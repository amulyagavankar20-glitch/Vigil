# SafeQuery Agent

Text-to-SQL with **table-level RBAC**, **human-in-the-loop approval** and a **read-only executor**.
Ask a question in plain English, inspect the generated SQL, then approve, edit or reject it before
anything runs.

Stack: React + Vite + TypeScript + Tailwind · FastAPI · LangGraph · PostgreSQL · Chroma (schema
retrieval only) · sqlglot · Groq-hosted `gpt-oss` (or an offline oracle for demos).

- **Architecture:** [`docs/architecture.md`](docs/architecture.md)
- **Demo video script:** [`docs/demo-script.md`](docs/demo-script.md)
- **Production checklist:** [`PRODUCTION_CHECKLIST.md`](PRODUCTION_CHECKLIST.md)
- **Remaining work:** [`REMAINING.md`](REMAINING.md)

---

## What it does

- **Natural language → one SQL query.** A LangGraph agent retrieves only the schema the user's role
  can access, generates SQL, validates it, and pauses for approval.
- **Review before running.** The approval card shows the SQL, tables used, and a deterministic risk
  score. `approve` runs the server-held SQL; `edit` is re-validated; `reject` ends the run.
- **Table-level RBAC.** Roles map to `(schema, table)` grants. The model never sees ungranted
  tables, and the validator enforces the same grants again before execution.
- **Defence in depth.** A sqlglot guard rejects writes/DDL/multi-statement/unsafe functions, and the
  executor connects as a read-only Postgres role with a timeout and row cap.
- **Auditable.** Logins, queries, approvals, edits, rejections, failures, admin changes and
  cross-user thread probes are recorded.
- **Persistent approvals.** Paused threads live in the LangGraph checkpointer, so an approval can
  wait hours and survive a restart.
- **History, admin and dark mode.** Reopen a past result or a pending approval; manage users, role
  grants and the audit log.
- **Configure the target database in the UI.** Admin → Database saves a Postgres connection, tests it,
  verifies the role is read-only, and every worker applies it on its next request — no restart, no
  `.env` edit.
- **Self-service account security.** Change your own password from the Account page; logins, refresh
  and query endpoints are rate-limited.
- **Multi-worker safe.** Per-thread approvals are serialized with a Postgres advisory lock, so the
  backend can run several uvicorn workers without double-resuming a paused thread.

---

## Quick start (Docker)

```bash
cp .env.example .env
# set a strong JWT_SECRET (>=32 chars; required — process refuses to start otherwise), then either:
#   GROQ_API_KEY=...            (real model), or
#   LLM_PROVIDER=oracle         (no key; answers the sample questions only)
docker compose up --build -d
docker compose ps               # postgres + backend healthy, frontend up
```

- Frontend: <http://localhost:5173>
- API docs: <http://localhost:8000/docs>
- Health: <http://localhost:8000/health>

Seeded accounts:

| Role | Email | Password |
|---|---|---|
| Admin | `admin@safequery.dev` | `admin123` |
| Analyst | `analyst@safequery.dev` | `analyst123` |
| Viewer | `viewer@safequery.dev` | `viewer123` |

Demo users exist only when `SEED_DEMO_USERS=true` (default in `.env.example` is `false`). Change the
admin password and use a unique `JWT_SECRET` before deploying anywhere.

Sample `analytics` data and the `safequery_ro` role are created by `db/init/*.sql` on the **first**
Postgres start. If you already have a `pgdata` volume, run `docker compose down -v` once to
re-initialise (this deletes app data, history and checkpoints too).

> The backend can run several uvicorn workers: set `WEB_CONCURRENCY` (default `1`). Approvals are
> serialized with a Postgres advisory lock, so a paused thread cannot be resumed twice. Rate limits
> are in-process, so each worker enforces its own budget.
> See [`docs/architecture.md#6-concurrency-startup-and-multi-worker-safety`](docs/architecture.md#6-concurrency-startup-and-multi-worker-safety).

### Production-style Compose

```bash
cp .env.example .env
# JWT_SECRET, SEED_DEMO_USERS=false, CORS_ORIGINS=https://your.domain, GROQ_API_KEY=...
docker compose -f docker-compose.prod.yml up --build -d
```

- UI on port **8080** (nginx static build; API proxied same-origin).
- Full checklist: [`PRODUCTION_CHECKLIST.md`](PRODUCTION_CHECKLIST.md).

---

## Demo without an API key

Set these in `.env` and restart the backend:

```dotenv
LLM_PROVIDER=oracle
EMBEDDINGS=hash
```

`oracle` is a demo harness, not a model. It answers the exact golden-set questions in
`backend/evals/golden.json` (case-insensitive) and refuses everything else. Good first questions:

```text
How many customers are there?
What is the total revenue for each product category?
Show the 3 cheapest products with their prices, cheapest first.
How many orders are there?
```

Expected numbers and a full recording script are in [`docs/demo-script.md`](docs/demo-script.md).
For free-form questions, use a real `GROQ_API_KEY`.

---

## How a query runs

```text
POST /query   {question, conversation_id?}            -> {thread_id}
GET  /stream/{thread_id}   (SSE)                      -> step* , then interrupt (approval) or result
POST /resume  {thread_id, action, sql?}  (SSE)        -> step* , then interrupt or result
                                                          action: approve | reject | edit
```

- `thread_id` is `<user_id>:<conversation>:<run>`. `/stream` and `/resume` verify the thread belongs
  to the caller and return **404** otherwise (so ids cannot be probed); the attempt is audited.
- `GET /stream` is idempotent: reconnecting replays the pending approval card or the finished
  result without re-running anything.
- `approve` executes the server-held, validated SQL — client SQL is ignored.
- `edit` is re-validated against current grants and never sent to the LLM repair loop.
- Grants are re-read at resume time, and the executor re-validates immediately before running.
- Validator or DB errors go back to the LLM up to `MAX_REPAIRS` times; repaired SQL is shown for
  approval again.
- `HITL_MODE=always|risky|off` (`risky` pauses at `HITL_RISK_THRESHOLD`). SQL is limited to
  `MAX_ROWS + 1` so truncation is detectable; the executor returns at most `MAX_ROWS`.

Graph: `schema_retriever → sql_generator → safety_validator → hitl_gate → sandboxed_executor →
result_sanity → insight_chart`, with a bounded repair loop. Details and diagrams:
[`docs/architecture.md`](docs/architecture.md).

---

## Safety model

1. **Schema filtering.** Retrieval runs against only the tables the caller's grants allow. The model
   never sees ungranted tables or the app's own `public` tables.
2. **SQL validation.** `sqlglot` enforces one statement, `SELECT`/CTE only, no DML/DDL/`SELECT
   INTO`/`FOR UPDATE`, a function denylist, a per-role table allow-list, schema-qualified tables and
   a forced `LIMIT`.
3. **Human approval.** By default every query pauses. Approve runs the server-held SQL; edit is
   re-validated; reject executes nothing.
4. **Read-only execution.** `SafeExecutor` connects as `safequery_ro`, opens a `READ ONLY`
   transaction, sets `statement_timeout`, caps rows and uses a small pool. A connection saved from
   Admin → Database is only accepted after the role is verified read-only.
5. **Audit.** Every security-relevant action is written to `audit_logs` and visible in the admin UI.

The validator is what enforces per-user table grants; the read-only role is a second layer, not a
replacement. See [`backend/app/tools/safe_sql.py`](backend/app/tools/safe_sql.py).

---

## Roles and grants

| Role | Default access |
|---|---|
| `viewer` | `analytics.products`, `analytics.orders`, `analytics.order_items` (no customer PII) |
| `analyst` | `analytics.*` |
| `admin` | `analytics.*` + user, role and audit management |

Grants are `(schema, table)` rows; `table = "*"` means the whole schema, including future tables.
Admins edit the matrix in **Admin → Role access**. Changes apply on each user's next request, and a
query already paused for approval picks up the new grants when it resumes. The app's `public` tables
are deliberately never granted.

---

## Target database (Admin → Database)

`TARGET_DATABASE_URL` is the default. Admins can override it in **Admin → Database** with host, port,
database, read-only username/password and schemas:

- **Test connection** connects, reports the server version and tables, and says whether the role is
  read-only. It saves nothing.
- **Save & apply** re-runs those checks, stores the connection and bumps a revision token. Each worker
  compares that token with the one its live agent was built from and rebuilds on its next request, so
  no restart is needed. In-flight streams keep the old connection for a short grace period.
- **Reset to environment** deletes the saved row; workers fall back to `TARGET_DATABASE_URL` on their
  next request.

Safeguards:

- A connection is refused unless the role is verified read-only: no
  `SUPERUSER`/`CREATEDB`/`CREATEROLE`/`BYPASSRLS`, no `CREATE` on the target schemas, and no
  `INSERT`/`UPDATE`/`DELETE`/`TRUNCATE` on their tables.
- RBAC is unchanged. The saved connection only changes *where* the schema comes from; per-role table
  grants still decide what each user can query.
- The password is never returned by the API. Leave the field blank when saving or testing to reuse the
  stored password (or the environment URL's password).
- The URL, including the password, is stored in plaintext in the app DB (`target_database_config`).
  The credential is intentionally read-only, but treat the app DB as sensitive. Keeping
  `TARGET_DATABASE_URL` in the environment remains the alternative.

---

## Configuration

Settings come from `.env` (read from the process working directory) or environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | Postgres localhost | App DB + LangGraph checkpointer. |
| `TARGET_DATABASE_URL` | `safequery_ro` localhost | Target DB default; a saved Admin → Database config wins. |
| `TARGET_SCHEMAS` | `analytics` | Comma-separated schemas to introspect. |
| `DEFAULT_SCHEMA` | `analytics` | Schema used for unqualified table names. |
| `JWT_SECRET` | (must set) | Signing secret; **≥32 random chars required** or the process exits. |
| `ACCESS_TOKEN_MINUTES` / `REFRESH_TOKEN_DAYS` | 30 / 7 | Token lifetimes. |
| `GROQ_API_KEY` | empty | Required when `LLM_PROVIDER=groq`. |
| `LLM_PROVIDER` | `groq` | `groq` or `oracle` (offline demo). |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Groq model id. |
| `EMBEDDINGS` | `default` | `default` (ONNX MiniLM) or `hash` (offline/test). |
| `HITL_MODE` / `HITL_RISK_THRESHOLD` | `always` / `0.4` | Approval policy. |
| `MAX_REPAIRS` | 2 | LLM repair attempts. |
| `MAX_ROWS` / `STATEMENT_TIMEOUT_MS` | 500 / 10000 | Executor caps. |
| `AUTO_CREATE_TABLES` | `true` | Dev/tests only; Docker sets `false` and Alembic owns the schema. |
| `SEED_DEMO_USERS` | `false` | Create the analyst/viewer demo accounts. |
| `WEB_CONCURRENCY` | `1` | uvicorn workers; `>1` is safe with Postgres advisory locks. |
| `RATE_LIMIT_ENABLED` | `true` | Turn the in-process limiter on/off. |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window for all limits. |
| `LOGIN_RATE_LIMIT` | `10` | Login attempts per IP per window. |
| `REFRESH_RATE_LIMIT` | `60` | Token refreshes per IP per window. |
| `QUERY_RATE_LIMIT` | `30` | Per user, per endpoint (`/query`, `/stream`, `/resume`) per window. |
| `PASSWORD_RATE_LIMIT` | `5` | Password changes per user per window. |

---

## Tests and evals

From `backend/`:

```bash
pip install -r requirements.txt
pytest                                   # SQLite + fake LLM; no Postgres or Groq key needed
pytest tests/test_agent.py::test_pauses_for_approval_then_runs_on_approve
```

Postgres integration tests (read-only role, timeout, checkpointer, golden set):

```bash
SQ_TEST_PG=localhost:5432 pytest tests/integration/test_postgres.py
```

Evals (30 golden questions + 10 adversarial cases):

```bash
python -m evals.run --oracle                 # keyless, needs the sample target DB
python -m evals.run                          # real Groq run
python -m evals.run --ids g01 --tags join --limit 5 --fail-under 0.9
```

Reports land in `backend/evals/reports/`. The oracle run is a pipeline check, not an LLM quality
measurement.

`tests/test_database_config.py` covers connection parsing, admin-only access, read-only rejection,
save/reset and the revision-based per-worker reload.

Frontend check (there is no lint or test script):

```bash
cd frontend && npm install && npm run build   # tsc -b && vite build
```

In Docker, run the same commands with `docker compose exec -T backend …` /
`docker compose exec -T frontend npm run build`.

---

## Local dev (no Docker)

```bash
# backend — needs a reachable DATABASE_URL (Postgres, or sqlite+aiosqlite:///./dev.db)
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload

# frontend
cd frontend
npm install
npm run dev
```

Notes:

- Settings read `.env` from the process CWD. The root `.env` is used by Compose; for local
  `cd backend && uvicorn`, copy it to `backend/.env` or export the variables.
- `get_settings()` is cached and the engine is built at import time, so set env vars before importing
  `app.*`.
- Use `EMBEDDINGS=hash` offline; the default downloads Chroma's ONNX MiniLM on first use.
- New target tables need `POST /schema/refresh` (admin) or a restart. A connection saved in
  Admin → Database applies on each worker's next request.

---

## Project layout

```text
backend/app/api/          auth, query/stream/resume, history, admin
backend/app/graph/        LangGraph nodes, prompts, checkpointer, LLM factory
backend/app/tools/        SafeSQL validator/executor, schema retrieval, risk, charts
backend/app/services/     AgentService singleton, streaming, audit, per-thread locks
backend/app/core/         config, security, RBAC, rate limiter
backend/app/db/           models, seed, session
backend/evals/            golden set, runner, oracle, reports
backend/tests/            unit/API tests + Postgres integration tests
frontend/src/pages/       Ask, History, Admin, Account, Login
frontend/src/components/  chat, approval card, results, chart, schema browser, admin tabs
frontend/src/lib/api.ts   the single HTTP/SSE client and shared types
db/init/                  first-start SQL: analytics data + read-only role
docs/                     architecture and demo script
PRODUCTION_CHECKLIST.md   deploy checklist
docker-compose.prod.yml   nginx static frontend + internal API
```

---

## Before deploying

Follow [`PRODUCTION_CHECKLIST.md`](PRODUCTION_CHECKLIST.md). Highlights:

- Rate limits are **per worker**. With `WEB_CONCURRENCY > 1`, either accept N× the configured
  budget or front the API with a shared limiter.
- Approvals are safe across workers via a Postgres advisory lock. SQLite/dev keeps the in-process
  fallback, so a multi-worker SQLite deployment is still unsupported.
- `JWT_SECRET` must be ≥32 characters or the backend **refuses to start**. Turn off `SEED_DEMO_USERS`
  and change the admin password (Account page).
- Password changes keep existing JWTs valid until they expire; there is no token revocation list.
- A saved target connection is stored in plaintext in the app DB. Prefer `TARGET_DATABASE_URL` in
  the environment / secrets manager.
- Use `docker compose -f docker-compose.prod.yml` (nginx + static build) or your own reverse proxy.
  Do not run the Vite dev server in production.
- Browser end-to-end tests and a real-Groq eval run are still outstanding — see
  [`REMAINING.md`](REMAINING.md).
