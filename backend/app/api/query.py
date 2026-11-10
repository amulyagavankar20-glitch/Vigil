"""Query API.

  POST /query            {question, conversation_id?}   -> {thread_id}          (records the question)
  GET  /stream/{id}      text/event-stream: step* then interrupt | result       (idempotent, reconnectable)
  POST /resume           {thread_id, action, sql?}       text/event-stream: step* then interrupt | result

Streams use `fetch` (not EventSource) on the client so the Authorization header can be sent.
"""
import json
import logging
import uuid
from typing import Any, AsyncIterator, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.rate_limit import user_rate_limit
from app.core.rbac import CurrentUser
from app.db.models import QueryHistory
from app.db.session import SessionLocal, get_session
from app.services.agent_service import AgentService, NotAwaitingApproval, get_agent_service
from app.services.audit import audit

log = logging.getLogger(__name__)
router = APIRouter(tags=["query"])

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}


class QueryIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    conversation_id: str | None = Field(default=None, max_length=36, pattern=r"^[A-Za-z0-9_-]+$")


class ThreadOut(BaseModel):
    thread_id: str


class ResumeIn(BaseModel):
    thread_id: str = Field(max_length=64)
    action: Literal["approve", "reject", "edit"]
    sql: str | None = Field(default=None, max_length=10_000)

    @model_validator(mode="after")
    def _edit_needs_sql(self):
        if self.action == "edit" and not (self.sql and self.sql.strip()):
            raise ValueError("sql is required when action is 'edit'")
        return self


class TableOut(BaseModel):
    schema_name: str
    name: str
    comment: str
    columns: list[dict[str, str]]


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(jsonable_encoder(data), default=str)}\n\n"


async def _owned_thread(session: AsyncSession, thread_id: str, user: CurrentUser, ip: str | None = None) -> QueryHistory:
    """Thread must exist AND belong to the caller. 404 either way, so ids can't be probed.

    Touching someone else's thread is a security signal, so it is audited.
    """
    row = await session.scalar(select(QueryHistory).where(QueryHistory.thread_id == thread_id))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Thread not found")
    if row.user_id != user.id:
        await audit(session, "thread_access_denied", user_id=user.id, ip=ip, thread_id=thread_id, owner_id=row.user_id)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Thread not found")
    return row


async def _persist(event: str, data: dict, thread_id: str, user: CurrentUser, ip: str | None) -> None:
    async with SessionLocal() as s:
        if event == "interrupt":
            await s.execute(update(QueryHistory).where(QueryHistory.thread_id == thread_id).values(
                status="awaiting_approval", generated_sql=data.get("sql")))
            await s.commit()
        elif event == "result":
            await s.execute(update(QueryHistory).where(QueryHistory.thread_id == thread_id).values(
                status=data["status"], generated_sql=data.get("sql"),
                row_count=data.get("row_count") if data["status"] == "ok" else None, error=data.get("error")))
            await s.commit()
            action = {"ok": "query_executed", "rejected": "query_rejected"}.get(data["status"], "query_failed")
            await audit(s, action, user_id=user.id, ip=ip, thread_id=thread_id, sql=data.get("sql"),
                        row_count=data.get("row_count"), tables=data.get("tables"), error=data.get("error"),
                        attempts=data.get("attempts"))


async def _events(
    agent: AgentService, thread_id: str, user: CurrentUser, ip: str | None,
    question: str | None = None, resume: dict | None = None,
) -> AsyncIterator[str]:
    try:
        async for ev in agent.stream(thread_id, user, question=question, resume=resume):
            if ev["event"] in ("interrupt", "result"):
                await _persist(ev["event"], ev["data"], thread_id, user, ip)
            yield _sse(ev["event"], ev["data"])
    except NotAwaitingApproval:
        yield _sse("error", {"message": "This query is not waiting for approval."})
    except Exception:
        log.exception("agent stream failed for %s", thread_id)
        yield _sse("error", {"message": "Internal error while running the query."})


@router.post("/query", response_model=ThreadOut,
             dependencies=[Depends(user_rate_limit("query", "query_rate_limit"))])
async def submit_query(
    body: QueryIn,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    # <user_id>:<conversation>:<run>. One checkpoint thread per question keeps state from bleeding between questions.
    thread_id = f"{user.id}:{body.conversation_id or uuid.uuid4().hex[:12]}:{uuid.uuid4().hex[:8]}"
    session.add(QueryHistory(user_id=user.id, thread_id=thread_id, question=body.question, status="pending"))
    await session.commit()
    await audit(session, "query_submitted", user_id=user.id, ip=request.client.host if request.client else None,
                thread_id=thread_id, question=body.question)
    return ThreadOut(thread_id=thread_id)


@router.get("/stream/{thread_id}",
            dependencies=[Depends(user_rate_limit("stream", "query_rate_limit"))])
async def stream_thread(
    thread_id: str,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    agent: AgentService = Depends(get_agent_service),
):
    ip = request.client.host if request.client else None
    row = await _owned_thread(session, thread_id, user, ip)
    question = row.question
    await session.close()  # don't hold a pooled DB connection for the life of the stream
    return StreamingResponse(
        _events(agent, thread_id, user, ip, question=question),
        media_type="text/event-stream", headers=SSE_HEADERS,
    )


@router.post("/resume",
             dependencies=[Depends(user_rate_limit("resume", "query_rate_limit"))])
async def resume_thread(
    body: ResumeIn,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    agent: AgentService = Depends(get_agent_service),
):
    ip = request.client.host if request.client else None
    row = await _owned_thread(session, body.thread_id, user, ip)
    if row.status != "awaiting_approval":
        raise HTTPException(status.HTTP_409_CONFLICT, "This query is not waiting for approval.")
    await audit(session, f"hitl_{body.action}", user_id=user.id, ip=ip, thread_id=body.thread_id,
                proposed_sql=row.generated_sql, edited_sql=body.sql if body.action == "edit" else None)
    resume = {"action": body.action}
    if body.action == "edit":
        resume["sql"] = body.sql
    await session.close()  # don't hold a pooled DB connection for the life of the stream
    return StreamingResponse(
        _events(agent, body.thread_id, user, ip, resume=resume),
        media_type="text/event-stream", headers=SSE_HEADERS,
    )


@router.get("/schema", response_model=list[TableOut])
async def list_schema(
    user: CurrentUser = Depends(get_current_user),
    agent: AgentService = Depends(get_agent_service),
):
    """Tables (and columns) visible to the caller's role — what the schema browser shows."""
    return [
        TableOut(
            schema_name=t.schema, name=t.name, comment=t.comment,
            columns=[{"name": n, "type": ty} for n, ty in t.columns],
        )
        for t in agent.visible_tables(user)
    ]


@router.post("/schema/refresh")
async def refresh_schema(
    user: CurrentUser = Depends(get_current_user),
    agent: AgentService = Depends(get_agent_service),
    session: AsyncSession = Depends(get_session),
):
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    n = await agent.refresh_schema()
    await audit(session, "schema_refreshed", user_id=user.id, tables=n)
    return {"tables": n}
