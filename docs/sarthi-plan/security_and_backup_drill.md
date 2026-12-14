# Security Sign-Off & Backup/Restore Drill Log (Phase 8 / P8-4)

## 1. Security Audit Sign-Off Checklist
- [x] **Fail-Fast Production Startup (`R-1` / `P0B-1`):** `validate_production_config()` blocks SQLite URLs and weak `<32` char `SECRET_KEY` when `FLASK_ENV=production`; `SESSION_COOKIE_SECURE` & `pool_pre_ping` enforced; `MAX_CONTENT_LENGTH = 5MB` (`413` handler).
- [x] **Tenant Isolation (`R-6` / `P0B-7` / `P0B-8`):** `@tenant_required` + `require_role` resolve `g.current_store_id` from verified server auth session only; `Store.is_active` enforced; cross-store IDs return `404`; Postgres RLS migration `003_rls.py` + `005..009` tenant policies (`FORCE ROW LEVEL SECURITY`).
- [x] **RBAC & CSRF (`R-2`):** Every intelligence, Brain, billing-adjustment, stock-in, PO approval, and PO receive endpoint enforces `OWNER` role (`HELPER` -> `403`); `ENABLE_CSRF` guard wired for session cookies; DB-backed login rate limiting (`5/min`, `20/hr`).
- [x] **SQL Brain Hardening (`P3-1`):** Read-only `sarthi_brain_ro` (`NOBYPASSRLS`) via `BRAIN_DATABASE_URL`, `SET TRANSACTION READ ONLY`, `statement_timeout`, `<user_question>` delimiters, `verify_numbers_in_summary()` fallback gate, `10/10` security attack block rate.
- [x] **Offline Multi-Tenant Isolation (`P1-7`, `P8-2`):** Both `OfflineCatalogCache` and `OfflineMutationQueue` are cleared automatically on `logoutActiveSession()` and `switchActiveStore()`.
- [x] **PII Retention (`P8-4`):** `flask jobs redact-old-pii --days 30` masks 10-digit / `+91` phone numbers in `VoiceSession`, `ChatTurn`, and `ChatActionLog` >30 days while leaving `Customer`, `Transaction`, `KhataEntry`, and `InventoryMovement` accounting records untouched.
- [x] **Sentry & Structured Logging (`P0A-4`):** `send_default_pii=False`, `environment` and `release` configured; `X-Request-ID` emitted on every response.

## 2. Backup & Restore Drill Verification
- **Local Verification (`scripts/backup_restore_drill.py` + `tests/integration/test_pii_redaction_and_health.py`):**
  - SQLite snapshot backup -> fresh DB restore -> `reconcile_all_stores()` verified `100%` passing in automated test suite.
- **PostgreSQL `pg_dump` / `pg_restore` Status:**
  - **Local Windows Host:** `ENV_BLOCKED_LOCALLY` (`pg_dump` / `pg_restore` and PostgreSQL server are not installed on this Windows host).
  - **Production / Staging Runbook Command:**
    ```bash
    pg_dump -Fc "$DATABASE_URL" -f sarthi_backup.dump
    pg_restore --clean --if-exists -d "$RESTORE_VERIFY_URL" sarthi_backup.dump
    python scripts/backup_restore_drill.py --pg-url "$DATABASE_URL" --pg-restore-url "$RESTORE_VERIFY_URL"
    ```
