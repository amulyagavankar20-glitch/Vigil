-- Read-only role used later by the SafeSQL executor (Phase 2).
-- Created now so the isolation story is in place from day one.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'vigil_ro') THEN
    CREATE ROLE vigil_ro LOGIN PASSWORD 'vigil_ro';
  END IF;
END $$;

ALTER ROLE vigil_ro SET statement_timeout = '10s';
ALTER ROLE vigil_ro SET default_transaction_read_only = on;
ALTER ROLE vigil_ro CONNECTION LIMIT 5;

REVOKE ALL ON SCHEMA public FROM vigil_ro;
-- Target data lives in its own schema; grants are added in Phase 2.
CREATE SCHEMA IF NOT EXISTS analytics;
GRANT USAGE ON SCHEMA analytics TO vigil_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO vigil_ro;
