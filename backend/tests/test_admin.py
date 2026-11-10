import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import AuditLog, QueryHistory, User
from app.db.seed import seed
from app.db.session import SessionLocal
from app.main import app
from app.services.agent_service import get_agent_service
from tests.helpers import FakeLLM, make_service

ADMIN = {"username": "admin@safequery.dev", "password": "admin123"}


async def login(client, email, password, expect=200):
    r = await client.post("/auth/login", data={"username": email, "password": password})
    assert r.status_code == expect, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"} if expect == 200 else None


@pytest_asyncio.fixture
async def env(client, target_db, monkeypatch):
    monkeypatch.setattr(get_settings(), "seed_demo_users", True)
    async with SessionLocal() as s:
        await seed(s)  # adds demo analyst/viewer
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name FROM customers"] * 5), hitl_mode="off")
    app.dependency_overrides[get_agent_service] = lambda: svc
    env = type("Env", (), {})()
    env.c = client
    env.admin = await login(client, "admin@safequery.dev", "admin123")
    env.analyst = await login(client, "analyst@safequery.dev", "analyst123")
    env.viewer = await login(client, "viewer@safequery.dev", "viewer123")
    yield env
    app.dependency_overrides.clear()


async def audit_rows(action=None):
    async with SessionLocal() as s:
        q = select(AuditLog).order_by(AuditLog.id)
        if action:
            q = q.where(AuditLog.action == action)
        return (await s.scalars(q)).all()


# ------------------------------------------------------------ access control
@pytest.mark.asyncio
async def test_admin_endpoints_are_admin_only(env):
    calls = [
        ("GET", "/admin/users", None), ("POST", "/admin/users", {"email": "a@b.co", "password": "longenough", "role": "viewer"}),
        ("PATCH", "/admin/users/1", {"is_active": False}), ("GET", "/admin/roles", None),
        ("PUT", "/admin/roles/1/permissions", {"permissions": []}), ("GET", "/admin/catalog", None),
        ("GET", "/admin/audit", None), ("GET", "/admin/audit/actions", None),
    ]
    for who in (env.analyst, env.viewer):
        for method, url, body in calls:
            r = await env.c.request(method, url, headers=who, json=body)
            assert r.status_code == 403, (method, url, r.status_code)
    for method, url, body in calls:
        assert (await env.c.request(method, url, json=body)).status_code == 401


@pytest.mark.asyncio
async def test_seeded_role_mapping_hides_customers_from_viewer(env):
    viewer = {t["name"] for t in (await env.c.get("/schema", headers=env.viewer)).json()}
    analyst = {t["name"] for t in (await env.c.get("/schema", headers=env.analyst)).json()}
    assert viewer == {"orders"} and analyst == {"customers", "orders"}  # fixture db has customers+orders only
    roles = {r["name"]: r for r in (await env.c.get("/admin/roles", headers=env.admin)).json()}
    assert {"public"} & {p["schema_name"] for r in roles.values() for p in r["permissions"]} == set()
    assert roles["analyst"]["user_count"] == 1


# ------------------------------------------------------------ users
@pytest.mark.asyncio
async def test_create_user_and_login(env):
    r = await env.c.post("/admin/users", headers=env.admin,
                         json={"email": "New.User@Example.com", "password": "pw-12345", "full_name": "N", "role": "analyst"})
    assert r.status_code == 201 and r.json()["email"] == "new.user@example.com" and r.json()["role"] == "analyst"
    await login(env.c, "new.user@example.com", "pw-12345")
    created = await audit_rows("user_created")
    assert created[-1].detail["email"] == "new.user@example.com" and "password" not in str(created[-1].detail)


@pytest.mark.asyncio
async def test_create_user_validation(env):
    ok = {"email": "x@y.co", "password": "pw-12345", "role": "viewer"}
    assert (await env.c.post("/admin/users", headers=env.admin, json={**ok, "role": "root"})).status_code == 422
    assert (await env.c.post("/admin/users", headers=env.admin, json={**ok, "password": "short"})).status_code == 422
    assert (await env.c.post("/admin/users", headers=env.admin, json={**ok, "email": "not-an-email"})).status_code == 422
    assert (await env.c.post("/admin/users", headers=env.admin, json=ok)).status_code == 201
    assert (await env.c.post("/admin/users", headers=env.admin, json={**ok, "email": "X@Y.co"})).status_code == 409


@pytest.mark.asyncio
async def test_deactivated_user_loses_access_immediately(env):
    async with SessionLocal() as s:
        uid = (await s.scalar(select(User).where(User.email == "viewer@safequery.dev"))).id
    assert (await env.c.get("/schema", headers=env.viewer)).status_code == 200
    r = await env.c.patch(f"/admin/users/{uid}", headers=env.admin, json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert (await env.c.get("/schema", headers=env.viewer)).status_code == 401  # already-issued token is dead
    await login(env.c, "viewer@safequery.dev", "viewer123", expect=401)
    await env.c.patch(f"/admin/users/{uid}", headers=env.admin, json={"is_active": True})
    await login(env.c, "viewer@safequery.dev", "viewer123")


@pytest.mark.asyncio
async def test_role_change_applies_to_existing_token(env):
    async with SessionLocal() as s:
        uid = (await s.scalar(select(User).where(User.email == "viewer@safequery.dev"))).id
    assert {t["name"] for t in (await env.c.get("/schema", headers=env.viewer)).json()} == {"orders"}
    await env.c.patch(f"/admin/users/{uid}", headers=env.admin, json={"role": "analyst"})
    assert {t["name"] for t in (await env.c.get("/schema", headers=env.viewer)).json()} == {"customers", "orders"}
    upd = (await audit_rows("user_updated"))[-1]
    assert upd.detail["changes"]["role"] == {"from": "viewer", "to": "analyst"}


@pytest.mark.asyncio
async def test_password_reset_not_logged_and_works(env):
    async with SessionLocal() as s:
        uid = (await s.scalar(select(User).where(User.email == "viewer@safequery.dev"))).id
    r = await env.c.patch(f"/admin/users/{uid}", headers=env.admin, json={"password": "brand-new-pw"})
    assert r.status_code == 200
    await login(env.c, "viewer@safequery.dev", "viewer123", expect=401)
    await login(env.c, "viewer@safequery.dev", "brand-new-pw")
    detail = (await audit_rows("user_updated"))[-1].detail
    assert detail["changes"] == {"password_reset": True} and "brand-new-pw" not in str(detail)


@pytest.mark.asyncio
async def test_admin_cannot_lock_themselves_out(env):
    me = (await env.c.get("/auth/me", headers=env.admin)).json()["id"]
    assert (await env.c.patch(f"/admin/users/{me}", headers=env.admin, json={"is_active": False})).status_code == 400
    assert (await env.c.patch(f"/admin/users/{me}", headers=env.admin, json={"role": "viewer"})).status_code == 400
    assert (await env.c.patch(f"/admin/users/{me}", headers=env.admin, json={"full_name": "Boss"})).status_code == 200
    assert (await env.c.patch("/admin/users/9999", headers=env.admin, json={"is_active": False})).status_code == 404


# ------------------------------------------------------------ grants
@pytest.mark.asyncio
async def test_set_role_permissions_takes_effect_and_is_audited(env):
    roles = {r["name"]: r for r in (await env.c.get("/admin/roles", headers=env.admin)).json()}
    vid = roles["viewer"]["id"]
    r = await env.c.put(f"/admin/roles/{vid}/permissions", headers=env.admin,
                        json={"permissions": [{"schema_name": "analytics", "table_name": "customers"}]})
    assert r.status_code == 200
    assert r.json()["permissions"] == [{"schema_name": "analytics", "table_name": "customers"}]
    assert {t["name"] for t in (await env.c.get("/schema", headers=env.viewer)).json()} == {"customers"}  # same token
    a = (await audit_rows("role_permissions_updated"))[-1].detail
    assert a["role"] == "viewer" and a["after"] == ["analytics.customers"] and "analytics.orders" in a["before"]
    # wildcard
    await env.c.put(f"/admin/roles/{vid}/permissions", headers=env.admin,
                    json={"permissions": [{"schema_name": "analytics", "table_name": "*"}]})
    assert len((await env.c.get("/schema", headers=env.viewer)).json()) == 2
    # empty = no access
    await env.c.put(f"/admin/roles/{vid}/permissions", headers=env.admin, json={"permissions": []})
    assert (await env.c.get("/schema", headers=env.viewer)).json() == []


@pytest.mark.asyncio
async def test_set_role_permissions_validation(env):
    rid = (await env.c.get("/admin/roles", headers=env.admin)).json()[0]["id"]
    bad = [
        {"schema_name": "public", "table_name": "*"},  # not a queryable schema
        {"schema_name": "analytics", "table_name": "ghost"},  # unknown table
        {"schema_name": "analytics; drop", "table_name": "*"},  # bad identifier
        {"schema_name": "pg_catalog", "table_name": "pg_user"},
    ]
    for p in bad:
        r = await env.c.put(f"/admin/roles/{rid}/permissions", headers=env.admin, json={"permissions": [p]})
        assert r.status_code == 422, p
    assert (await env.c.put("/admin/roles/999/permissions", headers=env.admin, json={"permissions": []})).status_code == 404


@pytest.mark.asyncio
async def test_catalog_is_unfiltered(env):
    names = {t["name"] for t in (await env.c.get("/admin/catalog", headers=env.admin)).json()}
    assert names == {"customers", "orders"}


# ------------------------------------------------------------ audit log
@pytest.mark.asyncio
async def test_audit_listing_filter_and_pagination(env):
    r = await env.c.get("/admin/audit?action=login", headers=env.admin)
    body = r.json()
    assert body["total"] >= 3 and all(i["action"] == "login" for i in body["items"])
    assert {"admin@safequery.dev", "analyst@safequery.dev"} <= {i["user_email"] for i in body["items"]}
    p1 = (await env.c.get("/admin/audit?limit=2&offset=0", headers=env.admin)).json()
    p2 = (await env.c.get("/admin/audit?limit=2&offset=2", headers=env.admin)).json()
    assert len(p1["items"]) == 2 and p1["total"] == p2["total"]
    assert not {i["id"] for i in p1["items"]} & {i["id"] for i in p2["items"]}
    assert p1["items"][0]["id"] > p1["items"][1]["id"]  # newest first
    assert (await env.c.get("/admin/audit?limit=999", headers=env.admin)).status_code == 422
    assert "login" in (await env.c.get("/admin/audit/actions", headers=env.admin)).json()


@pytest.mark.asyncio
async def test_failed_login_is_audited(env):
    await login(env.c, "viewer@safequery.dev", "wrong", expect=401)
    row = (await audit_rows("login_failed"))[-1]
    assert row.detail["email"] == "viewer@safequery.dev" and row.user_id is not None


@pytest.mark.asyncio
async def test_cross_user_thread_probe_is_audited_and_hidden(env):
    tid = (await env.c.post("/query", headers=env.analyst, json={"question": "list customers"})).json()["thread_id"]
    for call in (env.c.get(f"/stream/{tid}", headers=env.viewer),
                 env.c.post("/resume", headers=env.viewer, json={"thread_id": tid, "action": "approve"})):
        assert (await call).status_code == 404
    denied = await audit_rows("thread_access_denied")
    assert len(denied) == 2 and denied[0].detail["thread_id"] == tid
    assert (await env.c.get("/stream/does-not-exist", headers=env.viewer)).status_code == 404
    assert len(await audit_rows("thread_access_denied")) == 2  # unknown ids aren't "denied", just missing


# ------------------------------------------------------------ history
@pytest.mark.asyncio
async def test_history_scoping_filter_search_pagination(env):
    for i in range(3):
        env.c.headers.update(env.analyst)
        tid = (await env.c.post("/query", json={"question": f"list customers {i}"})).json()["thread_id"]
        await env.c.get(f"/stream/{tid}")  # runs to completion (hitl off)
    env.c.headers.clear()
    await env.c.post("/query", headers=env.viewer, json={"question": "viewer secret question"})

    mine = (await env.c.get("/history", headers=env.analyst)).json()
    assert mine["total"] == 3 and all(i["status"] == "ok" and i["row_count"] == 4 for i in mine["items"])
    assert all(i["user_email"] is None for i in mine["items"])
    assert mine["items"][0]["question"] == "list customers 2"  # newest first
    assert (await env.c.get("/history", headers=env.viewer)).json()["total"] == 1

    page = (await env.c.get("/history?limit=2&offset=2", headers=env.analyst)).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert (await env.c.get("/history?q=CUSTOMERS 1", headers=env.analyst)).json()["total"] == 1
    assert (await env.c.get("/history?q=%25", headers=env.analyst)).json()["total"] == 0  # LIKE wildcards are escaped
    assert (await env.c.get("/history?status=pending", headers=env.analyst)).json()["total"] == 0

    assert (await env.c.get("/history?scope=all", headers=env.analyst)).status_code == 403
    everything = (await env.c.get("/history?scope=all", headers=env.admin)).json()
    assert everything["total"] == 4 and {i["user_email"] for i in everything["items"]} == {
        "analyst@safequery.dev", "viewer@safequery.dev"}
    assert (await env.c.get("/history?limit=0", headers=env.analyst)).status_code == 422


@pytest.mark.asyncio
async def test_history_open_replays_finished_result(env):
    env.c.headers.update(env.analyst)
    tid = (await env.c.post("/query", json={"question": "list customers"})).json()["thread_id"]
    await env.c.get(f"/stream/{tid}")
    again = await env.c.get(f"/stream/{tid}")
    assert "event: result" in again.text and "Asha" in again.text
    env.c.headers.clear()
    async with SessionLocal() as s:
        assert (await s.scalar(select(QueryHistory).where(QueryHistory.thread_id == tid))).status == "ok"


# ------------------------------------------------------------ service availability
@pytest.mark.asyncio
async def test_agent_service_unavailable_returns_503_and_is_not_cached(monkeypatch):
    from fastapi import HTTPException

    import app.services.agent_service as mod

    mod._service = None
    calls = {"n": 0}

    async def no_config():
        return None

    async def boom(settings, **kw):
        calls["n"] += 1
        raise RuntimeError("GROQ_API_KEY is not set")

    monkeypatch.setattr(mod, "_load_target", no_config)
    monkeypatch.setattr(mod.AgentService, "create", boom)
    for _ in range(2):
        with pytest.raises(HTTPException) as e:
            await mod.get_agent_service()
        assert e.value.status_code == 503 and "GROQ_API_KEY" in e.value.detail
    assert calls["n"] == 2  # retried, not cached
