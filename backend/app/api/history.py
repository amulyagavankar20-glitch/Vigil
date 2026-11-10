from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.rbac import CurrentUser
from app.db.models import QueryHistory, User
from app.db.session import get_session

router = APIRouter(tags=["history"])


class HistoryItem(BaseModel):
    id: int
    thread_id: str
    user_id: int
    user_email: str | None = None
    question: str
    sql: str | None
    status: str
    row_count: int | None
    error: str | None
    created_at: datetime


class HistoryPage(BaseModel):
    total: int
    items: list[HistoryItem]


@router.get("/history", response_model=HistoryPage)
async def history(
    scope: Literal["mine", "all"] = "mine",
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if scope == "all" and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    where = []
    if scope == "mine":
        where.append(QueryHistory.user_id == user.id)
    if status_filter:
        where.append(QueryHistory.status == status_filter)
    if q:
        where.append(func.lower(QueryHistory.question).contains(q.lower(), autoescape=True))

    total = await session.scalar(select(func.count()).select_from(QueryHistory).where(*where))
    rows = (await session.execute(
        select(QueryHistory, User.email).join(User, User.id == QueryHistory.user_id).where(*where)
        .order_by(QueryHistory.created_at.desc(), QueryHistory.id.desc()).limit(limit).offset(offset)
    )).all()
    return HistoryPage(total=total or 0, items=[
        HistoryItem(id=h.id, thread_id=h.thread_id, user_id=h.user_id,
                    user_email=email if scope == "all" else None, question=h.question, sql=h.generated_sql,
                    status=h.status, row_count=h.row_count, error=h.error, created_at=h.created_at)
        for h, email in rows
    ])
