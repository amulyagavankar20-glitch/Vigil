import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import CurrentUser, to_current_user
from app.core.security import decode_token
from app.db.models import User, UserTargetDatabaseConfig
from app.db.session import get_session

oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/login")


async def get_current_user(
    token: str = Depends(oauth2), session: AsyncSession = Depends(get_session)
) -> CurrentUser:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}
    )
    try:
        user_id = decode_token(token, "access")
    except (jwt.PyJWTError, ValueError):
        raise unauthorized
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise unauthorized
    current = to_current_user(user)
    if current.role == "admin":
        # An admin who connected their own database can query the schemas they configured.
        # Other roles only get what an admin grants them.
        config = await session.get(UserTargetDatabaseConfig, user.id)
        if config is not None:
            current.grants |= {(s.strip(), "*") for s in config.schemas.split(",") if s.strip()}
    return current
