import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.rate_limit import ip_rate_limit, user_rate_limit
from app.core.rbac import CurrentUser
from app.core.security import (
    create_access_token, create_refresh_token, decode_token, hash_password, verify_password,
)
from app.db.models import User
from app.db.session import get_session
from app.services.audit import audit

router = APIRouter(prefix="/auth", tags=["auth"])


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshIn(BaseModel):
    refresh_token: str


class MeOut(BaseModel):
    id: int
    email: str
    role: str
    allowed_schemas: list[str]


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/login", response_model=TokenPair,
             dependencies=[Depends(ip_rate_limit("login", "login_rate_limit"))])
async def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    session: AsyncSession = Depends(get_session),
):
    ip = request.client.host if request.client else None
    user = await session.scalar(select(User).where(User.email == form.username.lower()))
    if user is None or not user.is_active or not verify_password(form.password, user.hashed_password):
        await audit(session, "login_failed", user_id=user.id if user else None, ip=ip, email=form.username)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    await audit(session, "login", user_id=user.id, ip=ip)
    return TokenPair(access_token=create_access_token(user.id), refresh_token=create_refresh_token(user.id))


@router.post("/refresh", response_model=TokenPair,
             dependencies=[Depends(ip_rate_limit("refresh", "refresh_rate_limit"))])
async def refresh(body: RefreshIn, session: AsyncSession = Depends(get_session)):
    try:
        user_id = decode_token(body.refresh_token, "refresh")
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    return TokenPair(access_token=create_access_token(user.id), refresh_token=create_refresh_token(user.id))


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser = Depends(get_current_user)):
    return MeOut(id=user.id, email=user.email, role=user.role, allowed_schemas=sorted(user.allowed_schemas()))


@router.post("/change-password", dependencies=[Depends(user_rate_limit("password", "password_rate_limit"))])
async def change_password(
    body: ChangePasswordIn,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Change your own password. Existing JWTs stay valid until they expire."""
    ip = request.client.host if request.client else None
    db_user = await session.scalar(select(User).where(User.id == user.id))
    if db_user is None or not verify_password(body.current_password, db_user.hashed_password):
        await audit(session, "password_change_failed", user_id=user.id, ip=ip)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "New password must be different from the current one")
    db_user.hashed_password = hash_password(body.new_password)
    await session.commit()
    await audit(session, "password_changed", user_id=user.id, ip=ip)
    return {"status": "ok"}
