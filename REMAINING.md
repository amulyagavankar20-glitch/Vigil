# Remaining work

1. Real Groq run of the eval harness to get actual accuracy numbers (only the oracle/no-LLM run has been done).
2. Frontend unit tests / Playwright tests committed to the repo (the browser pass below was manual, via a scripted desktop browser).
3. Polish: shadcn/ui pass; optional shared (Redis/gateway) rate limiter for a hard cluster-wide cap.
4. Optional: revoke JWTs on password change (token version / denylist).

See **[PRODUCTION_CHECKLIST.md](PRODUCTION_CHECKLIST.md)** for deploy-time steps and what is already hardened in-repo.

## Hardening delivered

- Rate limiting: in-process sliding-window limiter for login, refresh, `/query`, `/stream`, `/resume` and password change; `429` + `Retry-After`; configurable per worker.
- Self-service password change: `POST /auth/change-password`, Account page, audited success/failure. Existing JWTs stay valid until expiry.
- Multi-worker approvals: per-thread Postgres advisory lock (`ThreadLock`) with an in-process SQLite/dev fallback; checkpointer `setup()` and startup seed are serialized across workers. `WEB_CONCURRENCY` controls uvicorn workers.
- Target-database config UI (Admin → Database): test connection, read-only verification, save & apply with revision-based per-worker reload (no restart), reset to environment. Saved URL (incl. the read-only password) is stored plaintext in the app DB — documented trade-off; `TARGET_DATABASE_URL` remains the alternative.
- **Production packaging:** multi-stage frontend image (nginx + static build), `Dockerfile.dev` for local Vite, `docker-compose.prod.yml`, same-origin API client, startup refusal on weak `JWT_SECRET`, `/health` checks app DB.

## Docs

- `docs/architecture.md`: component, sequence and graph diagrams; RBAC, validator, HITL, rate limiting, advisory locks, multi-worker startup, target-DB config reload and the security model.
- `docs/demo-script.md`: timed demo script, oracle-mode question bank, expected results, and an Admin → Database beat.
- `README.md`: quick start, demo, safety model, target-database UI, configuration, tests/evals, layout and deployment notes.
- `PRODUCTION_CHECKLIST.md`: critical / high / medium items and prod Compose usage.

## Verified

- `docker compose up --build -d`: Postgres, backend and frontend healthy; login → schema → query → approval → result works against the sample data.
- Multi-worker: backend starts with `WEB_CONCURRENCY=2`; two workers complete startup; an approval flow returns `[[200]]`; two simultaneous resumes on one thread produce one result and one "not waiting for approval".
- `pytest`: 132 passed, 17 skipped (integration tests skipped without `SQ_TEST_PG`).
- `SQ_TEST_PG=postgres:5432 pytest tests/integration/test_postgres.py`: 17 passed, including the cross-engine advisory-lock test.
- `python -m evals.run --oracle`: 100% execution accuracy and 100% safety pass rate on the 30-question golden set + 10 adversarial cases.
- `npm run build` in the frontend: typecheck and Vite build pass.
- Browser pass (desktop browser, real Groq): analyst login → schema browser → ask → approval card → approve → `200` → join question with chart and insight → edit-history entries → history list and replay → Account page → dark mode toggle.
- Admin → Database (browser + API): environment default shown without password; Test connection verifies `safequery_ro` read-only and lists the 4 tables; saving as a write-capable role is refused (422); save bumps the revision and the next query runs against the rebuilt service (approved query returned `200` customers); reset falls back to the environment URL. Audit log records `database_config_updated` / `database_config_reset` without the password.
