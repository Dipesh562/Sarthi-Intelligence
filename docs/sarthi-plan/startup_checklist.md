# Vyapar Saarthi — Startup Configuration Validation Checklist

**Target Implementation Task:** Phase 0B (`P0B-1` in `config.py` / `app/__init__.py`)  
**Rule Alignment:** R-6, R-9, `00_audit_report.md` A2

---

## 1. Mandatory Production Fail-Fast Checks (`FLASK_ENV == 'production'`)

`validate_startup_config(app)` MUST raise `RuntimeError` and abort boot if any condition below fails when `FLASK_ENV == 'production'` (and `not app.config.get('TESTING')`):

| Variable / Config Key | Validation Rule | Current Audit Status |
| :--- | :--- | :--- |
| `DATABASE_URL` / `SQLALCHEMY_DATABASE_URI` | Must be present, non-empty, and **must NOT start with `sqlite`** (`postgresql://` required); silent SQLite fallback disabled | **FAIL** (`app/__init__.py:125-140` silently falls back to SQLite) |
| `SECRET_KEY` | Must NOT equal `'dev-secret-key-change-in-production'`; length `>= 32` chars | **FAIL** (`config.py:9` allows weak default) |
| `SESSION_COOKIE_HTTPONLY` | Must be `True` | **PASS** (`config.py:17`) |
| `SESSION_COOKIE_SAMESITE` | Must be `'Lax'` or `'Strict'` | **PASS** (`config.py:18`) |
| `SESSION_COOKIE_SECURE` | Must be `True` in production | **MISSING** (add in `P0B-1`) |
| `MAX_CONTENT_LENGTH` | Must be set (`5 * 1024 * 1024` = 5 MB) to block upload OOM | **MISSING** (add in `P0B-1`) |
| `SQLALCHEMY_ENGINE_OPTIONS` | Must include `pool_pre_ping=True` on Postgres | **MISSING** (add in `P0B-1`) |

---

## 2. Integration & Feature-Key Validation (Warnings / Graceful Degradation)

| Variable / Config Key | Validation Rule | Current Audit Status |
| :--- | :--- | :--- |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_WHATSAPP_NUMBER` / `TWILIO_PHONE_NUMBER` | All 4 attributes must exist on `Config` (defaults `None`/`''`) so `receipts.py:202-214` never raises `AttributeError` | **FAIL** (`TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_NUMBER`, `TWILIO_PHONE_NUMBER` missing on `Config`) |
| `GEMINI_API_KEY` | If missing or `mock*`, log structured warning; local fallback parser stays active | **PASS** (handled in `ai_orchestration.py`, `stt_client.py`) |
| `GEMINI_CHAT_MODEL` / `GEMINI_STT_MODEL` / `ANTHROPIC_FALLBACK_MODEL` | Non-empty strings; loaded strictly via `Config` | **PASS** (completed in `P0A-3`) |
| `LLM_TIMEOUT_SECONDS` | Positive float (`default 4.0`) | **PASS** (added in `P0A-3`) |
| `SARVAM_API_KEY` | If missing, log warning; `SarvamTTSClient` falls back to native synthesis | **PASS** |
| `SENTRY_DSN` | If set and not `mock*`, init with `send_default_pii=False` | **PASS** (completed in `P0A-4`) |
| `SEED_DEMO` | In `production`, log warning if `SEED_DEMO=true` (recommended `false` after initial seed) | **PARTIAL** (warn in `P0B-1`) |
| `STRUCTURED_LOGGING` | Default `true`; attaches `X-Request-ID` + `JsonLogFormatter` | **PASS** (completed in `P0A-4`) |

