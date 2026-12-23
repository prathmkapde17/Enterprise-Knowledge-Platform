-- Local development database initialization for PostgreSQL 16 + pgvector.
-- Creates separate migration (ekp_migrator) and non-owner runtime (ekp_app) roles.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ekp_migrator') THEN
        CREATE ROLE ekp_migrator WITH LOGIN PASSWORD 'ekp_migrator_dev_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ekp_app') THEN
        CREATE ROLE ekp_app WITH LOGIN PASSWORD 'ekp_app_dev_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

SELECT 'CREATE DATABASE enterprise_knowledge OWNER ekp_migrator'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'enterprise_knowledge')\gexec

\connect enterprise_knowledge

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS citext;

GRANT ALL PRIVILEGES ON DATABASE enterprise_knowledge TO ekp_migrator;
GRANT ALL PRIVILEGES ON SCHEMA public TO ekp_migrator;

GRANT CONNECT ON DATABASE enterprise_knowledge TO ekp_app;
GRANT USAGE ON SCHEMA public TO ekp_app;

ALTER DEFAULT PRIVILEGES FOR ROLE ekp_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ekp_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ekp_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO ekp_app;
