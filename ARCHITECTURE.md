# ARCHITECTURE.md — System Architecture & Component Design

---

## 1. End-to-End System Architecture

```
+---------------------------------------------------------------------------------------+
|                                  USER INTERFACE                                       |
|              (Web Browser POS / Mobile PWA / Counter Microphone Audio)                |
+---------------------------------------------------------------------------------------+
                                           |
                                    HTTP REST / JSON
                                           v
+---------------------------------------------------------------------------------------+
|                         FLASK APPLICATION FACTORY (app/__init__.py)                   |
|                                                                                       |
|  Security & Auth Layer:                                                               |
|   ├── Flask-Login (@login_required)         — Session-based authentication           |
|   ├── werkzeug.security                     — Scrypt password hashing                |
|   ├── HTTP-Only Lax session cookies         — XSS & CSRF protection                  |
|   └── @require_role('owner')                — Role-based route access control        |
|                                                       |  Blueprint API Routing Layer (18 Blueprints):                                         |
|  +-----------------------+---------------------------+------------------------------+ |
|  | Blueprint             | URL Prefix                | Purpose                      | |
|  +-----------------------+---------------------------+------------------------------+ |
|  | main_bp               | / (root)                  | HTML index, /manifest.json,  | |
|  |                       |                           | /sw.js (PWA service worker)  | |
|  | auth_bp               | /api/v1/auth              | Register owner/helper, login | |
|  | stores_bp             | /api/v1/stores            | Store creation, switch & del | |
|  | voice_bp              | /api/v1/voice             | STT transcribe, voice bill,  | |
|  |                       |                           | feedback, Sarvam TTS (/tts)   | |
|  | billing_bp            | /api/v1/billing           | Create/confirm/void drafts   | |
|  | products_bp           | /api/v1/products          | Catalog CRUD & search        | |
|  | inventory_bp          | /api/v1/inventory         | Stock levels, adjust, history| |
|  | inventory_csv_bp      | /api/v1/products/import   | CSV bulk catalog import      | |
|  | customers_bp          | /api/v1/customers         | Customer profiles & Khata    | |
|  | payments_bp           | /api/v1/payments          | Idempotent Udhaar payment    | |
|  | receipts_bp           | /api/v1/receipts          | HTML receipts & WhatsApp URL | |
|  | sales_bp              | /api/v1/sales             | Sales reporting & analytics  | |
|  | alerts_bp             | /api/v1/alerts            | Low stock notifications      | |
|  | ai_bp                 | /api/v1/ai                | Direct AI assistant queries  | |
|  | assistant_bp          | /api/v1/assistant         | Conversation assistant       | |
|  | chat_bp               | /api/v1/chat              | Chotu Action Chatbot & turns | |
|  | brain_bp              | /api/v1/brain, /brain/ask | "Ask Anything" Text-to-SQL   | |
|  | health_bp             | /health                   | System healthcheck           | |
|  +-----------------------+---------------------------+------------------------------+ |
|                                                                                       |
|  Decoupled Domain Services Layer (app/services/):                                     |
|   ├── STTClient                  — Audio-to-text transcription                       |
|   ├── AIOrchestrationService     — Voice billing intent parser (Pure local regex in legacy mode) |
|   ├── ToolRouter & WriteTools    — 23 structured business tools with RBAC validation |
|   ├── ChatFastMatcher            — Sub-millisecond direct SQL matcher for reference chips |
|   ├── ChatGeminiClient           — Privacy-preserving function calling with Gemini chain |
|   ├── GeminiLimiter              — Token-bucket rate limiter with exponential backoff & jitter |
|   ├── ConfirmParser              — Multi-language verbal confirmation grammar parser |
|   ├── DateResolver               — Relative & natural language date boundary calculator |
|   ├── DraftBillUndoEngine        — Multi-step reversible undo engine for draft bills |
|   ├── ProductMatchingEngine      — 4-tier fuzzy/phonetic product lookup              |
|   ├── SarvamTTSClient            — Realistic Indian voice synthesis with LRU caching |
|   ├── BillingEngine              — Draft bill lifecycle (create/confirm/void)        |
|   ├── KhataEngine                — Udhaar/Jama balance computation                  |
|   ├── InventoryEngine            — Manual stock adjustment with audit log            |
|   ├── QueryRouter                — Local SQL business query templates (sales, stock) |
|   ├── VoiceFeedbackService       — Hinglish spoken confirmation generator            |
|   └── MerchantCartSession        — In-memory per-store cart state                    |
+---------------------------------------------------------------------------------------+
                                           |
                                    SQLAlchemy ORM
                          (BigInteger with SQLite Integer variant)
                                           v
+---------------------------------------------------------------------------------------+
|                                PERSISTENCE LAYER                                      |
|   Primary: PostgreSQL (Production / Cloud)                                            |
|   Fallback: SQLite (vyapar_saarthi_dev.db — auto-activated on DB failure)             |
+---------------------------------------------------------------------------------------+

---

## 2. Application Factory Pattern (`create_app`)

Defined in [app/__init__.py](file:///d:/projectss/Vypaar%20sarthi/app/__init__.py), the factory:

1. **Accepts a config object or dict**: Supports plain `Config` class for production or inline `dict` overrides for test isolation (`TESTING=True`).
2. **Initializes extensions**: `db.init_app()`, `login_manager.init_app()`, `migrate.init_app(app_obj, db)`.
3. **Conditionally loads Sentry**: Only initializes `sentry_sdk` if `SENTRY_DSN` is set **and** does not start with `'mock'` (prevents accidental Sentry calls during testing).
4. **Registers all 16 blueprints**.
5. **Registers a global HTTP 500 error handler** that returns sanitized JSON, preventing stack traces leaking to clients.
6. **Runs database boot sequence** inside `app_obj.app_context()`:
   - Imports all models to register them with SQLAlchemy.
   - Calls `db.create_all()`. If this raises any exception (e.g., PostgreSQL unreachable), it:
     - Overrides `SQLALCHEMY_DATABASE_URI` to `sqlite:///vyapar_saarthi_dev.db`.
     - Calls `db.engine.dispose()` to close dead connection pool.
     - Calls `db.create_all()` again on the SQLite database.
   - If `TESTING` is False and `SEED_DEMO` is True, checks `Product.query.count() == 0` and calls `run_seed_in_context()` from `seed/load_seed.py`.

---

## 3. Database Column Type Strategy

All primary and foreign key columns use:
```python
db.BigInteger().with_variant(db.Integer, "sqlite")
```
This ensures **PostgreSQL receives `BIGINT`** (for scale) while **SQLite falls back to `INTEGER`** (which SQLite requires for `AUTOINCREMENT` primary keys). This is used consistently across all 16 models.

---

## 4. Inventory Architecture: Separation of Concerns

Stock is tracked through **three separate tables** to maintain clean audit trails:

| Table | Purpose |
| :--- | :--- |
| `inventory` | Current `quantity_on_hand` and `low_stock_threshold` (one-to-one with `Product`) |
| `inventory_movements` | Immutable log of every stock change: type (`SALE`, `STOCK_IN`, `STOCK_OUT`, `ADJUSTMENT`, `RETURN`), `previous_stock`, `new_stock` |
| `inventory_adjustments` | Owner-only manual correction records with `quantity_delta` and `reason` |

---

## 5. Billing Lifecycle: Draft → Confirm → Transaction

The billing process follows a two-phase commit pattern:

```
Phase 1 — Draft (tentative)
  POST /api/v1/billing/create
  └── Creates DraftBill (line_items_json, subtotal, total)
  └── Checks product existence but does NOT deduct stock yet
  └── Returns draft_bill_id

Phase 2 — Confirm (atomic)
  POST /api/v1/billing/confirm
  ├── Validates idempotency_key against BillingIdempotency table
  ├── If 'udhaar': validates customer_id is provided
  ├── Deducts inventory (checking for INSUFFICIENT_STOCK)
  ├── Creates Transaction + TransactionItem records
  ├── If 'udhaar': creates KhataEntry of type 'credit'
  └── Returns txn_id, invoice_number

Phase 3 — Digital Receipt & WhatsApp Dispatch (optional)
  ├── GET /api/v1/receipts/<txn_id>/view (Printable thermal-style HTML invoice)
  └── wa.me WhatsApp URL formatting with line items, total, and merchant greeting
```

---

## 6. User Role Architecture

Two roles exist — `'owner'` and `'helper'` — enforced at route level:

```python
@require_role('owner')  # decorator in app/utils/decorators.py
def adjust_inventory(product_id): ...
```

- **Owner**: Full access — can register helpers, adjust inventory manually, view all reports.
- **Helper**: Can create bills, process voice commands, record payments. Cannot adjust stock or register new users.

---

## 7. PWA (Progressive Web App) Support

The `main_bp` blueprint serves two additional routes:
- **`GET /manifest.json`**: Returns a JSON PWA manifest (`name`, `short_name`, `start_url`, `display: standalone`, `theme_color: #0ea5e9`).
- **`GET /sw.js`**: Returns a Network-First Service Worker JavaScript file that enables offline fallback via cache.

---

## 8. Business Query & Assistant Architecture

The Business Assistant (`POST /api/v1/assistant/query`) follows a decoupled, grounded architecture:

```
User (Voice or Text)
  │
  ▼
Frontend Assistant UI (index.html)
  │ ── Sends { question, language }
  ▼
Assistant Blueprint (app/routes/assistant.py)
  │
  ▼
BusinessAssistantQueryRouter (app/services/query_router.py)
  ├── 1. Language Resolution (_resolve_language): Marathi, Hindi, English
  ├── 2. Time Window Calculation (_get_time_window): Store IST date bounds → UTC range
  ├── 3. Intent & Entity Extraction: metric, time_range, candidate product
  ├── 4. Product Matching (ProductMatchingEngine.match_product): Resolves catalog items
  ├── 5. Deterministic SQLAlchemy Aggregation (SUM, COUNT, AVG, TOP on Transaction/Item)
  └── 6. Multilingual Template Generation: Strictly formatted with calculated figures
  │
  ▼
Response JSON { answer_text, data_used }
  │
  ▼
Frontend UI Bubble & TTS (speakText) in selected voice (mr-IN / hi-IN / en-IN)
```

**Guardrail Guarantee**: The assistant never calls an LLM to generate or guess numerical data. All figures are generated deterministically via SQLAlchemy.

---

## 9. Chotu AI Action Chatbot & Hybrid Execution Architecture

The Chotu Action Chatbot (`/api/v1/chat/*`) employs a hybrid intelligence pipeline:

```
                      [ User Input: Text / Mic Speech / Suggestion Chip ]
                                              │
                       Is it a top reference chip or store query?
                         (Today's sales, Low stock, Udhaar, etc.)
                                    /                   \
                                  YES                   NO
                                  /                       \
                 Direct SQL Path (<5ms)             Gemini Cloud Path
                         │                                 │
           chat_fast_matcher.py                    chat_gemini_client.py
                         │                         (gemini-3-flash-preview)
                         │                                 │
                         └───────────────┬─────────────────┘
                                         ▼
                             ToolRouter & WriteTools
                         (23 Business Tools + RBAC Check)
                                         │
                    Is it a high-risk write operation?
                   (Manage stock, Set price, Khata credit)
                                /                 \
                              YES                 NO
                              /                     \
                   Phase 2: Proposal Card     Phase 1: Execute Immediately
                  (Requires Confirm Tap/Voice) (Reversible Cart Actions)
                              │                             │
                              └──────────────┬──────────────┘
                                             ▼
                                  Updated Session State
                               (Undo stack in SQLite/Postgres)
```

1. **Top Reference Chips / Store Queries**:
   - Resolved locally via `chat_fast_matcher.py` with direct SQLAlchemy queries against the local database. Zero external LLM calls, zero latency (<5ms).
2. **Custom / Open-Ended Questions**:
   - Interpreted by Google Gemini (`gemini-3-flash-preview` with automatic fallback to `gemini-3.1-flash-lite`) protected by `GeminiLimiter` token-bucket rate limiting.
3. **Safety & Auditability**:
   - Write tools enforce RBAC (`owner` vs `helper`). High-risk actions generate explicit proposal cards requiring user confirmation. Cart edits record reverse operations in `draft_bill_undo_logs` for instant multi-step rollback.
4. **ChotuController State Machine (`static/js/chotu.js`)**:
   - **Wake Word Grammar**: Matches prefix variants (*"Hey Chotu"*, *"Hello Chotu"*, *"Ok Chotu"*, Devanagari *"हे छोटू"*) and standalone aliases (*"Chotu"*, *"Saarthi"*, *"छोटू"*).
   - **Awake State & Chime**: Saying wake phrase triggers an audio chime, shifts UI badge to `Awake & Listening`, and opens an 8-second command listening window where commands can be spoken without repeating the wake phrase.
   - **Acoustic Echo Cancellation & Grace Period**: Enforces a ~700ms post-TTS grace period and Levenshtein similarity filtering against `lastBotSpeech` to prevent the assistant from hearing and executing its own audio reflections.
   - **High-Risk Confirmation Guard**: For dangerous operations (stock modifications, price alterations, manual khata credit), the voice controller rejects bare "haan" or "yes" responses, strictly demanding *"Hey Chotu haan"* or an explicit UI confirmation button tap to prevent accidental triggers from counter chatter.
5. **Sarvam AI Voice Synthesis & Dynamic Pace Scaling**:
   - Voice feedback uses Sarvam AI's expressive `aayan` persona (`bulbul:v4-flash`).
   - Normal conversational responses play at default speed (`SARVAM_TTS_PACE=1.0`).
   - **1.25x Accelerated Pace**: Pre-checkout bill read-back modal (`showReadbackConfirmationModal`), product disambiguation clarification (`showClarificationItem` and chat `needs_clarification`), and mixed confirmation clarification ("Haan ya Nahi?") execute at `pace = 1.25` for rapid merchant workflow.
   - Offline fallback to browser `SpeechSynthesisUtterance` dynamically scales `utterance.rate = Math.min(Math.max(0.5, 0.95 * safePace), 2.0)` (~1.19x rate for 1.25 pace).

---

## 10. "Ask Anything" Text-to-SQL Analytics Architecture (Brain Engine)

The Brain Text-to-SQL subsystem (`app/brain/`) translates complex, multi-lingual analytical questions into hardened, store-scoped SQL queries:

```
[ User Query: Marathi / Hindi / Hinglish / English (Voice or Text) ]
                               │
                               ▼
            POST /api/v1/brain/sql/ask  (app/brain/routes.py)
            ├── Feature Flag Guard: BRAIN_ENABLED (404 if disabled)
            ├── Role Guard: @require_role('owner') (403 for helpers)
            └── In-Memory Rate Limiter: 10 req/min, 100 req/day per user
                               │
                               ▼
               1. Pre-LLM Entity Hints Resolution
                  (app/brain/entity_hints.py)
            ├── Resolves specific product or customer names via RapidFuzz & stopwords
            └── If ambiguous: returns { disambiguation_needed: true, candidates: [...] }
                (Halts immediately — 0 LLM calls consumed)
                               │
                               ▼
               2. Gemini Text-to-SQL Generation
                  (app/brain/generator.py)
            ├── System Prompt: 7 logical views schema & IST named parameters
            ├── Calls Gemini Flash (google-genai Client with backoff)
            └── Max 1 Retry Loop: If SQL validation fails, feeds error back to LLM
                               │
                               ▼
               3. sqlglot AST Security Validator
                  (app/brain/validator.py)
            ├── Deny-by-Default AST inspection: Only SELECT / UNION expressions
            ├── Table Whitelist: ONLY 7 views (v_sales, v_sale_items, etc.)
            ├── Function Whitelist: SUM, COUNT, AVG, MIN, MAX, ROUND, COALESCE
            ├── Structural Guards: No window functions (OVER), No user CTEs (WITH)
            ├── Complexity Limits: Max 5 JOINs, query string length ≤ 2000 chars
            └── Row Clamping: Clamps or injects LIMIT ≤ 200
                               │
                               ▼
               4. Dual-Dialect CTE Wrapper & Injection
                  (app/brain/registry.py)
            ├── Injects 7 store-scoped CTEs (WHERE store_id = :active_store_id)
            ├── Dialect switching: SQLite datetime vs PostgreSQL AT TIME ZONE
            └── Computes IST parameters (:today, :yesterday, :days_ago_7, :month_start, etc.)
                               │
                               ▼
               5. Dual-Dialect Defense-in-Depth Executor
                  (app/brain/executor.py)
            ├── SQLite: Executes PRAGMA query_only = ON; (finally: PRAGMA query_only = OFF;)
            ├── PostgreSQL: Executes SET TRANSACTION READ ONLY;
            ├── Interrupt handler: Kills runaway executions exceeding timeout (3000ms)
            └── Decimal-to-String formatting & column type inference
                               │
                               ▼
               6. Privacy-First Local Python Summarizer
                  (app/brain/summarizer.py)
            ├── Database rows are NEVER sent to Gemini or external LLMs
            ├── Multilingual templates: Marathi, Hindi, English, Hinglish
            └── Formats Indian currency (₹1,23,456.00) & KPI metrics
                               │
                               ▼
               7. Audit Logging & Client Response
            ├── Records execution stats in brain_query_logs table
            └── Returns JSON: { summary, columns, rows, sql_shown, chart_hint, elapsed_ms }
                               │
                               ▼
                   Interactive Web UI (/brain/ask)
            ├── Voice recording pulse (Web Speech API)
            ├── Chart.js dynamic Line/Bar chart visualization
            ├── CSV Export & SQL Accordion Inspector
            └── Disambiguation Chip Buttons
```


