"""Small in-process sliding-window rate limiter.

Limits are per process, not per cluster: with N backend workers each worker enforces its own
budget. Keep that in mind when scaling out (or front the API with a shared limiter).
"""
from __future__ import annotations

import asyncio
import time
from collections import deque

from fastapi import HTTPException, status


class SlidingWindowLimiter:
    """Allow at most `limit` hits per `window_seconds` for each key."""

    def __init__(self, limit: int, window_seconds: float):
        self.limit = max(0, int(limit))
        self.window = max(0.001, float(window_seconds))
        self._hits: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()
        self._last_sweep = 0.0

    async def check(self, key: str) -> tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_seconds)."""
        if self.limit <= 0:  # 0 disables the limit
            return True, 0, 0
        now = time.monotonic()
        cutoff = now - self.window
        async with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                retry = max(1, int(hits[0] + self.window - now) + 1)
                return False, 0, retry
            hits.append(now)
            remaining = self.limit - len(hits)
            if now - self._last_sweep >= self.window:
                self._sweep(cutoff)
                self._last_sweep = now
            return True, remaining, 0

    def _sweep(self, cutoff: float) -> None:
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= cutoff]:
            self._hits.pop(key, None)


_limiters: dict[tuple[str, int, float], SlidingWindowLimiter] = {}


def limiter(scope: str, limit: int, window_seconds: float) -> SlidingWindowLimiter:
    key = (scope, max(0, int(limit)), max(0.001, float(window_seconds)))
    return _limiters.setdefault(key, SlidingWindowLimiter(key[1], key[2]))


def reset() -> None:
    """Drop all counters. Tests use this; it is harmless in production."""
    _limiters.clear()


async def enforce(scope: str, identity: str, limit: int, window_seconds: float) -> None:
    ok, _, retry = await limiter(scope, limit, window_seconds).check(identity)
    if not ok:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many requests. Try again in {retry} seconds.",
            headers={"Retry-After": str(retry)},
        )
