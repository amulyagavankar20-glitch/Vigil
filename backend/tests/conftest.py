import os

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./test.db"
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-32b"
os.environ["BCRYPT_ROUNDS"] = "4"
# Keep the limiter enabled in the suite but high enough that unrelated tests never trip it.
os.environ["RATE_LIMIT_ENABLED"] = "true"
os.environ["LOGIN_RATE_LIMIT"] = "1000"
os.environ["REFRESH_RATE_LIMIT"] = "1000"
os.environ["QUERY_RATE_LIMIT"] = "1000"
os.environ["PASSWORD_RATE_LIMIT"] = "1000"

import sqlite3

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.db.models import Base
from app.db.seed import seed
from app.db.session import SessionLocal, engine
from app.main import app


@pytest_asyncio.fixture
async def client():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as session:
        await seed(session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def target_db(tmp_path):
    """SQLite file attached as the `analytics` schema, standing in for the target Postgres."""
    path = tmp_path / "analytics.db"
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, country TEXT);
        CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id), status TEXT);
        INSERT INTO customers VALUES (1,'Asha','India'),(2,'Ben','USA'),(3,'Chen','Japan'),(4,'Dev','India');
        INSERT INTO orders VALUES (1,1,'delivered'),(2,1,'pending'),(3,2,'delivered');
        """
    )
    con.commit()
    con.close()
    return path
