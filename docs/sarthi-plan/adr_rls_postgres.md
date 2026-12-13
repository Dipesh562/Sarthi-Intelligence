# ADR-X3: PostgreSQL Row-Level Security (RLS) Defense-in-Depth

- **Status:** Accepted (Prototype behind `ENABLE_PG_RLS` in Phase 0B / `P0B-8`)
- **Date:** 2026-12-12
- **Related Rules:** R-6 (Tenant Isolation), Task `P0B-8`

## Context
All application endpoints derive `store_id` from server-side authentication (`g.current_store_id`). To eliminate single-point-of-failure risk if a future developer or `app/brain/` read query omits `.filter_by(store_id=...)`, PostgreSQL Row-Level Security (RLS) adds database-enforced tenant isolation as defense-in-depth.

## Decision
1. **Least-Privilege Runtime Role (`sarthi_app`):**
   - Schema migrations execute as table-owner role `sarthi_migrator`.
   - Application requests and integration tests connect as `sarthi_app`, created strictly with `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`. (PostgreSQL superusers and roles with `BYPASSRLS` bypass RLS policies automatically.)
2. **Scoped Tables (`003_rls.py`):**
   - Direct `store_id` tables (`products`, `product_synonyms`, `customers`, `draft_bills`, `transactions`, `khata_entries`, `inventory_movements`, `inventory_adjustments`, `voice_sessions`, `price_change_log`, `chat_sessions`, `chat_action_logs`, `draft_bill_undo_logs`, `brain_query_logs`, `idempotency_keys`) enforce:
     `store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint`
     with `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`.
   - Child tables without direct `store_id` (`inventory`, `transaction_items`, `chat_turns`) enforce tenant isolation via `EXISTS (...)` against their parent table.
   - Pre-auth / multi-store bootstrap tables (`stores`, `users`, `owner_stores`, `rate_limit_entries`, `billing_idempotency`) remain outside RLS so login and `flask_login.user_loader` operate cleanly before store context binding.
3. **Transaction-Local Session Binding (`app/middleware/tenant_auth.py`):**
   - SQLAlchemy `Session` `after_begin` hook sets `SELECT set_config('app.current_store_id', :sid, true)` on PostgreSQL connections whenever `ENABLE_PG_RLS=true` and `resolve_rls_store_id()` returns an active `store_id`.
   - `_populate_tenant_and_check_csrf` also applies `set_config(..., true)` on the open transaction immediately after Flask-Login resolves `current_user` (preventing an already-started transaction from missing the setting).
   - Background CLI jobs (`app/cli.py`) iterate per store using `with rls_store_context(store_id):`.

## Consequences & Reversibility
- **Fail-Closed Default:** Direct SQL queries on tenant tables without setting `app.current_store_id` return 0 rows (`NULLIF('', '')::bigint` is `NULL`).
- **Reversibility:** Toggle `ENABLE_PG_RLS=false` at runtime or execute `flask db downgrade 002_hardening` as `sarthi_migrator`.
