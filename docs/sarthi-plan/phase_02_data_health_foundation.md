# Phase 2 — Data Health Foundation ("Maal Aaya" & "Nahi Tha")

**Timeline Target:** ~1.4 calendar weeks | **Effort:** Low `7.0` / Likely `9.5` / High `13.0` ideal-days

---

## 1. Objective and Merchant Value
Give shopkeepers ultra-fast voice and one-tap tools to record incoming wholesale stock with purchase rates (*"Maal Aaya"*) and unfulfilled customer demand during stockouts (*"Nahi Tha"*), immediately protecting store profit margins when supplier prices jump and capturing clean data so downstream forecasts are never blinded by zero-stock days.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 0B & Phase 1 exit gates passed (`Decimal` math, `X-Idempotency-Key`, normalizer, LLM orchestrator).
- **Exit Criteria (Phase Gate):**
  1. `POST /api/v1/inventory/stock-in` (idempotent, `OWNER` or confirmed draft) increments stock, logs `InventoryMovement(type='STOCK_IN')`, updates `Product.cost_price` + `PriceChangeLog`, and generates a `MarginAlert` when gross margin drops `>= 2.0%`.
  2. Time-boxed X4 bill-photo extraction spike completed on `>=30` real distributor bills (`printed + handwritten`) with documented go/no-go decision; if enabled, outputs `DRAFT` stock-in only (never auto-commits).
  3. `lost_sales` table (`004_data_health_tables.py`) + `POST /api/v1/inventory/lost-sale` + voice `LOG_LOST_SALE` + 1-tap UI button work end-to-end.
  4. `PATCH /api/v1/products/<id>` logs `PriceChangeLog`; 100% of stock mutations write signed `InventoryMovement` rows.
  5. Adoption telemetry endpoint/query (`stock_ins_per_store_day`, `lost_sales_per_store_day`, `voice_vs_touch_ratio`) live.

## 3. Current State (Audit Evidence)
- **Inventory & Price Logs (`A11`):** `PARTIAL` — `Inventory`, `InventoryMovement`, `InventoryAdjustment`, `PriceChangeLog` exist; `chat_write_tools.py` `tool_manage_stock` handles generic add/subtract without cost/supplier tracking; `PATCH /api/v1/products/<id>` (`products.py:137-138`) skips `PriceChangeLog`; zero `MarginAlert` logic exists; initial stock creation writes 0 movements.
- **Maal Aaya & Nahi Tha:** `PLANNED` — Neither `stock_in_service.py`, `lost_sale_service.py`, nor `lost_sales` table exists.

## 4. Design
- **Database Migration `004_data_health_tables.py`:**
  - `lost_sales`: `id` (PK), `store_id` (FK, NOT NULL), `product_id` (FK nullable for uncatalogued items), `raw_spoken_name` (`String(255)`), `requested_qty` (`Numeric(12,3)`), `estimated_lost_revenue` (`Numeric(12,2)`), `reported_by_user_id` (FK), `created_at` (`DateTime(timezone=True)`). Index: `ix_lost_sales_store_product_date (store_id, product_id, created_at)`.
  - `margin_alerts` (or extend alerts model / table `operational_alerts`): `id`, `store_id`, `product_id`, `old_cost_price` (`Numeric(12,2)`), `new_cost_price` (`Numeric(12,2)`), `selling_price` (`Numeric(12,2)`), `old_margin_pct` (`Numeric(6,2)`), `new_margin_pct` (`Numeric(6,2)`), `suggested_selling_price` (`Numeric(12,2)`), `status` (`OPEN`/`ACKNOWLEDGED`/`DISMISSED`), `created_at`.
  - Add `unit_cost_price` (`Numeric(12,2)` nullable) and `supplier_id` (nullable FK prep / `supplier_name` `String(128)` nullable) to `inventory_movements` and `cost_price_old`/`cost_price_new` (`Numeric(12,2)`) to `price_change_log` (or `change_type` `'SELLING'|'COST'`).
  - **Downgrade:** Drop `margin_alerts`, `lost_sales`, and added columns cleanly.
- **Stock-In Service (`app/services/stock_in_service.py`):**
  - `process_stock_in(store_id, user_id, items:[{product_id, qty, unit_cost_price, supplier_name}])` inside single ACID transaction with sorted `Inventory.with_for_update()`.
  - Appends `InventoryMovement(movement_type='STOCK_IN', quantity=+qty_dec, previous_stock, new_stock, unit_cost_price)`.
  - Margin Guard check in `Decimal`:
    - `old_margin = (sp - old_cp) / sp`, `new_margin = (sp - new_cp) / sp`.
    - If `sp > 0` and `(old_margin - new_margin) >= Decimal('0.02')` (2.0% drop) or `new_cp >= sp`: create `MarginAlert` and suggest `suggested_sp = (new_cp / (Decimal('1') - old_margin)).quantize(Decimal('1'), rounding=ROUND_CEILING)` (or nearest rupee).
  - Voice tool `tool_stock_in` in `chat_write_tools.py` **always creates a confirmable action / `DRAFT`**, never auto-mutates (R-2).
- **Bill-Photo Extraction Spike (X4):**
  - `app/services/bill_ocr_service.py` behind `ENABLE_BILL_OCR=false`: tests Gemini Multimodal vs Sarvam Document Extract on `>=30` real distributor bills (`printed + handwritten`). Outputs `StockInDraftPayload` (`product_hint, qty, rate, confidence`) for merchant review—never auto-commits. Go/No-Go gate: `>=80%` line-item qty+rate accuracy on printed bills and `<=8s` p95 latency.
- **Lost-Sale Service (`app/services/lost_sale_service.py`):**
  - `log_lost_sale(store_id, user_id, raw_name, requested_qty=Decimal('1.000'), product_id=None)`: attempts `ProductMatchingEngine` if `product_id` omitted; computes `estimated_lost_revenue = to_money(qty * product.price)` if matched else `Decimal('0.00')`; inserts `LostSale`. Allowed for both `OWNER` and `HELPER`.
- **API Contracts (all `/api/v1/*`, envelope `{success, data, error, meta:{request_id}}`):**
  - `POST /api/v1/inventory/stock-in` — Auth: `OWNER` | Idempotent: `X-Idempotency-Key` required | Req: `{items:[{product_id, quantity, unit_cost_price?, supplier_name?}]}` | Resp `201`: `{movements, margin_alerts}` | Errors: `400, 403, 404, 409, 422`.
  - `POST /api/v1/inventory/lost-sale` — Auth: `OWNER|HELPER` | Idempotent: `X-Idempotency-Key` recommended | Req: `{raw_spoken_name, requested_qty?, product_id?}` | Resp `201`: `{lost_sale_id, product_id, estimated_lost_revenue}` | Errors: `400, 404, 422`.
  - `POST /api/v1/inventory/stock-in/ocr-draft` *(conditional on X4 Go)* — Auth: `OWNER` | `multipart/form-data` (`<=5MB`) | Resp `200`: `{draft_lines, provider, latency_ms}` (non-mutating!).
  - `GET /api/v1/inventory/adoption-metrics` — Auth: `OWNER` | Resp `200`: `{stock_ins_7d, lost_sales_7d, daily_avg_stock_ins, daily_avg_lost_sales, voice_pct}`.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P2-1** | Migration `004` + `Maal Aaya` service & Margin Guard | Create `004_data_health_tables.py`, `stock_in_service.py`, `POST /api/v1/inventory/stock-in`, voice `tool_stock_in` (`DRAFT` confirm), `MarginAlert` check (`>=2.0%` drop) | `migrations/versions/004_*.py`, `app/models/intelligence.py`, `app/services/stock_in_service.py`, `app/routes/inventory.py`, `app/services/chat_write_tools.py`, `app/routes/alerts.py` | P0B-4,5,9; P1-3 | P2-3 | L | 1.5 / 2.0 / 3.0 | `tests/integration/test_maal_aaya_margin_guard.py` | *"24 Fortune tel aaya, rate 135"* confirms -> stock +24, cost logged, MarginAlert triggered when margin drops >=2% | `ENABLE_MARGIN_GUARD` / `downgrade` | Task 2.1, DATA-01, R-1, R-2, R-7 |
| **P2-2** | X4 Bill-photo extraction spike (Go/No-Go) | Prototype Gemini Multimodal vs Sarvam Document Extract on `>=30` real bills -> `DRAFT` lines only; write evaluation report & Go/No-Go decision | `app/services/bill_ocr_service.py`, `scripts/eval_bill_ocr.py`, `docs/sarthi-plan/x4_ocr_spike_report.md` | P2-1 | P2-3,4,5 | M | 1.5 / 2.0 / 2.5 | `tests/unit/test_bill_ocr_mock.py` | Down-test returns clean fallback; spike report evaluates >=30 bills; zero auto-commit | `ENABLE_BILL_OCR=false` | X4, R-2, R-9 |
| **P2-3** | `"Nahi Tha"` lost-sale capture | Build `LostSale` model, `lost_sale_service.py`, `POST /api/v1/inventory/lost-sale`, voice `tool_log_lost_sale`, 1-tap UI hook | `app/models/intelligence.py`, `app/services/lost_sale_service.py`, `app/routes/inventory.py`, `app/services/chat_write_tools.py`, `app/templates/index.html` | P1-3,4; P0B-7 | P2-1,4,5 | M | 1.5 / 2.0 / 2.5 | `tests/integration/test_lost_sale_capture.py` | *"Hide and Seek maanga, nahi tha"* logs `LostSale` with `Decimal` `estimated_lost_revenue` | None / `git revert` | Task 2.2, DATA-02, R-6 |
| **P2-4** | Adoption instrumentation & T1 field kit | Add `GET /api/v1/inventory/adoption-metrics` tracking daily stock-ins, lost sales, voice ratio; add 1-tap quick buttons in PWA + merchant logging prompt | `app/routes/inventory.py`, `app/templates/index.html`, `docs/sarthi-plan/pilot_t1_script.md` | P2-1,3 | P2-2,5 | S | 1.0 / 1.5 / 2.0 | `tests/integration/test_adoption_metrics.py` | Returns exact store-scoped daily averages; 1-tap UI buttons trigger draft stock-in / lost sale | None / `git revert` | T1, Product Risk |
| **P2-5** | Complete movement & price-change audit | Ensure `PATCH /api/v1/products/<id>` logs `PriceChangeLog`; verify all stock entrypoints write `InventoryMovement` with `store_id` & `Decimal` | `app/routes/products.py`, `app/services/inventory_engine.py` | P0B-9, P2-1 | P2-2,3,4 | S | 1.0 / 1.5 / 2.0 | `tests/integration/test_ledger_completeness.py` | Price edit via REST creates `PriceChangeLog`; 0 stock updates bypass `InventoryMovement` | None / `git revert` | A11, R-7 |

## 6. Edge Cases & Failure Handling
- **Uncatalogued `"Nahi Tha"` request:** `product_id` stays `NULL`, `raw_spoken_name` saved so top unstocked requests still surface for merchant review.
- **Negative or zero `unit_cost_price`:** Rejected with `422 VALIDATION_ERROR`.
- **OCR API timeout/garbled handwritten bill:** Returns `200` empty/partial draft with `manual_entry_required: true` (R-9).
- **Duplicate stock-in tap:** Blocked by `X-Idempotency-Key` (R-7).

## 7. Security & Data Integrity Checklist
- [x] `POST /api/v1/inventory/stock-in` strictly `OWNER` role (`HELPER` receives `403`); `lost-sale` allows `OWNER|HELPER`.
- [x] `product_id` verified against `g.current_store_id`.
- [x] Cost/margin math uses `Decimal` (`NUMERIC(12,2)/(12,3)`).
- [x] Voice `Maal Aaya` & OCR never auto-commit without explicit confirmation.

## 8. Test Plan
- **New:** `test_maal_aaya_margin_guard.py` (cost increase >=2% margin drop alert, idempotent retry, helper 403), `test_lost_sale_capture.py` (matched & unmatched SKU, `Decimal` revenue), `test_bill_ocr_mock.py` (mocked API down fallback), `test_adoption_metrics.py`, `test_ledger_completeness.py`.

## 9. Risks, Assumptions, Open Questions
- **Product Risk (Highest):** Merchants forget to log *"Maal Aaya"* and *"Nahi Tha"* during rush hours. Mitigated by 1-tap PWA chips, <=5s voice shortcut, and T1 pilot observation starting Phase 1–2.
- **Open Question:** Q4 (`06_open_questions.md`) — Confirm X4 OCR provider preference & budget cap (`Gemini Multimodal` vs `Sarvam Document Extract`).

## 10. Rollback & Feature-Flag Strategy
- `ENABLE_BILL_OCR` defaults `false` until X4 passes >=80% printed-bill accuracy gate. `ENABLE_MARGIN_GUARD` can suppress alert generation without blocking stock-in.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 2 (Data Health Foundation)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/services/inventory_engine.py`, `app/models/inventory_movement.py`, `app/models/price_change_log.py`, `app/routes/products.py`, `app/routes/alerts.py`, and `app/services/chat_write_tools.py` BEFORE editing.
> 2. Reuse `InventoryEngine`, `ProductMatchingEngine`, and Phase 0B `@require_idempotency_key` / `@tenant_required`.
> 3. Work on branch `feat/phase-2-data-health` in small commits (`P2-1` through `P2-5`).
> 4. Write tests BEFORE or WITH each task (`Decimal` margin guard, `lost_sales`, OCR down-test, ledger completeness).
> 5. Enforce R-2: voice `Maal Aaya` and bill-photo OCR MUST only create a `DRAFT` for explicit merchant confirmation.
> 6. Run full `pytest -q` and `flask db upgrade`/`downgrade`; verify every Phase 2 exit criterion.
> 7. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 8. If 30 real sample bills are not yet available for X4 spike, build the harness + mock tests and **STOP and request sample bills rather than fabricating OCR accuracy.**

