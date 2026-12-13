# Phase 4 — Predict: Censored Demand Velocity, Stockout & Evaluation

**Timeline Target:** ~1.5 calendar weeks | **Effort:** Low `7.5` / Likely `10.5` / High `14.0` ideal-days

---

## 1. Objective and Merchant Value
Predict how fast each SKU is truly selling—corrected for stockout days and spoken *"Nahi Tha"* lost sales—so shopkeepers get accurate days-until-stockout warnings before shelves empty, without being misled by cold-start stores, festival one-off bulk orders, or intermittent slow-moving items.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 2 (`lost_sale_service`) and Phase 3 (`state_engine`, `daily_sku_states`, canonical `data_maturity`) exit gates passed (**hard dependency rule**).
- **Exit Criteria (Phase Gate):**
  1. `forecast_engine.py` computes `censored_daily_velocity` (`alpha=0.80` dampening on `lost_sales_qty`, `DaysInStock` denominator) and winsorizes single-day bulk spikes at `P95`; 4 days @ 10/day + 3 OOS days yields `10.0/day` (not `5.71/day`).
  2. Tier 0 (`TIER_0_COLD`) suppresses velocity/stockout predictions (R-5); Tier 1 computes `7d/14d` blended censored MA (`0.60/0.40`); TSB / SBA-Croston handles intermittent SKUs (X5); Tier 2 (DOW-EWMA) activates only if `>=60` days & backtest beats Tier 1.
  3. `days_until_stockout` and `CRITICAL_STOCKOUT_RISK` computed in `Decimal` and exposed via `GET /api/v1/intelligence/forecasts`.
  4. `demand_forecast_logs` (`006_forecast_logs.py`) evaluates realized predictions using `MAE`, `WAPE`, `MASE`, `simulated_stockout_days`, `simulated_excess_stock_inr`, and `ape_percent` (`NULL` when `actual == 0`, per C9).
  5. Rolling-origin backtest harness (`scripts/backtest_forecasts.py`) demonstrates TSB/SBA & Tier-2 vs Tier-1 baseline on synthetic/real store data.

## 3. Current State (Audit Evidence)
- **Forecast Engine & Telemetry (`PRED-01`, `PRED-02`):** `PLANNED` — `app/services/forecast_engine.py`, `DemandForecastLog`, and `/api/v1/intelligence/forecasts` do not exist (`00_audit_report.md`).

## 4. Design
- **Database Migration `006_forecast_logs.py`:**
  - Add velocity/stockout columns to `daily_sku_states`: `rolling_7d_velocity` (`Numeric(12,4)`), `rolling_14d_velocity` (`Numeric(12,4)`), `censored_daily_velocity` (`Numeric(12,4)`), `days_until_stockout` (`Numeric(10,2)`), `forecast_model_used` (`String(32)`).
  - Create `demand_forecast_logs`: `id` (PK), `store_id` (FK), `product_id` (FK), `forecast_date` (`Date`), `horizon_days` (`Integer`, default `7`), `model_used` (`String(64)`), `predicted_demand_qty` (`Numeric(12,3)`), `actual_demand_qty` (`Numeric(12,3)` nullable), `absolute_error` (`Numeric(12,3)` nullable), `ape_percent` (`Numeric(8,2)` nullable — NULL when actual == 0), `naive_baseline_error` (`Numeric(12,3)` nullable for MASE), `evaluated_at` (`DateTime(timezone=True)` nullable). Index: `ix_forecast_logs_store_prod_date (store_id, product_id, forecast_date)`.
  - **Downgrade:** Drop `demand_forecast_logs` and added `daily_sku_states` columns.
- **Forecast Engine (`app/services/forecast_engine.py`):**
  - **Data Maturity Gate:** Calls `get_store_data_maturity(store_id)` (C6). If `TIER_0_COLD`: writes no velocity forecasts, sets `data_confidence_status = 'COLD_START'`.
  - **Outlier Winsorization:** Caps single-day `units_sold` over the last 30d at `P95` (when `>=7` non-zero sale days exist) before velocity math.
  - **Censored Velocity (`V_i`):** `V_w = (SUM(units_sold) + Decimal('0.80') * SUM(lost_sales_qty)) / max(1, count(days where opening_stock > 0 or closing_stock > 0))` for `W in {7, 14}`. Blend: `V_blend = Decimal('0.60') * V_7 + Decimal('0.40') * V_14`.
  - **Intermittent SKUs (X5):** If `zero_sale_in_stock_days / in_stock_days >= 0.50` over 14–30d, run pure-Python `Decimal` **SBA (Syntetos-Boylan Approximation)** or **TSB (Teunter-Syntetos-Babai)** (`alpha=0.2, beta=0.2`) and select it when backtest `WAPE` improves over Tier-1 MA. Foundation TS models remain in **PARKING LOT**.
  - **Stockout Prediction:** `days_until_stockout = (current_stock + incoming_confirmed_po_qty) / max(Decimal('0.01'), V_blend)`.
  - **Evaluation (`evaluate_past_forecasts`, C9):** Evaluates elapsed `horizon_days` logs computing `MAE`, `WAPE`, `MASE`, `ape_percent` (only where `actual > 0`), and simulated stockout days / excess stock cost in INR.
- **API Contracts (`/api/v1/*`):**
  - `GET /api/v1/intelligence/forecasts?filter=critical|all&page=1` — Auth: `OWNER` | Resp `200`: `{data_maturity, items:[{product_id, name, current_stock, censored_velocity, days_until_stockout, model_used, stockout_risk}], accuracy_summary:{wape, mae, mase, evaluated_count}}`.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P4-1** | Migration `006` + censored velocity & P95 clamping | Add `006_forecast_logs.py`, censored `7d/14d` velocity (`alpha=0.80`), `DaysInStock` denominator, P95 spike clamping | `migrations/versions/006_*.py`, `app/models/intelligence.py`, `app/services/forecast_engine.py` | P3-2, P3-3 | P4-4 | M | 1.5 / 2.0 / 2.5 | `tests/unit/test_forecast_censored.py` | 4d@10 + 3 OOS days -> `10.0/day`; 1 bulk outlier day clamped at P95; pure `Decimal` | None / `downgrade` | Task 4.1, PRED-01, R-1 |
| **P4-2** | Tier 0/1/2 models & TSB/SBA intermittent estimator (X5) | Implement Tier-0 cold gating, pure-Python `Decimal` TSB/SBA-Croston for intermittent SKUs, and Tier-2 DOW-EWMA (`>=60d`) | `app/services/forecast_engine.py`, `app/services/intermittent_forecast.py` | P4-1 | P4-3,4 | M | 1.5 / 2.5 / 3.5 | `tests/unit/test_intermittent_tsb_sba.py` | Intermittent SKU produces non-zero smoothed demand without float; Tier-0 suppresses velocity | `ENABLE_TIER2_FORECAST` / revert | X5, R-5 |
| **P4-3** | Days-until-stockout & `/intelligence/forecasts` API | Compute `days_until_stockout` (incl. incoming PO hook=0 until P6), expose `GET /api/v1/intelligence/forecasts`, wire into `flask jobs run-daily-state` | `app/services/forecast_engine.py`, `app/routes/intelligence.py`, `app/cli.py` | P4-1,2 | P4-4 | M | 1.5 / 2.0 / 2.5 | `tests/integration/test_forecast_api.py` | Endpoint returns tenant-scoped items sorted by stockout urgency; `HELPER` gets 403 | None / `git revert` | Task 4.1, R-6 |
| **P4-4** | `DemandForecastLog` & C9 evaluation engine | Log 7d horizon forecasts, evaluate realized `MAE`, `WAPE`, `MASE`, `ape_percent` (`actual>0` only), and simulated stockout/excess INR | `app/services/forecast_engine.py`, `app/models/intelligence.py` | P4-1 | P4-2,3 | M | 1.5 / 2.0 / 2.5 | `tests/integration/test_forecast_telemetry.py` | Zero-actual weeks leave `ape_percent=None` without ZeroDivisionError; WAPE/MASE exact | None / `git revert` | Task 4.2, PRED-02, C9 |
| **P4-5** | Rolling-origin backtest harness | Build `scripts/backtest_forecasts.py` comparing Tier-1 MA vs TSB/SBA vs Tier-2 DOW-EWMA using C9 metrics across synthetic/real stores | `scripts/backtest_forecasts.py`, `tests/unit/test_backtest_harness.py` | P4-2,4 | — | M | 1.5 / 2.0 / 3.0 | `tests/unit/test_backtest_harness.py` | Backtest runs deterministically on fixture store; proves Tier-2 activation gate (R-5) | None / `git revert` | X5, C9, R-5 |

## 6. Edge Cases & Failure Handling
- **Zero velocity (`V_i == 0`):** Guard denominator with `max(Decimal('0.01'), V_i)` or return `days_until_stockout = Decimal('999.00')` (`NO_RECENT_DEMAND`) cleanly.
- **Cold-start or low DCS (`< 0.60`):** Never compute aggressive stockout projections; return `data_confidence = 'LOW_DATA_CONFIDENCE'` (R-5).
- **Zero actual demand at evaluation (`actual == 0`):** `ape_percent = None`; evaluate via `MAE`, `WAPE`, `MASE` (C9).

## 7. Security & Data Integrity Checklist
- [x] `GET /api/v1/intelligence/forecasts` requires `OWNER` role & `g.current_store_id`.
- [x] All velocity/error/stockout math in `Decimal` (zero `float`).
- [x] Zero LLM calls in forecasting math (R-1).

## 8. Test Plan
- **New:** `test_forecast_censored.py`, `test_intermittent_tsb_sba.py`, `test_forecast_api.py`, `test_forecast_telemetry.py`, `test_backtest_harness.py`.

## 9. Risks, Assumptions, Open Questions
- **Risk:** Small sample sizes (`<14` days) produce noisy P95 thresholds; fallback to `median * 4` cap when `<7` non-zero days exist.

## 10. Rollback & Feature-Flag Strategy
- `ENABLE_TIER2_FORECAST=false` forces safe Tier-1 Censored MA; `flask db downgrade` removes `006` schema cleanly.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 4 (Predict: Censored Demand Velocity, Stockout & Evaluation)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/services/state_engine.py`, `app/models/intelligence.py`, `app/routes/intelligence.py`, and `app/cli.py` BEFORE editing.
> 2. Reuse `DailySKUState`, `LostSale`, and `get_store_data_maturity()` from Phases 2–3; do NOT install heavy deep-learning frameworks (R-8 / X5).
> 3. Work on branch `feat/phase-4-predict` in small commits (`P4-1` through `P4-5`).
> 4. Write tests BEFORE or WITH each task (censored OOS velocity test, TSB/SBA intermittent test, zero-actual C9 metric test, cold-start suppression test).
> 5. Enforce R-1 (`Decimal` math only) and R-5 (cold-start & backtest gating).
> 6. Run `pytest -q`, `scripts/backtest_forecasts.py`, and `flask db upgrade`/`downgrade`; verify every exit criterion.
> 7. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 8. If any formula or edge case conflicts with `state_engine.py` output types, **STOP and report the mismatch before assuming.**

