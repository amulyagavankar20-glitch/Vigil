"""Self-service target database connection for the signed-in account."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from typing import Literal
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.rbac import CurrentUser
from app.db.models import UserTargetDatabaseConfig
from app.db.session import get_session
from app.services.audit import audit
from app.services.target_db import (
    ENV_REVISION, ConfigError, build_url, clear_user_target_config, decrypt_target_url, describe,
    parse_schemas, password_of, probe, save_user_target_config,
)

router = APIRouter(tags=["database"])


class DatabaseIn(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=63)
    username: str = Field(min_length=1, max_length=63)
    password: str = Field(default="", max_length=256)
    schemas: str = Field(default="analytics", max_length=255)
    ssl_mode: Literal["prefer", "require", "disable"] = "prefer"


class DatabaseOut(BaseModel):
    source: str
    host: str | None = None
    port: int | None = None
    database: str | None = None
    username: str | None = None
    has_password: bool = False
    ssl_mode: str = "prefer"
    schemas: list[str] = Field(default_factory=list)
    revision: str
    updated_at: datetime | None = None


class DatabaseProbeOut(BaseModel):
    ok: bool
    error: str | None = None
    server_version: str | None = None
    current_user: str | None = None
    database: str | None = None
    tables: list[str] = Field(default_factory=list)
    read_only: bool = False
    write_reasons: list[str] = Field(default_factory=list)


def _describe(url: str) -> dict:
    try:
        return describe(url)
    except Exception:
        return {"host": None, "port": None, "database": None, "username": None, "has_password": False}


async def _effective(session: AsyncSession, user_id: int) -> tuple[str, list[str], str, datetime | None]:
    row = await session.get(UserTargetDatabaseConfig, user_id)
    if row is not None:
        return decrypt_target_url(row.encrypted_url), parse_schemas(row.schemas), row.revision, row.updated_at
    settings = get_settings()
    return settings.target_database_url, settings.target_schema_list, ENV_REVISION, None


async def _out(session: AsyncSession, user_id: int) -> DatabaseOut:
    row = await session.get(UserTargetDatabaseConfig, user_id)
    if row is not None:
        try:
            url = decrypt_target_url(row.encrypted_url)
        except ConfigError:
            # Allow the owner to replace a credential after JWT_SECRET rotation.
            return DatabaseOut(source="saved", has_password=True, schemas=parse_schemas(row.schemas),
                               revision=row.revision, updated_at=row.updated_at)
        return DatabaseOut(source="saved", schemas=parse_schemas(row.schemas), revision=row.revision,
                           updated_at=row.updated_at, **_describe(url))
    url, schemas, revision, updated_at = await _effective(session, user_id)
    return DatabaseOut(source="environment", schemas=schemas,
                       revision=revision, updated_at=updated_at, **_describe(url))


async def _candidate(body: DatabaseIn, user_id: int, session: AsyncSession) -> tuple[str, list[str]]:
    try:
        schemas = parse_schemas(body.schemas)
        row = await session.get(UserTargetDatabaseConfig, user_id)
        if body.password:
            password = body.password
        elif row is not None:
            password = password_of(decrypt_target_url(row.encrypted_url))
        else:
            default_url = get_settings().target_database_url
            default = describe(default_url)
            same_target = (
                body.host.strip().lower() == (default["host"] or "").lower()
                and body.port == default["port"]
                and body.database == default["database"]
                and body.username == default["username"]
            )
            if not same_target:
                raise ConfigError("Enter the password for this database")
            password = password_of(default_url)
        url = build_url(host=body.host, port=body.port, database=body.database,
                        username=body.username, password=password, ssl_mode=body.ssl_mode)
    except ConfigError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    return url, schemas


@router.get("/database", response_model=DatabaseOut)
async def get_database(user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await _out(session, user.id)


@router.post("/database/test", response_model=DatabaseProbeOut)
async def test_database(
    body: DatabaseIn, user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    url, schemas = await _candidate(body, user.id, session)
    return DatabaseProbeOut(**vars(await probe(url, schemas)))


@router.put("/database", response_model=DatabaseOut)
async def set_database(
    body: DatabaseIn, request: Request, user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    url, schemas = await _candidate(body, user.id, session)
    result = await probe(url, schemas)
    if not result.ok:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Could not connect: {result.error}")
    if not result.read_only:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                             "Refusing to save a write-capable role. " + "; ".join(result.write_reasons))
    await save_user_target_config(session, user_id=user.id, url=url, schemas=schemas)
    await audit(session, "user_database_config_updated", user_id=user.id,
                ip=request.client.host if request.client else None,
                host=body.host, database=body.database, username=body.username,
                schemas=schemas, tables=len(result.tables))
    return await _out(session, user.id)


@router.delete("/database", response_model=DatabaseOut)
async def reset_database(
    request: Request, user: CurrentUser = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    await clear_user_target_config(session, user.id)
    await audit(session, "user_database_config_reset", user_id=user.id,
                ip=request.client.host if request.client else None)
    return await _out(session, user.id)
