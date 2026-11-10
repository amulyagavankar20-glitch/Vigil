from types import SimpleNamespace

from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.rbac import CurrentUser
from app.graph.agent import INSIGHT_PROMPT, REPAIR_PROMPT
from app.services.agent_service import AgentService
from app.services.thread_lock import ThreadLock

USER = CurrentUser(id=1, email="a@b.c", role="analyst", grants={("analytics", "*")})


class FakeLLM:
    """Scripted LLM routed by system prompt. An empty script raises, so unexpected calls fail loudly."""

    def __init__(self, sql=(), repair=(), insight="Insight text."):
        self.sql, self.repair, self.insight = list(sql), list(repair), insight
        self.calls: list[tuple[str, list]] = []

    async def ainvoke(self, messages):
        system = messages[0].content
        if system.startswith(INSIGHT_PROMPT[:30]):
            kind, reply = "insight", self.insight
        elif system.startswith(REPAIR_PROMPT[:30]):
            kind, reply = "repair", self.repair.pop(0)
        else:
            kind, reply = "sql", self.sql.pop(0)
        self.calls.append((kind, messages))
        return SimpleNamespace(content=reply)

    def count(self, kind: str) -> int:
        return sum(1 for k, _ in self.calls if k == kind)

    def system_prompt(self, kind: str = "sql") -> str:
        return next(m[0].content for k, m in self.calls if k == kind)


def settings(**kw) -> Settings:
    base = dict(embeddings="hash", target_schemas="analytics", default_schema="analytics",
                max_rows=50, groq_api_key="x", hitl_mode="always", max_repairs=2)
    base.update(kw)
    return Settings(**base)


async def make_service(target_db, llm, checkpointer=None, **kw) -> AgentService:
    from langgraph.checkpoint.memory import InMemorySaver

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def _attach(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute(f"ATTACH DATABASE '{target_db}' AS analytics")
        cur.close()

    return await AgentService.create(
        settings(**kw), llm=llm, engine=engine, checkpointer=checkpointer or InMemorySaver(),
        locks=ThreadLock(),  # tests stay in-process and need no real Postgres
    )


async def run(svc, thread_id, user=USER, question=None, resume=None):
    return [ev async for ev in svc.stream(thread_id, user, question=question, resume=resume)]


def last(events):
    return events[-1]


def nodes(events):
    return [e["data"]["node"] for e in events if e["event"] == "step"]
