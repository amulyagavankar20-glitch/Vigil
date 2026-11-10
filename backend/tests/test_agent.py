import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.core.rbac import CurrentUser
from app.services.agent_service import NotAwaitingApproval
from tests.helpers import USER, FakeLLM, last, make_service, nodes, run

GROUP = "SELECT country, count(*) AS n FROM customers GROUP BY country ORDER BY country"
NARROW = CurrentUser(id=2, email="v@b.c", role="viewer", grants={("analytics", "customers")})


# ---------------- HITL gate ----------------

@pytest.mark.asyncio
async def test_pauses_for_approval_then_runs_on_approve(target_db):
    llm = FakeLLM(sql=[GROUP])
    svc = await make_service(target_db, llm)

    ev = await run(svc, "t1", question="customers per country")
    assert last(ev)["event"] == "interrupt"
    card = last(ev)["data"]
    assert "analytics.customers" in card["sql"] and card["risk"]["level"] in {"low", "medium", "high"}
    assert nodes(ev) == ["schema_retriever", "sql_generator", "safety_validator"]

    ev2 = await run(svc, "t1", resume={"action": "approve"})
    res = last(ev2)["data"]
    assert last(ev2)["event"] == "result" and res["status"] == "ok"
    assert res["rows"] == [["India", 2], ["Japan", 1], ["USA", 1]]
    assert res["chart"] == {"type": "bar", "x": "country", "y": ["n"]}
    assert res["insight"] == "Insight text."
    assert llm.count("sql") == 1  # resume did not regenerate SQL


@pytest.mark.asyncio
async def test_reject_never_executes(target_db):
    svc = await make_service(target_db, FakeLLM(sql=[GROUP]))
    await run(svc, "t", question="q")
    res = last(await run(svc, "t", resume={"action": "reject"}))["data"]
    assert res["status"] == "rejected" and res["rows"] == [] and res["error"] == "Query rejected."


@pytest.mark.asyncio
async def test_edit_is_revalidated_then_runs_without_second_prompt(target_db):
    llm = FakeLLM(sql=[GROUP])
    svc = await make_service(target_db, llm)
    await run(svc, "t", question="q")
    ev = await run(svc, "t", resume={"action": "edit", "sql": "SELECT name FROM customers WHERE id = 1"})
    res = last(ev)["data"]
    assert res["status"] == "ok" and res["rows"] == [["Asha"]]
    assert "analytics.customers" in res["sql"]  # re-qualified by the validator
    assert llm.count("repair") == 0


@pytest.mark.asyncio
async def test_malicious_edit_is_blocked_and_not_sent_to_llm_repair(target_db):
    llm = FakeLLM(sql=[GROUP])
    svc = await make_service(target_db, llm)
    await run(svc, "t", question="q")
    res = last(await run(svc, "t", resume={"action": "edit", "sql": "DROP TABLE customers"}))["data"]
    assert res["status"] == "error" and res["error"].startswith("Blocked by safety validator")
    assert llm.count("repair") == 0
    # data intact
    svc2 = await make_service(target_db, FakeLLM(sql=["SELECT count(*) AS n FROM customers"]), hitl_mode="off")
    assert last(await run(svc2, "x", question="n"))["data"]["rows"] == [[4]]


@pytest.mark.asyncio
async def test_approve_executes_server_held_sql_not_client_sql(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name FROM customers WHERE id = 2"]))
    await run(svc, "t", question="q")
    res = last(await run(svc, "t", resume={"action": "approve", "sql": "DROP TABLE customers"}))["data"]
    assert res["rows"] == [["Ben"]]


@pytest.mark.asyncio
async def test_resume_requires_pending_interrupt(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name FROM customers"]), hitl_mode="off")
    await run(svc, "done", question="q")
    with pytest.raises(NotAwaitingApproval):
        await run(svc, "done", resume={"action": "approve"})
    with pytest.raises(NotAwaitingApproval):
        await run(svc, "never-started", resume={"action": "approve"})


@pytest.mark.asyncio
async def test_risky_mode_only_prompts_above_threshold(target_db):
    low = FakeLLM(sql=["SELECT name FROM customers WHERE id = 1"])
    svc = await make_service(target_db, low, hitl_mode="risky", hitl_risk_threshold=0.4)
    assert last(await run(svc, "a", question="q"))["event"] == "result"

    high = FakeLLM(sql=["SELECT * FROM customers CROSS JOIN orders"])
    svc = await make_service(target_db, high, hitl_mode="risky", hitl_risk_threshold=0.4)
    ev = await run(svc, "b", question="q")
    assert last(ev)["event"] == "interrupt" and last(ev)["data"]["risk"]["level"] == "high"


# ---------------- durability / idempotency ----------------

@pytest.mark.asyncio
async def test_approval_survives_process_restart(target_db, tmp_path):
    db = str(tmp_path / "ckpt.db")
    async with AsyncSqliteSaver.from_conn_string(db) as saver:
        svc1 = await make_service(target_db, FakeLLM(sql=[GROUP]), checkpointer=saver)
        assert last(await run(svc1, "durable", question="q"))["event"] == "interrupt"
        await svc1.aclose()

    # "new process": fresh engine, fresh service, fresh saver on the same file. LLM has no SQL scripted.
    async with AsyncSqliteSaver.from_conn_string(db) as saver:
        llm2 = FakeLLM()
        svc2 = await make_service(target_db, llm2, checkpointer=saver)
        again = await run(svc2, "durable", user=USER)  # reconnect: replays the pending card
        assert last(again)["event"] == "interrupt" and llm2.count("sql") == 0
        res = last(await run(svc2, "durable", resume={"action": "approve"}))["data"]
        assert res["status"] == "ok" and len(res["rows"]) == 3
        # finished thread replays its result without re-running anything
        replay = await run(svc2, "durable")
        assert [e["event"] for e in replay] == ["result"] and replay[0]["data"]["rows"] == res["rows"]
        await svc2.aclose()


@pytest.mark.asyncio
async def test_grants_revoked_while_paused_are_enforced_on_resume(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name FROM customers"]))
    await run(svc, "t", user=USER, question="q")
    revoked = CurrentUser(id=1, email="a@b.c", role="analyst", grants={("analytics", "orders")})
    res = last(await run(svc, "t", user=revoked, resume={"action": "approve"}))["data"]
    assert res["status"] == "error" and "not permitted" in res["error"] and res["rows"] == []


# ---------------- repair loop ----------------

@pytest.mark.asyncio
async def test_repairs_validation_failure(target_db):
    llm = FakeLLM(sql=["DROP TABLE customers"], repair=["SELECT name FROM customers WHERE id = 1"])
    svc = await make_service(target_db, llm, hitl_mode="off")
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["status"] == "ok" and res["attempts"] == 1 and res["rows"] == [["Asha"]]


@pytest.mark.asyncio
async def test_repairs_real_database_error(target_db):
    llm = FakeLLM(sql=["SELECT nope FROM customers"], repair=["SELECT name FROM customers WHERE id = 1"])
    svc = await make_service(target_db, llm, hitl_mode="off")
    ev = await run(svc, "t", question="q")
    assert last(ev)["data"]["status"] == "ok" and last(ev)["data"]["attempts"] == 1
    # the DB error text was fed to the repair prompt
    repair_msgs = next(m for k, m in llm.calls if k == "repair")
    assert "Query failed" in repair_msgs[1].content and "nope" in repair_msgs[1].content


@pytest.mark.asyncio
async def test_repair_is_bounded(target_db):
    llm = FakeLLM(sql=["SELECT nope FROM customers"], repair=["SELECT nope2 FROM customers", "SELECT nope3 FROM customers"])
    svc = await make_service(target_db, llm, hitl_mode="off", max_repairs=2)
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["status"] == "error" and res["error"].startswith("Query failed") and res["attempts"] == 2
    assert llm.count("sql") == 1 and llm.count("repair") == 2


@pytest.mark.asyncio
async def test_repaired_sql_goes_back_through_approval(target_db):
    llm = FakeLLM(sql=["SELECT nope FROM customers"], repair=["SELECT name FROM customers WHERE id = 1"])
    svc = await make_service(target_db, llm)
    first = await run(svc, "t", question="q")
    assert last(first)["event"] == "interrupt" and "nope" in last(first)["data"]["sql"]
    second = await run(svc, "t", resume={"action": "approve"})  # fails in DB -> repair -> asks again
    assert last(second)["event"] == "interrupt" and "name" in last(second)["data"]["sql"]
    assert last(second)["data"]["attempts"] == 1
    final = last(await run(svc, "t", resume={"action": "approve"}))["data"]
    assert final["status"] == "ok" and final["rows"] == [["Asha"]]


# ---------------- RBAC, refusal, sanity ----------------

@pytest.mark.asyncio
async def test_rbac_hides_ungranted_tables_from_llm(target_db):
    llm = FakeLLM(sql=["SELECT name FROM customers"])
    svc = await make_service(target_db, llm, hitl_mode="off")
    await run(svc, "t", user=NARROW, question="customers")
    prompt = llm.system_prompt("sql")
    assert "analytics.customers" in prompt and "analytics.orders" not in prompt


@pytest.mark.asyncio
async def test_ungranted_table_blocked_even_if_llm_names_it(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["SELECT * FROM orders"]), hitl_mode="off", max_repairs=0)
    res = last(await run(svc, "t", user=NARROW, question="orders"))["data"]
    assert "not permitted" in res["error"] and res["rows"] == []


@pytest.mark.asyncio
async def test_no_grants_short_circuits_without_llm(target_db):
    llm = FakeLLM()
    svc = await make_service(target_db, llm)
    nobody = CurrentUser(id=3, email="x@y.z", role="viewer", grants=set())
    res = last(await run(svc, "t", user=nobody, question="anything"))["data"]
    assert res["error"] == "No accessible tables for your role." and llm.calls == []


@pytest.mark.asyncio
async def test_cannot_answer(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["CANNOT_ANSWER: no weather data"]))
    res = last(await run(svc, "t", question="weather?"))["data"]
    assert last(await run(svc, "t"))["event"] == "result"
    assert "no weather data" in res["error"]


@pytest.mark.asyncio
async def test_truncation_flag_and_warning(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name FROM customers ORDER BY id"]),
                             hitl_mode="off", max_rows=2)
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["truncated"] is True and len(res["rows"]) == 2
    assert any("cut off" in w for w in res["warnings"])


@pytest.mark.asyncio
async def test_exact_cap_is_not_truncated(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name FROM customers WHERE id <= 2 ORDER BY id"]),
                             hitl_mode="off", max_rows=2)
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["truncated"] is False and len(res["rows"]) == 2


@pytest.mark.asyncio
async def test_empty_result_warns_and_skips_insight(target_db):
    llm = FakeLLM(sql=["SELECT name FROM customers WHERE id = 999"])
    svc = await make_service(target_db, llm, hitl_mode="off")
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["rows"] == [] and any("no rows" in w for w in res["warnings"])
    assert res["insight"] is None and llm.count("insight") == 0


@pytest.mark.asyncio
async def test_all_null_column_warns(target_db):
    svc = await make_service(target_db, FakeLLM(sql=["SELECT name, NULL AS ghost FROM customers"]), hitl_mode="off")
    res = last(await run(svc, "t", question="q"))["data"]
    assert any("'ghost'" in w for w in res["warnings"])


@pytest.mark.asyncio
async def test_insight_failure_does_not_fail_query(target_db):
    class Boom(FakeLLM):
        async def ainvoke(self, messages):
            if messages[0].content.startswith("You write short"):
                raise RuntimeError("llm down")
            return await super().ainvoke(messages)

    svc = await make_service(target_db, Boom(sql=["SELECT name FROM customers"]), hitl_mode="off")
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["status"] == "ok" and res["insight"] is None


# ---------------- LLM failure handling ----------------

@pytest.mark.asyncio
async def test_llm_failure_in_generation_is_a_clean_error(target_db):
    class Down(FakeLLM):
        async def ainvoke(self, messages):
            raise ConnectionError("groq unreachable")

    svc = await make_service(target_db, Down(), hitl_mode="off")
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["status"] == "error" and res["error"] == "The language model request failed. Please try again."
    assert res["rows"] == []


@pytest.mark.asyncio
async def test_llm_failure_in_repair_keeps_original_db_error(target_db):
    class RepairDown(FakeLLM):
        async def ainvoke(self, messages):
            if messages[0].content.startswith("You are fixing"):
                raise TimeoutError("slow")
            return await super().ainvoke(messages)

    svc = await make_service(target_db, RepairDown(sql=["SELECT nope FROM customers"]), hitl_mode="off")
    res = last(await run(svc, "t", question="q"))["data"]
    assert res["status"] == "error" and res["error"].startswith("Query failed") and "nope" in res["error"]
