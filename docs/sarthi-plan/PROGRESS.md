# Sarthi Intelligence — Planning & Execution Progress

**Plan Run Status:** Complete (all planning docs under `docs/sarthi-plan/`)  
**Current Implementation Phase:** **Phase 0A Override Delta — GA Model Hygiene** (Branch: `feat/phase-0a-override`)  
**Updated:** 2026-12-12

## Phase 0A Override Delta Plan
- **Tasks:**
  - `P0A-7`: Switch `Config` & `.env.example` defaults to GA models (`GEMINI_EXTRACTION_MODEL=gemini-3.5-flash-lite`, `GEMINI_STT_MODEL=gemini-3.5-flash-lite`, `GEMINI_CHAT_MODEL=gemini-3.8-flash`, fallback chains including `gemini-3.6-flash` and `gemini-3.8-flash`, zero `*-preview` defaults, `ANTHROPIC_FALLBACK_MODEL=claude-haiku-5-5`); wire `ai_orchestration.py` to `GEMINI_EXTRACTION_MODEL`; update `scripts/check_gemini_models.py` to load `Config` chains and skip cleanly without keys; extend `tests/unit/test_model_config_and_schema.py`.
- **Files Touched:** `config.py`, `.env.example`, `app/services/ai_orchestration.py`, `scripts/check_gemini_models.py`, `tests/unit/test_model_config_and_schema.py`, `docs/sarthi-plan/PROGRESS.md`.
- **Risks:** `tests/test_stt_fix.py:57` asserts `"gemini-2.5-flash"` as second STT fallback; keep `'gemini-2.5-flash'` in `GEMINI_STT_FALLBACK_MODELS` after `'gemini-3.5-flash-lite'`? Wait: if `'gemini-2.5-flash'` is first fallback in `GEMINI_STT_FALLBACK_MODELS`, `test_stt_fix.py` passes untouched while primary default `GEMINI_STT_MODEL` is GA `'gemini-3.5-flash-lite'`. Documented as open note.

## Phase 0-HF Plan (Security Hotfix, <=1 day)
- **Tasks:**
  - `P0HF-1`: Regression test suite (`tests/integration/test_phase_0hf_security.py`) written FIRST covering billing/payments `customer_id` IDOR, `voice/feedback` `chosen_product_id` IDOR, `sales_history` auth/owner RBAC, `Config.TWILIO_*` attrs, `app/brain/routes.py` `Tuple` annotation, and HTTP cross-store customer isolation.
  - `P0HF-2`: Enforce `Customer.store_id == store_id` in `billing_engine.py` (`create_draft_bill`, `confirm_bill`) & `billing.py` (`404` on mismatch), and `Product.store_id == store_id` in `voice.py:voice_feedback` (`404` on mismatch).
  - `P0HF-3`: Add `@login_required` and `@require_role('owner')` to `sales_history` in `app/routes/sales.py`.
  - `P0HF-4`: Add optional env-driven `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_NUMBER`, `TWILIO_PHONE_NUMBER` to `config.py` (and `.env.example`), plus missing `Tuple` import in `app/brain/routes.py` (removing temporary `F821` ignore in `pyproject.toml`).
- **Files Touched:** `app/services/billing_engine.py`, `app/routes/billing.py`, `app/routes/voice.py`, `app/routes/sales.py`, `config.py`, `.env.example`, `app/brain/routes.py`, `pyproject.toml`, `tests/integration/test_phase_0hf_security.py`, `docs/sarthi-plan/api_contract_v1.md`, `docs/sarthi-plan/PROGRESS.md`.
- **Risks:** Returning `404` for mismatched `customer_id` on `billing/create` or `billing/confirm` must not break valid single-store drafts (`tests/test_billing.py`); adding `@require_role('owner')` on `sales_history` must not break owner UI calls.

## Phase 0-HF Task Progress (`feat/phase-0hf-security-hotfix` — COMPLETE)
- [x] `P0HF-1`: Failing regression tests first (`tests/integration/test_phase_0hf_security.py`, 6 tests: 5 failed pre-fix, 6/6 pass post-fix)
- [x] `P0HF-2`: Billing & voice/feedback cross-tenant IDOR fixes (`Customer.store_id` on `billing/create` & `billing/confirm`, `Product.store_id` on `voice/feedback` -> `404`)
- [x] `P0HF-3`: `sales_history` `@login_required` + `@require_role('owner')` (`401` unauth, `403` helper, `200` owner)
- [x] `P0HF-4`: `Config.TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_NUMBER`, `TWILIO_PHONE_NUMBER` + `app/brain/routes.py` `Tuple` import + `pyproject.toml` & `api_contract_v1.md` sync
- **Phase 0-HF Gate Verified:** `271` pytest (`265 -> 271`), `8/8` JS, `47/47` Brain SQL, `160` Golden Voice offline (`81.87%` intent)

## Phase 0A Override Delta (Next on CONTINUE before Phase 0B)
- [ ] Update `config.py` / `.env.example` / `scripts/check_gemini_models.py` defaults to GA models (`gemini-3.5-flash-lite` for extraction/STT, `gemini-3.8-flash` for tool-calling chat; zero `*-preview` defaults) per Mission Override.

## Phase 0A Task Progress (`P0A-1` .. `P0A-6`, on `feat/phase-0a-safety-net`)
- [x] `P0A-1`: 160-utterance multilingual golden dataset (`eval/voice_golden.yaml`) + schema validator (`tests/unit/test_voice_golden_schema.py`)
- [x] `P0A-2`: Golden evaluation harness (`scripts/eval_voice_golden.py`) + smoke test (`tests/test_voice_golden_smoke.py`)
- [x] `P0A-3`: Model IDs externalized to `Config` + Pydantic `response_schema` validation + regression tests (`tests/unit/test_model_config_and_schema.py`) *(Note: Phase 0A override for GA model defaults `gemini-3.5-flash-lite` / `gemini-3.8-flash` & `check_gemini_models.py` tracked as follow-up delta)*
- [x] `P0A-4`: `X-Request-ID` structured JSON logging middleware (`app/middleware/logging_middleware.py`) + Sentry `send_default_pii=False` + `print()` cleanup (`tests/unit/test_request_id_logging.py`)
- [x] `P0A-5`: GitHub Actions CI workflow (`.github/workflows/ci.yml`), `pyproject.toml`, and `tests/unit/test_ci_config.py`
- [x] `P0A-6`: Canonical `/api/v1/*` contract map (`docs/sarthi-plan/api_contract_v1.md`), `docs/sarthi-plan/startup_checklist.md`, and `tests/unit/test_api_contract_sync.py`

## Phase 0A Recorded Baseline Metrics
- **Test Counts:** `265` pytest (up from `255` baseline) + `8` Node JS tests + `47/47` Brain SQL golden queries (`10/10` attacks blocked)
- **Voice Golden Baseline (`scripts/eval_voice_golden.py --mode offline`, 160 utterances):**
  - Intent Accuracy: `81.87%` (`131/160`), Qty+Unit: `67.52%` (`106/157`), Top-1 SKU: `64.63%` (`95/147`), Ambiguous: `90.00%` (`9/10`), p95: `~11.1ms`
