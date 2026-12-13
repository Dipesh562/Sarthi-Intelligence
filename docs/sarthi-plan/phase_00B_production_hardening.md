# Phase 0B — Production Hardening

**Timeline Target:** ~2.6 calendar weeks | **Effort:** Low `13.5` / Likely `18.0` / High `24.5` ideal-days

---

## 1. Objective and Merchant Value
Eliminate all production data-loss, cross-tenant leak, floating-point drift, multi-worker state-loss, and double-billing bugs before writing any new intelligence or financial feature—so every shopkeeper's inventory, Udhaar balance, and rupee total remain 100% accurate and isolated even under shaky 4G retries or concurrent counter helpers.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 0A CI pipeline, golden voice baseline, and structured logging passing.
- **Exit Criteria (Phase Gate):**
  1. `FLASK_ENV=production` raises `RuntimeError` if `DATABASE_URL` is missing/SQLite or `SECRET_KEY` is default/short (`<32` chars); missing `Config.TWILIO_*` attributes added.
  2. Alembic baseline revision `001` upgrades cleanly from an empty Postgres & SQLite DB AND downgrades cleanly (`flask db upgrade` / `downgrade`).
  3. Zero `float(` or float arithmetic in `billing_engine`, `chat_cart_engine`, `chat_write_tools`, `chat_tools`, `inventory_engine`, `khata_engine`, `inventory_csv`, or route math; money columns `NUMERIC(12,2)` and qty columns `NUMERIC(12,3)`.
  4. `X-Idempotency-Key` header middleware + `idempotency_keys` table protects all mutating endpoints (including `/api/v1/payments`), returning cached response on identical retry and `409 CONFLICT` on payload mismatch.
  5. `confirm_bill()` locks `DraftBill` and `Inventory` rows sorted by `product_id`, aggregates duplicate items, and generates atomic IST invoice numbers.
  6. `MerchantCartSession` RAM dict retired; cart + `disambiguation_state` + `updated_at` persist in `draft_bills`.
  7. `@tenant_required` binds `g.current_store_id`; `customer_id` billing IDOR and `voice/feedback` IDOR fixed; `Store.is_active` enforced; REST RBAC aligned with `ToolRouter`; CSRF + login rate limit + `MAX_CONTENT_LENGTH` enforced; RLS prototype (X3) verified on Postgres.
  8. `InventoryMovement` `SALE` records `-quantity` and opening-stock paths write movements; `flask jobs cleanup-expired` purges by `updated_at` (`>24h`).

## 3. Current State (Audit Evidence)
- **DB Fallback & Config (`A2`):** `PARTIAL` — `app/__init__.py:125-140` silently falls back to SQLite; `receipts.py:202-214` raises `AttributeError` on missing `Config.TWILIO_*`.
- **Migrations (`A3`):** `PARTIAL` — `alembic_version` has 0 rows in dev DB; no initial migration for 15 core tables; `b2c3d4e5f6a7` lacks SQLite `BigInteger` variant; columns are `Numeric(10,2)/(10,3)`.
- **Float Usage (`A4`):** `PARTIAL` — Heavy `float` arithmetic in `chat_cart_engine.py:61-75,214-215,380-385`, `billing_engine.py:51-53` (`DraftBill` JSON), `chat_write_tools.py`, `chat_tools.py`, `inventory_csv.py`.
- **Process-Local State (`A5`):** `PARTIAL` — `cart_session.py:9`, `payments.py:12`, `gemini_limiter.py:89`, `brain/routes.py:30-57` break under `Procfile`'s `--workers 2 --threads 4`.
- **Billing / Locking / Idempotency (`A6`):** `PARTIAL` — Unsorted `with_for_update()`, unlocked `DraftBill`, UTC `COUNT(*)+1` invoice numbering, JSON-body `idempotency_key` with check-then-insert race.
- **Tenant / RBAC / Security (`A7, A19, A20`):** `PARTIAL` — `customer_id` IDOR in `billing_engine.py:59,125,200`; `sales_history` lacks `@login_required`/`@require_role`; helper leak on `customers/<id>/khata`, `alerts`, `assistant/query`; `accessible_store_ids` ignores `Store.is_active`; zero CSRF, zero auth rate limit, no `MAX_CONTENT_LENGTH`.
- **Inventory Ledger (`A11`):** `PARTIAL` — `SALE` stores `+qty`; initial stock writes 0 movements.

## 4. Design
- **Startup Guard (`config.py`, `app/__init__.py`):** Add `validate_production_config(app)` failing fast (`RuntimeError`) when `FLASK_ENV == 'production'` and (`DATABASE_URL` missing/sqlite or `SECRET_KEY` weak/default). Disable silent SQLite fallback in production (`TESTING` or explicit `development` only). Add `SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}`, `MAX_CONTENT_LENGTH = 5 * 1024 * 1024`, `SESSION_COOKIE_SECURE = (FLASK_ENV == 'production')`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_NUMBER`, `TWILIO_PHONE_NUMBER`.
- **Decimal Standard (`app/utils/decimal_math.py`):** Helpers `to_money(val) -> Decimal` (`ROUND_HALF_UP`, `0.01`), `to_qty(val) -> Decimal` (`ROUND_HALF_UP`, `0.001`), `money_str(d) -> str`. Store decimal strings (`"43.50"`) in `DraftBill.line_items_json` (never Python `float`); serialize money/qty JSON fields consistently (`float` removed from all engine math; JSON API numeric format or string decimal consistent with existing contract tests—note: check test expectations and keep API JSON numbers parsed cleanly via `Decimal(str(...))` at boundary while internal math & stored JSON use `str`/`Decimal`).
- **Idempotency Middleware (`app/middleware/idempotency.py`, `app/models/idempotency.py`):** Table `idempotency_keys (id, store_id, idempotency_key, endpoint, request_hash, response_status, response_body JSON, created_at, expires_at)`. `@require_idempotency_key` reads `X-Idempotency-Key` header (fallback to JSON body `idempotency_key` with deprecation warning during transition), inserts/locks atomically (`IntegrityError` handled cleanly), returns cached response on hash match, `409 IDEMPOTENCY_CONFLICT` on hash mismatch. Unify `POST /api/v1/payments` & `POST /api/v1/billing/confirm` onto this middleware.
- **Row Locking & Invoice Sequence (`billing_engine.py`, `inventory_engine.py`):** Lock `DraftBill` (`with_for_update()`), aggregate quantities by `product_id`, sort `product_ids = sorted(agg.keys())`, lock `Inventory` rows in ascending `product_id` order. Replace `COUNT(*)+1` with store-scoped `Store.last_invoice_seq` / `daily_invoice_counter` locked via `SELECT ... FOR UPDATE` on `Store` (or Postgres sequence) using IST date (`Asia/Kolkata`).
- **Persistent Cart & Disambiguation (`draft_bill.py`, `cart_session.py`):** Add `disambiguation_state` (`JSON`), `updated_at` (`DateTime(timezone=True)`), and `session_context` (`JSON`) to `draft_bills`. Replace `MerchantCartSession._sessions` with DB queries on `DraftBill`.
- **Tenant Auth & Security (`app/middleware/tenant_auth.py`, `app/utils/decorators.py`):** `@tenant_required(roles=('owner', 'helper'))` sets `g.current_store_id`, `g.current_user_role`. Verify `Customer.store_id == store_id` in `billing_engine` and `Product.store_id == store_id` in `voice/feedback`. Filter `Store.is_active == True` in `User.accessible_store_ids`. Add `@require_role('owner')` to `sales_history`, `customers/<id>/khata` (or redacted helper view), `assistant/query` owner-only intents, and redact `udhaar_alerts` & `cost_price` for `helper`. Add `Flask-WTF` CSRF (with header `X-CSRFToken` for PWA JS + exempt/token-tested API flow) or double-submit CSRF token, plus DB/thread-safe login rate limiter (`5/min`, `20/hr` per IP+phone).
- **RLS Prototype (X3):** Create `docs/sarthi-plan/adr_rls_postgres.md` + SQLAlchemy `after_begin` hook executing `SELECT set_config('app.current_store_id', :sid, true)` on Postgres connections, plus Alembic policy migration on core tenant tables (`products`, `inventory`, `customers`, `transactions`, `khata_entries`, `draft_bills`) with `FORCE ROW LEVEL SECURITY`.
- **Alembic Baseline & Schema Revisions:**
  - `001_baseline_and_hardening.py`: Squashed/idempotent baseline ensuring all 23 existing tables + missing `product_synonyms` columns + `NUMERIC(12,2)/(12,3)` widening + `BigInteger().with_variant(Integer, 'sqlite')` alignment + `idempotency_keys` + `draft_bills.disambiguation_state` & `updated_at` + `stores.daily_invoice_seq` / `daily_invoice_date`. **Upgrade:** table-existence safe checks for existing DBs (`inspector.has_table`), alter column types (`NUMERIC(12,2)/(12,3)`). **Downgrade:** drop new tables/columns (`idempotency_keys`, `disambiguation_state`, `updated_at`) and revert `NUMERIC(12,*)` -> `NUMERIC(10,*)`.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P0B-1** | DB fail-fast & Config hardening | Production `RuntimeError` on missing/SQLite `DATABASE_URL` or weak `SECRET_KEY`; disable prod SQLite fallback; add `TWILIO_*`, `pool_pre_ping`, `MAX_CONTENT_LENGTH`, `SESSION_COOKIE_SECURE` | `config.py`, `app/__init__.py` | P0A-6 | P0B-2..9 | S | 1.0 / 1.5 / 2.0 | `tests/unit/test_config.py` | Prod boot fails fast on bad DB/secret; Twilio attrs exist; >5MB upload returns 413 | None / `git revert` | Task 0.1, INFRA-01, R-9 |
| **P0B-2** | Alembic baseline `001` & FK alignment | Create clean baseline migration `001`, align `BigInteger` SQLite variants, fix `DraftBill`/`ChatSession` FK widths, remove duplicate indexes, remove `_sync_sqlite_schema` hacks | `migrations/versions/001_*.py`, `app/models/*.py`, `app/__init__.py` | P0B-1 | P0B-3,4,6,7 | M | 1.5 / 2.0 / 3.0 | `tests/integration/test_migrations.py` | `flask db upgrade` & `downgrade` succeed from empty DB; `alembic check` clean | None / `flask db downgrade` | Task 0.1, INFRA-01 |
| **P0B-3** | Strict `Decimal` enforcement (`NUMERIC(12,2)/(12,3)`) | Create `decimal_math.py`; widen money/qty columns; eliminate `float` math from `billing_engine`, `chat_cart_engine`, `chat_write_tools`, `chat_tools`, `inventory_csv`, `billing.py`, `voice.py` | `app/utils/decimal_math.py`, `app/models/*.py`, `app/services/*.py`, `app/routes/*.py` | P0B-2 | P0B-4,5,6,7 | L | 2.0 / 2.5 / 3.5 | `tests/unit/test_decimal_precision.py` | `0.25 * 43.50 == Decimal('10.88')`; 0 `float(` in financial engines | None / `git revert` | Task 0.3, INFRA-03, R-1 |
| **P0B-4** | Idempotency middleware & `idempotency_keys` | Create `IdempotencyKey` model & `@require_idempotency_key` (`X-Idempotency-Key` + 409 conflict + `IntegrityError` handling); migrate `/billing/confirm` & `/payments` off RAM dict | `app/models/idempotency.py`, `app/middleware/idempotency.py`, `app/routes/billing.py`, `app/routes/payments.py` | P0B-2 | P0B-3,5,6,7 | M | 1.5 / 2.0 / 2.5 | `tests/integration/test_idempotency.py` | 5 concurrent identical confirms deduct stock once; payload mismatch returns 409 | Header fallback flag / revert | Task 0.2, INFRA-02, R-7 |
| **P0B-5** | Row locking & atomic IST invoice numbering | Lock `DraftBill`, sort `product_ids` before `Inventory.with_for_update()`, aggregate duplicate SKUs, lock `InventoryEngine.adjust_stock`, atomic IST invoice seq on `Store` | `app/services/billing_engine.py`, `app/services/inventory_engine.py`, `app/models/store.py` | P0B-3,4 | P0B-6,7,8 | M | 1.5 / 2.0 / 2.5 | `tests/integration/test_concurrency_locking.py` | Concurrent multi-item overlapping bills never deadlock or collide on `invoice_number` | None / `git revert` | Task 0.2, R-7 |
| **P0B-6** | Persistent draft & disambiguation state | Add `disambiguation_state` + `updated_at` on `draft_bills`; migrate `cart_session.py` RAM dict to DB-backed `DraftBill` lookup; fix `ChatCartEngine` single-commit atomicity | `app/models/draft_bill.py`, `app/services/cart_session.py`, `app/services/chat_cart_engine.py`, `app/routes/voice.py`, `app/routes/billing.py` | P0B-2 | P0B-3,4,5,7 | M | 1.5 / 2.0 / 2.5 | `tests/integration/test_multiworker_cart.py` | Clearing in-memory state mid-turn preserves cart & disambiguation across requests | None / `git revert` | Task 0.3, INFRA-04, C1 |
| **P0B-7** | `@tenant_required`, IDOR fixes, RBAC & security | Add `@tenant_required` (`g.current_store_id`), fix `customer_id` billing IDOR & `voice/feedback` IDOR, filter `Store.is_active`, align REST RBAC (`sales_history`, `customers/<id>/khata`, `alerts`, `assistant/query`, `cost_price`), add CSRF + login rate limit | `app/middleware/tenant_auth.py`, `app/utils/decorators.py`, `app/models/user.py`, `app/services/billing_engine.py`, `app/routes/*.py` | P0B-1 | P0B-3..6 | L | 2.0 / 2.5 / 3.5 | `tests/integration/test_tenant_isolation.py`, `tests/integration/test_security_controls.py` | Store A cannot bill/read Store B customer; `helper` blocked from owner endpoints; 6th bad login throttled | `ENABLE_CSRF` flag / revert | Task 0.4, INFRA-05, C4, R-6 |
| **P0B-8** | Postgres RLS prototype (X3) & PG CI job | Implement `set_config('app.current_store_id', ..., true)` hook + Alembic RLS policy migration `002_rls_policies.py` (`FORCE ROW LEVEL SECURITY`) + add Postgres service to CI | `migrations/versions/002_rls_policies.py`, `app/middleware/tenant_auth.py`, `.github/workflows/ci.yml` | P0B-2,7 | P0B-9 | M | 1.5 / 2.0 / 3.0 | `tests/integration/test_postgres_rls.py` | Direct SQL query without `app.current_store_id` returns 0 rows on Postgres; tests run against PG in CI | `ENABLE_PG_RLS` / `downgrade` | X3, R-6 |
| **P0B-9** | Movement sign fix & last-activity cleanup CLI (C8) | Fix `SALE` movement `-quantity` sign & write opening `STOCK_IN` movements on product creation/seed; add `flask jobs cleanup-expired` purging `draft_bills` by `updated_at > 24h` & `idempotency_keys` by `expires_at` | `app/services/billing_engine.py`, `app/routes/products.py`, `app/services/chat_write_tools.py`, `seed/load_seed.py`, `app/cli.py` | P0B-2,3,6 | P0B-8 | S | 1.0 / 1.5 / 2.0 | `tests/unit/test_cleanup_jobs.py`, `tests/unit/test_movement_signs.py` | `SALE` movement negative; 25h-old active draft updated 1h ago is NOT purged; stale draft IS purged | None / `git revert` | C8, A11, A14 |

## 6. Edge Cases & Failure Handling
- **Concurrent duplicate `X-Idempotency-Key`:** Second thread catches `IntegrityError`, reads committed `idempotency_keys` row, returns cached status/body (or `409` if payload differs).
- **CSV invalid UTF-8 / empty file (`inventory_csv.py`):** Catch `UnicodeDecodeError` and `fieldnames is None`, return `400 INVALID_CSV` instead of 500 `str(e)`.
- **Active multi-turn draft spanning 24h boundary:** `updated_at` refreshes on every item add/remove/disambiguate so cleanup never deletes an active cart (C8).
- **Deactivated store in stale cookie session:** `User.accessible_store_ids` joins `Store.is_active == True`, forcing fallback or 403.

## 7. Security & Data Integrity Checklist
- [x] `store_id` derived solely from `g.current_store_id` (server auth context).
- [x] `Customer.store_id == store_id` & `Product.store_id == store_id` verified on all FKs.
- [x] `Decimal` (`NUMERIC(12,2)/(12,3)`) on all money/qty paths; zero `float`.
- [x] `X-Idempotency-Key` + sorted `with_for_update()` on money/stock mutations.
- [x] Login brute-force rate limit + CSRF + `MAX_CONTENT_LENGTH`.

## 8. Test Plan
- **Extend:** `tests/test_billing.py`, `tests/test_auth.py`, `tests/test_role_enforcement.py`.
- **New:** `test_config.py`, `test_migrations.py`, `test_decimal_precision.py`, `test_idempotency.py` (including multi-thread concurrency + `409` mismatch), `test_concurrency_locking.py`, `test_multiworker_cart.py`, `test_tenant_isolation.py` (Store A vs Store B across ALL endpoints + deactivated multi-store), `test_security_controls.py` (CSRF, 413 upload, login throttle), `test_postgres_rls.py` (Postgres CI job).

## 9. Risks, Assumptions, Open Questions
- **Risk:** Switching `DraftBill` JSON / route responses from `float` to `Decimal`-derived values may require adjusting float tolerance assertions in existing tests; keep numeric JSON types consistent while eliminating internal float math.
- **Risk:** Adding CSRF protection must preserve automated `pytest` tests and PWA `fetch` calls via `X-CSRFToken` meta tag / cookie helper.
- **Open Question:** Q2 (`06_open_questions.md`) — Confirm multi-store freeze scope and `X-Store-ID` removal vs header support.

## 10. Rollback & Feature-Flag Strategy
- `ENABLE_PG_RLS` and `ENABLE_CSRF` allow staged rollout in staging before production cutover.
- `flask db downgrade` reverts schema `002` and `001` cleanly.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 0B (Production Hardening)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `00_audit_report.md` (A2–A7, A11, A14, A18–A20), `config.py`, `app/__init__.py`, `app/utils/decorators.py`, `app/services/billing_engine.py`, `app/services/chat_cart_engine.py`, `app/services/cart_session.py`, and `migrations/` BEFORE writing code.
> 2. Reuse existing `BillingIdempotency` / `DraftBill` / `require_role` patterns cleanly; do NOT add Intelligence/Procurement features yet.
> 3. Work on branch `feat/phase-0b-hardening` in small commits (`P0B-1` through `P0B-9`).
> 4. Write tests BEFORE or WITH each task (concurrency, idempotency 409, cross-tenant `customer_id` IDOR, `Decimal` precision, migration upgrade/downgrade).
> 5. Verify zero `float(` remains in financial/quantity computation paths. Verify `SALE` movements use negative deltas and `SUM(movements)` logic is consistent.
> 6. Run full `pytest -q` (both SQLite and Postgres if configured), `node --test`, and `eval_brain_sql.py`; verify every exit criterion one by one.
> 7. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 8. If Postgres is unavailable locally to test `002_rls_policies.py` live, **STOP and report the environment gap instead of claiming Postgres RLS passed.**

