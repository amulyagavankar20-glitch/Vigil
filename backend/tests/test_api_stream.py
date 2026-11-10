import json

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.security import hash_password
from app.db.models import AuditLog, QueryHistory, Role, User
from app.db.session import SessionLocal
from app.main import app
from app.services.agent_service import get_agent_service
from tests.helpers import FakeLLM, make_service

GROUP = "SELECT country, count(*) AS n FROM customers GROUP BY country ORDER BY country"
ADMIN = {"username": "admin@safequery.dev", "password": "admin123"}


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        lines = dict(l.split(": ", 1) for l in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


async def _token(client, creds):
    r = await client.post("/auth/login", data=creds)
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest_asyncio.fixture
async def api(client, target_db):
    llm = FakeLLM(sql=[GROUP])
    svc = await make_service(target_db, llm)
    app.dependency_overrides[get_agent_service] = lambda: svc
    client.headers.update(await _token(client, ADMIN))
    client.svc, client.llm = svc, llm
    yield client
    app.dependency_overrides.clear()


async def _start(api, q="customers per country"):
    r = await api.post("/query", json={"question": q})
    assert r.status_code == 200, r.text
    return r.json()["thread_id"]


@pytest.mark.asyncio
async def test_full_flow_query_stream_approve(api):
    tid = await _start(api)
    assert tid.startswith("1:")

    s = await api.get(f"/stream/{tid}")
    assert s.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(s.text)
    assert events[-1][0] == "interrupt" and "analytics.customers" in events[-1][1]["sql"]
    assert [e for e, _ in events[:-1]] == ["step"] * 3

    async with SessionLocal() as db:
        assert (await db.scalar(select(QueryHistory).where(QueryHistory.thread_id == tid))).status == "awaiting_approval"

    r = await api.post("/resume", json={"thread_id": tid, "action": "approve"})
    events = parse_sse(r.text)
    kind, res = events[-1]
    assert kind == "result" and res["status"] == "ok" and res["row_count"] == 3
    assert res["chart"]["type"] == "bar" and res["insight"]

    async with SessionLocal() as db:
        h = await db.scalar(select(QueryHistory).where(QueryHistory.thread_id == tid))
        actions = [a.action for a in (await db.scalars(select(AuditLog).order_by(AuditLog.id))).all()]
    assert h.status == "ok" and h.row_count == 3 and "analytics.customers" in h.generated_sql
    assert {"query_submitted", "hitl_approve", "query_executed"} <= set(actions)


@pytest.mark.asyncio
async def test_stream_is_reconnectable_and_does_not_rerun(api):
    tid = await _start(api)
    first = parse_sse((await api.get(f"/stream/{tid}")).text)
    again = parse_sse((await api.get(f"/stream/{tid}")).text)
    assert first[-1][0] == again[-1][0] == "interrupt"
    assert api.llm.count("sql") == 1  # second GET replayed the checkpoint


@pytest.mark.asyncio
async def test_edit_and_reject_paths(api):
    tid = await _start(api)
    await api.get(f"/stream/{tid}")
    r = await api.post("/resume", json={"thread_id": tid, "action": "edit",
                                        "sql": "SELECT name FROM customers WHERE id = 3"})
    kind, res = parse_sse(r.text)[-1]
    assert kind == "result" and res["rows"] == [["Chen"]]
    async with SessionLocal() as db:
        a = await db.scalar(select(AuditLog).where(AuditLog.action == "hitl_edit"))
    assert a.detail["edited_sql"] == "SELECT name FROM customers WHERE id = 3" and a.detail["proposed_sql"]

    api.llm.sql.append(GROUP)
    tid2 = await _start(api)
    await api.get(f"/stream/{tid2}")
    kind, res = parse_sse((await api.post("/resume", json={"thread_id": tid2, "action": "reject"})).text)[-1]
    assert res["status"] == "rejected"
    async with SessionLocal() as db:
        h = await db.scalar(select(QueryHistory).where(QueryHistory.thread_id == tid2))
    assert h.status == "rejected"


@pytest.mark.asyncio
async def test_resume_state_and_input_validation(api):
    tid = await _start(api)
    # not yet streamed -> not awaiting approval
    assert (await api.post("/resume", json={"thread_id": tid, "action": "approve"})).status_code == 409
    await api.get(f"/stream/{tid}")
    assert (await api.post("/resume", json={"thread_id": tid, "action": "edit"})).status_code == 422
    assert (await api.post("/resume", json={"thread_id": tid, "action": "nuke"})).status_code == 422
    await api.post("/resume", json={"thread_id": tid, "action": "approve"})
    assert (await api.post("/resume", json={"thread_id": tid, "action": "approve"})).status_code == 409
    assert (await api.post("/query", json={"question": "hi"})).status_code == 422


@pytest.mark.asyncio
async def test_other_users_cannot_touch_my_thread(api):
    tid = await _start(api)
    await api.get(f"/stream/{tid}")

    async with SessionLocal() as db:
        viewer = await db.scalar(select(Role).where(Role.name == "viewer"))
        db.add(User(email="eve@x.dev", hashed_password=hash_password("pw123456"), role_id=viewer.id))
        await db.commit()
    eve = await _token(api, {"username": "eve@x.dev", "password": "pw123456"})

    for call in (
        api.get(f"/stream/{tid}", headers=eve),
        api.post("/resume", headers=eve, json={"thread_id": tid, "action": "approve"}),
    ):
        assert (await call).status_code == 404
    # and the owner's thread is untouched
    assert parse_sse((await api.post("/resume", json={"thread_id": tid, "action": "approve"})).text)[-1][0] == "result"


@pytest.mark.asyncio
async def test_unauthenticated_requests_rejected(client):
    for method, url, kw in [
        ("GET", "/stream/1:abc:def", {}),
        ("POST", "/resume", {"json": {"thread_id": "x", "action": "approve"}}),
        ("POST", "/query", {"json": {"question": "hello there"}}),
        ("GET", "/schema", {}),
    ]:
        assert (await client.request(method, url, **kw)).status_code == 401, url


@pytest.mark.asyncio
async def test_schema_endpoints(api):
    r = await api.get("/schema")
    assert {t["name"] for t in r.json()} == {"customers", "orders"}
    assert (await api.post("/schema/refresh")).json() == {"tables": 2}
