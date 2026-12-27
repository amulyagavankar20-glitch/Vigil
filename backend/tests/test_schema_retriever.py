import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.tools.schema_retriever import HashEmbedding, SchemaIndex, TableInfo, introspect


def _tables():
    mk = lambda s, n, cols: TableInfo(s, n, [(c, "TEXT") for c in cols])
    return [
        mk("analytics", "customers", ["id", "name", "email", "country", "signup_date"]),
        mk("analytics", "orders", ["id", "customer_id", "order_date", "status"]),
        mk("analytics", "products", ["id", "name", "category", "price"]),
        mk("analytics", "order_items", ["order_id", "product_id", "quantity", "unit_price"]),
        mk("hr", "salaries", ["employee_id", "salary", "bonus"]),
    ]


def _index():
    idx = SchemaIndex(HashEmbedding())
    idx.build(_tables())
    return idx


def test_search_ranks_relevant_table_first():
    idx = _index()
    hits = idx.search("what is the total price per product category", {("analytics", "*")}, k=2)
    assert hits[0].name in {"products", "order_items"}
    assert len(hits) == 2


def test_rbac_filtering_hides_other_schemas():
    idx = _index()
    hits = idx.search("employee salary and bonus", {("analytics", "*")}, k=3)
    assert all(t.schema == "analytics" for t in hits)
    assert "salaries" not in {t.name for t in hits}


def test_table_level_grant():
    idx = _index()
    names = {t.name for t in idx.visible_tables({("analytics", "orders"), ("hr", "salaries")})}
    assert names == {"orders", "salaries"}


def test_no_grants_sees_nothing():
    assert _index().search("anything", set(), k=5) == []


@pytest.mark.asyncio
async def test_introspect_sqlite(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    async with engine.begin() as conn:
        await conn.execute(text("CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT)"))
        await conn.execute(
            text("CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id))")
        )
    tables = await introspect(engine, ["main"])
    by_name = {t.name: t for t in tables}
    assert set(by_name) == {"customers", "orders"}
    assert by_name["orders"].foreign_keys == ["customer_id -> main.customers.id"]
    assert "Table main.orders" in by_name["orders"].to_document()
    await engine.dispose()


def test_indexes_do_not_overwrite_each_other():
    from app.tools.schema_retriever import HashEmbedding, SchemaIndex, TableInfo

    def tables(schema):
        return [TableInfo(schema, f"t{i}", [("id", "int")]) for i in range(8)]

    first, second = SchemaIndex(HashEmbedding()), SchemaIndex(HashEmbedding())
    first.build(tables("alpha"))
    second.build(tables("beta"))
    assert first.search("t1", {("alpha", "*")})
    first.close()
    assert second.search("t1", {("beta", "*")})
    second.close()
