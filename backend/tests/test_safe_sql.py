import pytest

from app.tools.safe_sql import SQLValidationError, validate_sql

ALLOWED = [("analytics", "customers"), ("analytics", "orders")]
WILDCARD = [("analytics", "*")]


def v(sql, allowed=ALLOWED, max_rows=100):
    return validate_sql(sql, allowed, default_schema="analytics", max_rows=max_rows)


def test_simple_select_gets_schema_and_limit():
    r = v("SELECT id FROM customers")
    assert "analytics.customers" in r.sql
    assert "LIMIT 100" in r.sql
    assert r.tables == [("analytics", "customers")]


def test_join_cte_and_union_ok():
    r = v("WITH t AS (SELECT * FROM orders) SELECT c.id FROM customers c JOIN t ON t.customer_id = c.id")
    assert "LIMIT 100" in r.sql
    assert ("analytics", "orders") in r.tables
    assert "LIMIT" in v("SELECT id FROM customers UNION ALL SELECT id FROM orders").sql


def test_wildcard_schema_grant():
    assert v("SELECT * FROM products", allowed=WILDCARD).tables == [("analytics", "products")]


def test_existing_small_limit_kept_large_limit_capped():
    assert v("SELECT id FROM customers LIMIT 5").limit_applied == 5
    big = v("SELECT id FROM customers LIMIT 100000")
    assert big.limit_applied == 100 and "100000" not in big.sql


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE customers",
        "DELETE FROM customers",
        "UPDATE customers SET id = 1",
        "INSERT INTO customers VALUES (1)",
        "SELECT * FROM customers; DROP TABLE customers",
        "SELECT * INTO newtable FROM customers",
        "SELECT * FROM customers FOR UPDATE",
        "SET ROLE postgres",
        "COPY customers TO '/tmp/x'",
        "SELECT pg_sleep(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT set_config('x','y',false)",
        "SELECT * FROM generate_series(1,10)",
        "SELECT * FROM pg_catalog.pg_user",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM secret.passwords",
        "SELECT * FROM otherdb.analytics.customers",
        "SELECT * FROM products",  # not granted
        "",
        "   ",
        "not sql at all ((",
    ],
)
def test_rejected(sql):
    with pytest.raises(SQLValidationError):
        v(sql)


def test_subquery_cannot_smuggle_forbidden_table():
    with pytest.raises(SQLValidationError):
        v("SELECT * FROM customers WHERE id IN (SELECT id FROM products)")


@pytest.mark.parametrize("sql", [
    "SELECT table_to_xml('analytics.customers', true, false, '')",
    "SELECT schema_to_xml('analytics', true, false, '')",
    "SELECT database_to_xml(true, false, '')",
    "SELECT * FROM ts_stat('SELECT to_tsvector(email) FROM analytics.customers')",
    "SELECT some_custom_function(1)",
    "WITH pg_roles AS (SELECT * FROM pg_roles) SELECT * FROM pg_roles",
    "SELECT * FROM (WITH customers AS (SELECT 1) SELECT * FROM customers) a, customers b",
    'WITH "Customers" AS (SELECT 1) SELECT * FROM customers',
])
def test_blocks_permission_bypasses(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql, [("analytics", "orders")])


@pytest.mark.parametrize("sql", [
    "WITH a AS (SELECT id FROM orders), b AS (SELECT id FROM a) SELECT * FROM b",
    "WITH a AS (SELECT id FROM orders) SELECT * FROM (SELECT * FROM a) s",
    "WITH RECURSIVE t AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM t WHERE n < 3) SELECT * FROM t",
    "SELECT to_char(now(), 'YYYY'), date_part('year', now())",
])
def test_allows_cte_scoping_and_common_functions(sql):
    validate_sql(sql, [("analytics", "orders")])
