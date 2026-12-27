# Production deployment checklist

Use this before putting Vigil (Vigil Agent) in front of real users or real data.
Items marked **DONE in repo** are implemented by the `production-hardening` changes.
Items marked **OPS** are environment / infrastructure steps you still perform at deploy time.

---

## Critical (must do)

- [x] **DONE in repo** — Production frontend image (multi-stage build + nginx)
  - `frontend/Dockerfile` builds static assets and serves with nginx.
  - `frontend/Dockerfile.dev` keeps the Vite dev server for local Compose.
  - `frontend/nginx.conf` serves SPA + proxies `/api/`, `/auth/`, `/query`, `/stream/`, `/resume`, `/schema`, `/history`, `/admin/`, `/health` to the backend.
- [x] **DONE in repo** — `docker-compose.prod.yml` for production-style compose (no Vite, no published Postgres port required).
- [x] **DONE in repo** — Fail startup if `JWT_SECRET` is the default or shorter than 32 characters.
- [x] **DONE in repo** — Health endpoint checks database connectivity (`/health`).
- [x] **DONE in repo** — `.env.example` documents production defaults (`SEED_DEMO_USERS=false`, strong secret, CORS).
- [x] **DONE in repo** — Frontend API client supports same-origin (empty `VITE_API_URL`) so nginx proxy works without hardcoding the API host.

- [ ] **OPS** — Generate a strong `JWT_SECRET` (≥32 random chars) and set it in the deploy environment. Never use the example value.
- [ ] **OPS** — Set `SEED_DEMO_USERS=false`. Change the admin password on first login (Account page) or set a strong `SEED_ADMIN_PASSWORD` only for bootstrap, then rotate.
- [ ] **OPS** — Set `CORS_ORIGINS` to your real frontend origin(s) only (comma-separated). No localhost in production.
- [ ] **OPS** — Terminate TLS (HTTPS) at a load balancer / reverse proxy. Do not expose HTTP only.
- [ ] **OPS** — Do not publish the Postgres port publicly. Keep the app DB and target DB private to the network.
- [ ] **OPS** — Put a **shared** rate limiter in front of the API if `WEB_CONCURRENCY > 1` (Redis, nginx `limit_req`, Cloudflare, API gateway). In-process limits are per worker.

---

## High priority

- [x] **DONE in repo** — Per-account Postgres targets are encrypted at rest using a key derived from `JWT_SECRET`; read-only role verification runs before save.
- [ ] **OPS** — Keep `JWT_SECRET` in a secrets manager and stable across deploys. Rotating it requires users to reconnect target databases.
- [ ] **OPS** — Ensure the backend can reach customer Postgres endpoints through firewall allowlists or private networking; require TLS where supported.
- [ ] **OPS** — Restrict backend egress to approved customer database networks. User-supplied DB hosts otherwise let signed-in users probe reachable Postgres endpoints.
- [ ] **OPS** — Front the stack with a reverse proxy (already partially covered by frontend nginx in prod compose). Add security headers at the edge if not already present.
- [ ] **OPS** — Set resource limits (CPU/memory) on containers and a backup schedule for the app DB (users, audit, history, checkpoints).
- [ ] **OPS** — Run a real Groq eval (`python -m evals.run` in `backend/`) and keep the report; do not rely only on the oracle harness for free-form quality.
- [ ] **Code (optional follow-up)** — Token revocation on password change (user token version / denylist). Today existing JWTs remain valid until expiry.

---

## Medium priority

- [ ] Frontend unit / Playwright tests for login → ask → approve → result.
- [ ] Structured JSON logging + metrics/traces.
- [ ] UI polish (e.g. shadcn/ui) if desired.
- [ ] CI pipeline: pytest, frontend `npm run build`, optional evals.

---

## Quick production start (Compose)

```bash
cp .env.example .env
# edit: JWT_SECRET, SEED_DEMO_USERS=false, CORS_ORIGINS=https://your.domain, GROQ_API_KEY=...

docker compose -f docker-compose.prod.yml up --build -d
```

- UI: port **8080** (nginx)
- API is not published separately; the UI proxies to the backend on the internal network.

For local development, keep using:

```bash
docker compose up --build -d   # Vite on 5173, API on 8000
```

---

## Pre-flight commands

```bash
# Backend tests
docker compose exec -T backend pytest

# Frontend production build (also runs in the prod image)
cd frontend && npm ci && npm run build

# Optional: real model eval (needs GROQ_API_KEY and target DB)
docker compose exec -T backend python -m evals.run
```
