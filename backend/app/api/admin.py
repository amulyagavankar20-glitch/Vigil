"""Admin API: users, roles/grants, schema catalog, audit log. Admin role only; every mutation is audited."""
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import CurrentUser, require_roles
from app.core.security import hash_password
from app.db.models import AuditLog, Permission, Role, User
from app.db.session import get_session
from app.services.agent_service import AgentService, get_agent_service
from app.services.audit import audit
from app.api.database import DatabaseIn, DatabaseOut, DatabaseProbeOut, _candidate, _out
from app.services.target_db import clear_user_target_config, probe, save_user_target_config

router = APIRouter(prefix="/admin", tags=["admin"])
admin_only = require_roles("admin")

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# Backward-compatible admin routes. The configuration is still scoped to this admin account.
@router.get("/database", response_model=DatabaseOut)
async def get_own_database(admin: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session)):
    return await _out(session, admin.id)


@router.post("/database/test", response_model=DatabaseProbeOut)
async def test_own_database(
    body: DatabaseIn, admin: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session),
):
    url, schemas = await _candidate(body, admin.id, session)
    return DatabaseProbeOut(**vars(await probe(url, schemas)))


@router.put("/database", response_model=DatabaseOut)
async def save_own_database(
    body: DatabaseIn, request: Request, admin: CurrentUser = Depends(admin_only),
    session: AsyncSession = Depends(get_session),
):
    url, schemas = await _candidate(body, admin.id, session)
    result = await probe(url, schemas)
    if not result.ok:
        raise HTTPException(422, f"Could not connect: {result.error}")
    if not result.read_only:
        raise HTTPException(422, "Refusing to save a write-capable role. " + "; ".join(result.write_reasons))
    await save_user_target_config(session, user_id=admin.id, url=url, schemas=schemas)
    await audit(session, "database_config_updated", user_id=admin.id, ip=_ip(request),
                host=body.host, database=body.database, username=body.username,
                schemas=schemas, tables=len(result.tables))
    return await _out(session, admin.id)


@router.delete("/database", response_model=DatabaseOut)
async def reset_own_database(
    request: Request, admin: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session),
):
    await clear_user_target_config(session, admin.id)
    await audit(session, "database_config_reset", user_id=admin.id, ip=_ip(request))
    return await _out(session, admin.id)


# ---------------------------------------------------------------- users
class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=128)
    role: str


class UserPatch(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, min_length=8, max_length=128)


def _user_out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, full_name=u.full_name, role=u.role.name,
                   is_active=u.is_active, created_at=u.created_at)


async def _role_by_name(session: AsyncSession, name: str) -> Role:
    role = await session.scalar(select(Role).where(Role.name == name))
    if role is None:
        raise HTTPException(422, f"Unknown role '{name}'")
    return role


@router.get("/users", response_model=list[UserOut])
async def list_users(_: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session)):
    users = (await session.scalars(select(User).order_by(User.id))).all()
    return [_user_out(u) for u in users]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate, request: Request,
    admin: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session),
):
    role = await _role_by_name(session, body.role)
    user = User(email=body.email.lower(), full_name=body.full_name, role_id=role.id,
                hashed_password=hash_password(body.password))
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with that email already exists")
    await session.refresh(user)
    await audit(session, "user_created", user_id=admin.id, ip=_ip(request),
                target_user_id=user.id, email=user.email, role=role.name)
    return _user_out(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int, body: UserPatch, request: Request,
    admin: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session),
):
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user.id == admin.id and (body.is_active is False or (body.role and body.role != user.role.name)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't deactivate or change the role of your own account")

    changes: dict = {}
    if body.role is not None and body.role != user.role.name:
        role = await _role_by_name(session, body.role)
        changes["role"] = {"from": user.role.name, "to": role.name}
        user.role_id = role.id
    if body.is_active is not None and body.is_active != user.is_active:
        changes["is_active"] = {"from": user.is_active, "to": body.is_active}
        user.is_active = body.is_active
    if body.full_name is not None and body.full_name != user.full_name:
        changes["full_name"] = True
        user.full_name = body.full_name
    if body.password is not None:
        user.hashed_password = hash_password(body.password)
        changes["password_reset"] = True  # never log the password itself
    await session.commit()
    session.expire_all()
    user = await session.scalar(select(User).where(User.id == user_id))
    if changes:
        await audit(session, "user_updated", user_id=admin.id, ip=_ip(request), target_user_id=user.id, changes=changes)
    return _user_out(user)


# ---------------------------------------------------------------- roles & grants
class PermissionIn(BaseModel):
    schema_name: str = Field(max_length=64)
    table_name: str = Field(default="*", max_length=64)


class RoleOut(BaseModel):
    id: int
    name: str
    description: str
    user_count: int
    permissions: list[PermissionIn]


class RolePermissionsIn(BaseModel):
    permissions: list[PermissionIn] = Field(max_length=500)


def _perm_key(p: Permission | PermissionIn) -> tuple[str, str]:
    return (p.schema_name, p.table_name)


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(_: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session)):
    counts = dict((await session.execute(select(User.role_id, func.count()).group_by(User.role_id))).all())
    roles = (await session.scalars(select(Role).order_by(Role.id))).all()
    return [
        RoleOut(id=r.id, name=r.name, description=r.description, user_count=counts.get(r.id, 0),
                permissions=sorted((PermissionIn(schema_name=s, table_name=t) for s, t in map(_perm_key, r.permissions)),
                                   key=_perm_key))
        for r in roles
    ]


@router.put("/roles/{role_id}/permissions", response_model=RoleOut)
async def set_role_permissions(
    role_id: int, body: RolePermissionsIn, request: Request,
    admin: CurrentUser = Depends(admin_only),
    session: AsyncSession = Depends(get_session),
    agent: AgentService = Depends(get_agent_service),
):
    """Replace the role's grants. Takes effect on the role's users' next request (grants are read per request)."""
    role = await session.scalar(select(Role).where(Role.id == role_id))
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")

    queryable = {s.lower() for s in agent.settings.target_schema_list}
    known = {(t.schema.lower(), t.name.lower()) for t in agent.index.all_tables()}
    wanted: set[tuple[str, str]] = set()
    for p in body.permissions:
        schema, table = p.schema_name.lower(), p.table_name.lower()
        if not _IDENT.match(schema) or not (table == "*" or _IDENT.match(table)):
            raise HTTPException(422, f"Invalid identifier in {p.schema_name}.{p.table_name}")
        if schema not in queryable:
            raise HTTPException(422, f"Schema '{schema}' is not queryable")
        if table != "*" and (schema, table) not in known:
            raise HTTPException(422, f"Unknown table '{schema}.{table}'")
        wanted.add((schema, table))

    before = sorted(_perm_key(p) for p in role.permissions)
    perms: list[Permission] = []
    for schema, table in sorted(wanted):
        perm = await session.scalar(
            select(Permission).where(Permission.schema_name == schema, Permission.table_name == table))
        if perm is None:
            perm = Permission(schema_name=schema, table_name=table)
            session.add(perm)
        perms.append(perm)
    role.permissions = perms
    await session.commit()
    await audit(session, "role_permissions_updated", user_id=admin.id, ip=_ip(request), role=role.name,
                before=[f"{s}.{t}" for s, t in before], after=[f"{s}.{t}" for s, t in sorted(wanted)])

    session.expire_all()
    roles = await list_roles(admin, session)
    return next(r for r in roles if r.id == role_id)


class CatalogTable(BaseModel):
    schema_name: str
    name: str
    comment: str


@router.get("/catalog", response_model=list[CatalogTable])
async def catalog(_: CurrentUser = Depends(admin_only), agent: AgentService = Depends(get_agent_service)):
    """Every table in the target DB (unfiltered). Used by the grants matrix."""
    return sorted(
        (CatalogTable(schema_name=t.schema, name=t.name, comment=t.comment) for t in agent.index.all_tables()),
        key=lambda t: (t.schema_name, t.name),
    )


# ---------------------------------------------------------------- audit log
class AuditOut(BaseModel):
    id: int
    created_at: datetime
    user_id: int | None
    user_email: str | None
    action: str
    ip: str | None
    detail: dict


class AuditPage(BaseModel):
    total: int
    items: list[AuditOut]


@router.get("/audit", response_model=AuditPage)
async def audit_log(
    action: str | None = Query(default=None, max_length=64),
    user_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: CurrentUser = Depends(admin_only),
    session: AsyncSession = Depends(get_session),
):
    where = []
    if action:
        where.append(AuditLog.action == action)
    if user_id is not None:
        where.append(AuditLog.user_id == user_id)
    total = await session.scalar(select(func.count()).select_from(AuditLog).where(*where))
    rows = (await session.execute(
        select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.user_id).where(*where)
        .order_by(AuditLog.id.desc()).limit(limit).offset(offset)
    )).all()
    return AuditPage(total=total or 0, items=[
        AuditOut(id=a.id, created_at=a.created_at, user_id=a.user_id, user_email=email, action=a.action,
                 ip=a.ip, detail=a.detail or {})
        for a, email in rows
    ])


@router.get("/audit/actions", response_model=list[str])
async def audit_actions(_: CurrentUser = Depends(admin_only), session: AsyncSession = Depends(get_session)):
    return list((await session.scalars(select(AuditLog.action).distinct().order_by(AuditLog.action))).all())
