"""Saved target-database connection, validated before it can be applied.

The executor always connects to the target DB as a read-only role; `probe()` refuses to accept a
configuration whose role can write. A saved row carries a revision token: every worker compares it
with the revision of its live `AgentService` and rebuilds on the next request when it changes.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.db.models import TargetDatabaseConfig
from app.tools.schema_retriever import introspect

DRIVER = "postgresql+asyncpg"
ENV_REVISION = "environment"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


class ConfigError(ValueError):
    """Invalid database settings. The message is safe to show the admin."""


@dataclass(frozen=True)
class TargetConfig:
    url: str
    schemas: list[str]
    revision: str


@dataclass
class ProbeResult:
    ok: bool
    error: str | None = None
    server_version: str | None = None
    current_user: str | None = None
    database: str | None = None
    tables: list[str] = field(default_factory=list)
    read_only: bool = False
    write_reasons: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- parsing / building
def parse_schemas(raw: str) -> list[str]:
    names = [s.strip().lower() for s in raw.split(",") if s.strip()]
    if not names:
        raise ConfigError("At least one schema is required.")
    for name in names:
        if not _IDENT.match(name):
            raise ConfigError(f"Invalid schema name '{name}'.")
    return names


def build_url(*, host: str, port: int, database: str, username: str, password: str) -> str:
    host, database, username = host.strip(), database.strip(), username.strip()
    if not host or not database or not username:
        raise ConfigError("Host, database and username are required.")
    if not (1 <= int(port) <= 65535):
        raise ConfigError("Port must be between 1 and 65535.")
    return URL.create(
        DRIVER, username=username, password=password or "", host=host, port=int(port), database=database
    ).render_as_string(hide_password=False)


def describe(url: str) -> dict:
    u = make_url(url)
    return {
        "host": u.host,
        "port": u.port or 5432,
        "database": u.database,
        "username": u.username,
        "has_password": bool(u.password),
    }


def password_of(url: str) -> str:
    return make_url(url).password or ""


# ---------------------------------------------------------------- connection probe
async def probe(url: str, schemas: list[str]) -> ProbeResult:
    """Connect, introspect, and verify the role cannot write. Never raises."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            user, database, version = (
                await conn.execute(
                    text("SELECT current_user, current_database(), current_setting('server_version')")
                )
            ).one()
            tables = await introspect(engine, schemas)
            reasons = await _write_reasons(conn, schemas)
        return ProbeResult(
            ok=True,
            server_version=str(version),
            current_user=user,
            database=database,
            tables=[t.qualified for t in tables],
            read_only=not reasons,
            write_reasons=reasons,
        )
    except Exception as e:  # unreachable host, bad password, unknown schema, ...
        return ProbeResult(ok=False, error=_friendly(e))
    finally:
        await engine.dispose()


async def _write_reasons(conn, schemas: list[str]) -> list[str]:
    """Reasons the connected role is not read-only. Empty list = safe to use."""
    if conn.dialect.name != "postgresql":
        return []
    reasons: list[str] = []
    role = (
        await conn.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
    ).first()
    if role:
        labels = ("superuser", "createdb", "createrole", "bypassrls")
        reasons += [f"role is {label}" for label, flag in zip(labels, role) if flag]
    if not schemas:
        return reasons
    schemas_created = (
        await conn.execute(
            text(
                "SELECT nspname FROM pg_namespace WHERE nspname = ANY(:schemas) "
                "AND has_schema_privilege(current_user, nspname, 'CREATE')"
            ),
            {"schemas": schemas},
        )
    ).scalars().all()
    reasons += [f"CREATE on schema {s}" for s in schemas_created]
    writable = (
        await conn.execute(
            text(
                "SELECT DISTINCT n.nspname || '.' || c.relname "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "CROSS JOIN (VALUES ('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE')) AS p(priv) "
                "WHERE n.nspname = ANY(:schemas) AND c.relkind IN ('r','p','v','m','f') "
                "AND has_table_privilege(current_user, c.oid, p.priv) LIMIT 10"
            ),
            {"schemas": schemas},
        )
    ).scalars().all()
    reasons += [f"write privilege on {t}" for t in writable]
    return reasons


def _friendly(e: Exception) -> str:
    message = str(getattr(e, "orig", e))
    # Never echo a password embedded in a DSN.
    message = re.sub(r"://([^:/@\s]+):([^@\s]+)@", r"://\1:***@", message)
    return message.splitlines()[0][:300] or type(e).__name__


# ---------------------------------------------------------------- persistence
async def load_target_config(session: AsyncSession) -> TargetConfig | None:
    row = await session.get(TargetDatabaseConfig, 1)
    if row is None:
        return None
    return TargetConfig(url=row.url, schemas=parse_schemas(row.schemas), revision=row.revision)


async def save_target_config(
    session: AsyncSession, *, url: str, schemas: list[str], user_id: int
) -> TargetConfig:
    revision = uuid.uuid4().hex
    joined = ",".join(schemas)
    row = await session.get(TargetDatabaseConfig, 1)
    if row is None:
        row = TargetDatabaseConfig(
            id=1, url=url, schemas=joined, revision=revision,
            updated_at=datetime.now(timezone.utc), updated_by=user_id,
        )
        session.add(row)
    else:
        row.url, row.schemas, row.revision = url, joined, revision
        row.updated_by = user_id
        row.updated_at = datetime.now(timezone.utc)
    await session.commit()
    return TargetConfig(url=url, schemas=schemas, revision=revision)


async def clear_target_config(session: AsyncSession) -> None:
    row = await session.get(TargetDatabaseConfig, 1)
    if row is not None:
        await session.delete(row)
        await session.commit()


def apply_target_config(base: Settings, config: TargetConfig | None) -> Settings:
    """Settings for the effective target DB: saved config wins over the environment."""
    if config is None:
        return base
    return base.model_copy(
        update={
            "target_database_url": config.url,
            "target_schemas": ",".join(config.schemas),
            "default_schema": config.schemas[0],
        }
    )
