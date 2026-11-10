-- Read-only role used later by the SafeSQL executor (Phase 2).
-- Created now so the isolation story is in place from day one.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'safequery_ro') THEN
    CREATE ROLE safequery_ro LOGIN PASSWORD 'safequery_ro';
  END IF;
END $$;

ALTER ROLE safequery_ro SET statement_timeout = '10s';
ALTER ROLE safequery_ro SET default_transaction_read_only = on;
ALTER ROLE safequery_ro CONNECTION LIMIT 5;

REVOKE ALL ON SCHEMA public FROM safequery_ro;
-- Target data lives in its own schema; grants are added in Phase 2.
CREATE SCHEMA IF NOT EXISTS analytics;
GRANT USAGE ON SCHEMA analytics TO safequery_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO safequery_ro;
