# Phase 6 — Procure: Suppliers, Smart Buy & Approved PO Dispatch

**Timeline Target:** ~2.0 calendar weeks | **Effort:** Low `10.5` / Likely `14.0` / High `19.0` ideal-days

---

## 1. Objective and Merchant Value
Solve the kirana owner's weekly working-capital puzzle: given an exact cash budget $B$ (e.g., *"Mere paas ₹10,000 hai"*), build an optimal, MOQ-compliant, multi-supplier **Smart Buy** basket that stops urgent stockouts, protects cash from dead stock, picks faster reliable suppliers when stockout is imminent, and produces **OWNER-approved** Purchase Orders ready to send via WhatsApp (`wa.me`) at zero API cost.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 0B (RBAC, `X-Idempotency-Key`, `Decimal`) and Phase 5 (`decision_engine`, `stock_bands`) exit gates passed (**hard dependency rule**).
- **Exit Criteria (Phase Gate):**
  1. `suppliers`, `supplier_products`, `purchase_orders`, `purchase_order_items` (`008_procurement_tables.py`) + `supplier_engine.py` CRUD, comparison, and EWMA (`lambda=0.25`) reliability scoring (C7) tested.
  2. `smart_buy_engine.py` Two-Pass Priority-Knapsack baseline passes `recommended_spend_inr <= budget_inr` invariant 100% across MOQs, pack multiples, and lead-time vs price trade-offs; separates `buy_now_items`, `postponed_items`, `avoid_buying_items`.
  3. X6 solver benchmark (`scipy.optimize.milp` / HiGHS or OR-Tools CP-SAT in integer paise vs greedy) run on 20-store fixture suite with documented adopt/keep-greedy decision and `Decimal` post-verification.
  4. PO state machine (`DRAFT -> APPROVED -> DISPATCHED -> PARTIALLY_RECEIVED -> RECEIVED -> CANCELLED`) blocks unapproved dispatch, enforces `OWNER` role (`HELPER` -> `403`) + `X-Idempotency-Key` on `/approve`.
  5. `dispatch_adapters.py` generates localized WhatsApp `wa.me` deep link + ONDC Beckn JSON stub (`ondc_adapter.py`).
  6. Smart Buy PWA modal lets merchant enter budget, review 3 tabs, and tap `Approve & Send via WhatsApp`.

## 3. Current State (Audit Evidence)
- **Procurement (`PROC-01`, `PROC-02`, `PROC-03`):** `PLANNED` — `app/models/procurement.py`, `supplier_engine.py`, `smart_buy_engine.py`, `dispatch_adapters.py`, `app/routes/procurement.py` do not exist.

## 4. Design
- **Database Migration `008_procurement_tables.py`:**
  - `suppliers`: `id`, `store_id` (FK), `name` (`String(255)`), `phone_whatsapp` (`String(32)`), `ondc_seller_id` (`String(128)` nullable), `default_lead_time_days` (`Int`, default 2), `min_order_value_inr` (`Numeric(12,2)`, default 0), `delivery_fee_inr` (`Numeric(12,2)`, default 0), `on_time_delivery_rate` (`Numeric(5,2)`, default `85.00`), `fulfillment_rate` (`Numeric(5,2)`, default `90.00`), `price_stability_score` (`Numeric(5,2)`, default `90.00`), `composite_reliability_score` (`Numeric(5,2)`, default `88.00`), `total_orders_completed` (`Int`, default 0), `is_active` (`Boolean`, default True).
  - `supplier_products`: `id`, `store_id` (FK), `supplier_id` (FK), `product_id` (FK), `quoted_unit_cost` (`Numeric(12,2)`), `moq_qty` (`Numeric(12,3)`, default 1), `pack_size_multiple` (`Numeric(12,3)`, default 1), `lead_time_days` (`Int`), `last_purchased_at` (`DateTime(timezone=True)` nullable). Unique: `uq_supplier_product (store_id, supplier_id, product_id)`.
  - `purchase_orders` & `purchase_order_items` per Blueprint §6.2 (`Numeric(12,2)` / `Numeric(12,3)`), unique `uq_po_store_number (store_id, po_number)`, indexed on `(store_id, status, created_at)`.
  - **Downgrade:** Drop `purchase_order_items`, `purchase_orders`, `supplier_products`, `suppliers`.
- **Supplier Reliability (`supplier_engine.py`, C7):**
  - EWMA (`lambda=0.25`) rules from ADR-C7 for `on_time`, `fulfillment`, and `price_stability`; `composite = 0.45*on_time + 0.35*fulfillment + 0.20*price_stability`.
- **Smart Buy Engine (`smart_buy_engine.py`, X6):**
  - **Baseline Oracle:** Two-Pass Constrained Priority-Knapsack (`Pass 1`: critical `days_remaining <= L+2` min-viable lot; `Pass 2`: expand to 7d coverage).
  - **Supplier Selection:** `EffectiveCost = (Q * Price) + StockoutPenalty(L, days_rem) + ReliabilityPenalty(R)`. Handles unlinked SKUs via last known `Product.cost_price` (`supplier_id=None`, `UNASSIGNED_SUPPLIER`).
  - **X6 Solver Spike:** Prototype `scipy.optimize.milp` (HiGHS) with integer paise (`int(amount * 100)`) handling MOQ, pack multiples, `min_order_value_inr`, and `delivery_fee_inr`. Adopt behind flag only if beating greedy on fixture suite in `<150ms`. Mandatory post-check: `Decimal` sum `<= budget_inr`.
- **PO Workflow & Dispatch (`dispatch_adapters.py`, `ondc_adapter.py`):**
  - State machine validates legal transitions (`DRAFT -> APPROVED` requires `OWNER` + `X-Idempotency-Key`; `DISPATCHED` rejected unless `APPROVED`).
  - `WhatsAppDeepLinkAdapter`: outputs localized `hi/mr/en` item list + `https://wa.me/<digits>?text=...`.
  - `ONDCAdapterStub`: interface returning valid Beckn `select`/`init` draft payload without live network calls (R-8 / Parking Lot).
- **API Contracts (`/api/v1/*`, all `OWNER`-only):**
  - `GET|POST /api/v1/procurement/suppliers` & `POST /api/v1/procurement/suppliers/<id>/products`
  - `POST /api/v1/procurement/smart-buy` — Req: `{budget_inr, include_unlinked_skus?: true}` | Resp `200`: `{budget_inr, recommended_spend_inr, buy_now_items, postponed_items, avoid_buying_items, supplier_breakdown, capital_saved_inr, summary_explanation, solver_used}`.
  - `POST /api/v1/procurement/orders` — Idempotent (`X-Idempotency-Key`) | Creates `DRAFT` PO(s) from plan.
  - `POST /api/v1/procurement/orders/<int:po_id>/approve` — `OWNER` + `X-Idempotency-Key` | Transitions `DRAFT -> APPROVED`, returns `wa_me_url` & formatted text.
  - `POST /api/v1/procurement/orders/<int:po_id>/mark-dispatched` — Transitions `APPROVED -> DISPATCHED`.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P6-1** | Migration `008` + `supplier_engine.py` & reliability (C7) | Create `008_procurement_tables.py`, models, supplier/SKU CRUD, comparison, and C7 EWMA reliability rules | `migrations/versions/008_*.py`, `app/models/procurement.py`, `app/services/supplier_engine.py`, `app/routes/procurement.py` | P0B-7, P5-1 | P6-4 | L | 2.0 / 2.5 / 3.5 | `tests/unit/test_supplier_reliability.py` | Late/partial delivery lowers composite reliability deterministically; `store_id` enforced | None / `downgrade` | Task 6.1, PROC-01, C7, R-6 |
| **P6-2** | Smart Buy Greedy Oracle & API + voice trigger | Implement Two-Pass Priority-Knapsack in `Decimal`, `POST /api/v1/procurement/smart-buy`, voice intent hook | `app/services/smart_buy_engine.py`, `app/routes/procurement.py`, `app/services/chat_tools.py` | P5-1,2,3; P6-1 | P6-4,5 | L | 2.0 / 3.0 / 4.0 | `tests/unit/test_smart_buy_optimizer.py` | `spend <= 9000` when need is 14200; MOQ respected; urgent fast supplier beats slow cheap; dead stock in `avoid_buying` | None / `git revert` | Task 6.2, PROC-02, R-1, R-4 |
| **P6-3** | X6 Solver spike (MILP/CP-SAT vs Greedy) | Prototype `scipy.optimize.milp` (integer paise) on 20-store fixture suite; enforce `Decimal` `<= budget` post-check; document decision | `app/services/smart_buy_milp.py`, `scripts/benchmark_smart_buy.py`, `docs/sarthi-plan/x6_solver_report.md` | P6-2 | P6-4,5,6 | M | 1.5 / 2.5 / 3.5 | `tests/unit/test_smart_buy_milp_oracle.py` | Benchmark table compares greedy vs MILP on runtime (`<150ms`) & stockout risk; budget invariant 100% | `SMART_BUY_SOLVER=greedy\|milp` | X6, R-1 |
| **P6-4** | PO state machine & `OWNER` approval gate | Build `DRAFT -> APPROVED -> DISPATCHED` state machine, `POST /orders`, `POST /orders/<id>/approve` (`OWNER` + `X-Idempotency-Key`) | `app/services/supplier_engine.py`, `app/routes/procurement.py` | P6-1, P0B-4,7 | P6-2,3,5 | M | 1.5 / 2.0 / 2.5 | `tests/integration/test_po_approval_workflow.py` | `HELPER` approve -> `403`; unapproved dispatch -> `409`; duplicate approve is idempotent | None / `git revert` | Task 6.3, PROC-03, R-2, R-7 |
| **P6-5** | Dispatch adapters (`wa.me` + ONDC stub) | Implement localized WhatsApp `wa.me` link builder (`INR 0`) and `ONDCAdapterStub` (Beckn interface only) | `app/services/dispatch_adapters.py`, `app/services/ondc_adapter.py` | P6-4 | P6-2,3,6 | S | 1.0 / 1.5 / 2.0 | `tests/unit/test_dispatch_adapters.py` | `wa.me` URL properly URL-encoded in `hi/mr/en`; ONDC stub validates payload schema offline | `ENABLE_ONDC_STUB` | Task 6.3, X7, R-8 |
| **P6-6** | Smart Buy PWA Modal UI | Add budget input, `Buy Now` / `Do Not Buy` / `Postponed` tabs, XAI reasons, and `Approve & Send via WhatsApp` button | `app/templates/index.html` | P6-2,4,5 | P6-3 | M | 2.0 / 2.5 / 3.5 | Manual UI + route integration test | Owner generates plan, inspects savings, approves PO, opens `wa.me` link | `ENABLE_SMART_BUY` / revert | Blueprint §10.2, R-2 |

## 6. Edge Cases & Failure Handling
- **Budget smaller than single cheapest MOQ:** `buy_now_items` empty, SKU placed in `postponed_items` with exact `moq_cost_inr` shortfall shown; `recommended_spend_inr = Decimal('0.00')` (`<= budget_inr`).
- **Urgent SKU with no linked `SupplierProduct`:** Included in `buy_now_items` using `Product.cost_price` flagged `UNASSIGNED_SUPPLIER`.
- **Duplicate PO approval click:** `X-Idempotency-Key` + `with_for_update()` on `PurchaseOrder` prevents double approval.

## 7. Security & Data Integrity Checklist
- [x] `OWNER`-only RBAC on ALL `/api/v1/procurement/*` routes (`HELPER` -> `403`).
- [x] `X-Idempotency-Key` required on `/orders` and `/orders/<id>/approve`.
- [x] `store_id` checked on `Supplier`, `SupplierProduct`, `PurchaseOrder`.
- [x] Zero LLM authorization of spend (R-2); all budget math in `Decimal` (R-1).

## 8. Test Plan
- **New:** `test_supplier_reliability.py`, `test_smart_buy_optimizer.py`, `test_smart_buy_milp_oracle.py`, `test_po_approval_workflow.py` (RBAC 403, state machine, concurrency/idempotency), `test_dispatch_adapters.py`.

## 9. Risks, Assumptions, Open Questions
- **Risk:** Merchants may not initially maintain `supplier_products` catalogs; mitigated by `last_purchased_at` auto-populating from Phase 2 *"Maal Aaya"* and `UNASSIGNED_SUPPLIER` fallback.
- **Open Question:** Q5 (`06_open_questions.md`) — Whether `scipy` can be added as an optional/core dependency for X6 on Python 3.14 Windows/Linux builds, or keep greedy + pure-Python MILP.

## 10. Rollback & Feature-Flag Strategy
- `SMART_BUY_SOLVER=greedy` instant fallback from MILP; `ENABLE_SMART_BUY` toggles UI/API cleanly; `flask db downgrade` drops `008` tables.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 6 (Procure: Suppliers, Smart Buy & Approved PO Dispatch)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/services/decision_engine.py`, `app/constants/stock_bands.py`, `app/middleware/idempotency.py`, `app/middleware/tenant_auth.py`, and `app/templates/index.html` BEFORE editing.
> 2. Reuse `decision_engine.py` outputs and Phase 0B idempotency/RBAC decorators. Do NOT build live ONDC network calls or autonomous purchasing (R-2, R-8).
> 3. Work on branch `feat/phase-6-procure` in small commits (`P6-1` through `P6-6`).
> 4. Write tests BEFORE or WITH each task (budget ceiling invariant, MOQ rounding, lead-time vs price trade-off, `HELPER` 403 on approve, X6 benchmark).
> 5. Verify `recommended_spend_inr <= budget_inr` in `Decimal` across all paths.
> 6. Run `pytest -q`, `scripts/benchmark_smart_buy.py`, and `flask db upgrade`/`downgrade`; verify every exit criterion.
> 7. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 8. If `scipy`/`ortools` wheel installation fails on Python 3.14, **STOP and report the build issue instead of forcing unsupported packages; keep greedy oracle active.**

