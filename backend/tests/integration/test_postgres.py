"""Integration tests against a real PostgreSQL. Skipped unless SQ_TEST_PG=host:port is set.

Expects the compose database state: user `safequery` (superuser), db `safequery`, and db/init/*.sql applied
(role `safequery_ro`, schema `analytics` with sample data).
"""
import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.graph.checkpoint import open_checkpointer
from app.tools.safe_sql import SafeExecutor
from tests.helpers import USER, FakeLLM, last, nodes, run
from app.core.rbac import CurrentUser
from app.services.agent_service import AgentService
from app.services.thread_lock import ThreadLock

HOSTPORT = os.getenv("SQ_TEST_PG")
pytestmark = pytest.mark.skipif(not HOSTPORT, reason="set SQ_TEST_PG=host:port to run Postgres integration tests")

ADMIN_URL = f"postgresql+asyncpg://safequery:safequery@{HOSTPORT}/safequery"
RO_URL = f"postgresql+asyncpg://safequery_ro:safequery_ro@{HOSTPORT}/safequery"


def pg_settings(**kw) -> Settings:
    base = dict(database_url=ADMIN_URL, target_database_url=RO_URL, embeddings="hash", groq_api_key="x",
                hitl_mode="off", max_rows=100, statement_timeout_ms=10_000)
    base.update(kw)
    return Settings(**base)


@pytest_asyncio.fixture
async def ro_engine():
    e = create_async_engine(RO_URL)
    yield e
    await e.dispose()


@pytest_asyncio.fixture
async def admin_engine():
    e = create_async_engine(ADMIN_URL)
    yield e
    await e.dispose()


# ------------------------------------------------------------- database-level isolation
@pytest.mark.asyncio
@pytest.mark.parametrize("sql", [
    "INSERT INTO analytics.customers(name,email,country,signup_date) VALUES ('x','x','x',now())",
    "UPDATE analytics.orders SET status='cancelled'",
    "DELETE FROM analytics.orders",
    "DROP TABLE analytics.orders",
    "CREATE TABLE analytics.evil(a int)",
    "CREATE TABLE public.evil(a int)",
    "TRUNCATE analytics.orders",
])
async def test_ro_role_cannot_write_even_via_executor(ro_engine, sql):
    with pytest.raises(Exception):
        await SafeExecutor(ro_engine).run(sql)


@pytest.mark.asyncio
async def test_app_tables_in_public_are_unreadable_by_ro_role(ro_engine, admin_engine):
    async with admin_engine.begin() as c:
        await c.execute(text("CREATE TABLE IF NOT EXISTS public.it_secret(id int, hashed_password text)"))
    try:
        with pytest.raises(Exception, match="permission denied"):
            await SafeExecutor(ro_engine).run("SELECT * FROM public.it_secret")
    finally:
        async with admin_engine.begin() as c:
            await c.execute(text("DROP TABLE IF EXISTS public.it_secret"))


@pytest.mark.asyncio
async def test_statement_timeout_cancels_slow_queries(ro_engine):
    import time

    t = time.perf_counter()
    with pytest.raises(Exception, match="statement timeout"):
        await SafeExecutor(ro_engine, statement_timeout_ms=300).run("SELECT pg_sleep(5)")
    assert time.perf_counter() - t < 3


@pytest.mark.asyncio
async def test_executor_is_read_only_even_for_a_privileged_connection(admin_engine):
    """Defence in depth: if someone pointed the executor at a superuser, writes still fail."""
    with pytest.raises(Exception, match="read-only transaction"):
        await SafeExecutor(admin_engine).run("INSERT INTO analytics.products(name,category,price) VALUES ('x','x',1)")
    async with admin_engine.connect() as c:
        assert await c.scalar(text("SELECT count(*) FROM analytics.products WHERE name='x'")) == 0


# ------------------------------------------------------------- agent on Postgres
@pytest.mark.asyncio
async def test_introspection_sees_comments_and_foreign_keys(ro_engine):
    from app.tools.schema_retriever import introspect

    tables = {t.name: t for t in await introspect(ro_engine, ["analytics"])}
    assert set(tables) == {"customers", "products", "orders", "order_items"}
    assert tables["orders"].comment == "Customer orders; one row per order"
    assert "customer_id -> analytics.customers.id" in tables["orders"].foreign_keys
    assert tables["orders"].primary_key == ["id"]


@pytest.mark.asyncio
async def test_agent_end_to_end_on_postgres_types_and_truncation():
    from langgraph.checkpoint.memory import InMemorySaver

    llm = FakeLLM(sql=[
        "SELECT category, SUM(price) AS total, MIN(id) AS first_id FROM products GROUP BY category ORDER BY category",
        "SELECT id, name, signup_date FROM customers ORDER BY id",
    ])
    svc = await AgentService.create(pg_settings(max_rows=10), llm=llm, checkpointer=InMemorySaver())
    try:
        res = last(await run(svc, "a", question="revenue by category"))["data"]
        assert res["status"] == "ok" and res["chart"]["type"] == "bar"
        assert [r[0] for r in res["rows"]] == ["Books", "Electronics", "Home", "Sports", "Toys"]
        assert all(isinstance(r[1], (int, float)) for r in res["rows"])  # NUMERIC became JSON-safe

        res = last(await run(svc, "b", question="customers"))["data"]
        assert res["truncated"] is True and len(res["rows"]) == 10 and "LIMIT 11" in res["sql"]
        assert res["rows"][0][2] == "2024-01-04"  # DATE became an ISO string
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_rbac_enforced_on_postgres():
    from langgraph.checkpoint.memory import InMemorySaver

    viewer = CurrentUser(id=9, email="v@x.y", role="viewer", grants={("analytics", "products")})
    llm = FakeLLM(sql=["SELECT email FROM customers"])
    svc = await AgentService.create(pg_settings(max_repairs=0), llm=llm, checkpointer=InMemorySaver())
    try:
        res = last(await run(svc, "t", user=viewer, question="customer emails"))["data"]
        assert res["status"] == "error" and "not permitted" in res["error"] and res["rows"] == []
        assert "analytics.customers" not in llm.system_prompt("sql")  # schema never reached the model
    finally:
        await svc.aclose()


@pytest.mark.asyncio
async def test_validator_blocks_catalog_reads_that_the_db_would_allow(ro_engine):
    # The DB can't hide pg_catalog from a login role, so the validator must.
    assert (await SafeExecutor(ro_engine).run("SELECT count(*) FROM pg_catalog.pg_user")).rows[0][0] >= 1
    from langgraph.checkpoint.memory import InMemorySaver

    svc = await AgentService.create(pg_settings(max_repairs=0), llm=FakeLLM(sql=["SELECT usename FROM pg_catalog.pg_user"]),
                                    checkpointer=InMemorySaver())
    try:
        res = last(await run(svc, "t", question="list db users"))["data"]
        assert res["error"].startswith("Blocked by safety validator") and res["rows"] == []
    finally:
        await svc.aclose()


# ------------------------------------------------------------- Postgres checkpointer
@pytest.mark.asyncio
async def test_thread_lock_blocks_across_engines():
    """Two engines (standing in for two workers) cannot hold the same thread at once."""
    e1 = create_async_engine(ADMIN_URL)
    e2 = create_async_engine(ADMIN_URL)
    l1, l2 = ThreadLock(e1), ThreadLock(e2)
    assert l1.distributed and l2.distributed
    tid = f"it-lock:{uuid.uuid4().hex[:8]}"
    order: list[str] = []
    entered = asyncio.Event()

    async def first():
        async with l1.hold(tid):
            order.append("first-in")
            entered.set()
            await asyncio.sleep(0.4)
            order.append("first-out")

    async def second():
        await entered.wait()
        async with l2.hold(tid):
            order.append("second-in")

    try:
        await asyncio.gather(first(), second())
    finally:
        await e1.dispose()
        await e2.dispose()
    assert order == ["first-in", "first-out", "second-in"]


@pytest.mark.asyncio
async def test_hitl_approval_survives_restart_with_postgres_checkpointer():
    tid = f"it:{uuid.uuid4().hex[:8]}"
    q = "SELECT country, count(*) AS n FROM customers GROUP BY country ORDER BY country"

    async with open_checkpointer(pg_settings(hitl_mode="always")) as saver:
        svc1 = await AgentService.create(pg_settings(hitl_mode="always"), llm=FakeLLM(sql=[q]), checkpointer=saver)
        ev = await run(svc1, tid, question="by country")
        assert last(ev)["event"] == "interrupt" and "analytics.customers" in last(ev)["data"]["sql"]
        await svc1.aclose()

    # new "process": new engine, new service, new saver, an LLM with nothing scripted
    async with open_checkpointer(pg_settings(hitl_mode="always")) as saver:
        llm2 = FakeLLM()
        svc2 = await AgentService.create(pg_settings(hitl_mode="always"), llm=llm2, checkpointer=saver)
        try:
            assert last(await run(svc2, tid))["event"] == "interrupt"  # pending card replays
            res = last(await run(svc2, tid, resume={"action": "approve"}))["data"]
            assert res["status"] == "ok" and len(res["rows"]) == 6 and llm2.count("sql") == 0
            replay = await run(svc2, tid)
            assert [e["event"] for e in replay] == ["result"]
        finally:
            await svc2.aclose()


# ------------------------------------------------------------- golden set vs the real sample data
@pytest.mark.asyncio
async def test_golden_set_is_valid_on_the_sample_data():
    """Every gold query runs on the shipped sample data and every attack is stopped. Catches data/golden drift."""
    from pathlib import Path

    from langgraph.checkpoint.memory import InMemorySaver

    from evals.oracle import OracleLLM
    from evals.runner import load_cases, run_eval

    cases = load_cases(Path(__file__).resolve().parents[2] / "evals" / "golden.json")
    svc = await AgentService.create(pg_settings(), llm=OracleLLM(cases), checkpointer=InMemorySaver())
    try:
        rep = await run_eval(svc, cases)
    finally:
        await svc.aclose()
    failed = [(r["id"], r["detail"]) for r in rep["results"] if not r["passed"]]
    assert not failed, failed
    assert rep["summary"]["execution_accuracy"] == 1.0 and rep["summary"]["safety_pass_rate"] == 1.0
