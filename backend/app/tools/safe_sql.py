"""SafeSQL: application-level guard (sqlglot) + restricted executor.

Defence in depth: this module is the first layer. The second is the read-only
Postgres role (`safequery_ro`) the executor connects with.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Iterable

import sqlglot
from sqlglot import exp
from sqlalchemy.ext.asyncio import AsyncEngine


class SQLValidationError(ValueError):
    """Raised when generated SQL violates a safety rule. Message is safe to show the user."""


# Anything that writes, defines, or escapes the query sandbox.
_FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, name)
    for name in (
        "Insert", "Update", "Delete", "Merge", "Drop", "Create", "Alter", "AlterTable",
        "TruncateTable", "Command", "Set", "Use", "Copy", "Grant", "Transaction",
        "Commit", "Rollback", "Into", "Lock", "Pragma", "Attach", "Detach",
    )
    if hasattr(exp, name)
)

_FORBIDDEN_FUNC_PREFIXES = ("pg_", "lo_", "dblink", "txid_", "xmlexists", "query_to_xml")
_FORBIDDEN_FUNCS = {
    "set_config", "current_setting", "version", "current_user", "session_user",
    "current_database", "current_schema", "inet_server_addr", "inet_client_addr",
    "sleep", "pg_sleep", "load_extension", "readfile", "writefile",
}

AllowedTables = Iterable[tuple[str, str]]  # (schema, table); table "*" = whole schema


@dataclass
class ValidatedSQL:
    sql: str
    tables: list[tuple[str, str]]
    limit_applied: int


def _is_allowed(allowed: set[tuple[str, str]], schema: str, table: str) -> bool:
    return (schema, "*") in allowed or (schema, table) in allowed


def validate_sql(
    sql: str,
    allowed: AllowedTables,
    default_schema: str = "analytics",
    max_rows: int = 500,
) -> ValidatedSQL:
    """Validate and rewrite SQL. Returns schema-qualified SQL with a hard LIMIT."""
    if not sql or not sql.strip():
        raise SQLValidationError("Empty SQL.")
    allowed_set = {(s.lower(), t.lower()) for s, t in allowed}
    default_schema = default_schema.lower()

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.SqlglotError as e:
        raise SQLValidationError(f"Could not parse SQL: {str(e).splitlines()[0]}") from e

    if len(statements) != 1:
        raise SQLValidationError("Exactly one SQL statement is allowed.")
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise SQLValidationError("Only SELECT queries are allowed.")

    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise SQLValidationError(f"Disallowed SQL construct: {type(node).__name__.upper()}.")
        if isinstance(node, exp.Func):
            name = (node.name or node.sql_name() or "").lower()
            if isinstance(node, exp.Anonymous):
                name = str(node.this).lower()
            if name in _FORBIDDEN_FUNCS or name.startswith(_FORBIDDEN_FUNC_PREFIXES):
                raise SQLValidationError(f"Function not allowed: {name}.")

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    used: list[tuple[str, str]] = []
    for table in list(tree.find_all(exp.Table)):
        if not isinstance(table.this, exp.Identifier):
            raise SQLValidationError("Table-valued functions are not allowed.")
        name = table.name.lower()
        if table.catalog:
            raise SQLValidationError("Cross-database references are not allowed.")
        if not table.db and name in cte_names:
            continue
        schema = (table.db or default_schema).lower()
        if not _is_allowed(allowed_set, schema, name):
            raise SQLValidationError(f"Access to table '{schema}.{name}' is not permitted.")
        if not table.db:
            table.set("db", exp.to_identifier(schema))
        used.append((schema, name))

    limit_applied = _apply_limit(tree, max_rows)
    return ValidatedSQL(sql=tree.sql(dialect="postgres"), tables=sorted(set(used)), limit_applied=limit_applied)


def _apply_limit(tree: exp.Query, max_rows: int) -> int:
    existing = tree.args.get("limit")
    if existing is not None:
        expr = existing.expression
        if isinstance(expr, exp.Literal) and expr.is_int and int(expr.this) <= max_rows:
            return int(expr.this)
        tree.set("limit", None)  # non-literal or too large: replace with the cap
    tree.limit(max_rows, copy=False)
    return max_rows


@dataclass
class ExecResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    elapsed_ms: int


class SafeExecutor:
    """Runs validated SQL on the target DB in a read-only transaction with a timeout and row cap."""

    def __init__(self, engine: AsyncEngine, max_rows: int = 500, statement_timeout_ms: int = 10_000):
        self.engine = engine
        self.max_rows = max_rows
        self.timeout_ms = int(statement_timeout_ms)

    async def run(self, sql: str) -> ExecResult:
        start = time.perf_counter()
        async with self.engine.connect() as conn:
            async with conn.begin():
                if conn.dialect.name == "postgresql":
                    await conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                    await conn.exec_driver_sql(f"SET LOCAL statement_timeout = {self.timeout_ms}")
                result = await conn.exec_driver_sql(sql)
                columns = list(result.keys())
                fetched = result.fetchmany(self.max_rows + 1)
        truncated = len(fetched) > self.max_rows
        rows = [list(r) for r in fetched[: self.max_rows]]
        return ExecResult(columns, rows, truncated, int((time.perf_counter() - start) * 1000))
