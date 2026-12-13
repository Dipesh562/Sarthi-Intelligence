# Vyapar Saarthi — Traceability Matrix & Quality Gates

---

## 1. Roadmap Deliverables & Task Traceability

### 1A. Roadmap Deliverables (`INFRA-01` .. `PROC-03`)

| Deliverable | Description | Plan Task IDs | Notes |
| :--- | :--- | :--- | :--- |
| **INFRA-01** | Prod DB fail-fast & Alembic baseline | `P0B-1`, `P0B-2`, `P0B-9` | Fixes silent SQLite fallback + adds `001` baseline + Twilio config fix |
| **INFRA-02** | DB-backed Idempotency Middleware | `P0B-4` | Replaces JSON-body-only & `payments.py` RAM cache with `idempotency_keys` + `X-Idempotency-Key` |
| **INFRA-03** | Strict `Decimal` + row locking | `P0B-3`, `P0B-5` | `NUMERIC(12,2)/(12,3)`, zero `float`, sorted `with_for_update()` + atomic IST invoice seq |
| **INFRA-04** | Persistent multi-worker cart/disambiguation state | `P0B-6` | Retires `MerchantCartSession` RAM dict; `disambiguation_state` & `updated_at` on `draft_bills` |
| **INFRA-05** | Multi-tenant `store_id` & RBAC enforcement | `P0B-7`, `P0B-8` | `@tenant_required`, `customer_id` IDOR fix, REST RBAC alignment, Postgres RLS prototype (X3) |
| **VOICE-01** | Normalizer + 3-tier LLM/local fallback | `P0A-1..3`, `P1-1..3`, `P1-5` | Golden eval (X2), model externalization (C10), Devanagari/Marathi normalizer, circuit breaker, X1 STT A/B |
| **VOICE-02** | Context-weighted matching + synonym promo | `P1-4`, `P1-7` | Stage-4 context ranking, `uq_synonym_store_term_product`, 2-confirm promotion, UI chips |
| **DATA-01** | *"Maal Aaya"* stock-in + cost + Margin Guard | `P2-1`, `P2-2`, `P2-5` | Stock-in API/voice `DRAFT`, `>=2%` margin alert, X4 bill OCR spike, complete movement ledger |
| **DATA-02** | *"Nahi Tha"* lost-sale capture | `P2-3`, `P2-4` | `lost_sales` schema/API/voice/1-tap + adoption instrumentation |
| **BRAIN-01** | SQL Brain hardening | `P3-1` | Fixes `Tuple` `NameError`, adds `sarthi_brain_ro`, prompt delimiters, `None`/label fix, `verify_numbers_in_summary()` |
| **STATE-01** | Daily Business State Engine | `P3-2`, `P3-3`, `P3-4`, `P3-5` | `daily_sku_states`, canonical `data_maturity()` + `DCS` (C6), advisory locks, ledger reconciliation |
| **PRED-01** | Censored velocity & stockout predictor | `P4-1`, `P4-2`, `P4-3` | `alpha=0.80` dampening, P95 clamping, Tier 0/1/2 + TSB/SBA intermittent (X5), stockout API |
| **PRED-02** | Closed-loop forecast accuracy tracker | `P4-4`, `P4-5`, `P7-2` | `DemandForecastLog` with C9 metrics (`WAPE/MAE/MASE` + `ape_percent` if `actual>0`), backtests |
| **DECIDE-01** | Smart reorder, dead stock & XAI | `P5-1`, `P5-2`, `P5-3`, `P5-5` | Explicit stock bands (C5), `Q_order`, dead-stock reallocation, multilingual XAI, cold-start gating |
| **DECIDE-02** | Morning Copilot Briefing + 30s TTS | `P5-4`, `P7-3` | `GET /api/v1/intelligence/briefing`, UI card, Sarvam TTS, `copilot_recommendations` acceptance |
| **PROC-01** | Supplier management & reliability scoring | `P6-1` | `suppliers`, `supplier_products`, C7 EWMA (`lambda=0.25`) reliability rules |
| **PROC-02** | Constraint-aware Smart Buy optimizer | `P6-2`, `P6-3`, `P6-6` | Two-pass greedy oracle + X6 MILP/CP-SAT spike + Smart Buy PWA modal |
| **PROC-03** | Human-approved PO & WhatsApp/ONDC | `P6-4`, `P6-5` | `OWNER` approval + idempotency, `wa.me` deep link (X7), ONDC Beckn stub |

### 1B. Roadmap Tasks (`0.1` .. `7.2`)

| Roadmap Task | Mapped Plan Task(s) | Status / Disposition |
| :--- | :--- | :--- |
| `0.1` Prod DB Fail-Fast & Migration Baseline | `P0B-1`, `P0B-2`, `P0A-6` | Expanded with Twilio config fix & FK alignment |
| `0.2` Idempotency Middleware & Row-Level Locking | `P0B-4`, `P0B-5` | Expanded with sorted `product_id` locks & atomic IST invoice seq |
| `0.3` Strict `Decimal` & Persistent Draft State | `P0B-3`, `P0B-6`, `P0B-9` | Expanded to `chat_cart_engine`, `cart_session`, `draft_bills.updated_at` (C8) |
| `0.4` Multi-Tenant `store_id` Guard & RBAC | `P0B-7`, `P0B-8` | Expanded with `customer_id` IDOR fix, REST RBAC alignment, RLS (X3) |
| `1.1` Numeral/Unit Normalizer & 3-Tier Router | `P0A-1..3`, `P1-1`, `P1-2`, `P1-3` | Expanded with model config hygiene (C10), golden eval (X2), circuit breaker |
| `1.2` Context Product Matching & Synonym Promo | `P1-4`, `P1-5`, `P1-7` | Expanded with `uq_synonym_store_term_product`, `>=2` rule, X1 STT A/B |
| `1.3` Behavioural Credit Risk Warning | `P1-6`, `P1-7` | Expanded to fix `alerts.py` real aging calculation |
| `2.1` *"Maal Aaya"* Stock-In & Margin Guard | `P2-1`, `P2-2`, `P2-5` | Expanded with X4 bill-photo OCR spike & full ledger audit |
| `2.2` *"Nahi Tha"* Lost-Sale Capture | `P2-3`, `P2-4` | Expanded with adoption instrumentation |
| `3.1` SQL Brain Hardening & Numeric Gate | `P3-1` | Expanded with `Tuple` fix, `sarthi_brain_ro`, `None`/label fixes |
| `3.2` Daily Business State Engine | `P3-2`, `P3-3`, `P3-4`, `P3-5` | Expanded with canonical `data_maturity` (C6), advisory locks, reconciliation |
| `4.1` Censored Velocity & Stockout Predictor | `P4-1`, `P4-2`, `P4-3` | Expanded with TSB/SBA (X5) & P95 outlier clamping |
| `4.2` Closed-Loop Forecast Accuracy Telemetry | `P4-4`, `P4-5` | Modified per C9: `MAE/WAPE/MASE` primary, `ape_percent` when `actual > 0` |
| `5.1` Smart Reorder & Dead-Stock Cash Reallocation | `P5-1`, `P5-2`, `P5-3`, `P5-5` | Expanded with explicit bands (C5) & cold-start gating |
| `5.2` Morning Copilot Briefing & 30s Voice | `P5-4` | Added `copilot_recommendations` acceptance table |
| `6.1` Supplier Management & Reliability Scoring | `P6-1` | Specified per-metric EWMA rules (C7) |
| `6.2` Constraint-Aware Smart Buy Optimizer | `P6-2`, `P6-3`, `P6-6` | Added X6 MILP/CP-SAT benchmark against greedy oracle |
| `6.3` Human-Approved PO & Dispatch Rails | `P6-4`, `P6-5` | Specified `wa.me` zero-cost link + ONDC interface stub |
| `7.1` Closed-Loop PO Receiving | `P7-1`, `P7-2`, `P7-3`, `P7-4` | Added accuracy calibration API, acceptance analytics, Master Loop E2E |
| `7.2` Offline PWA Catalog Cache & Queue | `P8-1`, `P8-2` (+ `P8-3..6`) | Expanded with SW precaching fix, load/soak, backup drill, unit cost model |

---

## 2. Rule Enforcement Matrix (`R-1` .. `R-9`)

| Rule | Description | Enforcing Automated Tests |
| :--- | :--- | :--- |
| **R-1** | Deterministic Financial Wall (`Decimal` `NUMERIC(12,2)/(12,3)`, zero `float`, no LLM math) | `tests/unit/test_decimal_precision.py`, `tests/unit/test_normalizer.py`, `tests/unit/test_forecast_censored.py`, `tests/unit/test_decision_reorder.py`, `tests/unit/test_smart_buy_optimizer.py`, `tests/brain/test_brain_security_and_verification.py` |
| **R-2** | Human in the Loop (no AI auto-confirm/mutate/PO approve; `OWNER` role on PO) | `tests/integration/test_maal_aaya_margin_guard.py`, `tests/unit/test_bill_ocr_mock.py`, `tests/integration/test_po_approval_workflow.py`, `tests/test_write_tools_confirm.py`, `tests/test_role_enforcement.py` |
| **R-3** | When Unsure, Ask (confidence gates, disambiguation, no silent SKU/price guesses) | `tests/unit/test_product_matching_cascade.py`, `tests/test_disambiguation.py`, `tests/test_voice_pipeline.py`, `tests/test_voice_golden_smoke.py` |
| **R-4** | Explainability (deterministic `"why"` traceable to exact inputs) | `tests/unit/test_decision_engine_xai.py`, `tests/integration/test_morning_briefing.py`, `tests/unit/test_smart_buy_optimizer.py` |
| **R-5** | Data Maturity (cold-start factual-only, backtest-gated advanced models) | `tests/unit/test_data_maturity.py`, `tests/unit/test_decision_cold_start.py`, `tests/unit/test_backtest_harness.py`, `tests/unit/test_intermittent_tsb_sba.py` |
| **R-6** | Tenant Isolation (`store_id` from server auth only; cross-store & RLS checks) | `tests/integration/test_tenant_isolation.py`, `tests/integration/test_postgres_rls.py`, `tests/brain/test_executor.py`, `tests/integration/test_lost_sale_capture.py`, `tests/integration/test_recommendation_acceptance.py` |
| **R-7** | Idempotency & Atomicity (`X-Idempotency-Key`, sorted row locks, append-only ledgers) | `tests/integration/test_idempotency.py`, `tests/integration/test_concurrency_locking.py`, `tests/integration/test_ledger_reconciliation.py`, `tests/e2e/test_closed_loop_procurement.py`, `tests/integration/test_offline_replay.py` |
| **R-8** | Scope Discipline (no autonomous spend, ONDC stub-only, no DL/K8s/LangGraph) | `tests/unit/test_dispatch_adapters.py`, `tests/integration/test_po_approval_workflow.py`, `docs/sarthi-plan/01_decisions.md` |
| **R-9** | Graceful Degradation (timeouts, circuit breakers, fallbacks, mocked-down tests) | `tests/unit/test_llm_fallback.py`, `tests/unit/test_stt_sarvam_mock.py`, `tests/unit/test_bill_ocr_mock.py`, `tests/test_sarvam_tts.py`, `tests/brain/test_brain_security_and_verification.py`, `tests/integration/test_morning_briefing.py` |

---

## 3. New & Changed Endpoint Contract Matrix (All `/api/v1/*`)

| Method & Path | Phase | Role | Tenant Scoping | Idempotency | Primary Test |
| :--- | :---: | :--- | :--- | :--- | :--- |
| `POST /api/v1/billing/confirm` *(upd)* | P0B | `owner`, `helper` | `g.current_store_id` + `Customer.store_id` | `X-Idempotency-Key` req | `test_idempotency.py`, `test_tenant_isolation.py` |
| `POST /api/v1/payments` *(upd)* | P0B | `owner`, `helper` | `g.current_store_id` + `Customer.store_id` | `X-Idempotency-Key` req | `test_idempotency.py` |
| `GET /api/v1/sales/history` *(upd)* | P0B | `owner` | `g.current_store_id` | N/A | `test_tenant_isolation.py` |
| `GET /api/v1/customers/<id>/khata` *(upd)* | P0B | `owner` | `g.current_store_id` | N/A | `test_tenant_isolation.py` |
| `POST /api/v1/voice/process_bill` *(upd)* | P1 | `owner`, `helper` | `g.current_store_id` | Optional draft key | `test_llm_fallback.py`, `test_khata_credit_warning.py` |
| `GET /api/v1/alerts` *(upd)* | P1 | `owner` (udhaar) / `helper` (low stock) | `g.current_store_id` | N/A | `test_khata_credit_warning.py` |
| `POST /api/v1/inventory/stock-in` *(new)* | P2 | `owner` | `g.current_store_id` | `X-Idempotency-Key` req | `test_maal_aaya_margin_guard.py` |
| `POST /api/v1/inventory/stock-in/ocr-draft` *(cond)* | P2 | `owner` | `g.current_store_id` | N/A (read-only draft) | `test_bill_ocr_mock.py` |
| `POST /api/v1/inventory/lost-sale` *(new)* | P2 | `owner`, `helper` | `g.current_store_id` | Optional | `test_lost_sale_capture.py` |
| `GET /api/v1/inventory/adoption-metrics` *(new)* | P2 | `owner` | `g.current_store_id` | N/A | `test_adoption_metrics.py` |
| `POST /api/v1/brain/sql/ask` *(upd)* | P3 | `owner` | `g.current_store_id` + RLS + `sarthi_brain_ro` | N/A | `test_brain_security_and_verification.py` |
| `GET /api/v1/intelligence/data-maturity` *(new)* | P3 | `owner` | `g.current_store_id` | N/A | `test_data_maturity.py` |
| `POST /api/v1/intelligence/state/refresh` *(new)* | P3 | `owner` | `g.current_store_id` | `X-Idempotency-Key` req | `test_state_engine.py` |
| `GET /api/v1/intelligence/forecasts` *(new)* | P4 | `owner` | `g.current_store_id` | N/A | `test_forecast_api.py` |
| `GET /api/v1/intelligence/briefing` *(new)* | P5 | `owner` | `g.current_store_id` | N/A | `test_morning_briefing.py` |
| `GET|POST /api/v1/procurement/suppliers` *(new)* | P6 | `owner` | `g.current_store_id` | Optional | `test_supplier_reliability.py` |
| `POST /api/v1/procurement/suppliers/<id>/products` *(new)* | P6 | `owner` | `g.current_store_id` | Optional | `test_supplier_reliability.py` |
| `POST /api/v1/procurement/smart-buy` *(new)* | P6 | `owner` | `g.current_store_id` | N/A (compute plan) | `test_smart_buy_optimizer.py` |
| `POST /api/v1/procurement/orders` *(new)* | P6 | `owner` | `g.current_store_id` | `X-Idempotency-Key` req | `test_po_approval_workflow.py` |
| `POST /api/v1/procurement/orders/<id>/approve` *(new)* | P6 | `owner` | `g.current_store_id` | `X-Idempotency-Key` req | `test_po_approval_workflow.py` |
| `POST /api/v1/procurement/orders/<id>/mark-dispatched` *(new)* | P6 | `owner` | `g.current_store_id` | `X-Idempotency-Key` req | `test_po_approval_workflow.py` |
| `POST /api/v1/procurement/orders/<id>/receive` *(new)* | P7 | `owner` | `g.current_store_id` | `X-Idempotency-Key` req | `test_closed_loop_procurement.py` |
| `GET /api/v1/intelligence/accuracy` *(new)* | P7 | `owner` | `g.current_store_id` | N/A | `test_accuracy_calibration.py` |
| `POST /api/v1/intelligence/recommendations/<id>/action` *(new)* | P7 | `owner` | `g.current_store_id` | Optional | `test_recommendation_acceptance.py` |
| `GET /api/v1/health/metrics` *(new)* | P8 | `owner` | `g.current_store_id` | N/A | `test_pii_redaction.py` / health suite |

---

## 4. Alembic Migration Plan Table

| Revision | Phase | Tables / Columns Changed | Upgrade Verification | Downgrade Verification |
| :--- | :---: | :--- | :--- | :--- |
| `001_baseline_and_hardening` | P0B | Baseline all 23 existing tables + `product_synonyms` missing cols + `NUMERIC(12,2)/(12,3)` + `idempotency_keys` + `draft_bills.disambiguation_state/updated_at` + `stores.daily_invoice_seq/date` | Empty PG & SQLite `upgrade` + `alembic check` | Drops added tables/cols, reverts `NUMERIC(12,*)` -> `(10,*)` |
| `002_rls_policies` | P0B | Postgres RLS `ENABLE` & `FORCE` on core tenant tables (`app.current_store_id`) | PG policy query test (`test_postgres_rls.py`) | `DROP POLICY` & `DISABLE ROW LEVEL SECURITY` (no-op on SQLite) |
| `003_synonym_uniqueness_and_khata_idx` | P1 | Deduplicate & add `uq_synonym_store_term_product`; add `ix_khata_store_customer_created` | `upgrade` succeeds with existing duplicate synonyms | Drops constraint & index cleanly |
| `004_data_health_tables` | P2 | Create `lost_sales`, `margin_alerts`; add `unit_cost_price` to `inventory_movements` & cost fields to `price_change_log` | `upgrade` & FK integrity verified | Drops `margin_alerts`, `lost_sales`, and added columns |
| `005_state_engine` | P3 | Create `daily_sku_states` with `uq_daily_sku_state (store_id, product_id, snapshot_date)` | `upgrade` + unique constraint verified | Drops `daily_sku_states` |
| `006_forecast_logs` | P4 | Add velocity/stockout cols on `daily_sku_states`; create `demand_forecast_logs` | `upgrade` + index verified | Drops `demand_forecast_logs` and added cols |
| `007_decision_recommendations` | P5 | Create `copilot_recommendations` | `upgrade` + index verified | Drops `copilot_recommendations` |
| `008_procurement_tables` | P6 | Create `suppliers`, `supplier_products`, `purchase_orders`, `purchase_order_items` | `upgrade` + all FKs/unique constraints verified | Drops 4 procurement tables in reverse FK order |

---

## 5. Plan Quality Self-Check Report

| Check | Result | Evidence |
| :--- | :---: | :--- |
| Zero forward phase dependencies | **PASS** | Adjacency list in `02_master_plan.md` §3 strictly topological (`P0A < P0B < ... < P8`); `forecast_engine` (P4) after `lost_sale` (P2) & `state_engine` (P3); `smart_buy` (P6) after `decision` (P5) & `supplier` (P6-1). |
| Every task has acceptance criteria and tests | **PASS** | Every task table row in `phase_00A`..`phase_08` defines explicit `Tests Required` and `Acceptance Criteria`. |
| Every migration has a downgrade note | **PASS** | Revisions `001`..`008` each document upgrade and downgrade behaviour in Phase §4 and Section 4 above. |
| No float in any financial or quantity design | **PASS** | `P0B-3` eliminates existing Python `float`; all new schemas use `Numeric(12,2)/(12,3)` and `Decimal`; X6 converts paise to integers only inside solver with `Decimal` post-check. |
| No LLM computes an authoritative number | **PASS** | `Decimal` Python/SQL computes all totals, stockouts, velocities, reorders, and budgets; Brain uses deterministic Python summarizer + `verify_numbers_in_summary()`. |
| Every external dependency has a fallback & down-test | **PASS** | STT -> Web Speech (`test_stt_sarvam_mock.py`), TTS -> native speechSynthesis (`test_sarvam_tts.py`), Gemini/Claude -> `local_intent_parser.py` (`test_llm_fallback.py`), OCR -> manual draft (`test_bill_ocr_mock.py`), Twilio -> `wa.me` / receipt link. |
| Every estimate is a range (Low / Likely / High) | **PASS** | All task and phase estimates expressed as `Low / Likely / High` ideal-days calibrated to 4 part-time student devs (`~7` id/wk). |

