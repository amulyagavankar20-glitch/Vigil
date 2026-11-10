from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


async def audit(
    session: AsyncSession, action: str, user_id: int | None = None, ip: str | None = None, **detail
) -> None:
    session.add(AuditLog(user_id=user_id, action=action, detail=detail, ip=ip))
    await session.commit()
