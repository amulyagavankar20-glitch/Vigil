from app.graph.checkpoint import _psycopg_url


def test_psycopg_url_translates_the_asyncpg_tls_option():
    url = _psycopg_url("postgresql+asyncpg://u:p@host/db?ssl=require")
    assert url == "postgresql://u:p@host/db?sslmode=require"
