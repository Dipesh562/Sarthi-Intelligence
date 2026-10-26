# PROJECT_OVERVIEW.md — Vyapar Saarthi AI System Overview

---

## 1. Executive Summary

**Vyapar Saarthi AI** is a voice-first Point of Sale (POS), billing, inventory management, and Khata (customer credit ledger) system engineered for Kirana stores and retail merchants across India.

Merchants can create bills, check stock, and manage customer credit using spoken **Hinglish, Hindi, or English** voice commands. The backend normalizes phonetic Indian product names, fuzzy-matches them against a live catalog, generates itemized draft bills, and deducts inventory automatically on checkout.

---

## 2. Core Business Problems Solved

| Problem | Vyapar Saarthi AI Solution |
| :--- | :--- |
| **Slow counter billing** | Multi-item voice commands converted to draft bills in under 1.5 seconds |
| **Spelling & regional name barriers** | Phonetic + fuzzy matching handles *"Fortune Tel"*, *"Tata Namak"*, *"Cheeni"* |
| **Khata credit tracking errors** | `KhataEntry` records every Udhaar and Jama, linked to specific invoices |
| **Unnoticed stockouts** | `Inventory.is_low_stock` triggers alerts when `quantity_on_hand ≤ low_stock_threshold` |
| **Bulk data entry overhead** | CSV bulk import with header auto-mapping and validation error reporting |
| **Duplicate payment accidents** | `idempotency_key` required on all billing confirm and payment endpoints |

---

## 3. Key Functional Modules

### 🎙️ 1. Voice-First Billing Engine (3-Checkpoint Architecture)
- **Multi-Modal Input**: Audio uploads (WAV, WebM) via `/api/v1/voice/transcribe` or pre-transcribed text via `/api/v1/voice/process_bill`.
- **Checkpoint 1 (STT Reliability & Retry)**: Detects STT failures or low confidence (<0.60) and triggers clear audio prompts with automatic mic reactivation.
- **Checkpoint 2 (Product Clarification & Disambiguation)**: When an item matches multiple products (60-84% fuzzy score) or is ambiguous, the system prompts the merchant with selectable candidate buttons and vocalized options at **1.25x voice pace**, saving confirmed corrections via `POST /api/v1/voice/feedback`.
- **Checkpoint 3 (Pre-Checkout Read-Back Modal)**: Displays item breakdown and speaks full bill read-back at **1.25x voice pace** for fast verbal confirmation before stock deduction.
- **AI Intent Classification**: Parses intents: `create_bill`, `check_stock`, `business_query` (with instant query redirection to the Assistant).
- **Entity Extraction**: Extracts product names, `quantity`, and measurement units per spoken item.
- **Referential Resolution**: Handles follow-up phrases like *"aur do"* or *"add 2 more"* by resolving to the last matched product via `MerchantCartSession`.
- **Merchant Feedback Learning**: When a merchant clarifies an ambiguous item via `/api/v1/voice/feedback`, the system records a `ProductSynonym` and increments its `evidence_count` for future auto-matching.
- **Spoken Audio Feedback**: `VoiceFeedbackService` generates Hindi/Hinglish confirmation strings read back to the merchant via Sarvam AI TTS (or native browser fallback).

### 📦 2. Product Catalog & Inventory Management
- **Product Model**: Stores `name`, `normalized_name`, `price`, `cost_price`, `unit`, `category`, `brand`, `sku`, `barcode`, `image_url`, and `is_active` flag.
- **Separate Inventory Table**: `Inventory` (one-to-one with `Product`) holds `quantity_on_hand`, `low_stock_threshold`, with computed properties `is_low_stock` and `stock_status` (`"in_stock"`, `"low_stock"`, `"out_of_stock"`).
- **Movement Log**: Every stock change (`SALE`, `STOCK_IN`, `STOCK_OUT`, `ADJUSTMENT`, `RETURN`) is recorded in `InventoryMovement` with `previous_stock` and `new_stock` for full audit trail.
- **Manual Adjustments**: Owner-only `PATCH /api/v1/inventory/<product_id>` writes an `InventoryAdjustment` record.
- **CSV Bulk Pipeline**: Bulk catalog preview and import via `/api/v1/products/import/preview` and `/api/v1/products/import/confirm`.

### 💳 3. Customer Khata (Credit Ledger)
- **Customer Profile**: Stores `name` and `phone` (per-store, not globally unique). No built-in `credit_limit` or `current_balance` fields — balance is computed dynamically from `KhataEntry` records.
- **Khata Entry Types**: `'credit'` (Udhaar — goods given on credit) or `'payment'` (Jama — payment collected).
- **Payment Recording**: `POST /api/v1/payments` with mandatory `idempotency_key` to prevent double payments.
- **Every entry is linked to**: `customer_id`, `store_id`, optional `txn_id`, and `recorded_by_user_id`.

### 🧾 4. Billing, Draft Bills & Digital Receipts
- **Draft Bill Lifecycle**:
  1. `POST /api/v1/billing/create` — Creates a `DraftBill` with JSON line items, `subtotal`, and `total`.
  2. `POST /api/v1/billing/confirm` — Finalizes draft: deducts inventory, creates `Transaction` + `TransactionItem` records, creates `KhataEntry` if `payment_status = 'udhaar'`.
  3. `DELETE /api/v1/billing/<draft_bill_id>` — Voids a draft before confirmation.
- **Idempotency**: `BillingIdempotency` table prevents duplicate `confirm` calls using a `cache_key`.
- **Payment Modes**: `'paid'` (cash/UPI/direct) or `'udhaar'` (credit — requires `customer_id`).
- **Digital Receipts & WhatsApp Sharing**:
  - `GET /api/v1/receipts/<txn_id>/view`: Clean printable thermal-style invoice preview.
  - One-click WhatsApp dispatch (`wa.me`) formatting line items, totals, and shop details directly into customer chat.
- **Transaction Adjustments**: `TransactionAdjustment` records voids, item corrections, and refunds against confirmed transactions.

### 🏬 5. Multi-Store Architecture & Isolation
- **Multi-Store Ownership**: Shop owners can create, manage, switch, and delete multiple store outlets (`OwnerStore` model).
- **Session & Header Store Context**: Active store context is selected via `session['active_store_id']` or `X-Store-ID` header.
- **Store Data Isolation**: All products, inventory, customers, transactions, and sales analytics are strictly filtered by active `store_id`.

### 🛡️ 6. Resilient Infrastructure & Production Operations
- **Self-Healing Database Boot**: Automatically falls back from PostgreSQL to local SQLite if connection fails and auto-syncs SQLite columns.
- **Automatic Seed Gate**: Seeds FMCG demo inventory on boot if `Product` table is empty and `SEED_DEMO=true`.
- **Role & Access Control**: `'owner'` role enforced via `@require_role('owner')` decorator.
- **PWA Support**: Serves `/manifest.json` and `/sw.js` for Progressive Web App installation on mobile.
- **Error Monitoring**: Optional Sentry SDK integration (skipped if `SENTRY_DSN` starts with `'mock'`).

### 🤖 7. Chotu AI Action Chatbot & Hybrid Intelligence Engine
- **Unified Always-Active Assistant**: Fully unified conversational companion with hands-free wake word (*"Hey Chotu"*, *"Chotu"*, *"Saarthi"*, Devanagari *"छोटू"*), 8-second listening window, and acoustic echo cancellation.
- **Instant SQL Short-Circuit (<5ms)**: Top reference chips (*Today's sales?*, *Yesterday's sales?*, *Today's bill count?*, *Top selling product?*, *Low stock items?*, *Customer udhaar?*) and common spoken phrases execute direct parameterized SQLAlchemy queries with zero Gemini calls and 100% mathematical precision.
- **23 Specialized Business Tools**: 9 read tools (stock, sales summaries, profit, low-stock, khata, cart) and 14 write tools (cart item manipulation, prices, stock adjustments, customer creation).
- **Two-Phase Action Proposals**: Cart additions execute immediately; sensitive state changes (price change, stock adjustment, draft bill voiding) present an interactive preview card requiring user confirmation. High-risk voice confirm requires wake phrase (*"Hey Chotu haan"*) or UI button click.
- **Multi-Step Cart Undo Engine**: Reversible draft cart modifications are snapshot into `draft_bill_undo_logs` with SHA-256 state hashes for instant undo.
- **Sarvam AI Text-to-Speech (TTS)**: Authentic Indian accent voice synthesis (`aayan` persona via `bulbul:v4-flash`) with LRU audio caching, configurable speed (`SARVAM_TTS_PACE`), **1.25x pace** for bill read-back and product clarifications, and resilient browser SpeechSynthesis fallback.
- **Google Gemini 3.x Flash Fallback**: General queries, conversational business advice, and complex questions invoke `gemini-3-flash-preview` / `gemini-3.1-flash-lite` with token-bucket rate limiting (`GeminiLimiter`) and strict prompt privacy (no customer balances, phone numbers, or inventory dumps exposed).

### 🧠 8. "Ask Anything" Text-to-SQL Analytics Engine (Brain)
- **Natural Language Retail Intelligence**: Shop owners ask analytical business questions in spoken or typed Marathi, Hindi, Hinglish, or English (e.g., *"Last 3 days madhe konte products kami vikle?"*, *"Is mahine ka profit kitna hua?"*, *"Kis customer ka sabse zyada udhaar baki hai?"*, *"Sunday ko kitni sale hoti hai?"*).
- **7 Store-Scoped Logical Views**: Dual-dialect (SQLite & PostgreSQL) Common Table Expressions (CTEs) ensure strict multi-store isolation:
  1. `v_sales`: Store-scoped receipts with IST date, weekday, hour, customer name, payment status.
  2. `v_sale_items`: Itemized line totals, cost price, and line profit.
  3. `v_products`: Active catalog with selling price, cost price, margins, and stock status.
  4. `v_stock_moves`: Audit trail of stock deductions, additions, and adjustments.
  5. `v_customers`: Store customer ledger totals, outstanding balance, and purchase frequency.
  6. `v_khata_entries`: Itemized Udhaar and Jama ledger entries with transaction links.
  7. `v_price_changes`: Audit trail of product price revisions.
- **Automatic IST Boundary Injections**: Named parameters (`:today`, `:yesterday`, `:week_start`, `:month_start`, `:last_month_start`, `:last_month_end`, `:days_ago_7`, `:days_ago_30`, `:year_start`) ensure date calculations are timezone-accurate without SQL date-math dialect incompatibilities.
- **`sqlglot` AST Security Validation**: Deny-by-default AST parser that forbids write operations (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`), system tables (`sqlite_master`, `pg_tables`), user CTEs, window functions, and functions outside a strict whitelist (`SUM`, `COUNT`, `AVG`, `MIN`, `MAX`, `ROUND`, `COALESCE`). Limits row returns ($\le$ 200) and restricts join depth ($\le$ 5).
- **Dual-Dialect Defense-in-Depth Execution**:
  - SQLite: Enforces `PRAGMA query_only = ON;` per query, with a mandatory `finally: PRAGMA query_only = OFF;` reset block.
  - PostgreSQL: Enforces `SET TRANSACTION READ ONLY;`.
  - Progress handler interrupt enforces execution timeout caps (default 3000ms).
- **Zero-LLM Summary Generation (Privacy by Architecture)**: Gemini is provided only the schema view definitions to generate SQL. Query results from the merchant's database are **never** transmitted to Gemini; natural language summaries are generated 100% locally in Python with Indian numbering formatting (`₹1,23,456.00`).
- **Interactive UI**: Dedicated interface at `/brain/ask` with Web Speech API speech-to-text, responsive tables, CSV download, SQL inspect accordion, and Chart.js line/bar charts.
- **Evaluation Harness & CLI**: Includes `scripts/dev_brain_cli.py` for terminal inspection and `scripts/eval_brain_sql.py` executing 47 golden test queries (`eval/brain_sql_golden.yaml`) with 100% attack blocking and 100% valid query execution.

---

## 4. Technology Stack

```
+-----------------------------------------------------------------------+
|                       VYAPAR SAARTHI AI STACK                         |
+-----------------------------------------------------------------------+
| Backend Framework | Python 3.10+ / Flask (Application Factory, 18 BPs)|
| ORM Layer         | SQLAlchemy (22 Models: 21 core + BrainQueryLog)    |
| Database          | PostgreSQL (Production) / SQLite (Local Fallback)  |
| Text-to-SQL Engine | sqlglot AST Validator, CTE Views, Dual Executor    |
| Migration Engine  | Flask-Migrate / Alembic                            |
| Auth & Security   | Flask-Login, werkzeug.security (Scrypt Hashing)    |
| Role Control      | Custom @require_role('owner') decorator            |
| Multi-Tenancy     | Per-Store Data Isolation & OwnerStore Junction     |
| NLP & Matching    | RapidFuzz, sqlglot, Gemini 3.x Flash, Sarvam TTS,  |
|                   | Anthropic Claude fallback, Local Kirana Regex      |
| Voice Pipeline    | Default 'legacy': Web Speech API + Local Regex     |
| Voice Synthesis   | Sarvam AI TTS (bulbul:v4-flash, aayan persona)     |
| Monitoring        | Sentry SDK (Optional, Flask Integration)           |
| Test Framework    | 263 Automated Tests (255 Pytest + 8 Node.js JS)    |
| PWA               | Service Worker (/sw.js) + Web App Manifest         |
+-----------------------------------------------------------------------+
```

---

## 5. Repository File Structure

```
d:/projectss/Vypaar sarthi/
├── app/                            # Main Application Package
│   ├── brain/                      # "Ask Anything" Text-to-SQL Analytics Engine
│   │   ├── registry.py             # 7 Store-Scoped Logical Views (Dual Dialect)
│   │   ├── validator.py            # sqlglot AST Security Validator
│   │   ├── executor.py             # Dual-Dialect Defense-in-Depth SQL Executor
│   │   ├── generator.py            # Gemini Text-to-SQL + Repair Loop
│   │   ├── summarizer.py           # Multilingual Zero-LLM Python Summarizer
│   │   ├── entity_hints.py         # Pre-LLM Product/Customer Disambiguation
│   │   ├── models.py               # BrainQueryLog Audit Model
│   │   └── routes.py               # REST API & Web UI Routes (/brain/ask)
│   ├── models/                     # SQLAlchemy Data Models (22 Models)
│   │   ├── user.py                 # User (owner role, phone-based login, accessible_store_ids)
│   │   ├── store.py                # Store (name, phone, gstin, is_active)
│   │   ├── owner_store.py          # OwnerStore (owner_id to store_id junction table)
│   │   ├── product.py              # Product (normalized_name, price, is_active)
│   │   ├── product_synonym.py      # ProductSynonym (term, maps_to_product_id, evidence_count)
│   │   ├── inventory.py            # Inventory (quantity_on_hand, low_stock_threshold)
│   │   ├── inventory_movement.py   # InventoryMovement (SALE/STOCK_IN/ADJUSTMENT/RETURN)
│   │   ├── inventory_adjustment.py # InventoryAdjustment (manual owner corrections)
│   │   ├── customer.py             # Customer (name, phone — balance computed from KhataEntry)
│   │   ├── khata.py                # KhataEntry (credit/payment, recorded_by_user_id)
│   │   ├── transaction.py          # Transaction, TransactionItem, TransactionAdjustment
│   │   ├── draft_bill.py           # DraftBill, BillingIdempotency
│   │   ├── voice_session.py        # VoiceSession (transcript, resolved_intent, needed_clarification)
│   │   ├── chat_session.py         # ChatSession (active assistant session state, pending confirmations)
│   │   ├── chat_turn.py            # ChatTurn (turn-by-turn messages, tool calls, status)
│   │   ├── chat_action_log.py      # ChatActionLog (idempotent tool execution audit trail)
│   │   ├── draft_bill_undo_log.py  # DraftBillUndoLog (cart snapshot stack with SHA-256 hash checks)
│   │   └── price_change_log.py     # PriceChangeLog (audit log for price changes)
│   ├── routes/                     # Flask Blueprint Route Handlers (18 Blueprints)
│   │   ├── main.py                 # main_bp — HTML index, /manifest.json, /sw.js
│   │   ├── auth.py                 # auth_bp — /register_owner, /login, /logout, /me
│   │   ├── stores.py               # stores_bp — store CRUD, active session switch, delete
│   │   ├── voice.py                # voice_bp — /transcribe, /process_bill, /feedback
│   │   ├── billing.py              # billing_bp — /create, /confirm, DELETE /<id>
│   │   ├── chat.py                 # chat_bp — Chotu AI Action Chatbot (/turn, /confirm, /cancel, /session)
│   │   ├── products.py             # products_bp — CRUD + search
│   │   ├── inventory.py            # inventory_bp — stock levels, PATCH adjust, history
│   │   ├── inventory_csv.py        # inventory_csv_bp — /api/v1/products/import (CSV preview & confirm)
│   │   ├── customers.py            # customers_bp — customer CRUD + khata ledger
│   │   ├── payments.py             # payments_bp — POST /api/v1/payments (idempotent)
│   │   ├── receipts.py             # receipts_bp — invoice generation
│   │   ├── sales.py                # sales_bp — reporting & analytics
│   │   ├── alerts.py               # alerts_bp — low stock notifications
│   │   ├── ai.py                   # ai_bp — direct AI assistant queries
│   │   ├── assistant.py            # assistant_bp — conversation assistant
│   │   ├── health.py               # health_bp — /health system status
│   │   └── (app/brain/routes.py)   # brain_bp — /api/v1/brain/sql/ask, /history, /brain/ask
│   ├── services/                   # Decoupled Core Business Logic
│   │   ├── ai_orchestration.py     # NLP intent & entity extraction
│   │   ├── chat_fast_matcher.py    # Sub-millisecond direct SQL matcher for common store queries
│   │   ├── chat_gemini_client.py   # Gemini 3.x Flash client with fallback chain & prompt privacy
│   │   ├── chat_executor.py        # Chat action dispatcher & 2-phase confirmation orchestrator
│   │   ├── chat_tools.py           # Read & write tool implementations (9 read tools)
│   │   ├── chat_write_tools.py     # Write tool implementations (14 write tools)
│   │   ├── chat_cart_engine.py     # Draft bill cart mutation engine
│   │   ├── chat_disambiguation.py  # Product ambiguity resolution service
│   │   ├── chat_formatters.py      # Hinglish & Hindi merchant response formatters
│   │   ├── confirm_parser.py       # Verbal confirmation parser ("ha", "theek hai", "yes", "nahi")
│   │   ├── date_resolver.py        # Natural language date resolver ("aaj", "kal", "last 7 days")
│   │   ├── gemini_limiter.py       # Rate limiter for Gemini API calls (daily + RPM caps)
│   │   ├── product_matching.py     # 4-tier fuzzy + phonetic matching engine
│   │   ├── sarvam_tts_client.py    # Sarvam AI TTS client (bulbul:v4-flash, aayan voice)
│   │   ├── billing_engine.py       # Draft bill creation, confirm, void
│   │   ├── khata_engine.py         # Udhaar/Jama ledger & balance computation
│   │   ├── inventory_engine.py     # Manual stock adjustment logic
│   │   ├── query_router.py         # BusinessAssistantQueryRouter — local SQL templates
│   │   ├── stt_client.py           # Speech-to-Text audio transcription
│   │   ├── voice_feedback.py       # Hinglish spoken confirmation generator
│   │   └── cart_session.py         # In-memory per-store cart session state
│   ├── templates/                  # Frontend Web Interface
│   │   ├── index.html              # Main kirana POS & Chotu assistant interface
│   │   └── brain/ask.html          # "Ask Anything" text-to-SQL analytics interface
│   ├── utils/
│   │   └── decorators.py           # @require_role('owner') role-based access control
│   ├── extensions.py               # Shared db, login_manager, migrate instances
│   └── __init__.py                 # create_app() factory + DB fallback + seed boot
├── eval/                           # Golden Evaluation Dataset
│   └── brain_sql_golden.yaml       # 47 Golden Queries (37 Valid + 10 Attacks)
├── scripts/                        # Diagnostic & CLI Utilities
│   ├── dev_brain_cli.py            # Developer Text-to-SQL Terminal Debugger
│   └── eval_brain_sql.py           # Automated Golden SQL Evaluation Harness
├── static/                         # Assets & Frontend Code
│   ├── brain/brain.css             # Text-to-SQL Dark/Emerald UI Styles
│   ├── brain/brain.js              # Speech recognition, chart & table rendering
│   └── js/chotu.js                 # Chotu AI Assistant Frontend Controller
├── instance/
│   └── vyapar_saarthi_dev.db       # Local SQLite dev database
├── migrations/                     # Alembic migration scripts
├── seed/
│   ├── load_seed.py                # run_seed_in_context() — seeds FMCG demo catalog
│   ├── seed_inventory.csv          # Source CSV seed data
│   └── seed_inventory.sql          # Raw SQL seed script
├── tests/                          # 263 Automated Tests (255 Pytest + 8 Node.js)
│   ├── brain/                      # 114 Text-to-SQL Tests (AST, execution, hints, routes)
│   └── js/                         # Node.js Controller Tests
├── .env                            # Environment variable configuration
├── config.py                       # Flask Config class (DB fallback, SEED_DEMO, LLM keys)
├── requirements.txt                # Python package dependencies
├── run.py                          # Server entry point
└── start.bat                       # Windows launch batch script
```
