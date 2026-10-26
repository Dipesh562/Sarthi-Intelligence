# DEVELOPER_GUIDE.md — Setup, Development Standards & Testing

---

## 1. System Requirements

| Requirement | Version / Notes |
| :--- | :--- |
| Python | 3.10+ |
| Database | SQLite 3 (included) or PostgreSQL 14+ |
| OS | Windows, macOS, or Linux |
| Package Installer | pip (included with Python) |

---

## 2. Quickstart (Windows)

```powershell
# Navigate to the project root
cd "d:\projectss\Vypaar sarthi"

# Activate the Python virtual environment
.\venv\Scripts\Activate.ps1

# Install Python dependencies (if adding new packages)
pip install -r requirements.txt

# Start the development server
python run.py

# Alternatively, use the batch launcher:
.\start.bat
```

By default the server runs at: `http://127.0.0.1:5000`

---

## 3. Environment Variable Reference (`.env`)

Copy `.env.example` to `.env` and fill in your values:

| Variable | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `FLASK_ENV` | String | `development` | Sets Flask environment mode |
| `FLASK_DEBUG` | `0` or `1` | `1` | Enables hot-reload & debug output |
| `SECRET_KEY` | String | `dev-secret-key-...` | Session cookie signing key — **change in production** |
| `DATABASE_URL` | URI | `sqlite:///vyapar_saarthi_dev.db` | Primary DB connection. `postgres://` auto-converts to `postgresql://` |
| `SEED_DEMO` | `true`/`false` | `true` | Auto-seeds FMCG demo inventory on first boot |
| `GEMINI_API_KEY` | String | — | Google Gemini API key for Chotu AI conversational queries |
| `GEMINI_CHAT_MODEL` | String | `gemini-3-flash-preview` | Primary Gemini model for Action Chatbot (falls back to `gemini-3.1-flash-lite`) |
| `GEMINI_DAILY_LIMIT` | Integer | `1500` | Max Gemini requests per 24 hours per store |
| `GEMINI_RPM_LIMIT` | Integer | `15` | Max Gemini requests per minute |
| `ANTHROPIC_API_KEY` | String | — | Anthropic Claude API key for NLP fallback after Gemini |
| `TWILIO_ACCOUNT_SID` | String | — | Twilio SID (for SMS/WhatsApp receipts if enabled) |
| `TWILIO_AUTH_TOKEN` | String | — | Twilio Auth Token |
| `SENTRY_DSN` | URI | — | Sentry DSN for production error tracking (skipped if starts with `'mock'`) |
| `VOICE_PIPELINE_MODE` | String | `legacy` | Pipeline mode: `legacy` (local regex + Web Speech) or `ai_first` |
| `SARVAM_API_KEY` | String | — | Sarvam AI API subscription key for Indian voice TTS |
| `SARVAM_TTS_MODEL` | String | `bulbul:v4-flash` | Sarvam TTS model name |
| `SARVAM_TTS_SPEAKER` | String | `aayan` | Voice persona (`aayan` = expressive Indian male) |
| `SARVAM_TTS_PACE` | Float | `1.0` | Voice playback speed |
| `BRAIN_ENABLED` | `true`/`false` | `false` | Feature flag for "Ask Anything" Text-to-SQL engine |
| `BRAIN_GEMINI_MODEL` | String | `gemini-3-flash-preview` | Gemini model for Text-to-SQL query generation |
| `BRAIN_SQL_TIMEOUT_MS` | Integer | `3000` | SQL statement execution timeout in milliseconds |
| `BRAIN_SQL_MAX_ROWS` | Integer | `200` | Hard cap on row limit returned to client |
| `BRAIN_SQL_RATE_PER_MIN` | Integer | `10` | Per-user rate limit per minute for text-to-SQL queries |
| `BRAIN_SQL_DAILY_CAP` | Integer | `100` | Per-user daily request cap for text-to-SQL queries |

> [!NOTE]
> **Hybrid Zero-Cloud Execution**:
> 1. **Voice Billing**: Defaults to `VOICE_PIPELINE_MODE=legacy`. Audio is processed locally in the browser via the Web Speech API and parsed with sub-millisecond local regex. Zero audio is sent to the server, and zero Gemini calls are made for billing.
> 2. **Chotu AI Store Chips**: Clicking reference chips (*Today's sales?*, *Yesterday's sales?*, *Today's bill count?*, *Top selling product?*, *Low stock items?*, *Customer udhaar?*) executes direct SQLAlchemy queries in <5ms with 100% mathematical precision and zero Gemini calls.
> 3. **Gemini Execution**: Gemini (`gemini-3-flash-preview`) is exclusively invoked for open-ended conversational inquiries and general merchant guidance.

---

## 4. Database Operations

### Automatic Local SQLite Fallback
If `DATABASE_URL` points to an unreachable PostgreSQL server, the application automatically switches to:
```
instance/vyapar_saarthi_dev.db
```
No manual action is required — this happens at startup in `create_app()`.

### Run Alembic Migrations (when model changes are made)
```powershell
flask db migrate -m "Describe what changed in the schema"
flask db upgrade
```

### Manually Seed Demo Inventory
```powershell
python seed/load_seed.py
```
Auto-seeding also runs at boot if `Product` table is empty and `SEED_DEMO=true`.

---

## 5. Test Suite Reference

Vyapar Saarthi AI includes **263 automated tests** (255 Python tests using `pytest` [141 baseline + 114 brain] + 8 Node.js tests for frontend controller logic).

### Run all Python backend tests (255 tests)
```powershell
.\venv\Scripts\pytest -v
```

### Run Brain Text-to-SQL test suite only (114 tests)
```powershell
.\venv\Scripts\pytest tests/brain/ -v
```

### Run Golden SQL Benchmark Evaluation Harness (47 golden test queries)
```powershell
python scripts/eval_brain_sql.py
```

### Run Developer CLI for Text-to-SQL Testing
```powershell
# Single query inspection with AST validation & execution timing
python scripts/dev_brain_cli.py --sql "SELECT product_name, current_stock FROM v_products ORDER BY current_stock ASC LIMIT 5"

# Interactive REPL mode
python scripts/dev_brain_cli.py --interactive
```

### Run Node.js frontend tests (8 tests)
```powershell
node --test tests/js/test_chotu_controller.test.js
```

### Test Suite Breakdown

```
tests/
├── brain/                       ← 114 Text-to-SQL Engine tests
│   ├── test_validator.py        ← 89 tests: 40+ attack queries rejected, 30+ valid queries, limit clamping
│   ├── test_executor.py         ← 6 tests: Multi-store isolation, PRAGMA query_only, IST parameters
│   ├── test_summarizer.py       ← 6 tests: Multilingual summaries (Marathi, Hindi, English, Hinglish)
│   ├── test_entity_hints.py     ← 4 tests: Pre-LLM product & customer fuzzy disambiguation
│   ├── test_generator.py        ← 4 tests: Schema prompt injection, 1-retry repair loop, markdown cleaning
│   └── test_routes.py           ← 5 tests: BRAIN_ENABLED flag, auth guards, rate limits, UI rendering
├── test_health.py               ← Health check endpoint verification
├── test_auth.py                 ← Registration (owner/helper), login, multi-store switching & deletion
├── test_billing.py              ← Draft creation, confirm (paid & udhaar), stock checks & idempotency
├── test_products.py             ← Product CRUD, barcode & SKU lookup, catalog search
├── test_sales_queries.py        ← Multilingual business assistant sales queries (Marathi, Hindi, English)
├── test_voice_ai.py             ← AI transcript NLP parsing, intent classification
├── test_voice_pipeline.py       ← End-to-end voice billing (transcribe → process_bill → draft)
├── test_voice_checkpoints.py    ← Referential follow-up ("add more"), clarification flow
├── test_assistant_alerts.py     ← Low-stock alert triggers (is_low_stock, stock_status)
├── test_seed_verification.py    ← Seed loading integrity — verifies all catalog items are present
├── test_chat_routes.py          ← Action chatbot HTTP endpoints (/turn, /confirm, /cancel, /session)
├── test_chat_session_model.py   ← ChatSession & ChatTurn model persistence & relationships
├── test_read_tools.py           ← 9 read-only SQL queries (stock, sales, udhaar, profit)
├── test_write_tools_confirm.py  ← 14 write actions, 2-phase proposal confirmation & idempotency
├── test_confirm_grammar.py      ← Regex & verbal confirmation parsing ("ha", "yes", "theek hai")
├── test_disambiguation.py       ← Multiple matching product resolution
├── test_tool_definitions.py     ← Strict Gemini JSON tool schemas
├── test_cart_tools.py           ← Draft bill cart mutations via chat
├── test_undo_engine.py          ← Multi-turn cart undo stack with SHA-256 hash checks
├── test_action_e2e.py           ← End-to-end conversation flows with tool execution
├── test_multi_action.py         ← Compound tool execution in a single turn
├── test_fast_matcher.py         ← Sub-millisecond direct SQL intent short-circuiting
├── test_stuck_recovery.py       ← Stale pending confirmation expiration & recovery
├── test_role_enforcement.py     ← Owner vs helper access enforcement on tools
├── test_gemini_client.py        ← Gemini 3.x client execution, fallback chain, mock resilience
├── test_chotu_accuracy.py       ← 17 tests: Reasoning accuracy, prompt privacy, edge cases
├── test_wake_phrase.py          ← Wake phrase ("Chotu", "Hey Chotu") detection
├── test_stt_fix.py              ← Audio transcription error handling & edge cases
├── test_sarvam_tts.py           ← 10 tests: Sarvam AI TTS client synthesis, pace controls (1.25x), caching & routes
└── js/
    └── test_chotu_controller.test.js ← 8 Node.js tests for frontend ChotuController state machine
```

---

## 6. Development Code Standards

### 1. Always use `create_app()` factory
Never import `app` directly. Use:
```python
from app import create_app
app = create_app()
```

### 2. SQLAlchemy ORM — Never Raw SQL Strings
Always use model queries:
```python
# ✅ Correct (filter_by)
product = Product.query.filter_by(store_id=store_id, sku="TATA-1KG").first()

# ✅ Correct (session.get — PK lookup, SQLAlchemy 2.0 pattern)
store = db.session.get(Store, store_id)

# ❌ Wrong — deprecated as of SQLAlchemy 2.0
store = Store.query.get(store_id)
```

### 3. Protect routes with decorators
```python
@login_required         # any authenticated user
@require_role('owner')  # owner-only route
```

### 4. Separate Business Logic from Route Handlers
Route handlers should only:
- Parse and validate request JSON.
- Call service methods (e.g. `BillingEngine.create_draft_bill(...)`).
- Return JSON responses with appropriate HTTP status codes.

All business logic (calculations, DB writes, entity lookups) belongs in `app/services/`.

### 5. BigInteger / SQLite Compatibility
When adding new FK or PK columns, always use:
```python
db.BigInteger().with_variant(db.Integer, "sqlite")
```
This ensures PostgreSQL gets `BIGINT` and SQLite gets `INTEGER` (required for auto-increment PKs).

### 6. Idempotency Keys
Any endpoint that writes financial data (bill confirmations, payments) must:
- Accept an `idempotency_key` in the request body.
- Check against `BillingIdempotency.cache_key` or `IDEMPOTENCY_CACHE` before writing.
- Return the cached response if the key already exists.

### 7. Timezone-Aware Datetimes
Always use timezone-aware UTC datetimes (Python 3.11+ requirement):
```python
# ✅ Correct
from datetime import datetime, timezone
now = datetime.now(timezone.utc)

# ❌ Deprecated (Python 3.12+)
now = datetime.utcnow()
```

In SQLAlchemy models, use `lambda:` to pass a callable:
```python
created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
```

### 8. Action Chatbot (Chotu AI) Development Standards

1. **Tool Categorization**:
   - **Read Tools (9)**: Always execute immediately without confirmation (`query_stock`, `query_sales_summary`, `calculate_profit`, `check_low_stock`, `check_khata_balance`, `query_cart_summary`, `get_last_bill`, `top_selling_products`, `get_udhaar_customers`).
   - **Write Tools (14)**: Cart mutations (`add_item_to_cart`, `remove_cart_item`, `update_cart_quantity`) execute immediately and push to the undo stack. Sensitive actions (`set_price`, `manage_stock`, `manage_khata`, `void_draft_bill`) require explicit 2-phase confirmation (`requires_confirmation=True`).
2. **Direct SQL Short-Circuiting**:
   - Reference chips and frequent queries (*"aaj ki sale"*, *"low stock"*, *"udhaar"*) must be registered in `chat_fast_matcher.py` with parameterized SQLAlchemy expressions to bypass Gemini and return in <5ms.
3. **Idempotency & Audit**:
   - All tool executions must be wrapped in `ChatActionLog` records using unique `action_key` (`turn_id:tool_name:index`).
4. **Draft Bill Undo Stack**:
   - Cart modifications record reverse operations in `draft_bill_undo_logs` alongside SHA-256 checksums of the resulting cart state.
5. **Role Enforcement on Tools**:
   - Sensitive tools (`set_price`, `manage_stock`) enforce owner role permissions via `enforce_role_on_action`. Helpers attempting owner-only actions receive a clear permission-denied notification.

### 9. "Ask Anything" Text-to-SQL (Brain Engine) Standards

1. **Logical Views Whitelist**:
   - Generated SQL queries MUST only reference the 7 registered logical views (`v_sales`, `v_sale_items`, `v_products`, `v_stock_moves`, `v_customers`, `v_khata_entries`, `v_price_changes`). Never query underlying base tables or SQLite/Postgres catalog tables.
2. **Deny-by-Default AST Validation**:
   - Every query must pass `SQLValidator.validate()` before reaching the database. Queries containing user `WITH` clauses, window functions, write operations, or unauthorized functions are rejected immediately.
3. **Dual-Dialect Read-Only Safety**:
   - SQLite execution must enforce `PRAGMA query_only = ON;` with guaranteed `finally: PRAGMA query_only = OFF;` reset. PostgreSQL execution must enforce `SET TRANSACTION READ ONLY;`.
4. **Zero-LLM Privacy Boundary**:
   - Never pass database query results back to Gemini. All multilingual natural language summaries must be generated locally using `BrainSummarizer.summarize()` in Python.
5. **Rate & Execution Limits**:
   - Respect the 2-LLM call maximum per user question (1 generation + at most 1 validation repair retry).
   - SQL executions must enforce row limits ($\le 200$) and query timeouts ($\le 3000$ms).

