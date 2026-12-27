-- Run once in the Neon SQL editor, BEFORE db/init/02-sample-data.sql.
-- Replace CHANGE_ME with a long random password (letters and digits only).
CREATE ROLE vigil_ro LOGIN PASSWORD 'CHANGE_ME';
ALTER ROLE vigil_ro SET statement_timeout = '10s';
ALTER ROLE vigil_ro SET default_transaction_read_only = on;
CREATE SCHEMA IF NOT EXISTS analytics;
GRANT USAGE ON SCHEMA analytics TO vigil_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO vigil_ro;
