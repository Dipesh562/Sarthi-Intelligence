# Phase 3 — Understand: SQL Brain Hardening & Business State Engine

**Timeline Target:** ~1.4 calendar weeks | **Effort:** Low `7.5` / Likely `10.0` / High `13.5` ideal-days

---

## 1. Objective and Merchant Value
Make natural-language business Q&A (*"Ask Anything"*) completely trustworthy and tamper-proof, while materializing nightly and on-demand daily store/SKU state snapshots (`daily_sku_states`) with a single canonical Data Maturity score—so merchants get fast, truthful answers about their store and downstream predictions never run on incomplete counter data.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 0B (RLS, `Decimal`, movement signs) and Phase 2 (`lost_sales`, complete `InventoryMovement` ledger) exit gates passed.
- **Exit Criteria (Phase Gate):**
  1. `app/brain/routes.py` `Tuple` `NameError` fixed; `app/brain/executor.py` connects using dedicated `sarthi_brain_ro` Postgres role (`SELECT`-only, `NOBYPASSRLS`) with `SET LOCAL app.current_store_id` & `3000ms` timeout; `summarizer.py` formats `None` sums as `₹0.00`, fixes `stock_04` label, and enforces `verify_numbers_in_summary()` safety gate; adversarial prompt-injection + timeout tests pass.
  2. `daily_sku_states` table (`005_state_engine.py`) and `state_engine.compute_daily_state_for_store()` populate accurate opening/sold/received/lost/closing stock.
  3. Canonical `get_store_data_maturity()` (C6) returns `TIER_0_COLD` / `TIER_1_VELOCITY` / `TIER_2_PATTERN` and `DCS`.
  4. `flask jobs run-daily-state` and `cleanup-expired` use `pg_try_advisory_lock`; Gunicorn boot `seed` / init lock prevents worker races.
  5. Automated ledger reconciliation test & check asserts `SUM(inventory_movements.quantity) == inventory.quantity_on_hand` for 100% of SKUs.

## 3. Current State (Audit Evidence)
- **SQL Brain (`A13`):** `PARTIAL` — `validator.py` (sqlglot AST whitelist) + `registry.py` (`WHERE store_id = :store_id` CTEs) pass 47/47 golden SQL queries, **but**: `brain/routes.py:4,35` misses `Tuple` import (`NameError`); `executor.py` uses primary `db.engine` (no `sarthi_brain_ro`); `summarizer.py` prints `None` (`sales_02`) and `"Total sales"` for stock valuation (`stock_04`); `generator.py:114` interpolates unescaped `question`; `UserBrainRateLimiter` (`routes.py:30-57`) is process-local RAM.
- **Business State Engine (`A14`):** `PLANNED` — `daily_sku_states` table, `state_engine.py`, `data_maturity()`, and advisory-locked CLI jobs do not exist.

## 4. Design
- **SQL Brain Hardening (`app/brain/`):**
  - Fix `from typing import Tuple` in `app/brain/routes.py:4`; migrate `UserBrainRateLimiter` off RAM or thread-safe DB/token bucket; verify optional `product_id`/`customer_id` hints belong to `g.current_store_id` before passing to `EntityHintsEngine`.
  - Add `BRAIN_DATABASE_URL` in `Config` pointing to `sarthi_brain_ro` (Postgres `SELECT`-only role on views/tables, `NOBYPASSRLS`, `SET TRANSACTION READ ONLY`, `SET LOCAL statement_timeout = '3000ms'`, `SET LOCAL app.current_store_id`). Falls back to `db.engine` read-only in SQLite tests.
  - Wrap `question` in XML-style delimiters + explicit system instruction ignoring instructions inside `<user_question>` in `generator.py`.
  - Fix `summarizer.py` `None` handling (`0` / `₹0.00`), metric-aware labels (`stock_valuation` vs `sales`), and add `verify_numbers_in_summary(summary_text, rows)` regex/number verifier (even though `summarizer.py` is currently template-based, enforces R-1/R-4 permanently if LLM phrasing is ever enabled).
- **Database Migration `005_state_engine.py`:**
  - `daily_sku_states`: `id` (PK), `store_id` (FK, NOT NULL), `product_id` (FK, NOT NULL), `snapshot_date` (`Date`, NOT NULL), `opening_stock` (`Numeric(12,3)`), `units_sold` (`Numeric(12,3)`), `units_received` (`Numeric(12,3)`), `lost_sales_qty` (`Numeric(12,3)`), `closing_stock` (`Numeric(12,3)`), `was_out_of_stock` (`Boolean`), `unit_cost_price` (`Numeric(12,2)`), `unit_selling_price` (`Numeric(12,2)`), `trapped_capital_amount` (`Numeric(12,2)`), `computed_at` (`DateTime(timezone=True)`).
  - Unique constraint: `uq_daily_sku_state (store_id, product_id, snapshot_date)`. Index: `ix_daily_sku_state_lookup (store_id, snapshot_date, product_id)`.
  - **Downgrade:** Drop `daily_sku_states`.
- **State Engine & Canonical `data_maturity` (`app/services/state_engine.py`, C6):**
  - `compute_daily_state_for_store(store_id, target_date)` computes IST-day `[00:00..23:59:59 IST]` aggregates from `inventory_movements` (`SALE`, `STOCK_IN`, `ADJUSTMENT`) and `lost_sales`, upserting `daily_sku_states` idempotently.
  - `get_store_data_maturity(store_id, as_of_date)`: computes `active_billing_days_total`, `active_billing_days_7d`, `dcs_score = min(Decimal('1.00'), Decimal(active_7d) / Decimal('5'))`, returning `TIER_0_COLD` (`total < 7` or `dcs < 0.60`), `TIER_1_VELOCITY` (`7 <= total < 60` and `dcs >= 0.60`), or `TIER_2_PATTERN` (`total >= 60` and `dcs >= 0.70` and backtest flag).
- **Advisory Locks & Ledger Reconciliation (`app/cli.py`, `app/services/reconciliation_service.py`):**
  - `with pg_advisory_lock(lock_id):` helper (no-op warning on SQLite, `pg_try_advisory_lock` on Postgres) used by `flask jobs run-daily-state`, `cleanup-expired`, and startup seed.
  - `reconcile_store_inventory(store_id)` compares `Inventory.quantity_on_hand` vs `SUM(InventoryMovement.quantity)` per SKU and reports/alerts on any discrepancy (`0` expected).
- **API Contracts (`/api/v1/*`):**
  - `GET /api/v1/intelligence/data-maturity` — Auth: `OWNER` | Resp `200`: `{tier, active_billing_days_total, active_billing_days_7d, dcs_score, allow_velocity_forecasts}`.
  - `POST /api/v1/intelligence/state/refresh` — Auth: `OWNER` | Idempotent: `X-Idempotency-Key` | Triggers synchronous single-store snapshot for `today`/`yesterday`.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P3-1** | SQL Brain hardening & bug fixes | Fix `routes.py` `Tuple` `NameError` & hint store check; wire `sarthi_brain_ro` `BRAIN_DATABASE_URL` + RLS; harden `generator.py` prompt delimiters; fix `summarizer.py` `None`/labels + `verify_numbers_in_summary()` | `app/brain/routes.py`, `app/brain/executor.py`, `app/brain/generator.py`, `app/brain/summarizer.py`, `config.py`, `migrations/` (role SQL doc) | P0B-8 | P3-2,4,5 | M | 1.5 / 2.0 / 2.5 | `tests/brain/test_brain_security_and_verification.py`, `tests/brain/test_summarizer.py` | `brain/routes.py` imports cleanly; hallucinated number triggers fallback; timeout returns 504; `None` renders `₹0.00` | `BRAIN_ENABLED` / revert | Task 3.1, BRAIN-01, X3, R-6, R-9 |
| **P3-2** | `daily_sku_states` model & `state_engine.py` | Create `005_state_engine.py`, `DailySKUState` model, `compute_daily_state_for_store()`, and `POST /api/v1/intelligence/state/refresh` | `migrations/versions/005_*.py`, `app/models/intelligence.py`, `app/services/state_engine.py`, `app/routes/intelligence.py` | P0B-9, P2-3, P2-5 | P3-1,4,5 | M | 1.5 / 2.0 / 3.0 | `tests/integration/test_state_engine.py` | Re-running snapshot for same `(store_id, date)` is idempotent and matches exact `Decimal` opening/sold/received/lost/closing | None / `downgrade` | Task 3.2, STATE-01, R-1 |
| **P3-3** | Canonical `data_maturity()` & `DCS` (C6) | Implement `get_store_data_maturity()` + `GET /api/v1/intelligence/data-maturity` | `app/services/state_engine.py`, `app/routes/intelligence.py` | P3-2 | P3-1,4,5 | S | 1.0 / 1.5 / 2.0 | `tests/unit/test_data_maturity.py` | `<7` days or `<3/5` active days in 7d returns `TIER_0_COLD` | None / `git revert` | C6, R-5 |
| **P3-4** | Postgres advisory locks & `flask jobs` CLI | Add `pg_try_advisory_lock` wrapper and `flask jobs run-daily-state`; guard boot auto-seed with advisory lock | `app/utils/db_locks.py`, `app/cli.py`, `app/__init__.py` | P0B-9, P3-2 | P3-1,3,5 | S | 1.0 / 1.5 / 2.0 | `tests/unit/test_job_locks.py` | Second concurrent worker skips job cleanly when lock is held | None / `git revert` | A14, Blueprint §15 |
| **P3-5** | Inventory ledger reconciliation test & check | Implement `reconcile_store_inventory()` verifying `SUM(movements) == quantity_on_hand` across billing, stock-in, adjustment, CSV, and seed | `app/services/reconciliation_service.py`, `tests/integration/test_ledger_reconciliation.py` | P2-5 | P3-1..4 | S | 1.0 / 1.5 / 2.0 | `tests/integration/test_ledger_reconciliation.py` | Mixed sales + stock-ins + adjustments reconcile with `Decimal('0.000')` drift | None / `git revert` | A11, R-7 |

## 6. Edge Cases & Failure Handling
- **Store with 0 sales on a given day:** `state_engine` still snapshots active SKUs with `units_sold = 0`, `opening_stock = closing_stock = current_stock`, `was_out_of_stock = (current_stock <= 0)`.
- **SQL Brain query timeout (`>3000ms`):** Returns `504 EXECUTION_TIMEOUT` cleanly; logs `BrainQueryLog` row without leaking stack trace.
- **Job runs twice for same `snapshot_date`:** Upserts on `uq_daily_sku_state` (`store_id, product_id, snapshot_date`) cleanly.

## 7. Security & Data Integrity Checklist
- [x] `sarthi_brain_ro` has `SELECT`-only + `NOBYPASSRLS` + `SET TRANSACTION READ ONLY` + `SET LOCAL app.current_store_id`.
- [x] Client `product_id`/`customer_id` hints in `/brain/sql/ask` validated against `g.current_store_id`.
- [x] `daily_sku_states` uses `Numeric(12,3)`/`Numeric(12,2)` (`Decimal`).

## 8. Test Plan
- **Extend:** `tests/brain/test_routes.py`, `tests/brain/test_summarizer.py`, `tests/brain/test_executor.py`.
- **New:** `test_brain_security_and_verification.py` (adversarial prompt-injection, timeout 504, mocked hallucinated number fallback, `sarthi_brain_ro` write denial), `test_state_engine.py`, `test_data_maturity.py`, `test_job_locks.py`, `test_ledger_reconciliation.py`.

## 9. Risks, Assumptions, Open Questions
- **Risk:** Creating a separate Postgres role (`sarthi_brain_ro`) requires DBA/provisioning permissions on managed Postgres (Supabase/Railway/Render); documented in migration/runbook with graceful fallback to `SET TRANSACTION READ ONLY` if `BRAIN_DATABASE_URL` is unset in dev.

## 10. Rollback & Feature-Flag Strategy
- `BRAIN_ENABLED` toggles Brain routes; `flask db downgrade` removes `daily_sku_states`.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 3 (Understand: SQL Brain Hardening & Business State Engine)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/brain/*.py`, `scripts/eval_brain_sql.py`, `app/models/inventory_movement.py`, `app/models/intelligence.py`, and `app/cli.py` BEFORE editing.
> 2. Reuse existing `SQLValidator`, `ViewRegistry`, and `BrainSummarizer` deterministic formatting; fix `routes.py` `Tuple` import and `summarizer.py` `None`/label bugs.
> 3. Work on branch `feat/phase-3-understand` in small commits (`P3-1` through `P3-5`).
> 4. Write tests BEFORE or WITH each task (adversarial Brain tests, numeric verification gate, `state_engine` idempotency, `data_maturity`, ledger reconciliation `SUM(movements) == stock`).
> 5. Run `pytest -q`, `python scripts/eval_brain_sql.py`, and `flask db upgrade`/`downgrade`; verify every exit criterion.
> 6. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 7. If Postgres role provisioning cannot be tested locally, verify SQLite/mocked tests and **STOP and report the Postgres role verification gap honestly.**

