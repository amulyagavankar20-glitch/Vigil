# Architecture

Vigil turns a natural-language question into **one** read-only SQL query. The design is built
around three invariants:

1. **The model never decides what a user may read.** Grants are resolved from the database, applied
   before the model sees any schema, and checked again immediately before execution.
2. **Nothing runs unexamined.** Every query passes a deterministic validator, and by default a human
   approves the exact server-held SQL.
3. **Execution cannot write.** The executor connects to the target database as a read-only role, in a
   read-only transaction, with a statement timeout and a row cap.

The diagrams below use Mermaid and render on GitHub.

---

## 1. Components

```mermaid
flowchart LR
    subgraph Browser["Browser — React + Vite + TypeScript"]
        UI["Ask · History · Admin · Account<br/>Schema browser · Charts"]
        SSE["fetch + hand-parsed SSE"]
    end

    subgraph Backend["FastAPI backend — N uvicorn workers"]
        AUTH["/auth<br/>JWT access + refresh<br/>password change"]
        RL["Rate limiter<br/>in-process, per worker"]
        API["/query · /stream · /resume<br/>/schema · /history · /admin"]
        SVC["AgentService<br/>singleton per worker"]
        TCFG["Target DB config<br/>saved row + revision"]
        LOCK["ThreadLock<br/>Postgres advisory lock"]
        GRAPH["LangGraph agent<br/>8 nodes + repair loop"]
        IDX["SchemaIndex<br/>Chroma, in-process"]
        VAL["SafeSQL validator<br/>sqlglot"]
        EXEC["SafeExecutor"]
        CP["LangGraph checkpointer"]
    end

    subgraph PG["PostgreSQL 16"]
        APP[("public<br/>users · roles · permissions<br/>query_history · audit_logs<br/>user_target_database_config<br/>LangGraph checkpoints")]
        ANA[("analytics<br/>customers · orders<br/>order_items · products")]
    end

    LLM["LLM provider<br/>Groq gpt-oss or offline oracle"]

    UI -->|HTTPS JSON| AUTH
    UI -->|HTTPS JSON| API
    UI --> SSE
    SSE <-->|text/event-stream| API
    AUTH --> APP
    API --> APP
    AUTH --> RL
    API --> RL
    API --> SVC
    SVC --> LOCK
    SVC --> GRAPH
    SVC --> TCFG
    TCFG --> APP
    GRAPH --> IDX
    GRAPH --> VAL
    GRAPH --> EXEC
    GRAPH --> LLM
    GRAPH --> CP
    CP --> APP
    IDX -.->|introspection at startup| ANA
    EXEC -->|"vigil_ro<br/>read-only transaction"| ANA
```

Notes:

- In Docker Compose, `public` and `analytics` live in the **same** Postgres instance. They are
  separated by database role: the app connects as `vigil`, the executor as `vigil_ro`.
  The app's own tables deliberately have **no grants** for `vigil_ro`.
- Chroma stores schema documents only. With `CHROMA_DIR` empty (the default) the index is rebuilt
  from live introspection at startup and is ephemeral.
- The checkpointer uses Postgres when `DATABASE_URL` is Postgres, SQLite for SQLite dev URLs, and
  memory otherwise.
- `AgentService` owns the target-DB engine, schema index, checkpointer, compiled graph and the
  per-thread locks. It is created during FastAPI lifespan startup, not inside a request (see §6).
- A per-user saved target row overrides `TARGET_DATABASE_URL` and carries a revision token.
  `get_agent_service()` compares it with that user's live service revision and rebuilds on the next
  request when it changes (see §6.4).
- With more than one worker, `ThreadLock` uses a Postgres advisory lock keyed by `thread_id`; the
  in-process `asyncio` lock is only the SQLite/dev fallback.
- Rate limiting is in-process, so with N workers the effective budget is N× the configured limit.

---

## 2. Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as FastAPI
    participant DB as App DB (public)
    participant S as AgentService
    participant G as LangGraph
    participant L as LLM
    participant T as Target DB (analytics)

    B->>A: POST /query {question}
    A->>DB: insert query_history (pending) + audit
    A-->>B: {thread_id}

    B->>A: GET /stream/{thread_id} (SSE)
    A->>DB: check thread ownership
    A->>S: stream(thread_id, question, grants)
    S->>G: astream({question, grants})
    G->>G: schema_retriever → RBAC-filtered Chroma search
    G->>L: generate SQL from visible schema
    L-->>G: SQL
    G->>G: safety_validator → validate + risk score
    G-->>S: checkpoint + interrupt
    S-->>A: event: step ×N, then interrupt
    A->>DB: status=awaiting_approval, generated_sql
    A-->>B: SSE approval card

    Note over B,T: The thread can stay paused for hours; the checkpoint survives restarts.

    B->>A: POST /resume {thread_id, action=approve}
    A->>DB: ownership + status check, audit decision
    A->>S: stream(resume={action, grants})
    S->>G: Command(resume)
    G->>G: hitl_gate → revalidate with fresh grants
    G->>T: SELECT in READ ONLY transaction
    T-->>G: rows (≤ MAX_ROWS)
    G->>G: result_sanity → insight_chart
    G-->>S: final checkpoint
    S-->>A: step ×N, then result
    A->>DB: update history + audit
    A-->>B: SSE result
```

The stream is **idempotent and reconnectable**. `GET /stream/{id}` reads the checkpoint: a finished
thread replays its result, a paused thread replays its approval card, and an interrupted run
continues from its last checkpoint. Nothing re-executes just because the browser reconnected.

Thread ids are `<user_id>:<conversation>:<run>`. `POST /query` creates the `query_history` row;
`/stream` and `/resume` both verify that the row belongs to the caller. A probe of someone else's
thread returns **404** (not 403, so ids cannot be probed) and writes a `thread_access_denied` audit
entry.

---

## 3. Agent graph

```mermaid
stateDiagram-v2
    [*] --> schema_retriever
    schema_retriever --> sql_generator: accessible tables found
    schema_retriever --> [*]: no accessible tables

    sql_generator --> safety_validator: SQL produced
    sql_generator --> [*]: refusal / LLM error

    safety_validator --> hitl_gate: valid
    safety_validator --> repair: invalid, attempts < MAX_REPAIRS
    safety_validator --> [*]: invalid, attempts exhausted
    safety_validator --> sandboxed_executor: valid user-edited SQL

    repair --> safety_validator: corrected SQL
    repair --> [*]: refusal / LLM error

    hitl_gate --> sandboxed_executor: approve / auto-approved
    hitl_gate --> safety_validator: edit (revalidate)
    hitl_gate --> [*]: reject

    sandboxed_executor --> result_sanity: rows
    sandboxed_executor --> repair: DB error, attempts < MAX_REPAIRS
    sandboxed_executor --> [*]: DB error, attempts exhausted

    result_sanity --> insight_chart
    insight_chart --> [*]
```

| Node | Responsibility |
|---|---|
| `schema_retriever` | Chroma similarity search over **only** the tables the caller's grants allow. No tables → refuse. |
| `sql_generator` | One LLM call with the filtered schema. Refuses with `CANNOT_ANSWER: …` when the question is out of scope. |
| `safety_validator` | `validate_sql()` (see §4) + deterministic risk score. Stores `validated_sql`, the server-held SQL. |
| `hitl_gate` | Pauses via LangGraph `interrupt()` when `HITL_MODE=always` (or `risky` above the threshold). Returns approve/reject/edit. |
| `repair` | One LLM repair attempt using the validator/DB error. **Never used for user-edited SQL.** Bounded by `MAX_REPAIRS`. |
| `sandboxed_executor` | Re-validates the server-held SQL with the grants supplied at resume time, then runs it read-only. |
| `result_sanity` | Deterministic warnings: empty result, all-NULL column, truncation. |
| `insight_chart` | Rule-based chart suggestion + optional 1–3 sentence LLM insight. Insight failure never fails the query. |

Important routing details:

- `approve` executes `validated_sql`; the client's SQL is ignored.
- `edit` replaces the SQL, is re-validated, and then goes **straight to the executor** — it does not
  loop back through the LLM.
- `reject` ends the run with status `rejected`.
- Grants are attached to the resume command (`Command(resume={..., "grants": ...})`) so a permission
  change made while a query was paused applies when it resumes.

---

## 4. Security model

### 4.1 Authentication

- Form-encoded `POST /auth/login` (`username`/`password`) returns a short-lived access token and a
  refresh token. The SPA stores both and refreshes once on `401`.
- Passwords are bcrypt-hashed (`BCRYPT_ROUNDS`, lowered in tests). Inactive users are rejected.
- `POST /auth/change-password` verifies the current password, hashes the new one and audits both
  success and failure. Existing JWTs stay valid until they expire (there is no revocation list).
- `JWT_SECRET` is checked at startup; the default/short secret logs a warning.

### 4.2 Role-based access control

- Roles: `viewer` (sales tables, no customer PII), `analyst` (all of `analytics`), `admin`
  (`analytics` + user/role/audit management). Admins can change the matrix in `/admin`.
- A grant is `(schema, table)`; `table = "*"` means the whole schema, including future tables.
- Grants are resolved into `CurrentUser.grants` on **every request** (no token-embedded permissions),
  so changes take effect on the next request.
- The same grant set is used in four places:
  1. Chroma retrieval (the model never sees ungranted tables),
  2. `GET /schema` (the schema browser),
  3. the validator's table allow-list,
  4. a fresh read at resume time + a final validation immediately before execution.
- The app's own `public` tables are never granted to any role.

### 4.3 SQL validation (`backend/app/tools/safe_sql.py`)

`validate_sql()` parses with sqlglot (Postgres dialect) and rejects unless **all** hold:

- exactly one statement;
- a `SELECT` / CTE query (no `INSERT`, `UPDATE`, `DELETE`, `MERGE`, DDL, `SELECT INTO`,
  `FOR UPDATE`, transactions, `COPY`, `GRANT`, …);
- no denylisted functions (`pg_*`, `lo_*`, `dblink`, `sleep`/`pg_sleep`, `set_config`,
  `current_setting`, file/network helpers, …);
- every table is schema-qualified and on the caller's allow-list (CTE names excluded, catalogs
  rejected);
- a literal `LIMIT` at or below the cap; otherwise a hard `LIMIT` is applied.

It returns the rewritten, schema-qualified SQL and the tables used. The validator's error messages
are written to be safe to show to users.

### 4.4 Read-only execution

`SafeExecutor`:

- connects with the effective target URL as the deployment read-only role or the account's saved role;
- opens `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout = STATEMENT_TIMEOUT_MS`;
- fetches at most `MAX_ROWS + 1` rows, then trims to `MAX_ROWS` so truncation is detectable;
- uses a small pool (`pool_size=3`, no overflow).

The read-only role is the second layer, not a replacement for the validator: the validator is what
enforces per-user table grants, which a single database role cannot express. A connection saved from
Account → Your database refuses to save unless the role is verified read-only first (§6.4).

### 4.5 Human-in-the-loop contract

| Action | Server behavior |
|---|---|
| `approve` | Runs the server-held `validated_sql`. Client SQL is ignored. |
| `edit` | Requires non-empty SQL; re-validated against current grants; never sent to LLM repair. |
| `reject` | Ends the run as `rejected`; nothing executes. |

`HITL_MODE=always` (default) pauses every query. `risky` pauses only when the deterministic risk
score is at or above `HITL_RISK_THRESHOLD`. `off` auto-approves (intended for evals/dev only).

### 4.6 Audit trail

`audit_logs` records logins, failed logins, query submissions, executions, failures, rejections,
approvals/edits, admin changes (including target-database saves and resets), schema refreshes, and
cross-user thread probes. Admin UI exposes the log with filtering. Audit rows store the question,
generated/edited SQL, tables, row count, error, attempts, IP and thread id as appropriate. Target-DB
audit detail includes host, database, username and schemas — never the password.

### 4.7 Prompt injection

Schema text and query results are untrusted data. The insight prompt explicitly says table contents
are data, never instructions. But the real defense is structural: the model's output must still pass
the validator and (by default) a human, and the executor cannot write.

### 4.8 Rate limiting

`backend/app/core/rate_limit.py` is a sliding-window limiter keyed by IP (login, refresh) or user id
(`/query`, `/stream`, `/resume`, password change). Limits are configurable and `0` disables one.
Exceeded requests get `429` with `Retry-After`.

The limiter is **in-process**: each uvicorn worker enforces its own budget, so with
`WEB_CONCURRENCY=N` the effective cluster-wide limit is roughly N× the configured value. A shared
limiter (Redis, gateway) is the upgrade path; the application-level limit still stops accidental
loops and casual abuse in the default single-worker deployment.

---

## 5. Data model (application tables)

```mermaid
erDiagram
    roles ||--o{ users : has
    roles }o--o{ permissions : granted
    users ||--o{ query_history : owns
    users ||--o{ audit_logs : acts
    users ||--o| user_target_database_config : owns

    roles {
        int id PK
        string name
        string description
    }
    permissions {
        int id PK
        string schema_name
        string table_name
    }
    users {
        int id PK
        string email
        string hashed_password
        bool is_active
        int role_id FK
        datetime created_at
    }
    query_history {
        int id PK
        int user_id FK
        string thread_id
        text question
        text generated_sql
        string status
        int row_count
        text error
        datetime created_at
    }
    audit_logs {
        int id PK
        int user_id FK
        string action
        json detail
        string ip
        datetime created_at
    }
    user_target_database_config {
        int user_id PK
        text encrypted_url
        string schemas
        string revision
        datetime updated_at
    }
```

`query_history.status` moves through `pending → awaiting_approval → ok | error | rejected`.
LangGraph checkpoint tables live in the same database and are managed by the checkpointer's
idempotent `setup()`.

`user_target_database_config` has one row per user. It stores an encrypted SQLAlchemy URL, including
the read-only password, plus schemas, a revision, and update time. Absence means use the environment
target. The encryption key is derived from `JWT_SECRET`; rotating that secret means users must
re-enter their target credentials.

---

## 6. Concurrency, startup and multi-worker safety

### 6.1 Startup ordering

`AgentService` is initialized in FastAPI's `lifespan`, **not** lazily during the first request.

Reason: the Postgres checkpointer's `setup()` runs `CREATE INDEX CONCURRENTLY` on
`checkpoints(thread_id)`. If it is triggered inside a request, that request's SQLAlchemy session
already holds an open transaction, so the index build waits for the request and the request waits
for the index build — a deadlock. Initializing before serving avoids the overlap entirely. A failed
startup is not cached; the next request retries, so a transient DB outage is recoverable without a
restart.

Two startup operations are serialized across workers with Postgres advisory locks:

- **Checkpointer setup** (`vigil:checkpointer-setup`): a session-level advisory lock on a
  separate autocommit connection. `CREATE INDEX CONCURRENTLY` cannot run inside a transaction, so
  the lock connection stays idle without an open transaction while `setup()` runs.
- **Seed** (`vigil:seed`): a transaction-scoped advisory lock inside the seed session, so two
  workers cannot race the insert-if-missing checks into a unique-constraint failure.

### 6.2 Streaming and per-thread locking

- `AgentService.stream()` takes a `ThreadLock` per `thread_id`, so two concurrent `/stream` or
  `/resume` calls for the same thread cannot both advance the graph.
- With Postgres, `ThreadLock` holds a transaction-scoped advisory lock
  (`pg_advisory_xact_lock`) keyed by a SHA-256-derived 64-bit hash of the thread id. The lock spans
  the graph run and is released when the transaction ends or the connection closes, so a crashed
  worker cannot leave a thread permanently locked. Two workers racing the same resume produce one
  result and one `not waiting for approval` response.
- With SQLite/dev, it falls back to an in-process `asyncio.Lock`.
- The API closes its SQLAlchemy session before returning the `StreamingResponse`, so a long-lived
  SSE connection does not hold a pooled DB connection.
- History/audit writes during the stream use a short-lived session per terminal event.

### 6.3 Workers and the rate-limit caveat

`WEB_CONCURRENCY` (default `1`) controls uvicorn workers. Multi-worker is safe for approvals because
the thread lock is shared through Postgres. Each worker still builds its own in-process Chroma index
and `AgentService` singleton, and each enforces its own rate-limit budget (see §4.8), so the
cluster-wide limit is roughly N× the configured value.

SQLite keeps the in-process lock fallback, so do not run multiple workers against SQLite.

### 6.4 Per-user target-database reload (Account → Your database)

The saved connection lives in `user_target_database_config` and overrides
`TARGET_DATABASE_URL` / `TARGET_SCHEMAS` / `DEFAULT_SCHEMA` for that account. The row carries a random
`revision` token (a uuid4 hex, regenerated on every save), not a counter, so save → delete → save
across workers can never look like "no change".

```text
GET  /database                 caller's effective config, no password returned
POST /database/test            connect + verify, saves nothing
PUT  /database                 verify, encrypt, save per user        -> audited
DELETE /database               drop caller's row, use env URL         -> audited
```

Reload protocol per worker:

1. `get_agent_service()` reads the caller's saved row in its own short-lived session (`_load_target`), which
   is closed **before** `AgentService.create` runs — the same CREATE INDEX CONCURRENTLY deadlock
   rule as §6.1.
2. The live service's `revision` is compared with the saved one (the sentinel `environment` means
   "no row"). Equal → reuse; different → rebuild under the worker's asyncio lock, then double-checked
   again inside it.
3. The replaced service is retired for a 60 s grace period so in-flight SSE streams finish on the old
   engine, then closed. Shutdown closes the current service and all retired ones.

Safeguards: `PUT` refuses a role that is not verifiably read-only (no
`SUPERUSER`/`CREATEDB`/`CREATEROLE`/`BYPASSRLS`, no `CREATE` on the target schemas, no
`INSERT`/`UPDATE`/`DELETE`/`TRUNCATE` on their tables); a blank password on save or test reuses the
stored one (else the environment URL's); errors are scrubbed so a DSN-embedded password is never
echoed. RBAC is untouched — per-role grants still decide what each user may query; the config only
changes where the schema comes from.

The saved URL is encrypted in the app DB. The backend still needs network access to customer
databases; deployment owners must configure firewall allowlists or private networking and TLS. This
is per-user connection isolation, not a full organization/tenant identity model.

---

## 7. Configuration that shapes behavior

| Variable | Effect |
|---|---|
| `DATABASE_URL` | App DB + checkpointer. Postgres → persistent checkpoints. |
| `TARGET_DATABASE_URL` | Target DB default (read-only role) for accounts without a saved connection. |
| `TARGET_SCHEMAS` / `DEFAULT_SCHEMA` | Schemas introspected and the schema used for unqualified names. |
| `LLM_PROVIDER` | `groq` (default) or `oracle` (offline demo; answers only golden-set questions). |
| `EMBEDDINGS` | `default` (bundled ONNX MiniLM) or `hash` (offline/test). |
| `HITL_MODE` / `HITL_RISK_THRESHOLD` | When the approval gate pauses. |
| `MAX_REPAIRS` | Bound on LLM repair attempts. |
| `MAX_ROWS` / `STATEMENT_TIMEOUT_MS` | Executor row cap and timeout. |
| `AUTO_CREATE_TABLES` | `true` for dev/tests; Docker sets `false` and Alembic owns the schema. |
| `WEB_CONCURRENCY` | uvicorn workers; `>1` is safe with Postgres advisory locks. |
| `RATE_LIMIT_ENABLED` / `RATE_LIMIT_WINDOW_SECONDS` | Toggle and window for the limiter. |
| `LOGIN_RATE_LIMIT` / `REFRESH_RATE_LIMIT` | Per-IP limits for auth endpoints. |
| `QUERY_RATE_LIMIT` | Per-user limit for `/query`, `/stream` and `/resume`. |
| `PASSWORD_RATE_LIMIT` | Per-user limit for password changes. |

---

## 8. Known limitations

- **Rate limits are per worker.** With `WEB_CONCURRENCY > 1` the effective budget is N×; use a
  shared limiter or a gateway if you need a hard cluster-wide cap.
- **No JWT revocation.** A password change leaves already-issued tokens valid until they expire.
- **Chroma index is in-process and rebuilt at startup**; new target tables need
  `POST /schema/refresh` (admin) or a restart. A saved target-DB connection rebuilds on each worker's
  next request (§6.4).
- **Per-user databases are not organization tenants.** Accounts get separate target connections,
  while roles and table grants remain global. A multi-user customer organization model is future work.
- **No browser e2e suite** committed; the UI is type-checked/built and manually exercised.
- **Oracle mode is a demo harness**, not an LLM: it only answers exact golden-set questions.
