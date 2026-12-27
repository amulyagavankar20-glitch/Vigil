# AGENTS.md

Vigil Agent: text-to-SQL with table-level RBAC, human-in-the-loop approval, and a read-only executor.
FastAPI + LangGraph backend (`backend/`), React/Vite/TS frontend (`frontend/`), Postgres + Chroma. No CI configured.

## Commands

Backend — all imports are `app.*` / `evals.*`, so run from `backend/`:
- `pip install -r requirements.txt`
- `uvicorn app.main:app --reload`
- `pytest` — full suite; uses SQLite + fake LLM, needs no Postgres or Groq key
- `pytest tests/test_agent.py::test_pauses_for_approval_then_runs_on_approve` — single test
- `SQ_TEST_PG=localhost:5432 pytest tests/integration/test_postgres.py` — Postgres tests; skipped without `SQ_TEST_PG`, expects the compose DB state
- `alembic upgrade head` — migrations; `alembic/env.py` reads `DATABASE_URL`
- `python -m evals.run --oracle` — keyless eval, still needs the sample target DB. Flags: `--ids g01`, `--tags join`, `--limit`, `--fail-under`. Reports land in `backend/evals/reports/`.
- On PowerShell, set inline env vars with `$env:NAME='value'` (for example `SQ_TEST_PG`).

Frontend — from `frontend/`:
- `npm install`
- `npm run dev` (port 5173)
- `npm run build` — the only frontend check (`tsc -b && vite build`); there are no lint or test scripts.

Full stack:
- `cp .env.example .env` (set `JWT_SECRET` and `GROQ_API_KEY`), then `docker compose up --build`.

## Setup / config gotchas
- Settings read `.env` from the process CWD (`backend/app/core/config.py`). The root `.env` is picked up by Compose, not by `cd backend && uvicorn`; copy it to `backend/.env` or export the vars.
- Local `uvicorn` still needs a reachable `DATABASE_URL` (Postgres, or `sqlite+aiosqlite:///./dev.db`); startup runs `create_all` + seed.
- `get_settings()` is `lru_cache`d and `app/db/session.py` builds the engine at import time. Set env vars before importing `app.*` (that is what `tests/conftest.py` does).
- The backend starts without `GROQ_API_KEY`; the first query or schema call returns 503. Use `LLM_PROVIDER=oracle` for a keyless demo (answers only golden-set questions).
- Use `EMBEDDINGS=hash` offline; the default downloads Chroma's ONNX MiniLM on first use.
- `db/init/*.sql` runs only on the first Postgres volume init. `docker compose down -v` resets it; the sample `analytics` data is deterministic and the golden set depends on it.
- The executor always connects to the target DB as a read-only role. `TARGET_DATABASE_URL` is the default; a per-user row in `user_target_database_config` (Account → Your database, `app/services/target_db.py`) wins when present. App tables live in `public` and intentionally have no grants — do not add any.
- Saving a per-user connection is refused unless the role is verified read-only (`probe()` in `target_db.py`: no superuser/createdb/createrole/bypassrls, no schema CREATE, no table INSERT/UPDATE/DELETE/TRUNCATE). The URL is encrypted at rest using a key derived from `JWT_SECRET`.
- Target-DB changes apply per worker: the saved row carries a `revision` token, `get_agent_service()` compares it with the live service's revision and rebuilds on the next request. The `_load_target()` session is closed before `AgentService.create` (same CREATE INDEX CONCURRENTLY deadlock rule as lifespan startup). Replaced services are retired and closed after a grace period.
- Seed accounts: admin from `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`; demo analyst/viewer only when `SEED_DEMO_USERS=true` (`analyst123` / `viewer123`).
- New target tables need `POST /schema/refresh` (admin) or a restart; grant changes take effect on the next request.
- `WEB_CONCURRENCY` sets uvicorn workers. `>1` is safe on Postgres (per-thread advisory locks, serialized checkpointer setup and seed); SQLite keeps the in-process lock. Rate limits are per worker.
- Rate limiting is in-process (`app/core/rate_limit.py`). Tests keep it enabled with high limits in `tests/conftest.py`; set `RATE_LIMIT_ENABLED=false` or a specific `*_RATE_LIMIT=0` to disable.

## Architecture and invariants
- Flow: `POST /query` → `GET /stream/{thread_id}` (SSE) → `POST /resume` (SSE). Thread id is `<user_id>:<conversation>:<run>`; ownership is checked, and cross-user access is 404 + audited.
- Graph (`backend/app/graph/agent.py`): `schema_retriever → sql_generator → safety_validator → hitl_gate → sandboxed_executor → result_sanity → insight_chart`, with a bounded repair loop.
- Do not weaken these: RBAC filters the schema before the LLM sees it; approve executes the server-held validated SQL (client SQL is ignored); edit is re-validated and never sent to LLM repair; grants are re-read on resume and the executor re-validates immediately before running.
- `safe_sql.py` is the sqlglot guard (one SELECT/CTE, function/construct denylist, table allow-list, forced LIMIT); the read-only DB role is the second layer. It is covered by `tests/test_safe_sql.py` and the integration suite.
- `AgentService` is created during lifespan startup; a failed startup is retried lazily on the next request. Tests override `get_agent_service`. Its per-thread `ThreadLock` uses a Postgres advisory lock in production and an in-process `asyncio.Lock` for SQLite/dev, so multiple uvicorn workers are safe on Postgres.
- Keep agent/checkpointer initialization out of request handling. The Postgres checkpointer's `setup()` runs `CREATE INDEX CONCURRENTLY`, which blocks on an open request transaction; that is why `main.py` initializes the service in `lifespan`. Startup `setup()` and `seed()` are serialized across workers with advisory locks.
- Schema creation: `AUTO_CREATE_TABLES=true` runs `create_all` on startup (dev); Docker sets it false and Alembic owns the schema. Add an Alembic revision for model changes (`0001` initial, `0002` legacy target config, `0003` per-user target config).
- Streaming uses `fetch` + hand-parsed SSE, not `EventSource`, so the bearer token can be sent. Login is form-encoded `username`/`password`, not JSON.
- `frontend/src/lib/api.ts` is the single HTTP/SSE client; keep its types in sync with backend response models.

## Tests and evals
- `tests/conftest.py` forces `DATABASE_URL=sqlite+aiosqlite:///./test.db` and `BCRYPT_ROUNDS=4` before app import, and raises the rate limits so unrelated tests never trip them; fixtures drop/create tables and attach a SQLite file as schema `analytics`.
- `tests/helpers.py` has `FakeLLM`, routed by system-prompt prefix (`sql` / `repair` / `insight`), and `make_service`. New prompts must be routed there or tests fail loudly.
- Golden set `backend/evals/golden.json`: tests assert every gold query passes the validator for its role and every `attack_sql` is blocked. Keep `role`, `tags`, `difficulty`, and `attack_sql` consistent when editing.
- `tests/test_database_config.py` covers target-DB parsing, admin-only access, read-only rejection, save/reset and the revision reload. Tests that call `get_agent_service` without an override go through `_load_target()`; the 503 test patches it out.
- `ROLE_GRANTS` in `app/db/seed.py` is the source for both seeded grants and eval users; changing it affects both.
- `REMAINING.md` tracks what is and isn't verified (real Groq eval is still outstanding); don't treat unlisted claims as verified.

## Where to look
- `backend/app/graph/agent.py` — graph, prompts, repair/HITL routing
- `backend/app/tools/safe_sql.py` — validator + executor
- `backend/app/services/agent_service.py` — singleton, streaming, checkpointer, revision-aware reload
- `backend/app/services/target_db.py` — saved target-DB config: URL build/parse, read-only probe, persistence
- `backend/app/services/thread_lock.py` — Postgres advisory per-thread lock (in-process fallback)
- `backend/app/core/rate_limit.py` + `backend/app/api/rate_limit.py` — sliding-window limiter and dependencies
- `backend/app/api/auth.py` — login/refresh, change-password
- `backend/app/api/query.py` — SSE contract, thread ownership, persistence
- `backend/app/api/admin.py` — users, roles/grants, audit log, target-database config endpoints
- `backend/app/tools/schema_retriever.py` — introspection + RBAC-filtered Chroma retrieval
- `frontend/src/lib/api.ts` — every HTTP/SSE call and shared types
- `frontend/src/pages/Account.tsx` — self-service password change
- `frontend/src/components/admin/DatabaseTab.tsx` — Account → Your database (test / save & apply / reset)
- `docs/architecture.md` — component/sequence/graph diagrams and the security model
- `docs/demo-script.md` — timed demo script with oracle-mode questions and expected numbers
