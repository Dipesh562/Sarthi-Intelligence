# VYAPAR SAARTHI: TECHNICAL ARCHITECTURE AND ENGINEERING BLUEPRINT
**Production Systems Engineering, Data Architecture, AI Guardrails & Module Specifications**  
*Master Engineering Reference — Single Source of Truth*

---

## 1. EXISTING ARCHITECTURE AND TECHNOLOGY STACK

### 1.1 Verified Technology Stack
In accordance with our core engineering mandate, Vyapar Saarthi preserves and builds upon its **existing Flask and SQLAlchemy modular monolith foundation**. While early conceptual pitch diagrams referenced FastAPI/Next.js, the verified codebase is implemented in **Python / Flask** with **SQLAlchemy ORM** and a **Progressive Web App (PWA)** frontend. Rewriting the web framework is unnecessary and counterproductive; instead, we harden and extend the existing architecture.

| Layer | Technology / Library | Current Role & Verification Status |
| :--- | :--- | :--- |
| **Backend Framework** | Python 3.10+, **Flask** | **[IMPLEMENTED & VERIFIED]** Modular HTTP API & view routing (`app/`). |
| **ORM & Database** | **SQLAlchemy**, **PostgreSQL** (Prod), SQLite (Local Dev) | **[IMPLEMENTED & VERIFIED]** Relational data persistence (`app/models/`). *Note: Silent fallback to SQLite in prod must be disabled.* |
| **Migrations** | Flask-Migrate / **Alembic** | **[PARTIALLY IMPLEMENTED]** Schema versioning required for all new intelligence/procurement tables. |
| **Frontend & UI** | HTML5, Vanilla JS (`chotu.js`), Tailwind CSS / CSS, **PWA** (Service Worker + Manifest) | **[IMPLEMENTED & VERIFIED]** Mobile-first installable counter interface with wake-word and voice controls. |
| **Speech-to-Text (STT)** | `stt_client.py` (Cloud STT / Whisper API + Web Speech fallback) | **[IMPLEMENTED & VERIFIED]** Multilingual audio transcription (Hindi, Marathi, English, Hinglish). |
| **Text-to-Speech (TTS)** | `sarvam_tts_client.py` (Sarvam AI Bulbul TTS) | **[IMPLEMENTED & VERIFIED]** Natural Indian-accented voice synthesis for Hindi/Marathi responses. |
| **String & Fuzzy Matching** | **RapidFuzz**, custom transliteration/normalization (`product_matching.py`, `chat_fast_matcher.py`) | **[IMPLEMENTED & VERIFIED]** High-speed lexical and fuzzy SKU resolution + synonym table lookup. |
| **LLM Orchestration** | Google **Gemini** (Primary), Anthropic **Claude** (Fallback), Local Regex/Rule Parser | **[IMPLEMENTED & VERIFIED]** Intent parsing, entity extraction, and grounded SQL generation/summarization. |
| **Messaging & Alerts** | **Twilio** API (SMS / WhatsApp), `alerts.py` | **[IMPLEMENTED & VERIFIED]** Customer receipts and operational alerts. |
| **Background Jobs** | APScheduler / CLI Cron Worker (Planned hardening) | **[PLANNED]** Daily Business State snapshot generation and forecast accuracy evaluation. |

---

## 2. CURRENT SYSTEM ARCHITECTURE

### 2.1 Repository Structure & Verified Modules
The current repository is organized as a Flask application under `app/`:
* **`app/models/`**: SQLAlchemy models including Store/Tenant, User (Owner/Helper roles), Product, ProductSynonym (`product_synonym.py`), Inventory (`inventory.py`), InventoryMovement (`inventory_movement.py`), PriceChangeLog (`price_change_log.py`), Customer, Khata (`khata.py`), Transaction/Invoice, DraftBill (`draft_bill.py`), DraftBillUndoLog (`draft_bill_undo_log.py`), and Alerts (`alerts.py`).
* **`app/services/`**:
  * **Voice & Clients:** `stt_client.py`, `sarvam_tts_client.py`.
  * **Conversational Cart & Matching:** `chat_cart_engine.py`, `chat_disambiguation.py`, `chat_fast_matcher.py`, `product_matching.py`, `chat_write_tools.py`.
  * **Core Transactional Engines:** `billing_engine.py`, `inventory_engine.py`, `khata_engine.py`.
* **`app/brain/`**: Grounded Business Query Engine consisting of `generator.py` (NL-to-SQL), `validator.py` (AST/keyword read-only & tenant safety check), `executor.py` (timed read-only execution), and `summarizer.py` (natural-language response synthesis).
* **`static/` & `templates/`**: Frontend assets including `chotu.js` (wake-word loop, audio recording, state handling), `wake_aliases.json`, and PWA manifest/service worker.

### 2.2 Architectural Strengths of Current Implementation
1. **Two-Stage Billing Pattern:** `draft_bill.py` and `billing_engine.py` already separate conversational draft assembly from final stock/financial mutation.
2. **Store-Scoped Synonym Learning:** `product_synonym.py` persists merchant-confirmed product aliases per store.
3. **Read-Only SQL Brain Pipeline:** `app/brain/` separates SQL generation, validation, execution, and summarization.

### 2.3 Identified Architectural Gaps in Current Implementation
1. **In-Memory vs. Persistent Conversational State:** Portions of active cart/disambiguation state and rate-limiting rely on process-local memory or uncoordinated session dicts, which break under multi-worker Gunicorn deployments.
2. **Database Fallback Risk:** Configuration patterns that silently fall back to a local SQLite file if `DATABASE_URL` fails can cause catastrophic data loss in containerized deployments.
3. **Float vs. Exact Decimal Arithmetic:** Several calculation paths and JSON serializations cast monetary or fractional quantity values to Python `float` instead of strict `Decimal` (`NUMERIC(12, 2)` / `NUMERIC(12, 3)`).
4. **Missing Intelligence & Procurement Layers:** Layers 2–6 (Business State snapshots, Lost-Sale capture, Demand Velocity & Stockout Engine, Decision/Copilot Engine, Smart Buy Optimizer, and Supplier/PO management) are not yet built in `app/services/` or `app/models/`.

---

## 3. RECOMMENDED TARGET ARCHITECTURE

We retain the **Modular Monolith** architecture on **Flask + SQLAlchemy + PostgreSQL**, enforcing strict layer boundaries between Probabilistic AI, Deterministic Operations, and Analytical/Decision Engines.

```
+-----------------------------------------------------------------------------------+
|                        CLIENT LAYER (PWA / MOBILE / DESKTOP)                      |
|  [chotu.js Voice Loop]  [Touch POS & Cart UI]  [Morning Briefing & Smart Buy UI]  |
|  [IndexedDB Offline Catalog Cache & Idempotent Request Queue]                     |
+-----------------------------------------+-----------------------------------------+
                                          | HTTPS (JSON / Multipart Audio)
                                          | + X-Idempotency-Key + Auth Token
                                          v
+-----------------------------------------------------------------------------------+
|                     FLASK APPLICATION GATEWAY & MIDDLEWARE                        |
|  [Tenant & Role Auth Guard]   [Idempotency Middleware]   [Structured Audit Log]   |
+-----------------+-----------------------+-----------------------+-----------------+
                  |                       |                       |
                  v                       v                       v
+------------------------+   +-------------------------+   +------------------------+
|   VOICE & AI GATEWAY   |   |  DETERMINISTIC SHOP OS  |   |   BRAIN & ANALYTICS    |
|                        |   |     (THE HANDS)         |   |     (THE MIND)         |
| - stt_client.py        |   | - billing_engine.py     |   | - app/brain/ (NL2SQL)  |
| - sarvam_tts_client.py |   | - draft_bill_service.py |   | - state_engine.py      |
| - intent_router.py     |   | - inventory_engine.py   |   | - forecast_engine.py   |
| - product_matching.py  |   | - khata_engine.py       |   | - decision_engine.py   |
| - chat_cart_engine.py  |   | - stock_in_service.py   |   | - smart_buy_engine.py  |
| - chat_disambiguation  |   | - lost_sale_service.py  |   | - supplier_engine.py   |
+-----------+------------+   +------------+------------+   +-----------+------------+
            |                             |                            |
            | (Structured Intent/Drafts)  | (ACID Decimal Mutations)   | (Read/Write)
            +-----------------------------+----------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                  POSTGRESQL PRIMARY DATABASE (SOURCE OF TRUTH)                    |
|  - Operational Core: stores, users, products, product_synonyms, inventory,        |
|    inventory_movements, customers, khata_ledgers, transactions, draft_bills       |
|  - Intelligence Core: daily_business_states, lost_sales, price_change_logs,       |
|    demand_forecasts, copilot_recommendations                                      |
|  - Procurement Core: suppliers, supplier_products, purchase_orders, po_items      |
+-----------------------------------------------------------------------------------+
```

---

## 4. MODULE RESPONSIBILITIES

Below is the engineering specification for every major module across the system.

### 4.1 `stt_client.py` & `sarvam_tts_client.py` (Speech Interface Module)
* **Responsibility:** Convert incoming merchant audio blobs into normalized text transcripts and synthesize text responses into regional audio (Hindi/Marathi).
* **Input Data:** Raw audio buffer (`webm`/`wav`/`ogg`), `store_id`, language hint (`hi-IN`, `mr-IN`, `en-IN`), store domain prompt keywords.
* **Output Data:** `STTResult(transcript, confidence, language_detected, provider_used)` and `TTSResult(audio_base64_or_url, duration_ms, fallback_used)`.
* **Inter-Module Communication:** Called by Voice API controller; passes transcript to `intent_router.py` / `chat_cart_engine.py`.
* **Important Dependencies:** External STT API (Whisper/Sarvam), Sarvam TTS API, `requests` with strict timeouts (`connect=2.0s, read=5.0s`).
* **Failure Scenarios:** API timeout, network drop, corrupted audio header, rate limit ($429$), background noise producing empty transcript.
* **Testing Requirements:** Unit tests with mocked HTTP timeouts verifying immediate fallback to browser Web Speech / text mode without raising $500$ errors.

### 4.2 `product_matching.py` & `chat_fast_matcher.py` (Entity & SKU Resolution Module)
* **Responsibility:** Map extracted raw product strings and spoken quantities/units to verified database `Product` records for a specific `store_id`.
* **Input Data:** `store_id`, `raw_query_string`, `spoken_qty`, `spoken_unit`, optional `customer_id`, current cart context.
* **Output Data:** `MatchResult(status=['EXACT'|'HIGH'|'AMBIGUOUS'|'NOT_FOUND'], matched_product, candidate_list, confidence_score, normalized_qty_decimal, unit)`.
* **Inter-Module Communication:** Reads `Product` and `ProductSynonym`; writes new confirmed aliases to `ProductSynonym`; returns candidates to `chat_disambiguation.py`.
* **Important Dependencies:** `rapidfuzz`, SQLAlchemy session, Hindi/Marathi numeral & unit normalization dictionary.
* **Failure Scenarios:** Duplicate product names in store catalog, zero-stock variants, unrecognized regional unit name.
* **Testing Requirements:** Parameterized benchmark suite covering $100+$ real Hinglish/Marathi utterances (misspellings, code-switching, fractional quantities like *"paav kilo"*, ambiguous category terms like *"tel"*).

### 4.3 `chat_cart_engine.py` & `chat_disambiguation.py` (Conversational State Module)
* **Responsibility:** Manage multi-turn cart assembly, quantity updates, item removals, and disambiguation prompts backed by persistent database state (`DraftBill`).
* **Input Data:** `store_id`, `user_id`, `session_id`, structured intent/entities or disambiguation selection index.
* **Output Data:** Updated `DraftBill` payload, next conversational prompt, disambiguation options if pending.
* **Inter-Module Communication:** Calls `product_matching.py`; persists state to `DraftBill` table; hands off confirmed drafts to `billing_engine.py`.
* **Important Dependencies:** PostgreSQL `draft_bills` table (replacing volatile in-memory dicts).
* **Failure Scenarios:** Concurrent requests from same user session, stale draft expiration, out-of-range option selection (*"teesra wala"* when only $2$ options exist).
* **Testing Requirements:** Multi-worker concurrency tests verifying that Turn 1 on Worker A and Turn 2 on Worker B preserve full cart and disambiguation state.

### 4.4 `billing_engine.py` (Deterministic Financial Execution Module)
* **Responsibility:** Execute atomic bill confirmation, exact `Decimal` total calculation, inventory deduction, invoice generation, Khata debit creation, and transactional undo.
* **Input Data:** `store_id`, `user_id`, `draft_bill_id`, `payment_mode` (`CASH`, `UPI`, `KHATA`, `SPLIT`), `customer_id` (required if `KHATA`), `idempotency_key`.
* **Output Data:** Confirmed `Transaction` object, `Invoice` details, updated stock balances, updated Khata balance.
* **Inter-Module Communication:** Invokes `inventory_engine.py` and `khata_engine.py` inside a single database transaction (`db.session.begin_nested()`).
* **Important Dependencies:** PostgreSQL row-level locking (`SELECT ... FOR UPDATE`), Python `decimal.Decimal`.
* **Failure Scenarios:** Insufficient stock during concurrent sale, duplicate confirmation tap (idempotency conflict), missing `customer_id` on credit sale, DB deadlock.
* **Testing Requirements:** Acid rollback tests (if Khata update fails, inventory deduction rolls back), idempotency replay tests ($10$ parallel identical POSTs create exactly $1$ bill), and `Decimal` precision tests.

### 4.5 `inventory_engine.py`, `stock_in_service.py`, `lost_sale_service.py` (Inventory & Data Health Module)
* **Responsibility:** Manage all stock mutations (`SALE`, `STOCK_IN`, `ADJUSTMENT`, `RETURN`), record supplier purchase costs during *"Maal Aaya"*, detect margin drops, and log unfulfilled customer demand during *"Nahi Tha"*.
* **Input Data:** `store_id`, `product_id`, `quantity_delta` (`Decimal`), `movement_type`, optional `unit_cost_price`, `supplier_id`, `reference_id`.
* **Output Data:** `InventoryMovement` record, updated `Inventory` row, optional `MarginAlert` if purchase cost increased without retail price adjustment, or `LostSale` record.
* **Inter-Module Communication:** Called by `billing_engine.py`, `chat_write_tools.py`, and PO receiving endpoints; feeds `state_engine.py`.
* **Important Dependencies:** `inventory`, `inventory_movements`, `price_change_logs`, and `lost_sales` tables.
* **Failure Scenarios:** Negative stock drift (when unrecorded stock-in was sold at counter), invalid unit conversions.
* **Testing Requirements:** Ledger reconciliation tests verifying that `SUM(inventory_movements.qty_delta)` equals current `inventory.current_stock`, plus margin-drop alert threshold tests.

### 4.6 `khata_engine.py` (Credit Ledger & Risk Module)
* **Responsibility:** Maintain append-only customer credit ledgers, process repayments, compute dynamic customer balances, and evaluate customer repayment behaviour.
* **Input Data:** `store_id`, `customer_id`, `entry_type` (`DEBIT_SALE`, `CREDIT_PAYMENT`, `ADJUSTMENT`), `amount` (`Decimal`), `transaction_id`.
* **Output Data:** `KhataEntry` record, updated customer balance, `CreditRiskAssessment(overdue_days, avg_payment_cycle_days, risk_level)`.
* **Inter-Module Communication:** Called by `billing_engine.py` and payment endpoints; queried by `draft_bill` and `decision_engine.py`.
* **Important Dependencies:** `customers`, `khata_entries` tables.
* **Failure Scenarios:** Overpayment/advance credit handling, duplicate payment recording.
* **Testing Requirements:** Immutable ledger summation tests, credit risk warning trigger tests for overdue accounts.

### 4.7 `app/brain/` (Grounded Business Query Engine)
* **Responsibility:** Answer natural-language analytical questions strictly from verified database records.
* **Input Data:** `store_id`, `question_text`, `language`.
* **Output Data:** `BrainResponse(answer_text, raw_sql_executed, verified_rows, verification_passed)`.
* **Inter-Module Communication:** `generator.py` $\rightarrow$ `validator.py` $\rightarrow$ `executor.py` $\rightarrow$ `summarizer.py`.
* **Important Dependencies:** Read-only DB connection/transaction, LLM client, numeric token verifier.
* **Failure Scenarios:** LLM generates DDL/DML (`DROP`, `UPDATE`), LLM omits `WHERE store_id = :store_id`, query exceeds timeout ($3\text{s}$), LLM hallucinates a number in summary not present in `executor.py` output.
* **Testing Requirements:** SQL injection & cross-tenant boundary tests, numeric verification gate tests (forcing fallback to deterministic template if LLM alters any number).

### 4.8 `state_engine.py` & `forecast_engine.py` (Business State & Demand Prediction Module)
* **Responsibility:** Compute daily store/SKU state snapshots ($S_t$), calculate censored-demand-adjusted sales velocity ($V_i$), predict days to stockout, and evaluate historical forecast accuracy.
* **Input Data:** Historical `transactions`, `inventory_movements`, `lost_sales`, `supplier_products` lead times.
* **Output Data:** `DailyBusinessState` rows, `SKUForecast(velocity_7d, velocity_14d, censored_velocity, days_until_stockout, stockout_date, data_confidence_score)`, accuracy metrics (`MAE`, `MAPE`).
* **Inter-Module Communication:** Scheduled daily job + on-demand trigger; outputs consumed by `decision_engine.py` and `smart_buy_engine.py`.
* **Important Dependencies:** PostgreSQL aggregation queries, Python `math`/`statistics`/`Decimal`.
* **Failure Scenarios:** Cold-start store ($<3$ days data), division by zero ($V_i = 0$), massive outlier bulk sale skewing average.
* **Testing Requirements:** Zero-stockout censorship tests (proving $3$ days of zero stock do not halve the $7$-day velocity), cold-start confidence gating tests, outlier dampening tests.

### 4.9 `decision_engine.py` (Action & Explainable Copilot Module)
* **Responsibility:** Convert forecasts and state snapshots into prioritized daily actions, smart reorder quantities, dead-stock cash reallocation recommendations, and plain-language explanations (XAI).
* **Input Data:** `SKUForecast` records, `DailyBusinessState`, `Khata` overdue metrics, `MarginAlert` logs.
* **Output Data:** `DailyBriefing(top_actions[3..5], tts_script, explanations)`, `ReorderRecommendation(product_id, recommended_qty, safety_buffer, reason_text)`, `DeadStockAlert(product_id, days_of_cover, trapped_capital_inr, reallocation_suggestion)`.
* **Inter-Module Communication:** Reads from `forecast_engine.py` and `khata_engine.py`; passes candidate reorder needs to `smart_buy_engine.py`.
* **Important Dependencies:** Deterministic template engine for XAI explanations, `sarvam_tts_client.py` for audio briefing.
* **Failure Scenarios:** Low data confidence score (must suppress aggressive reorder recommendations).
* **Testing Requirements:** Explanation verification tests ensuring every number in `reason_text` matches the underlying formula inputs.

### 4.10 `smart_buy_engine.py` & `supplier_engine.py` (Procurement Optimization Module)
* **Responsibility:** Score supplier reliability, compare suppliers across a basket, optimize purchase quantities within a merchant's stated cash budget ($B$), and manage human-approved Purchase Orders (`DRAFT` $\rightarrow$ `APPROVED` $\rightarrow$ `DISPATCHED` $\rightarrow$ `RECEIVED`).
* **Input Data:** `store_id`, `budget_inr` (`Decimal`), candidate `ReorderRecommendation` list, `DeadStockAlert` list, `Supplier` & `SupplierProduct` catalogs (price, MOQ, pack size, lead time, reliability score).
* **Output Data:** `SmartBuyPlan(budget_inr, recommended_spend_inr, buy_now_items[], postponed_items[], avoid_buying_items[], supplier_breakdown[], capital_saved_inr, summary_explanation)`, `PurchaseOrder` drafts.
* **Inter-Module Communication:** Consumes `decision_engine.py` outputs; upon merchant approval, creates `PurchaseOrder` records and invokes WhatsApp/ONDC export adapters; when received via *"Maal Aaya"*, triggers `inventory_engine.py` and updates supplier reliability metrics.
* **Important Dependencies:** Deterministic priority-knapsack optimizer in Python, PostgreSQL `suppliers` and `purchase_orders` tables.
* **Failure Scenarios:** Budget smaller than smallest single MOQ, no supplier linked to an urgent SKU (must still recommend generic purchase with last known cost price).
* **Testing Requirements:** Budget ceiling invariant tests ($\text{recommended\_spend} \le B$ always), MOQ rounding tests, lead-time vs. price trade-off tests, and unapproved PO execution block tests.

---

## 5. DATA FLOW BETWEEN MODULES

### 5.1 Counter Transaction to Business Intelligence Flow
1. **Audio/Text Input** $\rightarrow$ `stt_client.py` produces transcript.
2. **Transcript** $\rightarrow$ `intent_router.py` identifies `BILLING_ADD` and extracts `[qty, unit, raw_name]`.
3. **Entities** $\rightarrow$ `product_matching.py` queries `ProductSynonym` & `Product` $\rightarrow$ returns `MatchResult`.
4. **MatchResult** $\rightarrow$ `chat_cart_engine.py` writes/updates persistent `DraftBill` in PostgreSQL.
5. **Merchant Confirmation** (`POST /api/billing/confirm` with `X-Idempotency-Key`) $\rightarrow$ `billing_engine.py`:
   * Locks `Inventory` rows (`FOR UPDATE`).
   * Computes exact `Decimal` line totals and bill total.
   * Inserts `Transaction` and `TransactionItem` rows.
   * Calls `inventory_engine.py` to decrement `Inventory.current_stock` and insert `InventoryMovement(type='SALE')`.
   * If `payment_mode == 'KHATA'`, calls `khata_engine.py` to insert `KhataEntry(type='DEBIT_SALE')`.
   * Commits single ACID transaction.

### 5.2 Intelligence to Smart Buy to Closed-Loop Learning Flow
1. **Nightly / On-Demand Trigger** $\rightarrow$ `state_engine.py` aggregates `TransactionItem`, `InventoryMovement`, and `LostSale` rows into `DailyBusinessState`.
2. **State Snapshot** $\rightarrow$ `forecast_engine.py` calculates censored velocity $V_i$, days remaining $D_i = I_i \div V_i$, and logs predictions in `DemandForecastLog`.
3. **Forecasts** $\rightarrow$ `decision_engine.py` identifies urgent reorders ($D_i \le L_i + 2$) and dead stock ($D_i > 30$).
4. **Merchant Budget Request** (`POST /api/smart-buy/plan` with `budget=10000`) $\rightarrow$ `smart_buy_engine.py` fetches candidate SKUs + `SupplierProduct` constraints $\rightarrow$ executes constrained basket optimization $\rightarrow$ returns `SmartBuyPlan`.
5. **Merchant Approval** (`POST /api/procurement/orders/<id>/approve`) $\rightarrow$ transitions `PurchaseOrder` status to `APPROVED` $\rightarrow$ formats WhatsApp/ONDC payload.
6. **Goods Arrival ("Maal Aaya")** (`POST /api/procurement/orders/<id>/receive`) $\rightarrow$ updates `Inventory`, records `PriceChangeLog`, updates `Supplier.reliability_score` based on actual delivery time and quantity fulfilled, and closes the learning loop.

---

## 6. DATABASE ARCHITECTURE AND RELATIONSHIPS

All tables enforce **strict multi-tenant isolation** via `store_id` foreign keys and composite indexes starting with `store_id`. All monetary columns use `NUMERIC(12, 2)` and all fractional quantity columns use `NUMERIC(12, 3)`.

### 6.1 Core Entity-Relationship Schema

```
[stores] 1---* [users]
   |
   +---* [products] 1---* [product_synonyms]
   |         |
   |         +---1 [inventory]
   |         +---* [inventory_movements]
   |         +---* [price_change_logs]
   |         +---* [lost_sales]                 <-- NEW (Data Health)
   |         +---* [daily_sku_states]           <-- NEW (State Engine)
   |         +---* [demand_forecast_logs]       <-- NEW (Predict & Learn)
   |         +---* [supplier_products] *---1 [suppliers] <-- NEW (Procure)
   |
   +---* [customers] 1---* [khata_entries]
   |
   +---* [draft_bills] 1---* [draft_bill_undo_logs]
   |
   +---* [transactions] 1---* [transaction_items]
   |
   +---* [purchase_orders] 1---* [purchase_order_items] <-- NEW (Smart Buy)
   |
   +---* [idempotency_keys]                     <-- NEW (Reliability)
```

### 6.2 Detailed Specifications for New & Upgraded Tables

1. **`idempotency_keys` (New — Reliability):**
   * `id` (PK), `store_id` (FK, Indexed), `idempotency_key` (VARCHAR(128), Unique with `store_id`), `endpoint` (VARCHAR(128)), `request_hash` (VARCHAR(64)), `response_status` (INT), `response_body` (JSONB), `created_at` (TIMESTAMP), `expires_at` (TIMESTAMP).
2. **`lost_sales` (New — Data Health / "Nahi Tha"):**
   * `id` (PK), `store_id` (FK), `product_id` (FK, Nullable for uncatalogued requests), `raw_spoken_name` (VARCHAR(255)), `requested_qty` (`NUMERIC(12, 3)`), `estimated_lost_revenue` (`NUMERIC(12, 2)`), `reported_by_user_id` (FK), `created_at` (TIMESTAMP).
   * *Index:* `ix_lost_sales_store_product_date (store_id, product_id, created_at)`.
3. **`daily_sku_states` (New — Business State Engine):**
   * `id` (PK), `store_id` (FK), `product_id` (FK), `snapshot_date` (DATE), `opening_stock` (`NUMERIC(12, 3)`), `units_sold` (`NUMERIC(12, 3)`), `units_received` (`NUMERIC(12, 3)`), `lost_sales_qty` (`NUMERIC(12, 3)`), `closing_stock` (`NUMERIC(12, 3)`), `was_out_of_stock` (BOOLEAN), `unit_cost_price` (`NUMERIC(12, 2)`), `unit_selling_price` (`NUMERIC(12, 2)`), `rolling_7d_velocity` (`NUMERIC(12, 4)`), `rolling_14d_velocity` (`NUMERIC(12, 4)`), `censored_daily_velocity` (`NUMERIC(12, 4)`), `days_until_stockout` (`NUMERIC(10, 2)`), `trapped_capital_amount` (`NUMERIC(12, 2)`).
   * *Unique Constraint:* `uq_daily_sku_state (store_id, product_id, snapshot_date)`.
4. **`demand_forecast_logs` (New — Closed-Loop Evaluation):**
   * `id` (PK), `store_id` (FK), `product_id` (FK), `forecast_date` (DATE), `horizon_days` (INT, default $7$), `model_used` (VARCHAR(64)), `predicted_demand_qty` (`NUMERIC(12, 3)`), `actual_demand_qty` (`NUMERIC(12, 3)`, Nullable until horizon completes), `absolute_error` (`NUMERIC(12, 3)`, Nullable), `ape_percent` (`NUMERIC(8, 2)`, Nullable), `evaluated_at` (TIMESTAMP, Nullable).
5. **`suppliers` (New — Procurement):**
   * `id` (PK), `store_id` (FK), `name` (VARCHAR(255)), `phone_whatsapp` (VARCHAR(32)), `ondc_seller_id` (VARCHAR(128), Nullable), `default_lead_time_days` (INT, default $2$), `min_order_value_inr` (`NUMERIC(12, 2)`, default $0$), `delivery_fee_inr` (`NUMERIC(12, 2)`, default $0$), `on_time_delivery_rate` (`NUMERIC(5, 2)`, default $85.00$), `fulfillment_rate` (`NUMERIC(5, 2)`, default $90.00$), `price_stability_score` (`NUMERIC(5, 2)`, default $90.00$), `composite_reliability_score` (`NUMERIC(5, 2)`, default $88.00`), `total_orders_completed` (INT, default $0$), `is_active` (BOOLEAN).
6. **`supplier_products` (New — Supplier Catalog & Constraints):**
   * `id` (PK), `store_id` (FK), `supplier_id` (FK), `product_id` (FK), `quoted_unit_cost` (`NUMERIC(12, 2)`), `moq_qty` (`NUMERIC(12, 3)`, default $1$), `pack_size_multiple` (`NUMERIC(12, 3)`, default $1$), `lead_time_days` (INT), `last_purchased_at` (TIMESTAMP).
7. **`purchase_orders` & `purchase_order_items` (New — Smart Buy Execution):**
   * `purchase_orders`: `id` (PK), `store_id` (FK), `supplier_id` (FK), `po_number` (VARCHAR(64)), `status` (`DRAFT`, `APPROVED`, `DISPATCHED`, `PARTIALLY_RECEIVED`, `RECEIVED`, `CANCELLED`), `stated_budget_inr` (`NUMERIC(12, 2)`, Nullable), `total_amount_inr` (`NUMERIC(12, 2)`), `dispatch_channel` (`WHATSAPP`, `ONDC`, `MANUAL`), `expected_delivery_date` (DATE), `approved_by_user_id` (FK, Nullable), `approved_at` (TIMESTAMP, Nullable), `received_at` (TIMESTAMP, Nullable), `created_at` (TIMESTAMP).
   * `purchase_order_items`: `id` (PK), `purchase_order_id` (FK), `product_id` (FK), `ordered_qty` (`NUMERIC(12, 3)`), `received_qty` (`NUMERIC(12, 3)`, default $0$), `unit_cost_inr` (`NUMERIC(12, 2)`), `line_total_inr` (`NUMERIC(12, 2)`), `recommendation_reason` (TEXT).

---

## 7. VOICE PROCESSING ARCHITECTURE

```
[Client Microphone / chotu.js]
      | (1. Wake word "Chotu"/"Saarthi" or Mic Tap)
      | (2. WebAudio VAD trims leading/trailing silence)
      v
[POST /api/voice/process]
      |
      +---> [stt_client.py] (Primary: Sarvam/Whisper STT | Timeout: 5s)
      |          | (If STT fails -> Return client WebSpeech fallback signal)
      v
[Transcript Normalizer]
      | - Standardizes Devanagari/Latin numerals ("दो" / "don" / "2" -> 2)
      | - Normalizes colloquial units ("paav" -> 0.25, "ardha" -> 0.5, "dedh" -> 1.5, "dhai" -> 2.5)
      v
[Fast Deterministic Matcher vs. LLM Intent Router]
      | - Single/simple cart commands hit chat_fast_matcher.py (<100ms, 0 LLM cost)
      | - Complex multi-item / mixed-intent sentences hit LLM Orchestrator
      v
[Confidence Gate]
      |---> HIGH (>= 0.85): Update DraftBill -> Return visual + short TTS confirmation
      |---> MEDIUM (0.55 - 0.84): Trigger chat_disambiguation -> Speak top 2-3 options
      +---> LOW (< 0.55): Do not mutate cart -> Ask merchant to repeat item name
```

### Handling Noisy Shop Environments & Error Correction
1. **Utterance Chunking & Contextual Undo:** Merchants can speak $1\text{--}2$ items at a time or a full list. Saying *"Pichla item hatao"* or *"Undo"* immediately reverts the last `DraftBill` mutation using `draft_bill_undo_log.py`.
2. **TTS Audio Caching:** Common prompts (*"Bill confirm karein?"*, *"Kaunsa brand?"*) are cached locally so `sarvam_tts_client.py` is only invoked for dynamic numbers/names.

---

## 8. AI ORCHESTRATION ARCHITECTURE

### 8.1 Multi-Provider Fallback Chain
All LLM calls pass through a unified `LLMOrchestrator` service with strict JSON schema validation:
1. **Tier 1 (Primary):** Google Gemini (`gemini-2.5-flash` / configured production model) with structured JSON schema output and $4.0\text{s}$ timeout.
2. **Tier 2 (Secondary Fallback):** Anthropic Claude (`claude-3-5-haiku` / configured fallback) if Tier 1 returns HTTP $429 / 5\text{xx}$ or times out.
3. **Tier 3 (Local Deterministic Fallback):** Regex + rule-based grammar parser (`local_intent_parser.py`) capable of parsing billing commands (`[Qty] [Unit] [Item]`), Khata balance checks (`[Name] ka khata/udhaar`), and stock checks (`[Item] kitna hai`) with zero internet dependency on LLM providers.

### 8.2 Strict AI Safety Guardrails
* **No Direct Database Write Access for LLMs:** LLMs output structured intent payloads (`IntentPayload` dataclasses). Only validated Python service functions execute database mutations.
* **Post-Generation Numeric Verification Gate (`app/brain/summarizer.py`):** Before returning any LLM-generated summary of a business query, a regex extractor pulls all numerical values from the LLM text and checks that every number exists in the raw SQL result set (or its exact rounded integer/percentage equivalent). If a hallucinated number is detected, the system discards the LLM prose and returns a deterministic template formatting the exact SQL rows.

---

## 9. PRODUCT MATCHING AND ENTITY EXTRACTION

`product_matching.py` executes a **5-Stage Short-Circuiting Cascade**:

1. **Stage 1 — Exact & Barcode/SKU Match ($O(1)$):** Exact normalized string match against `Product.name`, `Product.sku_code`, or `Product.barcode` scoped to `store_id`. Confidence $= 1.00$.
2. **Stage 2 — Merchant Synonym Table Lookup (`ProductSynonym`):** Exact match against `product_synonyms.spoken_alias` for `store_id`. Confidence $= 0.98$.
3. **Stage 3 — Transliteration & RapidFuzz Lexical Matching:** Applies phonetic normalization (e.g., `ph` $\leftrightarrow$ `f`, `v` $\leftrightarrow$ `w`, vowel deduplication `"Parle Gee"` $\rightarrow$ `"parle g"`) and computes weighted `rapidfuzz.fuzz.WRatio` and `token_set_ratio`.
   * If top score $\ge 88$ and margin over second-best candidate $\ge 10$ points $\rightarrow$ Auto-match (Confidence $0.85\text{--}0.95$).
   * If top score $\in [65, 87]$ or multiple items cluster within $10$ points $\rightarrow$ Pass candidates to Stage 4.
4. **Stage 4 — Category & Store Context Re-Ranking:** When a generic category term is spoken (e.g., *"tel"*, *"atta"*, *"biscuit"*), ranks matching store SKUs using a composite score:
   $$\text{ContextScore}_i = 0.50 \cdot \text{TextSim}_i + 0.30 \cdot \text{NormSalesVelocity}_i + 0.20 \cdot \text{CustomerHistoryBoost}_i$$
   Because multiple variants exist in the store, generic category matches default to `AMBIGUOUS` status and present the top $3$ ranked variants via `chat_disambiguation.py`.
5. **Stage 5 — Synonym Persistence on Resolution:** When the merchant resolves a disambiguation prompt for a colloquial nickname, `product_synonym.py` increments the alias confirmation count; after $2$ consistent confirmations (or explicit alias creation), it promotes the alias to Stage 2.

---

## 10. BUSINESS INTELLIGENCE ENGINE

### 10.1 Grounding the Brain: Data-Health Inputs
To prevent "Garbage In, Garbage Out" in retail analytics, the BI engine integrates three primary operational streams:
1. **Counter Sales (`transactions`, `transaction_items`):** Outgoing stock and realized revenue.
2. **Stock Inwarding & Cost Tracking ("Maal Aaya" — `stock_in_service.py`):** Updates `Inventory.current_stock`, logs `Product.cost_price`, and triggers a **Margin Compression Alert** if:
   $$\frac{\text{SellingPrice} - \text{NewCostPrice}}{\text{SellingPrice}} < \frac{\text{SellingPrice} - \text{OldCostPrice}}{\text{SellingPrice}} - 0.02$$
3. **Lost Sales Capture ("Nahi Tha" — `lost_sale_service.py`):** Logs unfulfilled demand events when stock is zero.

### 10.2 The Daily Business State Engine (`state_engine.py`)
Rather than scanning millions of raw transaction rows during daytime counter queries, `state_engine.py` materializes `daily_sku_states` per store.
* **Data Completeness Score ($\text{DCS}$):** Calculates whether the store actively recorded transactions over the past $7$ days compared to its historical baseline:
  $$\text{DCS}_{\text{store}} = \min\left(1.0, \frac{\text{ActiveBillingDays}_{\text{last 7d}}}{5}\right)$$
  If $\text{DCS}_{\text{store}} < 0.60$, proactive reorder predictions are flagged as `LOW_DATA_CONFIDENCE` so the system never recommends large purchases based on incomplete counter usage.

---

## 11. DEMAND FORECASTING ARCHITECTURE

### 11.1 Censored-Demand Velocity Correction (Fixing Zero-Stockout Bias)
In retail, if an item sells $10\text{ units/day}$ for $4$ days and then stocks out for $3$ days, a naive $7$-day moving average calculates $\frac{40 + 0}{7} = 5.71\text{ units/day}$—underestimating true demand by $43\%$ and causing repeated stockouts.

Vyapar Saarthi's `forecast_engine.py` computes **Censored Daily Velocity ($V_i$)**:
$$V_i = \frac{\sum_{t \in W} \text{UnitsSold}_{i,t} + \alpha \sum_{t \in W} \text{LostSalesQty}_{i,t}}{\max\left(1, \text{DaysInStock}_{i,W}\right)}$$
Where:
* $W$ is the rolling window ($7$ or $14$ days).
* $\text{DaysInStock}_{i,W}$ is the count of days in $W$ where opening or closing stock was $> 0$.
* $\alpha = 0.80$ is a conservative dampening factor applied to spoken *"Nahi Tha"* lost-sale logs to prevent accidental over-counting.

### 11.2 Tiered Forecasting Models by Store Data Maturity
1. **Tier 0 — Cold Start ($< 7$ active days):** Uses static `Product.low_stock_threshold` only; suppresses velocity-based days-to-stockout numbers.
2. **Tier 1 — Censored Moving Average ($7\text{--}30$ active days):**
   $$V_i^{\text{blend}} = 0.60 \cdot V_{i, 7\text{d}} + 0.40 \cdot V_{i, 14\text{d}}$$
3. **Tier 2 — Day-of-Week Adjusted Exponential Smoothing ($> 30$ active days):** Applies EWMA ($\beta = 0.3$) multiplied by a store-specific day-of-week index $d_{\text{dow}} \in [0.7, 1.4]$ to capture weekend vs. weekday grocery spikes.
4. **Outlier Clamping:** Any single transaction exceeding $4\times$ normal daily velocity (e.g., a one-time festival bulk order) is winsorized (capped at $P_{95}$) when computing baseline daily velocity.

### 11.3 Stockout Prediction Formula
$$\text{DaysRemaining}_i = \frac{\text{CurrentStock}_i + \text{IncomingConfirmedPOQty}_i}{\max(0.01, V_i^{\text{blend}})}$$
An SKU enters `CRITICAL_STOCKOUT_RISK` when $\text{DaysRemaining}_i \le \text{SupplierLeadTime}_i + 1$.

---

## 12. DECISION AND RECOMMENDATION ENGINE

`decision_engine.py` translates predictions into concrete actions:

### 12.1 Target Reorder Quantity Calculation
For any SKU requiring replenishment over target coverage period $C$ (default $7\text{ days}$) with supplier lead time $L_i$ and safety stock factor $\gamma = 0.25$:
$$Q_i^{\text{raw}} = \max\left(0, \left[V_i^{\text{blend}} \times (L_i + C) \times (1 + \gamma)\right] - \left(\text{CurrentStock}_i + \text{IncomingPOQty}_i\right)\right)$$
$Q_i^{\text{raw}}$ is then rounded up to match supplier constraints ($\text{MOQ}_i$ and $\text{PackMultiple}_i$):
$$Q_i^{\text{order}} = \max\left(\text{MOQ}_i, \left\lceil \frac{Q_i^{\text{raw}}}{\text{PackMultiple}_i} \right\rceil \times \text{PackMultiple}_i\right)$$

### 12.2 Dead-Stock Detection & Cash Reallocation ("What NOT to Buy")
An SKU is flagged as **Slow / Dead Stock** if:
$$\text{DaysRemaining}_i > 30 \quad \text{AND} \quad \text{TrappedCapital}_i = \text{CurrentStock}_i \times \text{UnitCost}_i \ge \text{INR } 500$$
The Decision Engine sets `recommended_order_qty = 0`, calculates the avoided reorder spend ($\text{AvoidedSpend}_i = \text{TypicalOrderQty}_i \times \text{UnitCost}_i$), and pairs it directly with urgent fast-moving SKUs that can be funded with that saved cash.

### 12.3 Deterministic Explainability (XAI) Generator
Every recommendation object includes a structured `explanation_context` dictionary rendered via deterministic language templates (Hindi, Marathi, English) before optional LLM polishing—guaranteeing $100\%$ mathematical consistency.

---

## 13. SMART BUY OPTIMIZATION ARCHITECTURE

When a merchant requests a purchase plan for a budget $B$ (e.g., $\text{INR } 10,000$), `smart_buy_engine.py` executes a **Deterministic Constrained Priority-Knapsack Algorithm**:

### 13.1 Mathematical Formulation
1. **Filter Exclusion List:** Immediately exclude all SKUs where $\text{DaysRemaining}_i > 14$ and classify items with $\text{DaysRemaining}_i > 30$ into `avoid_buying_items`.
2. **Compute Priority Utility Score ($U_i$) for Eligible SKUs:**
   $$U_i = w_u \cdot \underbrace{\left(\frac{1}{\max(0.5, \text{DaysRemaining}_i - L_i + 1)}\right)}_{\text{Stockout Urgency}} + w_v \cdot \underbrace{\text{Norm}(V_i^{\text{blend}})}_{\text{Velocity}} + w_m \cdot \underbrace{\text{MarginPct}_i}_{\text{Profitability}}$$
   With default weights $w_u = 0.55$, $w_v = 0.30$, $w_m = 0.15$.
3. **Two-Pass Budget Allocation:**
   * **Pass 1 (Critical Stockout Protection — Min Viable Lot):** Sort SKUs with $\text{DaysRemaining}_i \le L_i + 2$ by $U_i \div \text{LotCost}_i$ descending. Allocate the minimum valid order lot ($\max(\text{MOQ}_i, \text{PackMultiple}_i)$) to prevent imminent shelf stockouts across as many critical staples as possible within budget $B$.
   * **Pass 2 (Coverage Expansion to Target $C=7$ Days):** Using remaining budget $B_{\text{rem}} = B - \sum \text{Cost}_{\text{Pass 1}}$, greedily allocate additional pack multiples in descending order of $U_i$ up to each item's full $7$-day target $Q_i^{\text{order}}$ without exceeding $B$.
4. **Output Classification:**
   * Items allocated $>0$ units $\rightarrow$ `buy_now_items`.
   * Eligible items that could not fit into $B$ $\rightarrow$ `postponed_items` (with exact rupee shortfall shown).
   * Overstocked items $\rightarrow$ `avoid_buying_items`.

---

## 14. SUPPLIER AND PROCUREMENT ARCHITECTURE

### 14.1 Dynamic Supplier Reliability Scoring (`supplier_engine.py`)
Whenever a Purchase Order is marked received (`RECEIVED` / `PARTIALLY_RECEIVED`), the supplier's metrics are updated using an exponentially weighted moving average ($\lambda = 0.25$ for new order):
* $\text{OnTimeScore} = 100$ if $\text{ActualDeliveryDays} \le \text{PromisedLeadTime}$, else $\max(0, 100 - 20 \times \text{DaysLate})$.
* $\text{FulfillmentScore} = \min\left(100, \frac{\text{TotalQtyReceived}}{\text{TotalQtyOrdered}} \times 100\right)$.
* $\text{CompositeReliability} = 0.45 \cdot \text{OnTimeRate} + 0.35 \cdot \text{FulfillmentRate} + 0.20 \cdot \text{PriceStabilityScore}$.

### 14.2 Multi-Supplier Basket Optimization
For each SKU $i$ in the `Buy Now` basket with candidate suppliers $s \in S_i$:
$$\text{EffectiveSupplierCost}_{i,s} = \left(Q_i \times \text{UnitPrice}_{i,s}\right) + \text{ExpectedStockoutPenalty}(L_{i,s}, \text{DaysRemaining}_i) + \text{ReliabilityPenalty}(R_s)$$
Where $\text{ExpectedStockoutPenalty} = \max(0, L_{i,s} - \text{DaysRemaining}_i) \times V_i^{\text{blend}} \times \text{UnitMargin}_i$.
* If $\text{DaysRemaining}_i < L_{i,s}$, a slow supplier incurs a real lost-margin penalty, naturally steering the engine toward faster, more reliable suppliers for urgent items.
* Finally, a basket consolidation pass checks whether consolidating minor single-item orders into an already-selected primary supplier saves delivery fees or meets `min_order_value_inr`.

---

## 15. BACKGROUND PROCESSING AND SCHEDULED JOBS

To keep the deployment simple and avoid external message-broker sprawl (like Kafka or RabbitMQ) for single-node/small-cluster deployments:
* **Flask CLI Commands + Cron / APScheduler Worker:**
  * `flask jobs run-daily-state`: Runs nightly at `01:00 IST` (and can be triggered on-demand for a store via API). Computes `daily_sku_states`, updates `demand_forecast_logs` actuals for completed horizons, and generates morning Copilot briefings.
  * `flask jobs cleanup-expired`: Purges expired `idempotency_keys` ($>48\text{h}$) and abandoned `draft_bills` ($>24\text{h}$).
* **Job Locking:** Uses PostgreSQL advisory locks (`pg_try_advisory_lock`) so that if multiple web workers exist, scheduled jobs execute on exactly one worker.

---

## 16. API DESIGN AND MODULE BOUNDARIES

All APIs are versioned/grouped cleanly under Flask Blueprints and return standard envelopes:
`{"success": bool, "data": {...}, "error": {"code": str, "message": str}, "meta": {"request_id": str}}`.

### Core Blueprints & Key Endpoints
1. **`voice_bp` (`/api/voice/*`):**
   * `POST /api/voice/process` — Audio/text input $\rightarrow$ STT $\rightarrow$ Intent/Cart/Query execution.
   * `POST /api/voice/tts` — On-demand Sarvam TTS audio generation.
2. **`billing_bp` (`/api/billing/*`):**
   * `GET /api/billing/draft` — Current active `DraftBill` for store/user.
   * `POST /api/billing/draft/item` — Add/update/remove item or resolve disambiguation.
   * `POST /api/billing/draft/undo` — Undo last draft action.
   * `POST /api/billing/confirm` — Requires `X-Idempotency-Key`. Finalizes bill, deducts stock, updates Khata.
3. **`inventory_bp` (`/api/inventory/*`):**
   * `POST /api/inventory/stock-in` — *"Maal Aaya"* inwarding + cost update + Margin Guard check.
   * `POST /api/inventory/lost-sale` — *"Nahi Tha"* lost-sale capture.
4. **`intelligence_bp` (`/api/intelligence/*`):**
   * `POST /api/intelligence/query` — Grounded SQL Brain Q&A.
   * `GET /api/intelligence/briefing` — Morning Copilot 3–5 action items + XAI reasons + TTS script.
   * `GET /api/intelligence/forecasts` — SKU velocity, days remaining, dead stock, and forecast accuracy telemetry.
5. **`procurement_bp` (`/api/procurement/*`):**
   * `POST /api/procurement/smart-buy` — Generates constraint-aware `SmartBuyPlan` for given `budget_inr`.
   * `POST /api/procurement/orders` — Creates `DRAFT` Purchase Orders from a Smart Buy plan.
   * `POST /api/procurement/orders/<int:po_id>/approve` — Requires Owner role + `X-Idempotency-Key`. Transitions PO to `APPROVED` and returns WhatsApp/ONDC dispatch payload.
   * `POST /api/procurement/orders/<int:po_id>/receive` — Marks PO received, updates inventory and supplier reliability score.

---

## 17. AUTHENTICATION, AUTHORIZATION, AND MULTI-TENANCY

1. **Strict Store Isolation (`store_id` Scoping):**
   * Every authenticated session/JWT carries `user_id`, `store_id`, and `role` (`OWNER` or `HELPER`).
   * `store_id` is **never** trusted from client request bodies or query parameters; it is injected exclusively from the verified server-side auth context (`g.current_store_id`).
   * All SQLAlchemy queries must filter by `store_id == g.current_store_id`.
2. **Role-Based Access Control (RBAC):**
   * `HELPER`: Allowed to operate counter voice billing, view draft bills, confirm standard bills, and log *"Nahi Tha"* lost sales.
   * `OWNER`: Full access including price edits, Khata adjustments, financial reports, Smart Buy budget planning, and Purchase Order approval.

---

## 18. SECURITY AND DATA PRIVACY

* **SQL Brain Sandboxing (`app/brain/validator.py`):**
  1. Rejects any SQL string containing `;` (multi-statement), DDL/DML keywords (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `GRANT`, `COPY`, `pg_sleep`), or system catalog tables (`pg_catalog`, `information_schema`).
  2. Enforces mandatory `store_id = :store_id` parameter binding.
  3. Executes over a read-only database transaction (`SET TRANSACTION READ ONLY`) with `SET LOCAL statement_timeout = '3000ms'`.
* **Secrets Management:** All API keys (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `SARVAM_API_KEY`, `TWILIO_AUTH_TOKEN`, `SECRET_KEY`, `DATABASE_URL`) are loaded strictly from environment variables and validated at startup.

---

## 19. FINANCIAL DATA INTEGRITY

1. **Zero-Float Policy:**
   * All Python calculations for prices, totals, taxes, discounts, Khata balances, and Smart Buy budgets must use `decimal.Decimal` with `ROUND_HALF_UP` to `0.01`.
   * All database columns for money use `db.Numeric(12, 2)`.
2. **Database-Level Row Locking:**
   * During `billing_engine.confirm_bill()`, matching `Inventory` rows are locked via `with_for_update()` in deterministic `product_id` ascending order (preventing AB-BA deadlocks) before checking stock and decrementing.
3. **Append-Only Audit Ledgers:**
   * Every change to `Inventory.current_stock` must have a corresponding immutable row in `inventory_movements`.
   * Every change to a customer's credit balance must have a corresponding immutable row in `khata_entries`.

---

## 20. ERROR HANDLING AND RELIABILITY

* **Fail-Fast Production Database Check:** If `FLASK_ENV == 'production'` and `DATABASE_URL` is unset or unreachable, the application must refuse to boot with a clear fatal log rather than silently falling back to an ephemeral local SQLite file.
* **Circuit Breakers on External APIs:** External calls (STT, TTS, LLM, Twilio) use explicit timeouts and circuit-breaker wrappers so third-party outages degrade gracefully to local/touch fallbacks within $<2\text{ seconds}$.

---

## 21. LOGGING, MONITORING, AND OBSERVABILITY

* **Structured JSON Logging:** Every HTTP request generates a `request_id` (UUID) logged alongside `store_id`, `user_id`, `endpoint`, `latency_ms`, and `status_code`.
* **AI & Matching Telemetry:** Log `stt_latency_ms`, `llm_provider_used`, `fallback_triggered`, `product_match_tier` (`EXACT`, `SYNONYM`, `FUZZY`, `AMBIGUOUS`), and `brain_numeric_verification_passed` to monitor real-world voice and AI reliability.

---

## 22. TESTING STRATEGY

1. **Unit Tests (`tests/unit/`):**
   * Decimal math invariants in `billing_engine`, `khata_engine`, `forecast_engine`, and `smart_buy_engine`.
   * 5-stage product matcher & Hinglish numeral/unit normalizer.
   * Censored-demand velocity formula and dead-stock threshold logic.
2. **Integration Tests (`tests/integration/`):**
   * Full Draft $\rightarrow$ Confirm $\rightarrow$ Undo billing lifecycle with database assertions on `Transaction`, `InventoryMovement`, and `KhataEntry`.
   * Idempotency middleware tests verifying duplicate `X-Idempotency-Key` requests return cached responses without double-mutating stock.
   * Multi-tenant isolation tests proving Store A cannot read, bill, or query Store B's data.
   * SQL Brain injection & numeric hallucination gate tests.
3. **End-to-End Workflow Tests (`tests/e2e/`):**
   * Complete loop: Counter Sales + *"Nahi Tha"* + *"Maal Aaya"* $\rightarrow$ `state_engine` snapshot $\rightarrow$ `forecast_engine` prediction $\rightarrow$ `smart_buy_engine` budget optimization $\rightarrow$ PO approval $\rightarrow$ PO receiving & supplier reliability update.

---

## 23. DEPLOYMENT AND PRODUCTION INFRASTRUCTURE

* **Containerized Modular Monolith:** Single Docker image running Gunicorn (`4` sync/gthread workers) behind Nginx/reverse proxy, connected to managed **PostgreSQL 15+**.
* **Startup Pipeline:** Container entrypoint runs `flask db upgrade` (Alembic migrations) and `flask verify-config` before starting Gunicorn workers.
* **Scheduled Worker:** Secondary lightweight container (or cron process sharing the same image) executing `flask jobs run-daily-state`.

---

## 24. SCALABILITY AND PERFORMANCE CONSIDERATIONS

* **Composite Indexing:** Every high-volume table (`transactions`, `inventory_movements`, `khata_entries`, `daily_sku_states`, `lost_sales`) is indexed on `(store_id, created_at DESC)` and `(store_id, product_id, snapshot_date DESC)`.
* **O(1) Analytics via State Snapshots:** Because daytime Copilot briefings and Smart Buy plans query pre-computed `daily_sku_states` rather than raw historical transactions, Smart Buy optimization for a store with $2,000$ SKUs completes in $<150\text{ ms}$ in pure Python.

---

## 25. EXTERNAL INTEGRATIONS

1. **WhatsApp Order Dispatch Adapter (`app/services/dispatch_adapters.py`):** Formats an approved `PurchaseOrder` into a localized Hindi/Marathi/English order summary and generates both a `https://wa.me/<supplier_phone>?text=...` deep link for instant merchant one-tap sending and an optional Twilio WhatsApp Business API server dispatch.
2. **ONDC DigiDukaan Adapter Stub (`app/services/ondc_adapter.py`):** Clean interface (`search_catalog()`, `create_cart()`, `submit_order_draft()`) mapping an approved `PurchaseOrder` to ONDC Beckn protocol payloads (`on_search`, `on_select`, `on_init`, `on_confirm`) so open-commerce rails can plug in without modifying `smart_buy_engine.py`.

---

## 26. TECHNICAL RISKS AND ARCHITECTURAL SAFEGUARDS

| Technical Risk | Impact if Unmitigated | Architectural Safeguard |
| :--- | :--- | :--- |
| **Silent SQLite fallback in production** | Complete data loss on container restart. | Fail-fast startup check in `config.py` when `FLASK_ENV=production`. |
| **In-memory cart/session state across workers** | Cart items disappear mid-conversation when load-balanced across Gunicorn workers. | Persist all active carts and disambiguation states in PostgreSQL `draft_bills`. |
| **Double stock deduction on shaky 4G retries** | Corrupted inventory and duplicate customer bills/Khata debits. | Mandatory `X-Idempotency-Key` middleware backed by `idempotency_keys` table + `SELECT FOR UPDATE` row locks. |
| **LLM numeric hallucination in financial Q&A** | Merchant loses trust due to invented revenue or stock figures. | Deterministic SQL generation + post-summary regex numeric verification gate in `summarizer.py`. |
| **Zero-stockout bias in demand forecasting** | Out-of-stock items show $0$ sales, causing the system to think demand dropped to $0$. | Censored-demand velocity formula excluding zero-stock days from denominator + *"Nahi Tha"* lost-sale capture. |
| **Uncontrolled AI purchasing** | Financial loss from unverified supplier orders. | Strict state machine requiring authenticated `OWNER` approval before any PO transitions out of `DRAFT`. |