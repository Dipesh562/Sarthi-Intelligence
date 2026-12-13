# PostgreSQL Read-Only Brain Role (`sarthi_brain_ro`) & RLS Provisioning (Phase 3 / P3-1)

Run the following idempotent SQL as a PostgreSQL superuser / database owner before enabling `BRAIN_DATABASE_URL` in production:

```sql
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sarthi_brain_ro') THEN
        CREATE ROLE sarthi_brain_ro NOINHERIT LOGIN NOBYPASSRLS PASSWORD 'CHANGE_ME_STRONG_SECRET';
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public FROM sarthi_brain_ro;
GRANT USAGE ON SCHEMA public TO sarthi_brain_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO sarthi_brain_ro;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA public FROM sarthi_brain_ro;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT ON TABLES TO sarthi_brain_ro;
```

## Runtime Guarantees (`app/brain/executor.py`)
1. Connects to `BRAIN_DATABASE_URL` (`sarthi_brain_ro` role with `NOBYPASSRLS`).
2. Begins every Brain query inside `SET TRANSACTION READ ONLY;`.
3. Sets `SET LOCAL statement_timeout = <BRAIN_SQL_TIMEOUT_MS>;` (default `3000ms`), returning HTTP `504` on timeout.
4. Sets `SELECT set_config('app.current_store_id', :sid, true);` per transaction so PostgreSQL RLS policies (`003_rls` + `005_data_health` + `006_state_engine`) enforce store isolation alongside the CTE tenant filter.
