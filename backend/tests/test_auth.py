from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.rate_limit import SlidingWindowLimiter, reset
from app.db.models import AuditLog
from app.db.session import SessionLocal

ADMIN = {"username": "admin@safequery.dev", "password": "admin123"}


async def _login(client, creds=ADMIN):
    return await client.post("/auth/login", data=creds)


@pytest.mark.asyncio
async def test_login_ok_and_me(client):
    r = await _login(client)
    assert r.status_code == 200
    tokens = r.json()
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200
    body = me.json()
    assert body["role"] == "admin"
    assert "analytics" in body["allowed_schemas"]


@pytest.mark.asyncio
async def test_login_bad_password(client):
    r = await _login(client, {"username": ADMIN["username"], "password": "nope"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_me_requires_token(client):
    assert (await client.get("/auth/me")).status_code == 401


@pytest.mark.asyncio
async def test_refresh_cannot_be_used_as_access(client):
    tokens = (await _login(client)).json()
    r = await client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_refresh_flow(client):
    tokens = (await _login(client)).json()
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    assert r.json()["access_token"]
    bad = await client.post("/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert bad.status_code == 401


# ---------------------------------------------------------------- rate limiting
@pytest.mark.asyncio
async def test_sliding_window_limiter():
    limiter = SlidingWindowLimiter(2, 60)
    assert await limiter.check("key") == (True, 1, 0)
    assert await limiter.check("key") == (True, 0, 0)
    ok, remaining, retry = await limiter.check("key")
    assert not ok and remaining == 0 and retry >= 1
    assert (await limiter.check("other"))[0]


@pytest.mark.asyncio
async def test_login_is_rate_limited(client, monkeypatch):
    from app.api import rate_limit as api_rate_limit

    reset()
    monkeypatch.setattr(api_rate_limit, "get_settings", lambda: SimpleNamespace(
        rate_limit_enabled=True, rate_limit_window_seconds=60,
        login_rate_limit=2, refresh_rate_limit=100, query_rate_limit=100, password_rate_limit=100,
    ))
    try:
        for _ in range(2):
            assert (await _login(client, {"username": ADMIN["username"], "password": "nope"})).status_code == 401
        r = await _login(client, {"username": ADMIN["username"], "password": "nope"})
        assert r.status_code == 429
        assert r.headers["retry-after"]
        assert "Too many requests" in r.json()["detail"]
    finally:
        reset()


# ---------------------------------------------------------------- change password
@pytest.mark.asyncio
async def test_change_password_flow(client):
    tokens = (await _login(client)).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    r = await client.post("/auth/change-password", headers=headers,
                          json={"current_password": "admin123", "new_password": "newadmin123"})
    assert r.status_code == 200 and r.json()["status"] == "ok"

    assert (await _login(client, {"username": ADMIN["username"], "password": "admin123"})).status_code == 401
    assert (await _login(client, {"username": ADMIN["username"], "password": "newadmin123"})).status_code == 200

    async with SessionLocal() as db:
        actions = [a.action for a in (await db.scalars(select(AuditLog))).all()]
    assert "password_changed" in actions


@pytest.mark.asyncio
async def test_change_password_rejects_wrong_current(client):
    tokens = (await _login(client)).json()
    r = await client.post(
        "/auth/change-password",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        json={"current_password": "wrong-password", "new_password": "newadmin123"},
    )
    assert r.status_code == 400 and "Current password is incorrect" in r.text


@pytest.mark.asyncio
async def test_change_password_requires_auth_and_min_length(client):
    assert (await client.post("/auth/change-password",
                              json={"current_password": "x", "new_password": "newadmin123"})).status_code == 401
    tokens = (await _login(client)).json()
    r = await client.post(
        "/auth/change-password",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        json={"current_password": "admin123", "new_password": "short"},
    )
    assert r.status_code == 422
