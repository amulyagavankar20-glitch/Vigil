from __future__ import annotations

import asyncio
import logging
from contextlib import AsyncExitStack
from typing import Any, AsyncIterator

from fastapi import Depends, HTTPException
from langgraph.types import Command
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings, get_settings
from app.core.rbac import CurrentUser
from app.api.deps import get_current_user
from app.db.session import SessionLocal
from app.graph.agent import GraphDeps, build_graph
from app.graph.checkpoint import open_checkpointer
from app.graph.llm import make_llm
from app.services.target_db import (
    ENV_REVISION, TargetConfig, apply_target_config, load_user_target_config,
)
from app.services.thread_lock import ThreadLock
from app.tools.safe_sql import SafeExecutor
from app.tools.schema_retriever import SchemaIndex, TableInfo, introspect, make_embedding_function


log = logging.getLogger(__name__)


class NotAwaitingApproval(Exception):
    """Resume was requested for a thread that is not paused at the approval gate."""


def _grants(user: CurrentUser) -> list[list[str]]:
    return [list(g) for g in sorted(user.grants)]


def _summarize(node: str, update: dict[str, Any]) -> dict[str, Any]:
    """Small, row-free payload for the progress stream."""
    if node == "schema_retriever":
        return {"tables": update.get("tables", []), "error": update.get("error")}
    if node in ("sql_generator", "repair"):
        return {"sql": update.get("sql"), "attempt": update.get("attempts"), "error": update.get("error")}
    if node == "safety_validator":
        return {"ok": not update.get("error"), "error": update.get("error"), "risk": update.get("risk")}
    if node == "hitl_gate":
        return {"decision": update.get("decision")}
    if node == "sandboxed_executor":
        return {"ok": not update.get("error"), "error": update.get("error"),
                "row_count": len(update.get("rows") or []), "elapsed_ms": update.get("elapsed_ms")}
    if node == "result_sanity":
        return {"warnings": update.get("warnings", [])}
    return {}


def _status(values: dict[str, Any]) -> str:
    if values.get("decision") == "reject":
        return "rejected"
    return "error" if values.get("error") else "ok"


def _lock_engine(settings: Settings):
    """Dedicated engine for cross-worker advisory locks; None keeps the in-process fallback."""
    if not settings.database_url.startswith("postgresql"):
        return None
    return create_async_engine(settings.database_url, pool_size=5, max_overflow=0, pool_pre_ping=True)


class AgentService:
    """Owns the target-DB engine, schema index, checkpointer, compiled graph and per-thread locks."""

    def __init__(
        self,
        graph,
        index: SchemaIndex,
        engine,
        settings: Settings,
        stack: AsyncExitStack | None = None,
        locks: ThreadLock | None = None,
        revision: str = ENV_REVISION,
    ):
        self.graph = graph
        self.index = index
        self.engine = engine
        self.settings = settings
        self._stack = stack
        self.locks = locks or ThreadLock()
        self.revision = revision

    @classmethod
    async def create(
        cls,
        settings: Settings,
        llm=None,
        engine=None,
        checkpointer=None,
        locks: ThreadLock | None = None,
        revision: str = ENV_REVISION,
    ) -> "AgentService":
        stack = AsyncExitStack()
        engine = engine or create_async_engine(
            settings.target_database_url, pool_size=3, max_overflow=0, pool_pre_ping=True
        )
        if checkpointer is None:
            checkpointer = await stack.enter_async_context(open_checkpointer(settings))
        # Postgres gets cross-worker advisory locks; SQLite/dev keeps the in-process fallback.
        # Tests inject an in-process lock so they never need a real Postgres.
        if locks is None:
            locks = ThreadLock(_lock_engine(settings))
        index = SchemaIndex(make_embedding_function(settings.embeddings), settings.chroma_dir)
        index.build(await introspect(engine, settings.target_schema_list))
        deps = GraphDeps(
            llm=llm or make_llm(settings),
            index=index,
            executor=SafeExecutor(engine, settings.max_rows, settings.statement_timeout_ms),
            default_schema=settings.default_schema,
            max_rows=settings.max_rows,
            top_k=settings.schema_top_k,
            hitl_mode=settings.hitl_mode,
            hitl_risk_threshold=settings.hitl_risk_threshold,
            max_repairs=settings.max_repairs,
            insight_rows=settings.insight_rows,
            insight_enabled=settings.insight_enabled,
        )
        return cls(build_graph(deps, checkpointer), index, engine, settings, stack, locks, revision)

    async def aclose(self) -> None:
        if self._stack:
            await self._stack.aclose()
        await self.locks.aclose()
        await self.engine.dispose()
        self.index.close()

    async def refresh_schema(self) -> int:
        tables = await introspect(self.engine, self.settings.target_schema_list)
        self.index.build(tables)
        return len(tables)

    def visible_tables(self, user: CurrentUser) -> list[TableInfo]:
        return self.index.visible_tables(user.grants)

    # ---- streaming ---------------------------------------------------------------------------
    async def stream(
        self,
        thread_id: str,
        user: CurrentUser,
        question: str | None = None,
        resume: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield {"event": step|interrupt|result, "data": {...}}.

        Idempotent and reconnectable: if the thread already ran, nothing re-executes; the terminal
        event is rebuilt from the checkpoint. A thread interrupted mid-run (e.g. client dropped,
        server restarted) continues from its last checkpoint.
        """
        config = {"configurable": {"thread_id": thread_id}}
        async with self.locks.hold(thread_id):
            snap = await self.graph.aget_state(config)
            pending = self._pending_interrupt(snap)

            graph_input: Any = None
            run = False
            if resume is not None:
                if pending is None:
                    raise NotAwaitingApproval(thread_id)
                graph_input = Command(resume={**resume, "grants": _grants(user)})
                run = True
            elif not snap.values:
                if not question:
                    raise ValueError("question required for a new thread")
                graph_input = {"question": question, "grants": _grants(user)}
                run = True
            elif snap.next and pending is None:
                run = True  # crashed/disconnected mid-run: continue from checkpoint

            if run:
                async for chunk in self.graph.astream(graph_input, config, stream_mode="updates"):
                    for node, update in chunk.items():
                        if node == "__interrupt__":
                            continue
                        yield {"event": "step", "data": {"node": node, **_summarize(node, update or {})}}
                snap = await self.graph.aget_state(config)
                pending = self._pending_interrupt(snap)

        if pending is not None:
            yield {"event": "interrupt", "data": pending}
            return
        v = snap.values
        yield {"event": "result", "data": {
            "thread_id": thread_id,
            "status": _status(v),
            "question": v.get("question"),
            "sql": v.get("executed_sql") or v.get("validated_sql") or v.get("sql") or None,
            "tables": v.get("tables_used") or v.get("tables") or [],
            "columns": v.get("columns") or [],
            "rows": v.get("rows") or [],
            "row_count": len(v.get("rows") or []),
            "truncated": bool(v.get("truncated")),
            "elapsed_ms": v.get("elapsed_ms"),
            "warnings": v.get("warnings") or [],
            "insight": v.get("insight"),
            "chart": v.get("chart"),
            "risk": v.get("risk"),
            "attempts": v.get("attempts", 0),
            "error": v.get("error"),
        }}

    @staticmethod
    def _pending_interrupt(snap) -> dict[str, Any] | None:
        for task in getattr(snap, "tasks", ()) or ():
            for it in getattr(task, "interrupts", ()) or ():
                return it.value
        return None


_service: AgentService | None = None
_user_services: dict[int, AgentService] = {}
_lock = asyncio.Lock()
# Replaced services are kept briefly so in-flight streams can finish before their engines close.
_retired: set[AgentService] = set()
_retire_tasks: set[asyncio.Task] = set()
RETIRE_SECONDS = 60.0


async def _load_target(user_id: int | None = None) -> TargetConfig | None:
    """Read the saved config in its own session, closed before AgentService.create runs.

    Creating the service opens the Postgres checkpointer, whose setup() runs CREATE INDEX
    CONCURRENTLY. Holding this session's transaction open across that would re-introduce the
    startup deadlock, so the session is always closed first.
    """
    async with SessionLocal() as session:
        return await load_user_target_config(session, user_id) if user_id is not None else None


def _retire(service: AgentService) -> None:
    _retired.add(service)

    async def _later() -> None:
        await asyncio.sleep(RETIRE_SECONDS)
        _retired.discard(service)
        await service.aclose()

    task = asyncio.create_task(_later())
    _retire_tasks.add(task)
    task.add_done_callback(_retire_tasks.discard)


async def _service_for(config: TargetConfig | None, user_id: int | None = None) -> AgentService:
    global _service
    services = _user_services if user_id is not None else None
    revision = config.revision if config else ENV_REVISION
    current = services.get(user_id) if services is not None else _service
    if current is not None and current.revision == revision:
        return current
    async with _lock:
        current = services.get(user_id) if services is not None else _service
        if current is not None and current.revision == revision:
            return current
        try:
            service = await AgentService.create(
                apply_target_config(get_settings(), config), revision=revision
            )
        except RuntimeError as e:  # e.g. GROQ_API_KEY missing
            log.error("agent service misconfigured: %s", e)
            raise HTTPException(503, f"Query service is not configured: {e}")
        except Exception:
            log.exception("agent service failed to start")
            raise HTTPException(503, "Query service is unavailable (could not reach the target database).")
        if services is not None:
            old = services.get(user_id)
            services[user_id] = service
        else:
            old, _service = _service, service
        if old is not None:
            _retire(old)
    return service


async def get_agent_service(user: CurrentUser = Depends(get_current_user)) -> AgentService:
    """FastAPI dependency. Rebuilds when the saved target-database revision changes.

    Failures are not cached, so a fixed config recovers without a restart.
    """
    if not isinstance(user, CurrentUser):  # direct internal call (startup/tests), not request DI
        return await _service_for(await _load_target())
    config = await _load_target(user.id)
    # Accounts without an override share the safe deployment default service.
    return await _service_for(config, user.id if config is not None else None)


async def get_default_agent_service() -> AgentService:
    """Default environment target used for warm startup and internal health checks."""
    return await _service_for(None)


async def close_agent_service() -> None:
    global _service
    for task in list(_retire_tasks):
        task.cancel()
    if _retire_tasks:
        await asyncio.gather(*_retire_tasks, return_exceptions=True)
        _retire_tasks.clear()
    for retired in list(_retired):
        await retired.aclose()
    _retired.clear()
    for service in list(_user_services.values()):
        await service.aclose()
    _user_services.clear()
    if _service is not None:
        await _service.aclose()
        _service = None
