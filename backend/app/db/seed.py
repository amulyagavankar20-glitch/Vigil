from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models import Permission, Role, User
from app.services.thread_lock import advisory_key

SEED_LOCK_NAME = "safequery:seed"

ROLES = {
    "viewer": "Sales data without customer PII",
    "analyst": "Full read access to the analytics schema",
    "admin": "Analytics access plus user, role and audit management",
}

# role -> [(schema, table)]; table "*" = whole schema. Admins can change these in the UI.
# Note: the app's own tables (public schema) are deliberately never granted to anyone.
ROLE_GRANTS = {
    "viewer": [("analytics", "products"), ("analytics", "orders"), ("analytics", "order_items")],
    "analyst": [("analytics", "*")],
    "admin": [("analytics", "*")],
}

DEMO_USERS = [
    ("analyst@safequery.dev", "Demo Analyst", "analyst", "analyst123"),
    ("viewer@safequery.dev", "Demo Viewer", "viewer", "viewer123"),
]


async def _permission(session: AsyncSession, schema: str, table: str) -> Permission:
    perm = await session.scalar(
        select(Permission).where(Permission.schema_name == schema, Permission.table_name == table)
    )
    if perm is None:
        perm = Permission(schema_name=schema, table_name=table)
        session.add(perm)
        await session.flush()
    return perm


async def seed(session: AsyncSession) -> None:
    """Idempotent. Creates missing roles (with default grants) and users; never overwrites existing grants."""
    if session.get_bind().dialect.name == "postgresql":
        # Multiple uvicorn workers seed on startup; serialize them so the insert-if-missing checks
        # cannot race into a unique-constraint failure.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": advisory_key(SEED_LOCK_NAME)}
        )
    roles: dict[str, Role] = {}
    for name, desc in ROLES.items():
        role = await session.scalar(select(Role).where(Role.name == name))
        if role is None:
            perms = [await _permission(session, s, t) for s, t in ROLE_GRANTS[name]]
            role = Role(name=name, description=desc, permissions=perms)
            session.add(role)
            await session.flush()
        roles[name] = role

    s = get_settings()
    wanted = [(s.seed_admin_email.lower(), "Admin", "admin", s.seed_admin_password)]
    if s.seed_demo_users:
        wanted += DEMO_USERS
    for email, full_name, role_name, password in wanted:
        if await session.scalar(select(User).where(User.email == email)) is None:
            session.add(
                User(email=email, full_name=full_name, hashed_password=hash_password(password),
                     role_id=roles[role_name].id)
            )
    await session.commit()
