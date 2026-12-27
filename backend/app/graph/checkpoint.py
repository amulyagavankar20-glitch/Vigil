"""Checkpointer factory. Postgres in production (survives restarts); SQLite/memory for dev and tests."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.services.thread_lock import advisory_key

SETUP_LOCK_NAME = "vigil:checkpointer-setup"


def _psycopg_url(url: str) -> str:
    # SQLAlchemy URL (postgresql+asyncpg://...) -> libpq URL for psycopg
    url = url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")
    # asyncpg spells the TLS option `ssl=`; libpq only understands `sslmode=`.
    return url.replace("?ssl=", "?sslmode=").replace("&ssl=", "&sslmode=")


@asynccontextmanager
async def _serialized_setup(url: str) -> AsyncIterator[None]:
    """Serialize checkpointer setup across workers.

    `setup()` runs CREATE INDEX CONCURRENTLY, which cannot run inside a transaction and must not
    race another worker doing the same. A session-level advisory lock on a separate autocommit
    connection serializes startup. The lock is released even if setup fails, and Postgres drops it
    if the worker dies.
    """
    engine = create_async_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    key = advisory_key(SETUP_LOCK_NAME)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
            try:
                yield
            finally:
                await conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    finally:
        await engine.dispose()


@asynccontextmanager
async def open_checkpointer(settings: Settings) -> AsyncIterator[BaseCheckpointSaver]:
    url = settings.database_url
    if url.startswith("postgresql"):
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(_psycopg_url(url)) as saver:
            async with _serialized_setup(url):
                await saver.setup()  # idempotent: creates checkpoint tables if missing
            yield saver
    elif url.startswith("sqlite"):
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        path = url.split(":///", 1)[1] if ":///" in url else ":memory:"
        async with AsyncSqliteSaver.from_conn_string(path.replace(".db", "_checkpoints.db")) as saver:
            yield saver
    else:
        from langgraph.checkpoint.memory import InMemorySaver

        yield InMemorySaver()
