"""FastAPI dependencies that apply the configured rate limits."""
from __future__ import annotations

from fastapi import Depends, Request

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.rate_limit import enforce
from app.core.rbac import CurrentUser


def client_ip(request: Request) -> str:
    # Behind a proxy this is the proxy's address; configure trusted forwarded headers there.
    return request.client.host if request.client else "unknown"


def ip_rate_limit(scope: str, setting: str):
    async def dependency(request: Request) -> None:
        s = get_settings()
        if not s.rate_limit_enabled:
            return
        await enforce(scope, client_ip(request), getattr(s, setting), s.rate_limit_window_seconds)

    return dependency


def user_rate_limit(scope: str, setting: str):
    async def dependency(user: CurrentUser = Depends(get_current_user)) -> None:
        s = get_settings()
        if not s.rate_limit_enabled:
            return
        await enforce(scope, f"user:{user.id}", getattr(s, setting), s.rate_limit_window_seconds)

    return dependency
