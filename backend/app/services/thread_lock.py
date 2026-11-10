"""Per-thread run lock.

On Postgres this is a transaction-scoped advisory lock, shared by every backend worker, so two
workers cannot advance the same checkpoint thread at once. On SQLite/dev it falls back to an
asyncio lock in the current process.

Advisory locks are released automatically when the transaction ends or the connection closes, so a
crashed worker cannot leave a thread permanently locked.
"""
from __future__ import annotations

import asyncio
import hashlib
from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


def advisory_key(name: str) -> int:
    """Stable signed 64-bit key for a name (Postgres advisory locks take bigint)."""
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


class ThreadLock:
    def __init__(self, engine: AsyncEngine | None = None):
        self._engine = engine
        self._locks: dict[str, asyncio.Lock] = {}

    @property
    def distributed(self) -> bool:
        return self._engine is not None

    @asynccontextmanager
    async def hold(self, thread_id: str) -> AsyncIterator[None]:
        if self._engine is None:
            async with self._locks.setdefault(thread_id, asyncio.Lock()):
                yield
            return

        # A dedicated transaction holds the advisory lock for the critical section. If the worker
        # dies, Postgres closes the connection and releases it.
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": advisory_key(thread_id)},
            )
            yield

    async def aclose(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
