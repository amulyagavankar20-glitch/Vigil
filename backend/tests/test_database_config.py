import pytest
import pytest_asyncio
from sqlalchemy import select

from app.db.models import AuditLog, TargetDatabaseConfig
from app.db.seed import seed
from app.db.session import SessionLocal
from app.main import app
from app.services.agent_service import get_agent_service
from app.services.target_db import (
    ConfigError, ProbeResult, build_url, describe, parse_schemas, password_of,
)
from tests.helpers import FakeLLM, make_service

ADMIN = ("admin@vigil.dev", "admin123")


async def login(client, email, password, expect=200):
    r = await client.post("/auth/login", data={"username": email, "password": password})
    assert r.status_code == expect, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"} if expect == 200 else None


@pytest_asyncio.fixture
async def env(client, target_db, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "seed_demo_users", True)
    async with SessionLocal() as s:
        await seed(s)
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name FROM customers"] * 5), hitl_mode="off")
    app.dependency_overrides[get_agent_service] = lambda: svc
    env = type("Env", (), {})()
    env.c = client
    env.admin = await login(client, *ADMIN)
    env.analyst = await login(client, "analyst@vigil.dev", "analyst123")
    yield env
    app.dependency_overrides.clear()


def body(**kw):
    base = {"host": "db.example", "port": 5432, "database": "analytics", "username": "reader",
            "password": "s3cret", "schemas": "analytics"}
    base.update(kw)
    return base


# ------------------------------------------------------------ parsing / building
def test_schemas_are_normalised_and_validated():
    assert parse_schemas(" Analytics , reporting ") == ["analytics", "reporting"]
    with pytest.raises(ConfigError):
        parse_schemas("")
    with pytest.raises(ConfigError):
        parse_schemas("analytics; DROP TABLE users")
    with pytest.raises(ConfigError):
        parse_schemas("9nope")


def test_url_round_trip_keeps_the_password_private_in_describe():
    url = build_url(host="db.example", port=6543, database="analytics", username="reader", password="s3cret")
    assert url.startswith("postgresql+asyncpg://")
    assert password_of(url) == "s3cret"
    info = describe(url)
    assert info == {"host": "db.example", "port": 6543, "database": "analytics",
                    "username": "reader", "has_password": True, "ssl_mode": "prefer"}


def test_build_url_rejects_missing_fields_and_bad_port():
    with pytest.raises(ConfigError):
        build_url(host="", port=5432, database="d", username="u", password="p")
    with pytest.raises(ConfigError):
        build_url(host="h", port=70000, database="d", username="u", password="p")


# ------------------------------------------------------------ access control
@pytest.mark.asyncio
async def test_database_endpoints_are_admin_only(env):
    calls = [("GET", "/admin/database", None), ("POST", "/admin/database/test", body()),
             ("PUT", "/admin/database", body()), ("DELETE", "/admin/database", None)]
    for who in (env.analyst,):
        for method, url, payload in calls:
            r = await env.c.request(method, url, headers=who, json=payload)
            assert r.status_code == 403, (method, url, r.status_code)
    for method, url, payload in calls:
        assert (await env.c.request(method, url, json=payload)).status_code == 401


# ------------------------------------------------------------ read / save / reset
@pytest.mark.asyncio
async def test_get_database_defaults_to_environment_without_password(env):
    r = await env.c.get("/admin/database", headers=env.admin)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["source"] == "environment"
    assert data["revision"] == "environment"
    assert data["has_password"] is True
    assert "password" not in data
    assert data["schemas"] == ["analytics"]


@pytest.mark.asyncio
async def test_put_rejects_unreachable_database(env, monkeypatch):
    import app.api.admin as admin_api

    async def unreachable(url, schemas):
        return ProbeResult(ok=False, error="connection refused")

    monkeypatch.setattr(admin_api, "probe", unreachable)
    r = await env.c.put("/admin/database", headers=env.admin, json=body())
    assert r.status_code == 422
    assert "Could not connect" in r.json()["detail"]
    async with SessionLocal() as s:
        assert await s.get(TargetDatabaseConfig, 1) is None


@pytest.mark.asyncio
async def test_put_rejects_write_capable_role(env, monkeypatch):
    import app.api.admin as admin_api

    async def writable(url, schemas):
        return ProbeResult(ok=True, read_only=False, write_reasons=["role is superuser"])

    monkeypatch.setattr(admin_api, "probe", writable)
    r = await env.c.put("/admin/database", headers=env.admin, json=body())
    assert r.status_code == 422
    assert "write-capable" in r.json()["detail"]
    assert "superuser" in r.json()["detail"]
    async with SessionLocal() as s:
        assert await s.get(TargetDatabaseConfig, 1) is None


@pytest.mark.asyncio
async def test_put_saves_masks_password_and_audits(env, monkeypatch):
    import app.api.admin as admin_api

    seen: dict = {}

    async def ok(url, schemas):
        seen["url"], seen["schemas"] = url, schemas
        return ProbeResult(ok=True, server_version="16.4", current_user="reader", database="analytics",
                           tables=["analytics.orders", "analytics.customers"], read_only=True)

    monkeypatch.setattr(admin_api, "probe", ok)
    r = await env.c.put("/admin/database", headers=env.admin, json=body())
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["source"] == "saved"
    assert data["revision"] != "environment"
    assert data["has_password"] is True and "password" not in data
    assert seen["schemas"] == ["analytics"] and "s3cret" in seen["url"]

    async with SessionLocal() as s:
        row = await s.get(TargetDatabaseConfig, 1)
        assert row is not None and row.revision == data["revision"]
        audit = await s.scalar(select(AuditLog).where(AuditLog.action == "database_config_updated"))
        assert audit is not None and "s3cret" not in str(audit.detail)

    again = (await env.c.get("/admin/database", headers=env.admin)).json()
    assert again["revision"] == data["revision"]


@pytest.mark.asyncio
async def test_put_with_blank_password_keeps_the_stored_one(env, monkeypatch):
    import app.api.admin as admin_api

    seen: list[str] = []

    async def ok(url, schemas):
        seen.append(url)
        return ProbeResult(ok=True, read_only=True, tables=["analytics.orders"])

    monkeypatch.setattr(admin_api, "probe", ok)
    assert (await env.c.put("/admin/database", headers=env.admin, json=body())).status_code == 200
    r = await env.c.put("/admin/database", headers=env.admin, json=body(password=""))
    assert r.status_code == 200, r.text
    assert len(seen) == 2
    assert password_of(seen[1]) == "s3cret"


@pytest.mark.asyncio
async def test_test_endpoint_reuses_the_stored_password(env, monkeypatch):
    import app.api.admin as admin_api

    seen: list[str] = []

    async def ok(url, schemas):
        seen.append(url)
        return ProbeResult(ok=True, read_only=True, tables=["analytics.orders"])

    monkeypatch.setattr(admin_api, "probe", ok)
    assert (await env.c.put("/admin/database", headers=env.admin, json=body())).status_code == 200
    r = await env.c.post("/admin/database/test", headers=env.admin, json=body(password=""))
    assert r.status_code == 200, r.text
    assert password_of(seen[-1]) == "s3cret"


@pytest.mark.asyncio
async def test_delete_reverts_to_environment(env, monkeypatch):
    import app.api.admin as admin_api

    async def ok(url, schemas):
        return ProbeResult(ok=True, read_only=True, tables=["analytics.orders"])

    monkeypatch.setattr(admin_api, "probe", ok)
    assert (await env.c.put("/admin/database", headers=env.admin, json=body())).status_code == 200
    r = await env.c.delete("/admin/database", headers=env.admin)
    assert r.status_code == 200
    assert r.json()["source"] == "environment"
    async with SessionLocal() as s:
        assert await s.get(TargetDatabaseConfig, 1) is None
        assert await s.scalar(select(AuditLog).where(AuditLog.action == "database_config_reset")) is not None


# ------------------------------------------------------------ per-worker reload
@pytest.mark.asyncio
async def test_agent_service_rebuilds_when_the_revision_changes(monkeypatch):
    import app.services.agent_service as mod
    from app.services.target_db import TargetConfig

    created: list[str] = []

    class Stub:
        def __init__(self, revision):
            self.revision = revision
            self.closed = False

        async def aclose(self):
            self.closed = True

    async def fake_create(settings, revision="environment", **kw):
        created.append(revision)
        return Stub(revision)

    async def load(revision):
        return TargetConfig("postgresql+asyncpg://reader:s3cret@db.example/analytics", ["analytics"], revision)

    monkeypatch.setattr(mod.AgentService, "create", fake_create)
    monkeypatch.setattr(mod, "_service", None)
    monkeypatch.setattr(mod, "_retired", set())
    monkeypatch.setattr(mod, "_retire_tasks", set())
    monkeypatch.setattr(mod, "RETIRE_SECONDS", 0.01)
    monkeypatch.setattr(mod, "_load_target", lambda: load("r1"))

    first = await mod.get_agent_service()
    assert created == ["r1"]
    assert await mod.get_agent_service() is first
    assert created == ["r1"]  # unchanged revision: no rebuild

    monkeypatch.setattr(mod, "_load_target", lambda: load("r2"))
    second = await mod.get_agent_service()
    assert created == ["r1", "r2"]
    assert second is not first
    await mod.close_agent_service()


async def test_admin_can_query_the_schemas_of_their_own_database(env):
    from app.db.models import User, UserTargetDatabaseConfig
    from app.db.session import SessionLocal
    from sqlalchemy import select

    async with SessionLocal() as s:
        for email in ("admin@vigil.dev", "analyst@vigil.dev"):
            user = await s.scalar(select(User).where(User.email == email))
            s.add(UserTargetDatabaseConfig(user_id=user.id, encrypted_url="x", schemas="public", revision="r"))
        await s.commit()

    for headers, expected in ((env.admin, True), (env.analyst, False)):
        me = (await env.c.get("/auth/me", headers=headers)).json()
        assert ("public" in me["allowed_schemas"]) is expected
