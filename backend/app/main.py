import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import admin, auth, database, history, query
from app.core.config import get_settings
from app.db.models import Base
from app.db.seed import seed
from app.db.session import SessionLocal, engine
from app.services.agent_service import close_agent_service, get_default_agent_service

log = logging.getLogger("vigil")


def _assert_production_secrets(s) -> None:
    """Refuse to start with a weak JWT secret. Dev convenience is not worth a compromised API."""
    secret = (s.jwt_secret or "").strip()
    if secret == "dev-secret-change-me" or len(secret) < 32:
        raise RuntimeError(
            "JWT_SECRET is missing, is the default, or is shorter than 32 characters. "
            "Set a strong random secret before starting (see .env.example / PRODUCTION_CHECKLIST.md)."
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    logging.basicConfig(level=s.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _assert_production_secrets(s)
    if s.auto_create_tables:  # dev/test only; production uses `alembic upgrade head`
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as session:
        await seed(session)
    # Build the agent outside a request: the Postgres checkpointer's setup runs
    # CREATE INDEX CONCURRENTLY, which blocks on any open request transaction.
    try:
        await get_default_agent_service()
    except HTTPException as e:
        log.warning("agent service not ready at startup: %s", e.detail)
    yield
    await close_agent_service()


app = FastAPI(title="Vigil Agent", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_id(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    request.state.request_id = rid
    try:
        response = await call_next(request)
    except Exception:  # last resort: never leak a stack trace, always return JSON with a correlation id
        log.exception("unhandled error [%s] %s %s", rid, request.method, request.url.path)
        response = JSONResponse({"detail": "Internal server error", "request_id": rid}, status_code=500)
    response.headers["X-Request-ID"] = rid
    return response


app.include_router(auth.router)
app.include_router(database.router)
app.include_router(query.router)
app.include_router(history.router)
app.include_router(admin.router)


@app.get("/health")
async def health():
    """Liveness + basic DB readiness. Returns 503 if the app DB is unreachable."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}
    except Exception as e:
        log.warning("health check failed: %s", e)
        return JSONResponse(
            {"status": "degraded", "database": "error"},
            status_code=503,
        )
