# Sarthi Intelligence — Planning & Execution Progress

**Plan Run Status:** Complete (all planning docs under `docs/sarthi-plan/`)  
**Current Implementation Phase:** **Phase 1 — Resilient Voice & Counter** (Complete locally on `feat/phase-1-resilient-voice`; awaiting real audio/API keys for live X1 & AI eval)  
**Next Incomplete Phase:** **Phase 2 — Data Health ("Maal Aaya" & "Nahi Tha")** (blocked on `"CONTINUE"`)  
**Updated:** 2026-12-13

## Phase 1 Plan (`feat/phase-1-resilient-voice`)
- **Tasks:**
  - `P1-1`: `app/services/normalizer.py` (Devanagari digits, Hindi/Marathi numbers & fractions `paav/ardha/pauna/savva/dedh/dhai`, unit aliases, pure `Decimal`) + `tests/unit/test_normalizer.py`.
  - `P1-2`: `app/services/local_intent_parser.py` (Tier 3 deterministic parser: add/remove/confirm bill, Khata payment/balance, stock check) + `tests/unit/test_local_intent_parser.py`.
  - `P1-3`: `app/services/llm_orchestrator.py` + thread-safe `gemini_limiter.py` (4s timeouts, 3-error/30s circuit breaker, Gemini -> Claude -> local parser), `voice.py` `filename` MIME fix, `chotu.js`/`wake_aliases.json` sync, dead `toggleChotuContinuousMode` DOM fix & Web Speech `onerror` -> MediaRecorder fallback in `index.html`, structured telemetry (`llm_provider_used`, `fallback_triggered`, `stt_latency_ms`, `match_tier`) + `tests/unit/test_llm_fallback.py`.
  - `P1-4`: Migration `004_voice_khata.py` (`revises 003_rls`; `uq_synonym_store_term_product` after dedup, `ix_khata_store_customer_created`), Stage-4 context matching (`0.50*Text + 0.30*Velocity + 0.20*CustomerHistory`), `evidence_count >= 2` synonym promotion rule, thresholds `>=88` (margin `>=10`), `65-87` ambiguous, `<65` not found + `tests/unit/test_product_matching_cascade.py` + calibrate golden set (`>=85%` offline / `>=90%` AI).
  - `P1-5`: X1 fair STT A/B adapter (`GeminiSTTProvider` & `SarvamSaarasProvider` receiving identical top-50 store vocabulary `<=64` chars), `scripts/eval_stt_ab.py`, `tests/unit/test_stt_sarvam_mock.py` (real `>=50` audio clips absent in repo -> build adapter + harness + mocks and report missing real clips/keys at gate without fabricating metrics).
  - `P1-6`: `KhataEngine.get_customer_credit_warning()` FIFO unpaid aging in `Decimal` (`>500` INR and `>14d`), `credit_warning` on `DraftBill`/billing/voice responses, real `oldest_unpaid_days` in `alerts.py` + `tests/unit/test_khata_credit_warning.py`.
  - `P1-7`: UI disambiguation chips + `credit_warning` badge in `index.html`, read-only app-shell `/sw.js` precache + IndexedDB catalog/synonym cache (`clearCatalogCache` on logout/store switch), JS tests, `docs/sarthi-plan/pilot_t1_script.md`.
- **Risks:** Raising fuzzy auto-match to `88` could alter existing tests expecting score ~70 auto-match — will verify and tune scoring features carefully so `tests/` stay 100% green AND `eval/voice_golden.yaml` reaches `>=85%` offline; missing real shop audio (`0` clips in repo) blocks live X1 metrics until supplied.

## Phase 1 Task Progress (`feat/phase-1-resilient-voice`)
- [x] `P1-1`: `app/services/normalizer.py` (Devanagari digits `०-९`, Hindi/Marathi cardinals, fractions `paav/ardha/pauna/savva/dedh/dhai/sadhe`, unit aliases & `darjan`/`dozen`, pure `Decimal`), wired into `product_matching.py` & `ai_orchestration.py` (fixed decimal `re.split` bug), `tests/unit/test_normalizer.py` (`313 passed, 1 skipped` pytest, `8/8` JS, `47/47` Brain SQL, `160` Golden offline Qty+Unit `89.17%` / Top-1 SKU `82.31%`)
- [x] `P1-2`: `app/services/local_intent_parser.py` (Tier-3 deterministic parser covering `create_bill`, `cart_control`, `record_payment`, `business_query`, `check_stock`, `maal_aaya`, `nahi_tha` in pure `Decimal`), guarded `chat_fast_matcher.py` collisions, wired `AIOrchestrationService._fallback_parser`, `tests/unit/test_local_intent_parser.py` (`318 passed, 1 skipped` pytest, `8/8` JS, `47/47` Brain SQL, `160` Golden offline Intent `99.38%` / Qty+Unit `92.36%` / Top-1 SKU `87.07%`)
- [x] `P1-3`: `app/services/llm_orchestrator.py` + `RLock`/`CircuitBreaker` in `gemini_limiter.py` (4s timeouts, 3-error/30s circuit breaker, Gemini -> Claude -> `LocalIntentParser`), `chat_gemini_client.py` timeout protection, `voice.py` `filename` MIME forwarding + `stt_latency_ms` & `telemetry` (`llm_provider_used`, `fallback_triggered`, `match_tier`), `wake_aliases.json` synced (`okay`), `index.html` `#btn-toggle-chotu`/`#chotu-status-bar` & Web Speech `onerror` -> MediaRecorder fallback, `tests/unit/test_llm_fallback.py` (`323 passed, 1 skipped` pytest, `8/8` JS, `47/47` Brain SQL)
- [x] `P1-4`: Migration `004_voice_khata.py` (`revises 003_rls`; dedupes `product_synonyms` & adds `uq_synonym_store_term_product` + `ix_khata_store_customer_created`), `ProductMatchingEngine` Stage-4 context ranking (`0.50*Text + 0.30*Velocity + 0.20*CustomerHistory`, `MATCHER_STAGE4_ENABLED`), `evidence_count >= 2` synonym promotion & `IntegrityError` handling, `88/10` / `65-87` thresholds, `entity_hints.py` `'bika'`/`'bike'` stopwords, `tests/unit/test_product_matching_cascade.py` (`325 passed, 1 skipped` pytest, `8/8` JS, `47/47` Brain SQL, `160` Golden offline Intent `99.38%` / Qty+Unit `97.45%` / Top-1 SKU `93.88%`)
- [x] `P1-5`: X1 fair STT A/B adapter (`STTProvider`, `GeminiSTTProvider`, `SarvamSaarasProvider` with symmetrical `get_store_stt_vocabulary(store_id, limit=50, max_chars=64)`), `scripts/eval_stt_ab.py`, `docs/sarthi-plan/x1_stt_ab_report.md` (**GATE BLOCKED FOR LIVE X1 METRICS**: 0/50 real shop audio clips & no live keys; adapter + mocks + fair parity verified via `tests/unit/test_stt_sarvam_mock.py`, `329 passed, 1 skipped` pytest)
- [x] `P1-6`: `KhataEngine.get_customer_credit_summary()` & `get_customer_credit_warning()` FIFO unpaid aging + average repayment days in pure `Decimal` (`>500.00` INR and `>14d`), `ENABLE_CREDIT_WARNING`, surfaced on `BillingEngine` (`create_draft_bill` & `get_draft_bill`), `voice.py`, and real `oldest_unpaid_days`/`risk_level` in `alerts.py`, `tests/unit/test_khata_credit_warning.py` (`332 passed, 1 skipped` pytest, `8/8` JS, `47/47` Brain SQL)
- [x] `P1-7`: UI `.clarify-chip-btn` disambiguation chips & `#draft-credit-warning-badge` in `index.html`, read-only app-shell `/sw.js` precaching (`main.py`), IndexedDB store-scoped `OfflineCatalogCache` (`static/js/offline_catalog.js`, cleared on `switchActiveStore` & `logoutActiveSession`), `tests/js/test_offline_catalog.test.js`, `tests/unit/test_phase1_ui_offline.py`, `docs/sarthi-plan/pilot_t1_script.md`, `docs/sarthi-plan/api_contract_v1.md`
- **Phase 1 Gate Verification (`feat/phase-1-resilient-voice`):**
  - `pytest -q`: `334 passed, 1 skipped` (live Postgres RLS test skipped locally; `POSTGRES_TEST_URL` unset)
  - `node --test tests/js/*.test.js`: `9/9` passing (`chotu.js` + `offline_catalog.js`)
  - `scripts/eval_brain_sql.py`: `47/47` passing (`10/10` attacks blocked, `37/37` queries)
  - `scripts/eval_voice_golden.py --mode offline`: Intent `99.38%` (`159/160`), Qty+Unit `97.45%` (`153/157`), Top-1 SKU `93.88%` (`138/147`), Ambiguous `90.00%` (`9/10`), p95 `14.42ms`
  - **Blocked on external credentials/assets (not fabricated):** X1 live STT A/B (`0/50` real shop clips in repo & no live `SARVAM_API_KEY`/`GEMINI_API_KEY`) and `--mode live` golden AI evaluation (`>=90%` live Gemini mode).

## Phase 0B Plan (Order: P0B-1, 2, 3, 4, 5, 6, 9, 7, 8)
- **Tasks:**
  - `P0B-1`: Production fail-fast (`DATABASE_URL`, `SECRET_KEY`), remove prod SQLite fallback, `pool_pre_ping`, `MAX_CONTENT_LENGTH=5MB`, `SESSION_COOKIE_SECURE`.
  - `P0B-2`: Alembic `001_baseline` (23 tables, stamp path documented) + `002_hardening` (`NUMERIC(12,2)/(12,3)`, `idempotency_keys`, `draft_bills` cols, `stores` invoice seq, `SALE` backfill).
  - `P0B-3`: `app/utils/decimal_math.py` + `DecimalJSONProvider`; remove all `float(` from financial/quantity paths; audit `chotu.js`/`index.html` money math.
  - `P0B-4`: `IdempotencyKey` + `@require_idempotency_key` (`X-Idempotency-Key`, `409` mismatch, `IntegrityError`-safe) on `/billing/confirm` & `/payments`.
  - `P0B-5`: Lock `DraftBill`, aggregate duplicate SKUs, sorted `Inventory.with_for_update()`, lock `InventoryEngine.adjust_stock`, atomic IST invoice seq.
  - `P0B-6`: Persist `MerchantCartSession` & `disambiguation_state` in `draft_bills` + single-commit `ChatCartEngine` + `flask jobs cleanup-expired` (`updated_at > 24h`).
  - `P0B-9`: Negative `SALE` movements + opening-balance movements + `reconcile_store_inventory()` + `test_ledger_reconciliation.py`.
  - `P0B-7`: `@tenant_required`, `Store.is_active` enforcement, REST RBAC alignment, DB login rate limit, `ENABLE_CSRF` flag, CSV/500 error sanitization.
  - `P0B-8`: `003_rls` Postgres RLS migration (`ENABLE_PG_RLS`), `after_begin` `set_config` hook, Postgres service container (`NOSUPERUSER NOBYPASSRLS`) in `.github/workflows/ci.yml`, `test_postgres_rls.py`.
- **Environment Risk Noted:** Local Windows host has no `PostgreSQL` or `Docker` installed (`C:\Program Files\PostgreSQL` and `C:\Program Files\Docker` absent); live Postgres `upgrade/downgrade` & RLS verification will be configured in CI and flagged honestly at the Phase 0B Gate unless a Postgres URL is provided.

## Phase 0B Task Progress (`feat/phase-0b-hardening`)
- [x] `P0B-1`: Production config fail-fast (`DATABASE_URL`, `SECRET_KEY`), removed prod SQLite fallback, `pool_pre_ping`, `MAX_CONTENT_LENGTH=5MB` + `413` handler, `SESSION_COOKIE_SECURE` (`tests/unit/test_config.py`, `278` pytest)
- [x] `P0B-2`: Alembic `001_baseline` + `002_hardening` (`Numeric(12,*)`, `idempotency_keys`, `rate_limit_entries`, `draft_bills`/`stores` cols, `SALE` backfill), removed `_sync_sqlite_schema`, `docs/sarthi-plan/migrations_runbook.md`, `tests/integration/test_migrations.py` (`280` pytest)
- [x] `P0B-3`: `app/utils/decimal_math.py` (`to_money`, `to_qty`, `DecimalJSONProvider`, `decimal_json_dumps`), removed `float(` from financial/quantity paths (`models`, `services`, `routes`, `brain/summarizer.py`), added `X-Total-Outstanding` server total header for `index.html` (`tests/unit/test_decimal_precision.py`, `284` pytest)
- [x] `P0B-4`: `app/middleware/idempotency.py` (`@require_idempotency_key`, `X-Idempotency-Key` + `409 IDEMPOTENCY_CONFLICT`, `IntegrityError`-safe atomic `idempotency_keys`), unified `/api/v1/billing/confirm` + `/api/v1/payments` (retired RAM `IDEMPOTENCY_CACHE`) (`tests/integration/test_idempotency.py`, `288` pytest)
- [x] `P0B-5`: `BillingEngine.confirm_bill` locked `DraftBill`, aggregated duplicate SKUs, sorted `Inventory.with_for_update()` ascending, atomic IST (`UTC+05:30`) invoice seq on `Store`, `InventoryEngine.adjust_stock` row lock (`tests/integration/test_concurrency_locking.py`, `292` pytest)
- [x] `P0B-6`: DB-persisted `MerchantCartSession` & `disambiguation_state` in `draft_bills` (`cart_session.py`, `voice.py`), single-commit `ChatCartEngine` + `updated_at` refresh, `flask jobs cleanup-expired` CLI in `app/cli.py` (purges drafts by `updated_at > 24h`, C8) (`test_multiworker_cart.py`, `test_cleanup_jobs.py`, `296` pytest)
- [x] `P0B-9`: Negative `SALE` `InventoryMovement`, opening `STOCK_IN` movements on `POST /api/v1/products`, `write_tool_add_product`, and `seed/load_seed.py`; `reconcile_store_inventory()` in `app/services/reconciliation_service.py`; permanent CI reconciliation gate (`tests/integration/test_ledger_reconciliation.py`, `300` pytest)
- [x] `P0B-7`: `@tenant_required` + `before_request` `g.current_store_id` & `ENABLE_CSRF` guard (`app/middleware/tenant_auth.py`), `Store.is_active` enforcement in `User.accessible_store_ids` & `get_active_store_id`, DB login rate limit (`5/min`, `20/hr` on `rate_limit_entries`), REST RBAC alignment (`khata`, `alerts`, `cost_price`, `assistant/query`, `auth.my_stores`), CSV/500 sanitization (`test_tenant_isolation.py`, `test_security_controls.py`, `307` pytest)
- [x] `P0B-8`: `migrations/versions/003_rls.py` (`FORCE ROW LEVEL SECURITY` on tenant tables; auth tables excluded), SQLAlchemy `after_begin` + `before_request` `set_config('app.current_store_id', :sid, true)` behind `ENABLE_PG_RLS`, `rls_store_context` in `app/cli.py`, `postgres-rls-ci` (`postgres:16`, `sarthi_migrator` + `sarthi_app NOSUPERUSER NOBYPASSRLS`) in `.github/workflows/ci.yml`, `docs/sarthi-plan/adr_rls_postgres.md`, `tests/integration/test_postgres_rls.py` (**GATE BLOCKED FOR LOCAL POSTGRES**: local Windows has no Postgres/Docker installed, so live PG test skipped locally; configured in CI)

## Phase 0A Override Delta (`feat/phase-0a-override` — COMPLETE)
- [x] `P0A-7`: Switched `Config` & `.env.example` defaults to GA models (`GEMINI_EXTRACTION_MODEL=gemini-3.5-flash-lite`, `GEMINI_STT_MODEL=gemini-3.5-flash-lite`, `GEMINI_CHAT_MODEL=gemini-3.8-flash`, fallback chains include `gemini-3.6-flash` and `gemini-3.8-flash`, zero `*-preview` defaults, `ANTHROPIC_FALLBACK_MODEL=claude-haiku-5-5`); wired `ai_orchestration.py` to `GEMINI_EXTRACTION_MODEL`; updated `scripts/check_gemini_models.py` to use `Config` chains and skip cleanly without keys; verified with `tests/unit/test_model_config_and_schema.py` (`273` pytest passing).
- **Note:** `tests/test_stt_fix.py:57` asserts `"gemini-2.5-flash"` as second STT fallback, so `'gemini-2.5-flash'` stays first in `GEMINI_STT_FALLBACK_MODELS` (behind GA `'gemini-3.5-flash-lite'` primary) to preserve existing test compatibility without weakening tests.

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

## Phase 0A Task Progress (`P0A-1` .. `P0A-7`)
- [x] `P0A-1`: 160-utterance multilingual golden dataset (`eval/voice_golden.yaml`) + schema validator (`tests/unit/test_voice_golden_schema.py`)
- [x] `P0A-2`: Golden evaluation harness (`scripts/eval_voice_golden.py`) + smoke test (`tests/test_voice_golden_smoke.py`)
- [x] `P0A-3`: Model IDs externalized to `Config` + Pydantic `response_schema` validation + regression tests (`tests/unit/test_model_config_and_schema.py`)
- [x] `P0A-4`: `X-Request-ID` structured JSON logging middleware (`app/middleware/logging_middleware.py`) + Sentry `send_default_pii=False` + `print()` cleanup (`tests/unit/test_request_id_logging.py`)
- [x] `P0A-5`: GitHub Actions CI workflow (`.github/workflows/ci.yml`), `pyproject.toml`, and `tests/unit/test_ci_config.py`
- [x] `P0A-6`: Canonical `/api/v1/*` contract map (`docs/sarthi-plan/api_contract_v1.md`), `docs/sarthi-plan/startup_checklist.md`, and `tests/unit/test_api_contract_sync.py`
- [x] `P0A-7`: GA model defaults override (`gemini-3.5-flash-lite` / `gemini-3.8-flash` / `gemini-3.6-flash` / `claude-haiku-5-5`, zero `*-preview`) + `scripts/check_gemini_models.py`

## Phase 0A Recorded Baseline Metrics
- **Test Counts:** `265` pytest (up from `255` baseline) + `8` Node JS tests + `47/47` Brain SQL golden queries (`10/10` attacks blocked)
- **Voice Golden Baseline (`scripts/eval_voice_golden.py --mode offline`, 160 utterances):**
  - Intent Accuracy: `81.87%` (`131/160`), Qty+Unit: `67.52%` (`106/157`), Top-1 SKU: `64.63%` (`95/147`), Ambiguous: `90.00%` (`9/10`), p95: `~11.1ms`
