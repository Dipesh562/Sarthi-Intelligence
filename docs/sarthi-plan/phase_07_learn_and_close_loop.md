# Phase 7 — Learn and Close the Loop

**Timeline Target:** ~1.1 calendar weeks | **Effort:** Low `5.5` / Likely `7.5` / High `10.0` ideal-days

---

## 1. Objective and Merchant Value
Close the entire retail intelligence loop so every received Purchase Order automatically updates shelf stock, checks supplier cost hikes via Margin Guard, calibrates supplier reliability scores, and measures forecast & recommendation accuracy—turning real store outcomes into better decisions next week.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 2 (`stock_in_service`), Phase 4 (`DemandForecastLog`), Phase 5 (`copilot_recommendations`), and Phase 6 (`supplier_engine`, `PurchaseOrder`) exit gates passed.
- **Exit Criteria (Phase Gate):**
  1. `POST /api/v1/procurement/orders/<id>/receive` (OWNER, `X-Idempotency-Key`) atomically transitions PO (`RECEIVED`/`PARTIALLY_RECEIVED`), calls `stock_in_service` (updating stock, `InventoryMovement`, `PriceChangeLog`, `MarginAlert`), and updates supplier EWMA reliability in one ACID transaction.
  2. `GET /api/v1/intelligence/accuracy` returns store forecast calibration metrics (`WAPE`, `MAE`, `MASE`, `simulated_stockout_days`, Tier-2 auto-promotion eligibility).
  3. `POST /api/v1/intelligence/recommendations/<id>/action` + acceptance analytics track merchant `ACCEPTED` / `MODIFIED` / `DISMISSED` rates.
  4. `tests/e2e/test_master_loop.py` executes the full Operate -> Data Health -> Understand -> Predict -> Decide -> Procure -> Learn continuous scenario and passes 100%.

## 3. Current State (Audit Evidence)
- **Closed-Loop Receiving, Calibration & Acceptance Analytics (`Task 7.1`):** `PLANNED` — None of `/receive`, accuracy summary API, recommendation action endpoint, or `test_master_loop.py` exist.

## 4. Design
- **PO Receiving (`supplier_engine.py`, `stock_in_service.py`):**
  - `receive_purchase_order(store_id, user_id, po_id, received_lines:[{po_item_id, received_qty, actual_unit_cost}])`: locks `PurchaseOrder` + `Supplier` + sorted `Inventory` rows (`with_for_update()`).
  - Updates `PurchaseOrderItem.received_qty`, transitions PO status (`RECEIVED` if all lines fulfilled, else `PARTIALLY_RECEIVED`), calls `stock_in_service.process_stock_in_in_tx()` (reusing same DB transaction -> `InventoryMovement`, `PriceChangeLog`, `MarginAlert`), updates `SupplierProduct.quoted_unit_cost`/`last_purchased_at` if changed, and recalculates `Supplier` EWMA metrics (C7).
  - Also updates `forecast_engine`'s `incoming_confirmed_po_qty` lookup to include `APPROVED`/`DISPATCHED`/`PARTIALLY_RECEIVED` PO remaining qty (`ordered_qty - received_qty`).
- **Forecast Calibration & Recommendation Analytics (`app/routes/intelligence.py`):**
  - `GET /api/v1/intelligence/accuracy?window_days=30` — returns rolling `WAPE`, `MAE`, `MASE`, top over/under-forecasted SKUs, and Tier-2 backtest gate status.
  - `POST /api/v1/intelligence/recommendations/<int:rec_id>/action` — validates `action in ('ACCEPTED', 'MODIFIED', 'DISMISSED')`, updates `CopilotRecommendation` (tenant-scoped), returns acceptance stats.
- **Master Loop E2E (`tests/e2e/test_master_loop.py`):** Implements the 7-step continuous test from Roadmap §16 (seed 15 SKUs + 3 suppliers + 14d history -> voice Khata sale -> Nahi Tha + Maal Aaya MarginAlert -> state + censored forecast + dead-stock detect -> Morning Briefing -> Smart Buy `INR 9,000` budget vs `14,200` need -> OWNER approve + WhatsApp -> PO receive -> stock + margin + supplier reliability + forecast evaluation verified).
- **API / DB Changes:** No new Alembic migration required (uses `005`–`008` schemas).

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P7-1** | Atomic PO receiving + stock-in + reliability loop | Implement `POST /api/v1/procurement/orders/<id>/receive` calling `stock_in_service` & `supplier_engine` EWMA in one ACID tx; wire `incoming_po_qty` into `forecast_engine` | `app/services/supplier_engine.py`, `app/services/stock_in_service.py`, `app/services/forecast_engine.py`, `app/routes/procurement.py` | P2-1, P6-4 | P7-2,3 | M | 1.5 / 2.5 / 3.0 | `tests/e2e/test_closed_loop_procurement.py` | PO receive atomically updates stock, triggers MarginAlert on cost spike, updates reliability; rollback on simulated error leaves all unchanged | None / `git revert` | Task 7.1, C7, R-1, R-7 |
| **P7-2** | Forecast calibration & accuracy API | Add `GET /api/v1/intelligence/accuracy` aggregating `DemandForecastLog` (`WAPE`, `MAE`, `MASE`) + Tier-2 eligibility check | `app/services/forecast_engine.py`, `app/routes/intelligence.py` | P4-4,5 | P7-1,3 | S | 1.0 / 1.5 / 2.0 | `tests/integration/test_accuracy_calibration.py` | Endpoint returns exact `Decimal` metrics; `HELPER` gets `403` | None / `git revert` | PRED-02, C9, R-5 |
| **P7-3** | Recommendation acceptance analytics | Add `POST /api/v1/intelligence/recommendations/<id>/action` + acceptance rate summary in `/accuracy` | `app/services/decision_engine.py`, `app/routes/intelligence.py`, `app/templates/index.html` | P5-4 | P7-1,2 | S | 1.0 / 1.5 / 2.0 | `tests/integration/test_recommendation_acceptance.py` | Tracks `ACCEPTED`/`MODIFIED`/`DISMISSED` per `store_id`; cross-store ID returns `404` | None / `git revert` | Layer 6 Learn, R-6 |
| **P7-4** | Master Loop E2E verification test | Implement continuous 7-stage `tests/e2e/test_master_loop.py` validating Operate -> Learn end-to-end | `tests/e2e/test_master_loop.py` | P7-1,2,3 | — | M | 2.0 / 2.0 / 3.0 | `tests/e2e/test_master_loop.py` | All 7 stages pass sequentially on SQLite & Postgres with `Decimal` invariants | None / `git revert` | Roadmap §16, R-1..R-9 |

## 6. Edge Cases & Failure Handling
- **Partial PO delivery (`received_qty < ordered_qty`):** PO enters `PARTIALLY_RECEIVED`; remaining qty stays visible in `incoming_confirmed_po_qty` until cancelled or received.
- **Receiving an already-`RECEIVED` or `CANCELLED` PO:** Rejected with `409 INVALID_PO_TRANSITION` (unless same `X-Idempotency-Key` replay).
- **Mid-transaction failure during PO receive:** Single DB transaction rolls back `PurchaseOrder`, `Inventory`, `InventoryMovement`, `PriceChangeLog`, and `Supplier` reliability together.

## 7. Security & Data Integrity Checklist
- [x] `POST /orders/<id>/receive` requires `OWNER` + `X-Idempotency-Key` + sorted `with_for_update()`.
- [x] Cross-store `po_id` or `rec_id` returns `404` via `g.current_store_id` filter.
- [x] All `Decimal` math enforced.

## 8. Test Plan
- **New:** `test_closed_loop_procurement.py` (including simulated mid-tx rollback atomicity), `test_accuracy_calibration.py`, `test_recommendation_acceptance.py`, `test_master_loop.py`.

## 9. Risks, Assumptions, Open Questions
- **Risk:** Repeated partial deliveries on one PO could over-weight EWMA updates; track per-delivery fulfillment only once at `RECEIVED` or weight by received fraction.

## 10. Rollback & Feature-Flag Strategy
- Pure additive service & endpoint hooks on existing `008` tables; revertible per commit.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 7 (Learn and Close the Loop)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/services/supplier_engine.py`, `app/services/stock_in_service.py`, `app/services/forecast_engine.py`, `app/services/decision_engine.py`, and Roadmap §16 BEFORE editing.
> 2. Reuse `stock_in_service.process_stock_in_in_tx()` so PO receiving shares one atomic DB transaction with stock-in and reliability updates.
> 3. Work on branch `feat/phase-7-learn` in small commits (`P7-1` through `P7-4`).
> 4. Write tests BEFORE or WITH each task, culminating in `tests/e2e/test_master_loop.py`.
> 5. Run `pytest -q` (and Postgres suite if available); verify every exit criterion one by one.
> 6. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 7. If `stock_in_service` lacks an in-transaction helper, refactor cleanly with tests or **STOP and report before breaking transaction boundaries.**

