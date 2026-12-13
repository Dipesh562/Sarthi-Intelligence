# Phase 0A — Safety Net and Model Hygiene

**Timeline Target:** ~1.0 calendar week | **Effort:** Low `5.0` / Likely `7.0` / High `9.5` ideal-days

---

## 1. Objective and Merchant Value
Establish an automated safety net before touching any financial or AI code so that every subsequent fix is measured against real Hindi/Marathi/Hinglish store utterances, model IDs are cleanly configurable instead of breaking silently on vendor deprecations (such as Google's post-2026-12-01 `gemini-2.5-flash` routing), and production errors become traceable via `request_id` structured logs—protecting counter reliability for merchants from day one.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Read-only audit (`00_audit_report.md`) and ADR decisions (`01_decisions.md`) reviewed; existing suite baseline recorded (`255` pytest + `8` node tests + `47` golden SQL tests).
- **Exit Criteria (Phase Gate):**
  1. `eval/voice_golden.yaml` contains `>=150` multilingual utterances and `scripts/eval_voice_golden.py` prints and records a baseline score in CI.
  2. Zero hardcoded Gemini/Claude model strings remain in `app/services/` or `app/brain/`; all model IDs load from `Config` and pass a Gemini schema/regression test suite.
  3. GitHub Actions (or CI config) runs `pytest`, `node --test`, `eval_voice_golden.py`, `eval_brain_sql.py`, and linter (`ruff`/`flake8`) on every PR.
  4. Every HTTP response includes `X-Request-ID` and JSON logs emit `request_id`, `store_id`, `user_id`, `latency_ms`, `status_code`.
  5. Canonical `/api/v1/*` contract map (`docs/sarthi-plan/api_contract_v1.md`) and startup validation checklist exist.

## 3. Current State (Audit Evidence)
- **Golden Voice Eval (X2):** `PARTIAL` — `eval/brain_sql_golden.yaml` (47 SQL queries) exists, but zero 150-utterance voice/intent/matching benchmark exists (`00_audit_report.md` A17).
- **Model Hygiene (C10):** `PARTIAL` — `ai_orchestration.py:79,111` hardcodes `gemini-3.6-flash`, `gemini-2.5-flash`, `gemini-1.5-flash`, `claude-3-5-sonnet-20241022`; `chat_gemini_client.py:50-51` hardcodes `gemini-3.8-flash`; `VOICE_PIPELINE_MODE` defaults `'legacy'` (`config.py:37`); `temperature=0.0/0.1` is relied upon without `response_schema`.
- **Observability (A16):** `PARTIAL` — Zero `request_id`, bare `print()` across routes/services; Sentry lacks `environment`/`release`/`send_default_pii=False`.
- **CI & API Map (A1, A17):** `UNVERIFIED/PARTIAL` — No CI workflow verified; `API_SPECIFICATION.md` drifts from code (`register_helper`, `X-Store-ID`).

## 4. Design
- **Golden Utterance Harness (`eval/voice_golden.yaml`, `scripts/eval_voice_golden.py`):** YAML schema (`id`, `utterance`, `language`, `noise_level`, `expected_intent`, `expected_items:[{product_hint, qty, unit}]`, `expected_customer`, `expected_match_status`). Runs offline against deterministic pipeline (`_normalize_multilingual` -> `match_local_fast_intent` -> `_fallback_parser` -> `ProductMatchingEngine`) plus optional `--live-llm` mode. Reports intent accuracy, qty/unit exact-match %, top-1 SKU accuracy, and p95 latency.
- **Model Registry in `Config` (`config.py`):** Centralize `GEMINI_CHAT_MODEL`, `GEMINI_STT_MODEL`, `GEMINI_MODEL_FALLBACK_CHAIN` (comma-separated env list), `BRAIN_GEMINI_MODEL`, `ANTHROPIC_FALLBACK_MODEL` (default `claude-haiku-5-5`), `LLM_TIMEOUT_SECONDS` (default `4.0`). Replace prompt-only JSON instructions in `ai_orchestration.py` with Pydantic schema (`VoiceIntentSchema`) + `google.genai.types.GenerateContentConfig(response_mime_type="application/json", response_schema=...)` so outputs do not depend on `temperature=0`.
- **Request-ID Structured Logging (`app/middleware/logging_middleware.py`):** `before_request` generates/accepts UUID `g.request_id` (`X-Request-ID`), `after_request` attaches header and logs single-line JSON `{timestamp, level, request_id, method, path, status_code, latency_ms, store_id, user_id}` via `logging.Logger`. Update `sentry_sdk.init` with `environment`, `release`, `send_default_pii=False`.
- **API Contracts & Startup Validation:** Document every `/api/v1/*` route (C3) and define `validate_startup_config(app)` requirements list for Phase 0B implementation.
- **API / DB Changes:** None in Phase 0A (non-breaking hygiene & observability only; `X-Request-ID` response header added). **Alembic Revision:** None.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P0A-1** | Golden utterance dataset (X2) | Author >=150 Hinglish/Marathi/Hindi/English utterances (numerals, `paav/ardha/dedh/dhai`, category `tel`, noise typos, Khata, Maal Aaya, Nahi Tha) | `eval/voice_golden.yaml` | — | P0A-2..6 | M | 1.0 / 1.5 / 2.0 | Schema validator test | >=150 cases validated, balanced across 4 langs & 6 categories | None / `git revert` | X2, R-3 |
| **P0A-2** | Golden evaluation harness | Build offline + optional live runner computing intent acc, qty/unit acc, top-1 SKU acc, p95 latency & JSON report | `scripts/eval_voice_golden.py`, `tests/test_voice_golden_smoke.py` | P0A-1 | P0A-3..6 | M | 1.0 / 1.5 / 2.0 | `test_voice_golden_smoke.py` | Runs in <10s offline; records baseline metrics JSON | None / `git revert` | X2, T2 |
| **P0A-3** | Externalize model IDs & schema regression (C10) | Move all Gemini/Claude model strings to `Config`; add Pydantic `response_schema` validation; remove reliance on `temperature=0`; align `VOICE_PIPELINE_MODE` doc/config | `config.py`, `app/services/ai_orchestration.py`, `app/services/chat_gemini_client.py`, `app/services/stt_client.py`, `app/brain/generator.py`, `.env.example` | — | P0A-1,4,5,6 | M | 1.0 / 1.5 / 2.0 | `tests/unit/test_model_config_and_schema.py` | `grep` shows 0 hardcoded model IDs in services; invalid LLM JSON rejected & triggers fallback | Env var rollback | C10, R-1, R-9 |
| **P0A-4** | `request_id` structured JSON logging & Sentry hygiene | Add `X-Request-ID` middleware, JSON formatter, replace `print()` in core services, harden Sentry `send_default_pii=False` | `app/middleware/logging_middleware.py`, `app/__init__.py`, `app/services/*.py` | — | P0A-1..3,5,6 | S | 0.75 / 1.0 / 1.5 | `tests/unit/test_request_id_logging.py` | Every response has `X-Request-ID`; logs valid JSON without PII/secrets | Flag `STRUCTURED_LOGGING` / revert | A16, T3 |
| **P0A-5** | CI pipeline setup | Configure CI workflow running `pytest`, `node --test`, `eval_brain_sql.py`, `eval_voice_golden.py`, and `ruff` lint | `.github/workflows/ci.yml`, `pyproject.toml` (ruff) | P0A-2 | P0A-3,4,6 | S | 0.5 / 0.75 / 1.0 | CI dry-run | All checks pass on PR; fails on lint/test regression | None / disable workflow | A17 |
| **P0A-6** | Canonical `/api/v1/*` contract map & startup check spec | Audit and emit verified `/api/v1/*` contract map + startup env checklist (`DATABASE_URL`, `SECRET_KEY`, `TWILIO_*`, `GEMINI_API_KEY`) for Phase 0B | `docs/sarthi-plan/api_contract_v1.md`, `docs/sarthi-plan/startup_checklist.md` | — | P0A-1..5 | S | 0.75 / 0.75 / 1.0 | Contract link check | 100% of 18 blueprints documented with exact paths/roles | Doc-only | C3, T4 |

## 6. Edge Cases & Failure Handling
- **Invalid/truncated LLM JSON:** Pydantic validation catches malformed/missing fields and falls back cleanly without raising 500.
- **Google model deprecation/unknown env ID:** Startup warning logged; fallback chain attempts next configured model before local parser.
- **Missing `X-Request-ID` header:** Middleware generates UUID4 automatically.

## 7. Security & Data Integrity Checklist
- [x] Zero `.env` values printed in golden eval or structured logs.
- [x] `send_default_pii=False` enforced on Sentry init.
- [x] No financial calculation paths modified in 0A (deferred to 0B).

## 8. Test Plan
- **Existing tests kept green:** All 255 `pytest` + 8 `node --test` + 47 `eval_brain_sql.py`.
- **New tests:** `tests/unit/test_model_config_and_schema.py` (verifies model IDs from `Config`, malformed JSON rejection, missing `temperature` tolerance), `tests/unit/test_request_id_logging.py`, `tests/test_voice_golden_smoke.py`.
- **Golden threshold:** Record baseline in 0A (no hard fail threshold yet until Phase 1 normalizer/local parser).

## 9. Risks, Assumptions, Open Questions
- **Risk:** `google-genai==2.23.0` `response_schema` behaviour with Gemini 3.x models needs smoke check against live API by owner (see `06_open_questions.md` Q1).
- **Assumption:** GitHub Actions is available for CI.

## 10. Rollback & Feature-Flag Strategy
- Model IDs roll back instantly via env vars (`GEMINI_CHAT_MODEL`, `GEMINI_STT_MODEL`). Logging middleware isolated in `app/middleware/logging_middleware.py`.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 0A (Safety Net and Model Hygiene)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `config.py`, `app/__init__.py`, `app/services/ai_orchestration.py`, `app/services/chat_gemini_client.py`, `app/services/stt_client.py`, `app/brain/generator.py`, and `eval/brain_sql_golden.yaml` BEFORE editing.
> 2. Reuse existing `Config`, `eval/` layout, and `logging` patterns; make NO unrelated edits to billing/inventory/khata/routes.
> 3. Work on branch `feat/phase-0a-safety-net` in small atomic commits (`P0A-1` through `P0A-6`).
> 4. Write tests BEFORE or WITH each task (`test_model_config_and_schema.py`, `test_request_id_logging.py`, `test_voice_golden_smoke.py`).
> 5. Do NOT touch financial arithmetic or DB schemas in this phase. Never print secrets or `.env`.
> 6. Run full `pytest -q`, `node --test tests/js/test_chotu_controller.test.js`, `python scripts/eval_brain_sql.py`, and `python scripts/eval_voice_golden.py` after final edit; verify every Phase 0A exit criterion with observed output.
> 7. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md` with baseline golden scores.
> 8. If blocked by missing live API credentials or ambiguous schema behaviour, **STOP and report with exact file/command evidence instead of guessing.**

