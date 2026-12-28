# Vigil Agent

**Live app:** https://vigil-ui-6qku.onrender.com (sign-in required; the free server can take about a minute to wake).

Vigil is a self-hostable, review-first natural-language interface for PostgreSQL. A user asks a
question, the agent drafts one SQL query using only the schema allowed for that user's role, and a
deterministic validator checks the query before it can reach a read-only executor. By default, the
user reviews and approves the validated SQL before it runs.

Vigil is built for teams that want the convenience of text-to-SQL while keeping authorization,
query validation, approval, execution limits, and audit records in the application they operate.

## Product capabilities

- Natural-language to PostgreSQL SELECT queries using LangGraph and Groq-hosted `gpt-oss`.
- Schema retrieval filtered by role grants before schema details are sent to the SQL model.
- SQL validation with sqlglot, table allow-lists, function and construct restrictions, and a forced
  row limit.
- Human approval, rejection, or SQL editing before execution. Edited SQL is revalidated.
- A read-only executor with a read-only transaction, statement timeout, and bounded result fetch.
- Persistent query history, approval checkpoints, security audit events, and reconnectable SSE.
- Per-account PostgreSQL target connections, read-only role checks, and encrypted saved URLs.
- Results tables and interactive bar, line, and scatter charts with series toggles and range brushing.
- Admin pages for accounts, role grants, and audit history; self-service account and database settings.
- Local demo mode using the deterministic oracle provider without a Groq key.

## Architecture

### Architecture diagram

The application database stores Vigil users, roles, grants, history, audit records, saved target
connection settings, and LangGraph checkpoints. The target database holds the data being queried. In
the bundled Compose demo, these are separate PostgreSQL roles and schemas in one PostgreSQL
instance. In a deployed setup, a user's target database can be an external PostgreSQL server that
the backend can reach over the network.

```mermaid
flowchart TB
    USER([User browser<br/>React + TypeScript])
    NGINX[nginx<br/>static UI and /api proxy]

    subgraph API[FastAPI backend]
        direction TB
        AUTH[JWT auth, RBAC, rate limits]
        ROUTES[Query, history and admin APIs<br/>SSE streaming]
        AUTH --> ROUTES
    end

    subgraph GRAPH[LangGraph workflow]
        direction TB
        RETRIEVE[1. Retrieve schema<br/>only granted tables]
        GENERATE[2. Generate SQL]
        VALIDATE{3. Validate SQL<br/>sqlglot}
        APPROVE{4. Human approval}
        EXECUTE[5. Read-only execution<br/>timeout and row cap]
        PRESENT[6. Sanity checks, chart, insight]
        REPAIR[Bounded repair]

        RETRIEVE --> GENERATE --> VALIDATE
        VALIDATE -->|valid| APPROVE
        APPROVE -->|approve| EXECUTE
        APPROVE -->|edit| VALIDATE
        EXECUTE --> PRESENT
        VALIDATE -->|invalid| REPAIR
        EXECUTE -->|database error| REPAIR
        REPAIR --> VALIDATE
    end

    LLM[[Groq gpt-oss<br/>or offline oracle]]
    CHROMA[(Chroma<br/>schema index)]
    APPDB[(App PostgreSQL<br/>users, grants, history,<br/>audit, checkpoints)]
    TARGET[(Target PostgreSQL<br/>read-only role)]

    USER -->|HTTPS| NGINX --> AUTH
    ROUTES --> RETRIEVE
    ROUTES --> APPDB
    APPROVE -.->|checkpoint| APPDB
    RETRIEVE --> CHROMA
    GENERATE --> LLM
    REPAIR --> LLM
    PRESENT -.->|optional sample rows| LLM
    EXECUTE --> TARGET
```

TLS is terminated by a load balancer or reverse proxy in front of nginx. Rejecting a query ends the run without executing it. User-edited SQL is revalidated and never sent to repair.


### Request lifecycle

1. The browser submits a question to `POST /query`. The API creates a user-owned thread identifier
   and records the submitted question.
2. The browser opens `GET /stream/{thread_id}`. The API verifies ownership and starts or resumes the
   graph for the caller's effective target database.
3. Schema retrieval introspects the target database and searches relevant table descriptions. It
   filters candidate tables against the caller's grants before constructing model context.
4. The configured LLM returns a SQL candidate. The SQL validator parses and rewrites it, rejects
   disallowed constructs and tables, and enforces the configured row cap.
5. The graph pauses at the approval gate by default. The checkpoint is persisted so the browser can
   reconnect and the user can approve later, including after a backend restart.
6. `POST /resume` carries `approve`, `reject`, or `edit`. Approval executes the server-held
   validated SQL. Client SQL is ignored for approval. Edited SQL is validated directly and does not
   enter the automatic repair loop.
7. Before execution, the backend reloads grants supplied for resume and validates the SQL again.
   The result is bounded, checked for simple anomalies, saved with the graph checkpoint, and sent to
   the UI. Chart suggestions are deterministic; a short optional insight may be generated by the
   configured LLM.

The graph is:

```text
schema_retriever -> sql_generator -> safety_validator -> hitl_gate
                                                       -> sandboxed_executor
                                                       -> result_sanity
                                                       -> insight_chart
```

Validation and execution errors can use a bounded repair loop. A repaired query must pass
validation and is presented for approval again. The repair count is controlled by `MAX_REPAIRS`.

### Application and target database boundaries

- `DATABASE_URL` is the Vigil application database and LangGraph checkpointer.
- `TARGET_DATABASE_URL` is the target default for accounts without a saved connection.
- A saved connection in `user_target_database_config` overrides the default for that account only.
- Per-account target database configuration does not yet provide organization-level tenancy.
  Accounts in the same company do not share a saved connection automatically, and role definitions
  and grants remain global.
- The backend, not the browser, connects to the target PostgreSQL server. Customer database DNS,
  firewall, TLS, and routing must allow connections from the backend deployment.

## SQL sandbox and execution security

This section describes the sandbox boundary separately because it is the core safety mechanism.
Here, “sandbox” means a constrained SQL language plus restricted database credentials and
transactions. It is **not** an operating-system container or process sandbox. Vigil does not run
model-generated code or give the model a database tool or credential.

```mermaid
flowchart TD
    Q[User question] --> GR[Resolve caller grants]
    GR --> SC[Retrieve only granted tables and columns]
    SC --> PROMPT[Send question and filtered schema to SQL model]
    PROMPT --> CAND[SQL candidate]
    CAND --> PARSE[Parse as PostgreSQL with sqlglot]
    PARSE --> CHECK{One allowed query?<br/>tables allowed?<br/>functions allowed?}
    CHECK -->|No| REPAIR[Bounded automatic repair]
    REPAIR --> PARSE
    CHECK -->|Yes| CAP[Qualify tables and apply row cap]
    CAP --> REVIEW[Human reviews server held SQL]
    REVIEW -->|Reject| STOP[No execution]
    REVIEW -->|Edit| EDIT[Validate edited SQL directly]
    EDIT --> CHECK
    REVIEW -->|Approve| AGAIN[Recheck current grants and validate again]
    AGAIN --> TX[Read only database transaction]
    TX --> LIMIT[Statement timeout and bounded fetch]
    LIMIT --> RESULT[Result, sanity warnings, table, chart]
```

### What the validator enforces

`backend/app/tools/safe_sql.py` uses sqlglot to parse SQL with the PostgreSQL dialect. It:

- Accepts exactly one query expression (`SELECT` or a query using CTEs).
- Rejects write, DDL, transaction, session-control, file, attachment, and locking constructs.
- Rejects selected server, large-object, network, sleep, and session-inspection functions.
- Rejects table-valued functions and cross-database references.
- Rejects functions that read tables or run SQL from a string argument (such as `table_to_xml` and
  `ts_stat`), and any function sqlglot does not recognize unless it is on an explicit allow-list.
- Checks every referenced table against `(schema, table)` grants, including CTE-aware table checks.
- Adds the configured default schema to unqualified table names.
- Replaces a missing, non-literal, or over-cap `LIMIT` with `MAX_ROWS + 1` so truncation can be
  detected.

The validator is an application-layer guard, not the only protection. Immediately before running,
`SafeExecutor` opens a transaction, sets PostgreSQL transaction read-only, applies
`STATEMENT_TIMEOUT_MS`, executes the validated statement, and fetches at most `MAX_ROWS + 1` rows.
It returns at most `MAX_ROWS` rows and marks results that were truncated. The target login is also
verified not to have superuser, role/database creation, bypass-RLS, schema-create, or table-write
privileges when a user saves a connection.

The SQL approval card includes the validated SQL, tables used, and a deterministic heuristic risk
score. The risk score informs review; it does not replace validation or database permissions.

### Data sent to the model

- SQL generation receives the user's question and the retrieved, grant-filtered table names,
  columns, types, comments, and key relationships. It does not receive database credentials.
- After execution, if `INSIGHT_ENABLED=true`, the insight call receives the question, column names,
  and the first `INSIGHT_ROWS` rows from the result. Set `INSIGHT_ENABLED=false` to disable this
  result-sample call.
- The selected provider is controlled by `LLM_PROVIDER`. `oracle` is local and keyless; `groq`
  sends model requests to the configured Groq API.

The schema index contains introspected schema descriptions, not customer row data. Chroma is
in-process by default; set `CHROMA_DIR` to persist its local index across backend restarts. Each
account's agent uses that account's target connection when building or refreshing the schema
context.

## Per-account PostgreSQL connections

Users can open **Account → Your database** and configure a PostgreSQL host, port, database,
read-only username/password, schema list, and TLS preference. The flow is:

1. **Test connection** connects and reports PostgreSQL version, visible tables, and write privilege
   checks without saving anything.
2. **Save & apply** repeats the checks and stores the target URL encrypted in the application DB.
   Saved credentials are encrypted with a key derived from `JWT_SECRET`.
3. Each worker compares the account's revision with its live agent. The next request for that
   account rebuilds the agent against the saved target; other accounts retain their own target.
4. **Reset to deployment default** removes the saved row for the current account.

Changing `JWT_SECRET` also changes the derived encryption key. Keep the secret stable across
restarts and deploys. After a rotation, users whose saved URLs can no longer be decrypted need to
enter their database credentials again.

An admin who saves a connection can query the schemas configured for it. Other roles see only the
tables an admin has granted to their role.

Only PostgreSQL is supported as a target. `localhost` means the backend container or host itself;
it does not refer to the user's browser machine. For a database running on the Docker host,
`host.docker.internal` may be the correct host from the container. Hosted databases generally need
an IP allowlist, private route, VPN, or other network path from the backend.

Because authenticated users can submit target hostnames, a public deployment should restrict
backend outbound traffic to approved customer database networks. Otherwise the connection test can
be abused to probe reachable PostgreSQL endpoints. See the production checklist for deployment
operations.

## Deploy with Docker Compose

The production Compose file builds a static frontend served by nginx, keeps the API and PostgreSQL
on the private Compose network, runs Alembic migrations when the backend starts, and publishes only
the frontend port by default. HTTPS termination is expected at a load balancer or reverse proxy in
front of nginx.

### 1. Prepare the host

- Install Docker Engine or Docker Desktop with the Compose v2 plugin.
- Use a host with persistent disk for the Compose PostgreSQL volume.
- Point your deployment hostname at the host or load balancer.
- Plan TLS termination and backend-to-customer-PostgreSQL network access before onboarding users.

### 2. Configure deployment secrets

Start from the example and edit the root `.env` file. Do not commit it:

```powershell
Copy-Item .env.example .env
```

Set at least:

```dotenv
POSTGRES_PASSWORD=<unique-app-database-password>
JWT_SECRET=<at-least-32-random-characters>
SEED_DEMO_USERS=false
SEED_ADMIN_EMAIL=admin@your-domain.example
SEED_ADMIN_PASSWORD=<unique-bootstrap-admin-password>
CORS_ORIGINS=https://vigil.example.com
LLM_PROVIDER=groq
GROQ_API_KEY=<your-groq-api-key>
```

`JWT_SECRET` must be at least 32 characters; startup rejects the built-in development secret and
short values. Replace the example placeholder with a randomly generated value because the startup
check does not measure entropy. Treat it as a long-lived secret because saved target database URLs
depend on it. The seeded admin password is only applied when the account is first created; change it
after first login. Demo analyst and viewer accounts are only created when `SEED_DEMO_USERS=true`.
Use URL-safe characters in `POSTGRES_PASSWORD` with the current Compose URL interpolation. If you
need punctuation that requires URL encoding, update the Compose connection URLs accordingly.

For a keyless, constrained demo instead of Groq, set `LLM_PROVIDER=oracle` and
`EMBEDDINGS=hash`. Oracle mode answers only questions in `backend/evals/golden.json`; it is not a
general-purpose model.

### 3. Build and start the production stack

```powershell
docker compose -f docker-compose.prod.yml up --build -d
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f backend
```

The default UI address is `http://localhost:8080`. In production, put TLS-enabled ingress in front
of that port and expose the HTTPS hostname to users. The backend is not published on a host port in
the production Compose file. PostgreSQL has no host port mapping there either.

Health and docs while the API is reachable:

- `GET /health` — application DB readiness check.
- `/docs` — FastAPI OpenAPI docs when the backend is reachable through an approved route. The
  production nginx proxy currently exposes only the API route prefixes and does not proxy `/docs`;
  use an internal route or temporarily publish the backend port for operator access if needed.

Useful operations:

```powershell
docker compose -f docker-compose.prod.yml logs -f backend
docker compose -f docker-compose.prod.yml restart backend
docker compose -f docker-compose.prod.yml down
```

`down` preserves the named database volume. `down -v` deletes it, including application users,
history, audit data, and approval checkpoints. Files in `db/init/` are only run when the PostgreSQL
data volume is first created. Alembic migrations run on backend startup.

The Compose PostgreSQL database and role names are now `vigil` and `vigil_ro`. Existing volumes
created with the previous names are not renamed by Compose, and initialization scripts do not rerun
on an existing volume. Back up first and perform an explicit PostgreSQL role/database migration
before starting the renamed stack against existing data. Existing user emails are stored as account
data; changing the demo seed defaults does not rename accounts already in the application database.

### 4. Connect a customer's PostgreSQL database

The backend must resolve and connect to the customer database hostname and port. Have the customer
create a dedicated login with SELECT privileges for the schemas they want to expose. For example,
run an equivalent of this as a PostgreSQL administrator, adapting the database, schema, and
password:

```sql
CREATE ROLE vigil_reader LOGIN PASSWORD 'replace-with-a-secret';
GRANT CONNECT ON DATABASE customer_db TO vigil_reader;
GRANT USAGE ON SCHEMA analytics TO vigil_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO vigil_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics
  GRANT SELECT ON TABLES TO vigil_reader;
```

The role must not be a superuser and must not have write or schema-creation rights. Default
privileges apply to objects created by the role that runs `ALTER DEFAULT PRIVILEGES`; repeat the
configuration for the relevant object owners as needed. The app's connection probe rejects a role
that can write to the selected schemas.

Then the signed-in account opens **Account → Your database**, enters the reachable host, port,
database, username, password, schema list, and TLS mode, clicks **Test connection**, and chooses
**Save & apply** after read-only verification succeeds. For managed PostgreSQL, choose `require`
when the service requires TLS. A blank password reuses the account's saved password; before the
first save it can reuse the deployment default only when the form matches that exact default
connection.

For a free hosted setup, see [docs/deploy-free.md](docs/deploy-free.md).

## Development and local demo

The regular Compose file is for local development. It runs PostgreSQL, the backend, and the Vite
development server:

```powershell
docker compose up --build -d
docker compose ps
```

- UI: `http://localhost:5173`
- API: `http://localhost:8000`
- API docs: `http://localhost:8000/docs`
- Health: `http://localhost:8000/health`

The first PostgreSQL initialization creates the sample `analytics` schema and `vigil_ro`
account. Demo users are available only if `SEED_DEMO_USERS=true`:

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@vigil.dev` | `admin123` (unless changed in the environment on first seed) |
| Analyst | `analyst@vigil.dev` | `analyst123` |
| Viewer | `viewer@vigil.dev` | `viewer123` |

Use these only for local demos. Replace the seeded admin password and disable demo users for a
deployment.

### Run without Docker

The backend settings load `.env` from the process working directory. For a local backend process,
put development settings in `backend/.env` or export variables before importing `app.*`. A
reachable PostgreSQL target is required for normal startup; SQLite is useful for the test suite.

Backend, from `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

Frontend, from `frontend/` in another terminal:

```powershell
npm.cmd ci
npm.cmd run dev
```

## API and streaming contract

The browser uses `fetch` with bearer tokens and parses Server-Sent Events itself so it can
authenticate the stream. Login is form encoded (`username` and `password`). Main query endpoints:

| Method and path | Purpose |
| --- | --- |
| `POST /auth/login` | Form-encoded login; returns access and refresh tokens. |
| `POST /auth/refresh` | Rotate the access/refresh token pair. |
| `GET /auth/me` | Return current account, role, and allowed schemas. |
| `POST /query` | Record a question and return a new `thread_id`. |
| `GET /stream/{thread_id}` | Stream graph progress, approval interrupt, or final result. |
| `POST /resume` | Resume a paused thread with `approve`, `reject`, or `edit`. |
| `GET /schema` | Return tables and columns visible to the current role. |
| `POST /schema/refresh` | Admin refresh of the current account's target schema index. |
| `GET /database` | Return the caller's effective target connection metadata; never returns a password. |
| `POST /database/test` | Probe a proposed PostgreSQL connection without saving. |
| `PUT /database` | Verify and save the caller's target database connection. |
| `DELETE /database` | Remove the caller's target override and return to deployment default. |
| `/admin/*` | Account administration, role grants, audit history, and admin's own legacy database routes. |
| `GET /health` | Check application database connectivity. |

Thread identifiers are structured as `<user_id>:<conversation_id>:<run_id>`. Stream and resume
operations check ownership and return 404 for missing or foreign threads. Reconnecting to a stream
replays the persisted approval or result instead of starting a duplicate query.

## Configuration reference

Settings come from environment variables or `.env`. Compose overrides internal database URLs for
its network.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Vigil application DB and LangGraph checkpointer. |
| `POSTGRES_PASSWORD` | Compose application PostgreSQL password. Set a unique value outside local demos. |
| `TARGET_DATABASE_URL` | Deployment default target PostgreSQL connection. Per-account saved settings override it. |
| `TARGET_SCHEMAS` / `DEFAULT_SCHEMA` | Comma-separated schemas to introspect and default schema for unqualified names. |
| `JWT_SECRET` | Token signing and derived target-URL encryption key; at least 32 characters. |
| `ACCESS_TOKEN_MINUTES` / `REFRESH_TOKEN_DAYS` | Access and refresh token lifetimes. |
| `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` | Initial admin account values on first seed only. |
| `SEED_DEMO_USERS` | Seed analyst and viewer demo accounts. Keep false in deployments. |
| `CORS_ORIGINS` | Comma-separated browser origins allowed by the API. |
| `GROQ_API_KEY` | API key required when `LLM_PROVIDER=groq`. |
| `LLM_PROVIDER` / `LLM_MODEL` | `groq` or keyless `oracle`; default model is `openai/gpt-oss-120b`. |
| `LLM_TEMPERATURE` | Model sampling temperature. |
| `EMBEDDINGS` / `CHROMA_DIR` | `default` or offline `hash` embeddings; optional persistent Chroma directory. |
| `SCHEMA_TOP_K` | Maximum retrieved table documents when the caller can see more than this count. |
| `HITL_MODE` / `HITL_RISK_THRESHOLD` | `always`, `risky`, or `off`; risk cutoff for `risky`. |
| `MAX_REPAIRS` | Maximum automatic SQL repair attempts. |
| `MAX_ROWS` / `STATEMENT_TIMEOUT_MS` | Result cap and PostgreSQL statement timeout. |
| `INSIGHT_ENABLED` / `INSIGHT_ROWS` | Enable optional LLM insight and number of returned rows included in its prompt. |
| `AUTO_CREATE_TABLES` | Development table creation; production Compose disables it and uses Alembic. |
| `WEB_CONCURRENCY` | Uvicorn worker count. PostgreSQL advisory locks coordinate approvals; rate limits remain per worker. |
| `RATE_LIMIT_ENABLED` | Enable the in-process rate limiter. |
| `RATE_LIMIT_WINDOW_SECONDS` | Sliding window for rate limits. |
| `LOGIN_RATE_LIMIT` / `REFRESH_RATE_LIMIT` | Per-IP authentication endpoint limits. |
| `QUERY_RATE_LIMIT` | Per-user and endpoint limits for query, stream, and resume. |
| `PASSWORD_RATE_LIMIT` | Per-user password-change limit. |
| `FRONTEND_PORT` | Host port mapping for the production nginx container; defaults to `8080`. |

## Operations and production boundaries

The repository includes a production-oriented Compose stack, migrations, startup checks, read-only
target validation, and deployment guidance. A deployment still needs operator-owned infrastructure
and security controls:

- Terminate HTTPS at a load balancer or reverse proxy. The Compose nginx container itself serves
  HTTP.
- Store `.env` or its values in a secrets manager. Never commit credentials or production secrets.
- Use a strong `POSTGRES_PASSWORD`, `JWT_SECRET`, and bootstrap admin password.
- Set `SEED_DEMO_USERS=false` and keep CORS restricted to the actual UI origin.
- Restrict backend egress to approved target database endpoints and configure target TLS.
- Back up the application PostgreSQL database and test restoration. It stores accounts, audit,
  history, and LangGraph checkpoints.
- Add shared rate limiting if running multiple workers; current rate limits are in-process and
  apply independently per worker.
- Monitor backend, nginx, PostgreSQL, and external target connectivity. The liveness endpoint checks
  only the application database, not every user's target database.
- Enforce resource limits and database connection budgets. Each worker manages the effective
  `AgentService` instances for accounts with custom target connections.

Known product boundaries:

- Target connections are per account, not per organization. User accounts, roles, and role grants
  are not a complete SaaS tenant or membership model.
- PostgreSQL is the supported target database engine.
- The approval and SQL sandbox controls reduce risk but do not prove that a generated query answers
  the user's business question correctly.
- The in-process rate limiter is not a cluster-wide limiter.
- Password changes do not revoke already issued JWTs before expiry.
- A full browser end-to-end suite and real-Groq evaluation are still outstanding; check
  [`REMAINING.md`](REMAINING.md) before making verification claims.

See [`PRODUCTION_CHECKLIST.md`](PRODUCTION_CHECKLIST.md) for the operator checklist and
[`docs/architecture.md`](docs/architecture.md) for deeper sequence, concurrency, data-model, and
security details.

## Verification, tests, and evaluation

The backend unit and API suite runs from `backend/` using SQLite and fake LLM implementations:

```powershell
python -m pip install -r requirements.txt
pytest
pytest tests/test_agent.py::test_pauses_for_approval_then_runs_on_approve
```

PostgreSQL integration tests need the sample Compose database and `SQ_TEST_PG`:

```powershell
$env:SQ_TEST_PG = 'localhost:5432'
pytest tests/integration/test_postgres.py
```

The deterministic oracle evaluation needs the sample target database. A normal eval uses Groq and
the configured API key:

```powershell
python -m evals.run --oracle
python -m evals.run
python -m evals.run --ids g01 --tags join --limit 5 --fail-under 0.9
```

Evaluation reports are written under `backend/evals/reports/`. Oracle mode verifies the pipeline
against known cases; it is not a measure of free-form model quality. The frontend check is:

```powershell
cd frontend
npm.cmd ci
npm.cmd run build
```

There is no configured CI workflow, browser end-to-end suite, or lint script at this time.

## Repository map

```text
backend/app/api/          authentication, database connections, query streams, history, admin
backend/app/graph/        LangGraph workflow, prompts, checkpointer, model provider
backend/app/tools/        SQL validator/executor, schema retrieval, risk scoring, charts
backend/app/services/     per-account agent services, audit, locks, target config
backend/app/core/         settings, security, RBAC, rate limiting
backend/app/db/           models, migrations support, seed, sessions
backend/alembic/          production schema migrations
backend/evals/            golden cases, oracle, evaluation runner and reports
backend/tests/            backend unit, API, and PostgreSQL integration tests
frontend/src/pages/       Ask, History, Admin, Account, and Login
frontend/src/components/  approval, chat, charts, schema browser, result table, admin UI
frontend/src/lib/api.ts   shared HTTP/SSE client and frontend API types
db/init/                  first-volume PostgreSQL role and sample data initialization
docs/architecture.md      detailed component, sequence, concurrency, and security reference
docs/demo-script.md       deterministic local demo walkthrough
PRODUCTION_CHECKLIST.md   deployment operations checklist
docker-compose.prod.yml   production-oriented nginx, backend, and private PostgreSQL stack
```
