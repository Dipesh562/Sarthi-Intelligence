# VYAPAR SAARTHI: IMPLEMENTATION ROADMAP AND EXECUTION PLAN
**Actionable Engineering Execution Guide for Antigravity & Coding Agents**  
*Master Implementation Blueprint — Single Source of Truth*

---

## 1. CURRENT IMPLEMENTATION STATUS

Every feature in the repository has been audited and categorized into four strict states. Coding agents must never assume a `[PLANNED]` feature already exists in the codebase.

| Module / Capability | Status | Existing Files / Location | Key Gaps to Close |
| :--- | :--- | :--- | :--- |
| **Voice Recording & Wake Word** | **[IMPLEMENTED & VERIFIED]** | `static/js/chotu.js`, `wake_aliases.json`, `stt_client.py`, `sarvam_tts_client.py` | Add strict client/server timeouts, numeral/unit normalizer, and clean Web Speech fallback on API failure. |
| **Product Matching & Synonyms** | **[IMPLEMENTED & VERIFIED]** | `product_matching.py`, `chat_fast_matcher.py`, `product_synonym.py` | Add Stage 4 category/velocity context ranking and automatic synonym promotion rule. |
| **Conversational Cart & Disambiguation** | **[PARTIALLY IMPLEMENTED]** | `chat_cart_engine.py`, `chat_disambiguation.py`, `draft_bill.py`, `draft_bill_undo_log.py` | Remove process-local memory dicts; persist all disambiguation and multi-turn cart state in PostgreSQL `draft_bills`. |
| **Two-Stage Billing Engine** | **[PARTIALLY IMPLEMENTED]** | `billing_engine.py`, `draft_bill.py` | Enforce strict `Decimal` math (eliminate `float`), add `SELECT FOR UPDATE` row locking, and enforce `X-Idempotency-Key`. |
| **Inventory & Price Logs** | **[IMPLEMENTED & VERIFIED]** | `inventory.py`, `inventory_engine.py`, `inventory_movement.py`, `price_change_log.py` | Add structured *"Maal Aaya"* purchase cost workflow, Margin Compression Alert, and *"Nahi Tha"* lost-sale logging. |
| **Customer & Khata Ledger** | **[IMPLEMENTED & VERIFIED]** | `khata.py`, `khata_engine.py` | Add immutable ledger balance verification and behavioural overdue credit risk warnings during draft billing. |
| **Grounded SQL Brain (`app/brain/`)** | **[PARTIALLY IMPLEMENTED]** | `app/brain/generator.py`, `validator.py`, `executor.py`, `summarizer.py` | Enforce strict `store_id` AST/parameter injection, read-only transaction timeout, and numeric hallucination verification gate. |
| **Business State Engine** | **[PLANNED]** | *To be created:* `app/models/business_state.py`, `app/services/state_engine.py` | Create `daily_sku_states` table, SQL aggregation pipeline, and store data-completeness scoring. |
| **Demand & Stockout Prediction** | **[PLANNED]** | *To be created:* `app/services/forecast_engine.py`, `app/models/forecast_log.py` | Implement censored-demand velocity ($V$), days-until-stockout, tiered models, and forecast accuracy telemetry (`MAE`/`MAPE`). |
| **Decision Engine & Copilot** | **[PLANNED]** | *To be created:* `app/services/decision_engine.py` | Implement smart reorder calculation, dead-stock cash reallocation (*"Don't Buy"*), XAI templates, and 30s morning voice briefing. |
| **Smart Buy & Procurement** | **[PLANNED]** | *To be created:* `app/models/procurement.py`, `app/services/smart_buy_engine.py`, `supplier_engine.py` | Build `suppliers` & `purchase_orders` schema, budget-constrained knapsack optimizer, supplier reliability scoring, human approval gate, and WhatsApp/ONDC export. |

---

## 2. REMAINING FEATURE INVENTORY

To reach the complete six-layer vision (`OPERATE` $\rightarrow$ `UNDERSTAND` $\rightarrow$ `PREDICT` $\rightarrow$ `DECIDE` $\rightarrow$ `PROCURE` $\rightarrow$ `LEARN`), the following $18$ concrete engineering deliverables remain:
1. **INFRA-01:** Production database fail-fast guard & Alembic migration baseline.
2. **INFRA-02:** Database-backed Idempotency Middleware (`idempotency_keys` table).
3. **INFRA-03:** Strict `Decimal` conversion across all monetary and quantity fields + row-level locking in `billing_engine.py`.
4. **INFRA-04:** Persistent multi-worker conversational state in `draft_bills` (eliminating in-memory cart/disambiguation state).
5. **INFRA-05:** Multi-tenant `store_id` authorization middleware & RBAC (`OWNER` vs `HELPER`) enforcement.
6. **VOICE-01:** Hinglish/Marathi numeral & fractional unit normalizer + 3-tier LLM/local regex fallback router.
7. **VOICE-02:** Context-weighted product matching upgrade + automated synonym promotion.
8. **DATA-01:** *"Maal Aaya"* Voice/Form Stock-Inwarding service with Wholesale Cost Tracking & Automated Margin Guard.
9. **DATA-02:** *"Nahi Tha"* Voice/One-Tap Lost-Sale Capture (`lost_sales` table & service).
10. **BRAIN-01:** SQL Brain Hardening (mandatory tenant scoping, read-only timeout, post-generation numeric verification gate).
11. **STATE-01:** Daily Business State Engine (`daily_sku_states` table, scheduled CLI job, Data Completeness Score).
12. **PRED-01:** Censored-Demand Velocity & Stockout Prediction Engine (`forecast_engine.py`).
13. **PRED-02:** Closed-Loop Forecast Accuracy Tracker (`demand_forecast_logs` table, `MAE`/`MAPE` evaluation job).
14. **DECIDE-01:** Smart Reorder & Dead-Stock Cash Reallocation Engine (`decision_engine.py`) with deterministic XAI templates.
15. **DECIDE-02:** Proactive Morning Copilot Briefing API, UI Card, and 30-second Sarvam TTS audio summary.
16. **PROC-01:** Supplier Management & Dynamic Supplier Reliability Scoring Engine (`supplier_engine.py`).
17. **PROC-02:** Constraint-Aware **Smart Buy** Budget Optimizer (`smart_buy_engine.py`).
18. **PROC-03:** Human-Approved Purchase Order Workflow, WhatsApp Deep-Link/API Dispatcher, and ONDC Adapter Stub.

---

## 3. CRITICAL BUGS AND INFRASTRUCTURE RISKS

Before building new AI or procurement layers, Phase 0 must resolve these verified architectural risks:
1. **Silent SQLite Fallback Risk:** If `DATABASE_URL` is missing or malformed in production, falling back to `sqlite:///...` causes silent data loss on container restart.
2. **In-Memory Session State Under Multi-Worker Gunicorn:** Storing pending disambiguation candidates or temporary cart context in Python module-level dictionaries causes state loss when subsequent HTTP requests hit a different worker process.
3. **Duplicate Transaction Mutation on Network Retry:** Tapping "Confirm Bill" twice on a slow mobile connection can deduct stock and add Khata debt twice without idempotency protection.
4. **Floating-Point Rounding Artifacts:** Using `float` for item prices and fractional weights (e.g., $0.25\text{ kg} \times \text{INR } 43.50$) introduces binary floating-point drift (`10.875000000000002`).
5. **Unverified LLM Numeric Outputs in `app/brain/summarizer.py`:** Without a deterministic numeric assertion check, an LLM summarizing SQL rows can transpose digits or hallucinate totals.

---

## 4. MISSING ARCHITECTURAL COMPONENTS

The following files and modules do not yet exist and must be created cleanly within the existing Flask structure:
* `app/middleware/idempotency.py` — Request deduplication middleware.
* `app/middleware/tenant_auth.py` — Server-side `store_id` and role injection decorator.
* `app/services/normalizer.py` — Deterministic Hindi/Marathi/Hinglish numeral and unit converter.
* `app/services/local_intent_parser.py` — Zero-dependency offline regex fallback parser for billing and queries.
* `app/services/stock_in_service.py` — *"Maal Aaya"* inwarding + Margin Guard logic.
* `app/services/lost_sale_service.py` — *"Nahi Tha"* unfulfilled demand logging.
* `app/models/intelligence.py` — SQLAlchemy models for `LostSale`, `DailySKUState`, `DemandForecastLog`.
* `app/services/state_engine.py` — Daily state vector builder & store data completeness calculator.
* `app/services/forecast_engine.py` — Censored velocity, days-to-stockout, and accuracy evaluator.
* `app/services/decision_engine.py` — Reorder math, dead-stock cash reallocator, XAI generator, and Morning Briefing builder.
* `app/models/procurement.py` — SQLAlchemy models for `Supplier`, `SupplierProduct`, `PurchaseOrder`, `PurchaseOrderItem`.
* `app/services/supplier_engine.py` — Supplier CRUD, comparison, and event-driven reliability scoring.
* `app/services/smart_buy_engine.py` — Budget-constrained priority-knapsack basket optimizer.
* `app/services/dispatch_adapters.py` — WhatsApp order formatter and ONDC Beckn payload stub.

---

## 5. DEPENDENCIES BETWEEN FEATURES

```
[Phase 0: DB Hardening, Decimal Math, Idempotency, Tenant Isolation]
                            |
                            v
[Phase 1: Persistent Voice Cart, Normalizer, Local Fallback, Khata Risk Guard]
                            |
                            v
[Phase 2: Data Health Foundation ("Maal Aaya" Stock-In + "Nahi Tha" Lost Sales)]
                            |
                            v
[Phase 3: Grounded SQL Brain Hardening + Daily Business State Engine (S_t)]
                            |
                            v
[Phase 4: Demand Velocity (Censored V), Stockout Predictor & Accuracy Telemetry]
                            |
                            v
[Phase 5: Decision Engine (Smart Reorder, Dead-Money Reallocation, XAI, Briefing)]
                            |
                            v
[Phase 6: Supplier Engine + Smart Buy Budget Optimizer + Approved PO Dispatch]
                            |
                            v
[Phase 7 & 8: Closed-Loop Learning Calibration, Offline PWA Queue & E2E Hardening]
```

**Strict Ordering Rule:** Do not implement `forecast_engine.py` (Phase 4) before `lost_sale_service.py` (Phase 2) and `state_engine.py` (Phase 3) are in place. Do not implement `smart_buy_engine.py` (Phase 6) before `decision_engine.py` (Phase 5) and `supplier_engine.py` (Phase 6) exist.

---

## 6. PRIORITIZED IMPLEMENTATION PHASES

* **Phase 0:** Existing System Audit & Production Hardening (DB, Decimal, Idempotency, Multi-Tenancy, Persistent Draft State).
* **Phase 1:** Complete Core Operations & Resilient Voice Workflows (Normalizer, 3-Tier Fallback, Context Matching, Khata Credit Warning).
* **Phase 2:** Reliable Business Data Foundation (*"Maal Aaya"* Stock-Inwarding, Margin Guard, *"Nahi Tha"* Lost-Sale Capture).
* **Phase 3:** Business Intelligence Foundation & State Engine (SQL Brain Verification Gate, `daily_sku_states` Snapshot Pipeline).
* **Phase 4:** Demand Prediction & Stock Intelligence (Censored Moving Average Velocity, Stockout Prediction, Forecast Telemetry).
* **Phase 5:** Decision Engine & Proactive Copilot (Smart Reorder, Dead-Stock Cash Reallocation, XAI Templates, 30s Morning Voice Briefing).
* **Phase 6:** Smart Buy & Procurement Engine (Suppliers, Reliability Scoring, Budget-Constrained Basket Optimizer, Human-Approved POs).
* **Phase 7:** Closed-Loop Learning & Omnichannel Polish (PO Receiving $\rightarrow$ Reliability/Inventory Loop, Forecast Error Calibration).
* **Phase 8:** Integrations, Offline PWA Resilience & Production Readiness (WhatsApp/ONDC Hooks, IndexedDB Queue, Full Test Suite).

---

## 7. DETAILED TASK BREAKDOWN FOR EACH PHASE

### PHASE 0: Existing System Audit & Production Hardening

#### Task 0.1 — Production Database Fail-Fast & Migration Baseline
* **Objective:** Prevent silent fallback to SQLite in production and establish clean Alembic migrations.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:** Update `config.py` / `app/__init__.py` to raise `RuntimeError` if `FLASK_ENV == 'production'` and `DATABASE_URL` is missing or starts with `sqlite`. Initialize/verify Alembic migration script tree.
* **Implementation Approach:** Add `validate_production_config(app)` hook at startup; configure `pool_pre_ping=True` on SQLAlchemy engine.
* **Dependencies:** None.
* **Files/Modules Affected:** `config.py`, `app/__init__.py`, `migrations/`.
* **Tests Required:** `tests/unit/test_config.py` verifying startup crash when `FLASK_ENV=production` and `DATABASE_URL` is unset.
* **Acceptance Criteria:** App boots cleanly with PostgreSQL in prod mode and fails immediately with descriptive error if DB URI is invalid.

#### Task 0.2 — Database-Backed Idempotency Middleware & Row-Level Locking
* **Objective:** Guarantee that duplicate network requests cannot create duplicate bills, double-deduct inventory, or double-charge Khata.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:** Create `IdempotencyKey` model and `@require_idempotency_key` decorator for mutating POST endpoints (`/api/billing/confirm`, `/api/inventory/stock-in`, `/api/khata/payment`, `/api/procurement/orders/<id>/approve`). Add `with_for_update()` sorted by `product_id` in `billing_engine.py`.
* **Implementation Approach:** Hash request payload + `store_id` + `idempotency_key`. If key exists and matches hash, return stored response; if key exists with different hash, return `409 Conflict`.
* **Dependencies:** Task 0.1.
* **Files/Modules Affected:** `app/models/idempotency.py`, `app/middleware/idempotency.py`, `app/services/billing_engine.py`.
* **Tests Required:** `tests/integration/test_idempotency.py` firing $5$ identical confirmation requests and asserting stock decrements once.
* **Acceptance Criteria:** Zero duplicate transactions under concurrent retry simulation.

#### Task 0.3 — Strict `Decimal` Enforcement & Persistent Draft State
* **Objective:** Replace all `float` currency/quantity arithmetic with `Decimal` and move all conversational cart/disambiguation state into PostgreSQL `draft_bills`.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:** Add `disambiguation_state` (`JSONB` / `Text` JSON) column to `draft_bills`. Refactor `chat_cart_engine.py` and `chat_disambiguation.py` to load and save state exclusively via `DraftBill` rows. Convert price/qty math in `billing_engine.py`, `inventory_engine.py`, and `khata_engine.py` to `Decimal`.
* **Implementation Approach:** Create helper `to_money(val) -> Decimal` (`0.01` quantize) and `to_qty(val) -> Decimal` (`0.001` quantize).
* **Dependencies:** Task 0.1.
* **Files/Modules Affected:** `app/models/draft_bill.py`, `app/services/chat_cart_engine.py`, `app/services/chat_disambiguation.py`, `app/services/billing_engine.py`.
* **Tests Required:** `tests/integration/test_multiworker_cart.py` and `tests/unit/test_decimal_precision.py`.
* **Acceptance Criteria:** Zero `float` usage in financial paths; cart and disambiguation survive worker restarts between conversational turns.

#### Task 0.4 — Multi-Tenant `store_id` Guard & RBAC Decorator
* **Objective:** Enforce strict tenant isolation and role checks across all routes.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:** Create `@tenant_required(roles=['OWNER', 'HELPER'])` decorator in `app/middleware/tenant_auth.py` that binds `g.current_store_id` and `g.current_user_role` from session/JWT and rejects any cross-store access.
* **Dependencies:** Task 0.1.
* **Files/Modules Affected:** `app/middleware/tenant_auth.py`, all route blueprints.
* **Tests Required:** `tests/integration/test_tenant_isolation.py`.
* **Acceptance Criteria:** $100\%$ of endpoints ignore client-supplied `store_id` parameters and use `g.current_store_id`.

---

### PHASE 1: Complete Core Operations & Resilient Voice Workflows

#### Task 1.1 — Multilingual Numeral & Unit Normalizer + 3-Tier Intent Router
* **Objective:** Normalize Hindi/Marathi/Hinglish numbers and fractional units deterministically and guarantee voice/chat parsing works even if cloud LLMs fail.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:** Create `app/services/normalizer.py` mapping Devanagari digits (`०-९`), spoken Hindi/Marathi number words (*"ek"*, *"don"*, *"teen"*, *"paav"* $\rightarrow 0.25$, *"ardha"* $\rightarrow 0.5$, *"savva"* $\rightarrow 1.25$, *"dedh"* $\rightarrow 1.5$, *"dhai"* $\rightarrow 2.5$), and unit aliases (*"pudi"*, *"pkt"*, *"kilo"*, *"liter"*). Create `app/services/local_intent_parser.py` as Tier-3 fallback behind Gemini and Claude.
* **Dependencies:** Phase 0.
* **Files/Modules Affected:** `app/services/normalizer.py`, `app/services/local_intent_parser.py`, `app/services/chat_cart_engine.py`.
* **Tests Required:** `tests/unit/test_normalizer.py` and `tests/unit/test_llm_fallback.py`.
* **Acceptance Criteria:** Utterances like *"ardha kilo chini aur dedh liter Fortune tel"* parse accurately even when Gemini and Claude APIs are mocked as offline ($503$).

#### Task 1.2 — Context-Weighted Product Matching & Synonym Auto-Promotion
* **Objective:** Upgrade `product_matching.py` with sales-velocity context re-ranking and automatic merchant vocabulary promotion.
* **Current Status:** `[IMPLEMENTED & VERIFIED]` *(Base matcher built; context ranking planned)*
* **Required Changes:** Add Stage 4 context scoring in `product_matching.py` and update `product_synonym.py` so confirming a disambiguated nickname twice promotes it to an active store synonym.
* **Dependencies:** Task 1.1.
* **Files/Modules Affected:** `app/services/product_matching.py`, `app/models/product_synonym.py`, `app/services/chat_disambiguation.py`.
* **Tests Required:** `tests/unit/test_product_matching_cascade.py`.
* **Acceptance Criteria:** Repeatedly resolving *"lal packet"* to *Knorr Tomato Soup* auto-matches on the 3rd attempt via Stage 2 Synonym lookup.

#### Task 1.3 — Behavioural Credit Risk Warning in Khata Engine
* **Objective:** Warn the merchant at the counter when creating a draft credit bill for a customer with overdue Udhaar.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Add `get_customer_credit_warning(store_id, customer_id)` in `khata_engine.py` computing current balance, days since oldest unpaid debit, and average repayment delay. Attach warning banner to `DraftBill` response.
* **Dependencies:** Task 0.3.
* **Files/Modules Affected:** `app/services/khata_engine.py`, `app/services/chat_cart_engine.py`.
* **Tests Required:** `tests/unit/test_khata_credit_warning.py`.
* **Acceptance Criteria:** Assigning a draft bill to a customer with balance $> \text{INR } 500$ overdue $> 14\text{ days}$ returns a structured `credit_warning` payload.

---

### PHASE 2: Reliable Business Data Foundation ("Maal Aaya" & "Nahi Tha")

#### Task 2.1 — "Maal Aaya" Stock-Inwarding & Automated Margin Guard
* **Objective:** Enable voice and form-based stock receiving that updates stock, records wholesale purchase cost, links the supplier, and alerts on margin compression.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:** Create `app/services/stock_in_service.py` and endpoint `POST /api/inventory/stock-in`. When `unit_cost_price` is provided, compare against previous `Product.cost_price` and current `Product.selling_price`. If gross margin percentage drops by $\ge 2.0\%$, generate a `MarginAlert` in `alerts.py` and suggest a revised retail price.
* **Dependencies:** Phase 0, Phase 1.
* **Files/Modules Affected:** `app/services/stock_in_service.py`, `app/services/inventory_engine.py`, `app/models/price_change_log.py`, `app/services/chat_write_tools.py`.
* **Tests Required:** `tests/integration/test_maal_aaya_margin_guard.py`.
* **Acceptance Criteria:** Speaking *"24 Fortune tel aaya, rate 135"* creates a confirmable stock-in draft, increments stock by $24$, logs the cost change, and returns a margin drop warning if retail price remained unchanged.

#### Task 2.2 — "Nahi Tha" Voice & One-Tap Lost-Sale Capture
* **Objective:** Capture unfulfilled customer demand during stockouts so demand velocity calculations are not blinded by zero-stock periods.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Create `LostSale` model in `app/models/intelligence.py`, `app/services/lost_sale_service.py`, voice intent `LOG_LOST_SALE` (*"Customer ne X maanga, nahi tha"*), and endpoint `POST /api/inventory/lost-sale`.
* **Dependencies:** Phase 1.
* **Files/Modules Affected:** `app/models/intelligence.py`, `app/services/lost_sale_service.py`, `app/services/chat_write_tools.py`.
* **Tests Required:** `tests/integration/test_lost_sale_capture.py`.
* **Acceptance Criteria:** Logging a lost sale records `store_id`, `product_id` (if matched), `requested_qty`, and `estimated_lost_revenue` (`requested_qty * selling_price`).

---

### PHASE 3: Business Intelligence Foundation & State Engine

#### Task 3.1 — Grounded SQL Brain Hardening & Numeric Verification Gate
* **Objective:** Guarantee zero cross-tenant leakage and zero hallucinated numbers in natural-language business queries.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:**
  * In `app/brain/validator.py`: Enforce read-only `SELECT` AST validation and require `:store_id` parameter binding.
  * In `app/brain/executor.py`: Execute inside `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout = '3000ms'`.
  * In `app/brain/summarizer.py`: Implement `verify_numbers_in_summary(summary_text, sql_rows)`. If any number in `summary_text` is not derived from `sql_rows`, fall back to deterministic row formatting.
* **Dependencies:** Phase 0.
* **Files/Modules Affected:** `app/brain/validator.py`, `app/brain/executor.py`, `app/brain/summarizer.py`.
* **Tests Required:** `tests/unit/test_brain_security_and_verification.py`.
* **Acceptance Criteria:** Any query attempting DML/DDL or missing `store_id` is blocked; any mocked LLM summary containing an invented number (`47` when DB returned `42`) is automatically replaced by verified deterministic output.

#### Task 3.2 — Daily Business State Engine (`state_engine.py`)
* **Objective:** Materialize daily store and SKU state snapshots (`daily_sku_states`) and compute store Data Completeness Scores ($\text{DCS}$).
* **Current Status:** `[PLANNED]`
* **Required Changes:** Create `DailySKUState` model in `app/models/intelligence.py` and `app/services/state_engine.py` with `compute_daily_state_for_store(store_id, target_date)` and Flask CLI command `flask jobs run-daily-state`.
* **Dependencies:** Phase 2.
* **Files/Modules Affected:** `app/models/intelligence.py`, `app/services/state_engine.py`, `app/cli.py`.
* **Tests Required:** `tests/integration/test_state_engine.py`.
* **Acceptance Criteria:** Running the state job populates accurate `opening_stock`, `units_sold`, `units_received`, `lost_sales_qty`, `closing_stock`, and `was_out_of_stock` per SKU.

---

### PHASE 4: Demand Prediction & Stock Intelligence

#### Task 4.1 — Censored-Demand Velocity & Stockout Predictor (`forecast_engine.py`)
* **Objective:** Calculate true daily demand velocity ($V_i$) corrected for stockout days and lost sales, and predict days remaining until stockout.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Create `app/services/forecast_engine.py` implementing Tier 0 (Cold start), Tier 1 ($7\text{d}/14\text{d}$ censored moving average), and Tier 2 (Day-of-week EWMA) models, plus outlier clamping at $P_{95}$.
* **Dependencies:** Task 3.2.
* **Files/Modules Affected:** `app/services/forecast_engine.py`, `app/models/intelligence.py`.
* **Tests Required:** `tests/unit/test_forecast_engine.py` verifying that $4$ days of $10\text{ units/day}$ sales followed by $3$ days of zero stock yields $V_i = 10.0\text{ units/day}$ (not $5.71$).
* **Acceptance Criteria:** Accurate `censored_daily_velocity` and `days_until_stockout` computed for all active SKUs.

#### Task 4.2 — Closed-Loop Forecast Accuracy Telemetry (`DemandForecastLog`)
* **Objective:** Log every demand prediction and evaluate realized `MAE` and `MAPE` once the forecast horizon elapses.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Create `DemandForecastLog` table and `evaluate_past_forecasts(store_id, evaluation_date)` function in `forecast_engine.py`. Expose store forecast accuracy summary via `/api/intelligence/forecasts`.
* **Dependencies:** Task 4.1.
* **Files/Modules Affected:** `app/models/intelligence.py`, `app/services/forecast_engine.py`.
* **Tests Required:** `tests/integration/test_forecast_telemetry.py`.
* **Acceptance Criteria:** System logs predictions and computes exact `absolute_error` and `ape_percent` $7$ days later.

---

### PHASE 5: Decision Engine & Proactive Copilot

#### Task 5.1 — Smart Reorder & Dead-Stock Cash Reallocation Engine (`decision_engine.py`)
* **Objective:** Convert velocity and stockout predictions into target reorder quantities ($Q_i^{\text{order}}$), identify slow/dead stock ($>30\text{ days}$ cover), quantify trapped cash, and generate plain-language XAI explanations.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Create `app/services/decision_engine.py` implementing reorder calculation, dead-stock detection (`DaysRemaining > 30` and `TrappedCapital >= 500`), cash reallocation pairing, and multilingual XAI string templates.
* **Dependencies:** Phase 4.
* **Files/Modules Affected:** `app/services/decision_engine.py`.
* **Tests Required:** `tests/unit/test_decision_engine_xai.py`.
* **Acceptance Criteria:** Every recommendation includes a deterministic plain-language explanation containing the exact velocity, current stock, lead time, and rupee impact.

#### Task 5.2 — Morning Copilot Briefing & 30-Second Voice Summary
* **Objective:** Deliver a daily prioritized list of $3\text{--}5$ high-impact store actions with optional Sarvam TTS audio playback.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Add `generate_morning_briefing(store_id, language)` in `decision_engine.py` combining top urgent stockouts, top dead-stock cash traps to avoid ordering, and top overdue Khata accounts. Create `GET /api/intelligence/briefing` and frontend Copilot card.
* **Dependencies:** Task 5.1.
* **Files/Modules Affected:** `app/services/decision_engine.py`, `app/routes/intelligence.py`, `templates/`, `static/js/`.
* **Tests Required:** `tests/integration/test_morning_briefing.py`.
* **Acceptance Criteria:** Endpoint returns $3\text{--}5$ ranked actions and a concise $<30\text{s}$ regional language TTS script.

---

### PHASE 6: Smart Buy & Procurement Engine

#### Task 6.1 — Supplier Management & Dynamic Reliability Scoring (`supplier_engine.py`)
* **Objective:** Manage suppliers, SKU price/MOQ/lead-time mappings, and event-driven supplier reliability scores.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Create `Supplier`, `SupplierProduct`, `PurchaseOrder`, and `PurchaseOrderItem` models in `app/models/procurement.py`. Implement `app/services/supplier_engine.py` with CRUD, multi-supplier SKU comparison, and EWMA reliability score updates upon order completion.
* **Dependencies:** Phase 0.
* **Files/Modules Affected:** `app/models/procurement.py`, `app/services/supplier_engine.py`, `app/routes/procurement.py`.
* **Tests Required:** `tests/unit/test_supplier_reliability.py`.
* **Acceptance Criteria:** Late or partial deliveries deterministically lower `composite_reliability_score`; on-time full deliveries increase it.

#### Task 6.2 — Constraint-Aware Smart Buy Optimizer (`smart_buy_engine.py`)
* **Objective:** Build the signature Smart Buy engine that takes a merchant's cash budget $B$ (e.g., $\text{INR } 10,000$) and produces an optimal, MOQ-compliant, multi-supplier purchase plan.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Create `app/services/smart_buy_engine.py` implementing the Two-Pass Constrained Priority-Knapsack algorithm, dead-stock exclusion, multi-supplier effective cost evaluation (trading off price vs. lead time when stockout is imminent), and voice/API trigger (`"Mere paas ₹10,000 hai, best maal bata"`).
* **Dependencies:** Task 5.1, Task 6.1.
* **Files/Modules Affected:** `app/services/smart_buy_engine.py`, `app/routes/procurement.py`, `app/services/chat_cart_engine.py`.
* **Tests Required:** `tests/unit/test_smart_buy_optimizer.py` testing budget constraints ($B = \text{INR } 9,000$ when full need is $\text{INR } 14,200$), MOQ rounding, and urgent lead-time supplier selection.
* **Acceptance Criteria:** `recommended_spend_inr <= budget_inr` invariant holds $100\%$ of the time; output cleanly separates `buy_now_items`, `postponed_items`, and `avoid_buying_items` with explanations.

#### Task 6.3 — Human-Approved Purchase Order Workflow & Dispatch Rails
* **Objective:** Enforce human-in-the-loop merchant approval before creating/dispatching Purchase Orders via WhatsApp or ONDC stub.
* **Current Status:** `[PLANNED]`
* **Required Changes:** Implement PO state machine (`DRAFT` $\rightarrow$ `APPROVED` $\rightarrow$ `DISPATCHED` $\rightarrow$ `RECEIVED`) in `supplier_engine.py` and `app/services/dispatch_adapters.py` (generating formatted WhatsApp message + `wa.me` link and ONDC Beckn JSON stub).
* **Dependencies:** Task 6.2.
* **Files/Modules Affected:** `app/services/supplier_engine.py`, `app/services/dispatch_adapters.py`, `app/routes/procurement.py`.
* **Tests Required:** `tests/integration/test_po_approval_workflow.py`.
* **Acceptance Criteria:** Unapproved POs cannot be dispatched; `HELPER` role cannot approve POs; approved POs generate valid localized WhatsApp order text.

---

### PHASE 7 & PHASE 8: Closed-Loop Learning, Offline Resilience & Production Readiness

#### Task 7.1 — Closed-Loop PO Receiving ("Maal Aaya" Linked to PO)
* **Objective:** Connect `POST /api/procurement/orders/<id>/receive` directly to `stock_in_service.py` and `supplier_engine.py` so receiving an order updates inventory, checks margin compression, and updates supplier reliability in one atomic transaction.
* **Current Status:** `[PLANNED]`
* **Dependencies:** Task 2.1, Task 6.3.
* **Files/Modules Affected:** `app/services/supplier_engine.py`, `app/services/stock_in_service.py`.
* **Tests Required:** `tests/e2e/test_closed_loop_procurement.py`.
* **Acceptance Criteria:** Receiving a PO atomically increments stock, logs cost changes, and updates the supplier's reliability score.

#### Task 7.2 — Offline PWA Catalog Cache & Idempotent Queue
* **Objective:** Keep counter billing usable during temporary internet drops.
* **Current Status:** `[PARTIALLY IMPLEMENTED]`
* **Required Changes:** Upgrade Service Worker and `chotu.js` to cache the store's active product catalog and synonym list in `IndexedDB` and queue offline draft confirmations with client UUID `X-Idempotency-Key` headers.
* **Dependencies:** Task 0.2.
* **Files/Modules Affected:** `static/sw.js`, `static/js/chotu.js`.
* **Tests Required:** Offline queue replay integration test.
* **Acceptance Criteria:** Counter catalog lookup works offline; queued confirmation syncs cleanly once connectivity returns.

---

## 8. EXPECTED OUTPUTS OF EVERY PHASE

* **Phase 0 Output:** Hardened Flask + PostgreSQL codebase with Alembic migrations, zero float math, idempotency protection, persistent draft bills, and strict multi-tenant RBAC.
* **Phase 1 Output:** Fault-tolerant voice billing with Hindi/Marathi numeral/unit normalization, 3-tier LLM/local fallback, synonym auto-promotion, and Khata credit risk alerts.
* **Phase 2 Output:** Live *"Maal Aaya"* stock inwarding with Margin Guard alerts and *"Nahi Tha"* lost-sale capture.
* **Phase 3 Output:** Sandboxed, numeric-verified SQL Brain and nightly/on-demand `daily_sku_states` snapshot engine.
* **Phase 4 Output:** Censored-demand velocity engine, stockout countdown predictions, and closed-loop forecast accuracy tracking (`MAE`/`MAPE`).
* **Phase 5 Output:** Explainable smart reorder engine, dead-stock cash reallocator, and 30-second spoken Morning Copilot Briefing.
* **Phase 6 Output:** Complete Smart Buy budget optimizer, supplier reliability engine, and human-approved PO generation with WhatsApp/ONDC dispatch.
* **Phase 7 & 8 Output:** Full closed-loop PO-to-stock receiving workflow, offline-resilient PWA caching, and $100\%$ passing unit/integration/E2E test suite.

---

## 9. DATABASE CHANGES REQUIRED

All schema changes must be generated and committed as ordered Alembic migration revisions under `migrations/versions/`:
1. **Revision 001 (`hardening_and_idempotency`):**
   * Alter any existing `Float` monetary/quantity columns on `products`, `inventory`, `transactions`, `transaction_items`, `khata_entries` to `Numeric(12, 2)` and `Numeric(12, 3)`.
   * Add `disambiguation_state` (`JSON`) to `draft_bills`.
   * Create `idempotency_keys` table with unique index on `(store_id, idempotency_key)`.
2. **Revision 002 (`data_health_and_state_engine`):**
   * Create `lost_sales` table indexed on `(store_id, product_id, created_at)`.
   * Create `daily_sku_states` table with unique constraint on `(store_id, product_id, snapshot_date)`.
   * Create `demand_forecast_logs` table indexed on `(store_id, product_id, forecast_date)`.
3. **Revision 003 (`procurement_and_smart_buy`):**
   * Create `suppliers` table.
   * Create `supplier_products` table with unique constraint on `(store_id, supplier_id, product_id)`.
   * Create `purchase_orders` and `purchase_order_items` tables.

---

## 10. API AND FRONTEND CHANGES REQUIRED

### 10.1 Backend API Additions
* Enforce `X-Idempotency-Key` header on all mutating POST endpoints.
* Add `/api/inventory/stock-in` and `/api/inventory/lost-sale`.
* Add `/api/intelligence/briefing` and `/api/intelligence/forecasts`.
* Add `/api/procurement/suppliers`, `/api/procurement/smart-buy`, `/api/procurement/orders`, `/api/procurement/orders/<id>/approve`, and `/api/procurement/orders/<id>/receive`.

### 10.2 Frontend UI Additions (Within Existing PWA)
1. **Counter View (`chotu.js` & POS screen):**
   * Disambiguation quick-select chips when voice match is `AMBIGUOUS`.
   * Subtle Customer Credit Risk badge on Draft Bill when Khata customer is overdue.
   * Quick-action buttons/voice hints for **"Maal Aaya"** (Stock-In) and **"Nahi Tha"** (Lost Sale).
2. **Morning Copilot Card:**
   * Top $3\text{--}5$ action cards with a **[Play 30s Audio Briefing]** button powered by `sarvam_tts_client.py`.
3. **Smart Buy Modal / View:**
   * Voice/input box for Weekly Budget ($\text{INR}$).
   * Three clear tabs/sections: **Buy Now Basket** (with supplier & XAI reason), **Do Not Buy (Cash Saved)**, and **Postponed Items**.
   * Single **[Approve & Send via WhatsApp]** button for the store owner.

---

## 11. AI/ML COMPONENTS REQUIRED

In strict adherence to our engineering principles, we introduce **zero unnecessary deep-learning bloat**:
1. **Intent & Entity Extraction:** Cloud LLM (Gemini $\rightarrow$ Claude) with strict JSON schema + Local Deterministic Regex/Grammar fallback (`local_intent_parser.py`).
2. **Product Resolution:** 5-Stage Cascade (`Exact` $\rightarrow$ `ProductSynonym` $\rightarrow$ `RapidFuzz` $\rightarrow$ `Context/Velocity Re-Rank` $\rightarrow$ `Disambiguation`).
3. **Demand Forecasting:** Tiered statistical engine in `forecast_engine.py` (Censored Moving Average $7\text{d}/14\text{d}$ + Day-of-Week EWMA + Outlier Clamping at $P_{95}$) with automated `MAE`/`MAPE` backtesting telemetry.
4. **Smart Buy Optimization:** Deterministic Two-Pass Constrained Priority-Knapsack Optimizer in `smart_buy_engine.py`.
5. **Grounded NLG & XAI:** Deterministic template rendering for all recommendations + post-generation numeric verification gate in `app/brain/summarizer.py`.

---

## 12. TESTING AND VALIDATION REQUIREMENTS

Every phase must pass automated `pytest` suites before proceeding to the next phase:
* **Unit Test Coverage Target:** $\ge 90\%$ on `billing_engine`, `khata_engine`, `normalizer`, `product_matching`, `forecast_engine`, `decision_engine`, and `smart_buy_engine`.
* **Concurrency & Idempotency Tests:** Simulated double-tap and multi-worker tests on bill confirmation and PO approval.
* **Adversarial AI Safety Tests:** Prompt injection attempts against `app/brain/` (attempting `UNION SELECT` across stores or `DROP TABLE`) and mocked LLM numeric hallucinations.

---

## 13. ACCEPTANCE CRITERIA

A feature or phase is accepted **only** when:
1. All financial and inventory mutations execute via deterministic `Decimal` code inside ACID transactions.
2. No LLM call can directly mutate database records or return unverified numbers.
3. Voice billing, *"Maal Aaya"*, *"Nahi Tha"*, Morning Briefing, and Smart Buy work end-to-end across Hindi, Marathi, English, and Hinglish.
4. Smart Buy strictly respects the merchant's stated budget ($B$), supplier MOQs, and dead-stock exclusions, and provides a plain-language `"Why"` for every line item.
5. Every Purchase Order requires explicit `OWNER` approval before dispatch.

---

## 14. DEFINITION OF DONE (DoD)

For every individual engineering task in Section 7:
* [ ] Code implemented cleanly within the modular Flask structure following PEP 8 and type annotations.
* [ ] Database migrations generated and verified via `flask db upgrade` and `flask db downgrade`.
* [ ] Strict `store_id` tenant scoping applied to all queries and writes.
* [ ] Unit and integration tests written and passing in `pytest`.
* [ ] Graceful error handling and fallback behavior verified when external APIs (STT, TTS, LLM) are mocked as unavailable.
* [ ] Documentation and API schemas updated if contracts changed.

---

## 15. PRODUCTION-READINESS CHECKLIST

* [ ] `FLASK_ENV=production` fail-fast check active for `DATABASE_URL` and `SECRET_KEY`.
* [ ] Zero `float` columns or calculations remaining in billing, inventory, Khata, or procurement modules.
* [ ] All conversational draft bills and disambiguation states stored in PostgreSQL (zero reliance on worker-local memory).
* [ ] `X-Idempotency-Key` enforced on all transactional POST endpoints.
* [ ] SQL Brain executes on a read-only transaction with $3,000\text{ ms}$ timeout and numeric verification gate active.
* [ ] Composite database indexes created on `(store_id, created_at)` and `(store_id, product_id, snapshot_date)`.
* [ ] Nightly `flask jobs run-daily-state` job configured with PostgreSQL advisory lock.

---

## 16. FINAL END-TO-END SYSTEM VALIDATION (THE MASTER VERIFICATION SCENARIO)

Before declaring Vyapar Saarthi complete, the engineering agent must execute and pass this single continuous end-to-end automated verification script (`tests/e2e/test_master_loop.py`):

1. **Seed Store:** Create a test kirana store (`store_id=1`) with $15$ products, $3$ suppliers (with varying prices, MOQs, lead times, and reliability scores), and $14$ days of historical transactions.
2. **Operate (Voice Sale & Khata):** Submit a mixed-language billing command (*"Ramesh ke khata mein do kilo chini aur teen Maggi"*). Verify Draft Bill creation, credit risk warning check, idempotent confirmation, exact `Decimal` stock deduction, and Khata debit entry.
3. **Data Health ("Nahi Tha" & "Maal Aaya"):**
   * Log a lost sale (*"Hide and Seek maanga, nahi tha"*).
   * Log incoming stock with a higher wholesale cost (*"24 Fortune tel aaya, rate 138"*). Verify stock increases and a `MarginAlert` is created.
4. **Understand & Predict:** Trigger `state_engine.compute_daily_state_for_store()` and `forecast_engine.run_forecasts()`. Verify that censored velocity properly accounts for stockout days and lost sales, and identifies slow-moving biscuits ($35\text{ days}$ cover) as dead stock.
5. **Decide (Copilot Briefing):** Call `GET /api/intelligence/briefing`. Verify $3\text{--}5$ prioritized actions are returned with exact arithmetic explanations.
6. **Procure (Smart Buy):** Call `POST /api/procurement/smart-buy` with `budget_inr = Decimal('9000.00')` (where full replenishment need is $\approx \text{INR } 14,200$). Verify:
   * Total recommended spend is $\le \text{INR } 9,000.00$.
   * Urgent stockouts (Maggi, Fortune Oil) are prioritized in `buy_now_items`.
   * Slow-moving biscuits are placed in `avoid_buying_items` with exact saved capital quantified.
   * For urgent items, a faster/reliable supplier is selected over a slow supplier that would cause a stockout.
7. **Approve & Learn:** Approve the generated Purchase Order as `OWNER`, verify WhatsApp payload generation, then receive the PO via `/receive` and verify that inventory updates, supplier reliability recalculates, and forecast accuracy telemetry closes the loop.