# Phase 1 — Resilient Voice and Counter Operations

**Timeline Target:** ~1.6 calendar weeks | **Effort:** Low `8.5` / Likely `11.5` / High `15.5` ideal-days

---

## 1. Objective and Merchant Value
Make voice billing fast, accurate, and unbreakable in noisy neighborhood kirana stores—normalizing Hindi/Marathi/Hinglish fractions (*"paav", "ardha", "dedh", "dhai"*), surviving cloud LLM/STT outages with zero-latency local fallbacks, showing one-tap disambiguation chips, and subtly warning merchants at the counter when a Khata customer has overdue Udhaar.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 0B exit gate passed (persistent `DraftBill`, `Decimal` math, `@tenant_required`, `X-Idempotency-Key` active).
- **Exit Criteria (Phase Gate):**
  1. `normalizer.py` passes 100% of Hindi/Marathi/Hinglish numeral & fraction unit tests.
  2. `local_intent_parser.py` handles billing, Khata payment/balance, and stock check when Gemini AND Claude are mocked offline (`503`/timeout).
  3. Unified `LLMOrchestrator` enforces explicit timeouts (`4s`), thread/DB-safe rate limiting + circuit breaker, and structured JSON schema validation; `VOICE_PIPELINE_MODE=ai_first` works reliably; `voice.py:38` passes `filename`; dead `toggleChotuContinuousMode` DOM mismatch in `index.html` fixed.
  4. `ProductMatchingEngine` implements Stage-4 context ranking, `ProductSynonym` uniqueness constraint (`003_voice_and_khata_hardening.py`), and 2-confirmation synonym promotion rule; `eval/voice_golden.yaml` achieves `>=85%` offline top-1 / `>=90%` AI-mode accuracy.
  5. X1 STT A/B experiment completed on >=50 recorded real shop clips with signed go/no-go decision (`Gemini STT` vs `Sarvam Saaras v4` with top-50 keyterms).
  6. `DraftBill` response includes deterministic `credit_warning` when Khata balance `> INR 500` and oldest unpaid debit `> 14 days`; PWA shows disambiguation chips & credit badge.

## 3. Current State (Audit Evidence)
- **Voice Stack (`A8`):** `PARTIAL` — `stt_client.py` uses Gemini Multimodal Audio (no timeout, `voice.py:38` drops `filename`); `sarvam_tts_client.py` has 6s timeout & `bulbul:v3` fallback; `chotu.js` `WAKE_PREFIXES` has `'okay'` missing from `wake_aliases.json`; `index.html:5993-6078` targets missing DOM IDs; Web Speech `onerror` does not auto-switch to MediaRecorder.
- **LLM Orchestration (`A9`):** `PARTIAL` — `ai_orchestration.py` defaults to `'legacy'` (`config.py:37`), has no timeouts/circuit breaker, lacks `record_payment`/`business_query` in `_fallback_parser`; `gemini_limiter.py` is process-local and unlocked.
- **Product Matching (`A10`):** `PARTIAL` — Uses `>=70` (margin `>5`), `50-69` clarify, promotes synonyms at `evidence_count=1` (`conf=1.0`), no uniqueness constraint on `ProductSynonym`, no Stage-4 customer history boost.
- **Khata Credit Warning (`A12`):** `PLANNED` — Zero aging/overdue calculation; `alerts.py:14` claims aging but returns all `balance > 0`.

## 4. Design
- **Normalizer (`app/services/normalizer.py`):** Deterministic pipeline mapping Devanagari digits (`०-९` -> `0-9`), spoken Hindi/Marathi cardinals (`ek, don, teen, char, paanch...`), spoken fractions (`paav -> 0.25`, `ardha/aadha -> 0.5`, `pauna -> 0.75`, `savva -> 1.25`, `dedh -> 1.5`, `dhai -> 2.5`), and unit aliases (`kilo/kg`, `gram/g`, `liter/l`, `pudi/pkt/packet`, `darjan/dozen -> 12`) returning `Decimal` quantities.
- **Local Intent Parser (`app/services/local_intent_parser.py`):** Tier-3 deterministic parser behind Gemini -> Claude handling: `BILLING_ADD`, `BILLING_REMOVE`, `BILLING_CONFIRM`, `KHATA_PAYMENT`, `KHATA_BALANCE`, `STOCK_CHECK` with confidence `0.75–0.90`.
- **LLM Orchestrator & Circuit Breaker (`app/services/llm_orchestrator.py`):** Consolidates `ai_orchestration.py` + `chat_gemini_client.py` timeouts (`httpx`/`genai` `timeout=4.0s`), thread-safe sliding-window + circuit breaker (`OPEN` for `30s` after `3` consecutive 429/5xx/timeouts -> immediate Tier-2 Claude or Tier-3 local fallback, `<100ms` fail-over). Logs `llm_provider_used`, `fallback_triggered`, `stt_latency_ms`.
- **Product Matching Upgrade (`app/services/product_matching.py`, `app/models/product_synonym.py`):**
  - Alembic `003`: Add `UniqueConstraint('store_id', 'term', 'maps_to_product_id', name='uq_synonym_store_term_product')` (deduplicating any existing rows first in migration) + `Customer` / `KhataEntry` indexes for FIFO aging lookup.
  - Stage-1 `ProductSynonym` auto-matches ONLY when `evidence_count >= 2` OR `is_auto_learned == False` (manual/seeded); `evidence_count == 1` auto-learned acts as a `+15` Stage-4 boost instead of `1.0` auto-match.
  - Stage-4 composite score: `0.50 * TextSim + 0.30 * NormSalesVelocity + 0.20 * CustomerHistoryBoost`.
  - Calibrate thresholds (`>=88` margin `>=10` auto-match, `65-87` ambiguous, `<65` not found) against `eval/voice_golden.yaml`.
- **X1 STT Keyterm A/B (`app/services/stt_client.py`):** Extract `STTProvider` adapter (`GeminiSTTProvider`, `SarvamSaarasProvider`). Refresh per-store top-50 SKUs + confirmed synonyms (`<=64` chars each). Compare on `>=50` recorded shop clips (top-1 SKU acc, WER/item error rate, p95 latency, INR/store/mo).
- **Khata Credit Warning (`app/services/khata_engine.py`, `app/routes/alerts.py`):** `get_customer_credit_warning(store_id, customer_id)` computes FIFO unpaid debit age (walking `KhataEntry` credits minus total payments in `Decimal`) and average repayment cycle. Attach `credit_warning: {balance, oldest_unpaid_days, risk_level, message}` to `DraftBill` when `balance > Decimal('500.00')` and `oldest_unpaid_days > 14`. Fix `alerts.py` to return real aging days.
- **API & DB Changes:**
  - `POST /api/v1/voice/process_bill` (updated: includes `credit_warning`, `match_tier`, `fallback_used`, accepts `X-Idempotency-Key` optional on draft).
  - `GET /api/v1/alerts` (updated: real `oldest_unpaid_days`, owner-only for `udhaar_alerts`).
  - **Alembic Revision `003_synonym_uniqueness_and_khata_idx`:** Deduplicate duplicate `(store_id, term, maps_to_product_id)` keeping max `evidence_count`, add unique constraint `uq_synonym_store_term_product`, add index `ix_khata_store_customer_created (store_id, customer_id, created_at)`. **Downgrade:** Drop unique constraint & index.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P1-1** | Multilingual numeral & unit normalizer | Build `normalizer.py` with Devanagari/Latin numerals, Marathi/Hindi fractions (`paav/ardha/savva/dedh/dhai`), and unit maps returning `Decimal` | `app/services/normalizer.py` | P0B-3 | P1-2,6,7 | M | 1.0 / 1.5 / 2.0 | `tests/unit/test_normalizer.py` | *"ardha kilo chini aur dedh liter tel"* -> `0.5 kg`, `1.5 l` | None / `git revert` | Task 1.1, VOICE-01 |
| **P1-2** | Tier-3 `local_intent_parser.py` | Deterministic regex/grammar parser for billing add/remove/confirm, Khata payment/balance, stock checks | `app/services/local_intent_parser.py` | P1-1 | P1-3,6,7 | M | 1.5 / 2.0 / 2.5 | `tests/unit/test_local_intent_parser.py` | Parses 90%+ single/multi-item billing & Khata commands offline | None / `git revert` | Task 1.1, VOICE-01, R-9 |
| **P1-3** | LLM orchestrator, circuit breaker & voice fixes | Unify Gemini -> Claude -> Local parser with 4s timeouts & thread-safe circuit breaker; fix `voice.py:38` `filename` & `chotu.js`/`wake_aliases.json` sync & `index.html` DOM IDs & Web Speech `onerror` fallback | `app/services/llm_orchestrator.py`, `app/services/ai_orchestration.py`, `app/services/gemini_limiter.py`, `app/routes/voice.py`, `static/js/chotu.js`, `static/data/wake_aliases.json`, `app/templates/index.html` | P1-2 | P1-4,6 | L | 1.5 / 2.0 / 2.5 | `tests/unit/test_llm_fallback.py`, `tests/js/test_chotu_controller.test.js` | Mocked Gemini+Claude 503/timeout falls back to local parser `<200ms` with 200 OK; `.webm` passes `audio/webm` | `VOICE_PIPELINE_MODE` / revert | Task 1.1, A8, A9, R-9 |
| **P1-4** | Stage-4 context matching & synonym promotion | Add Stage-4 velocity+customer history re-ranker, `uq_synonym_store_term_product` (`003`), `evidence_count >= 2` promotion rule; calibrate `88/10` & `65-87` thresholds on golden set | `app/services/product_matching.py`, `app/models/product_synonym.py`, `migrations/versions/003_*.py` | P1-1 | P1-3,5,6 | M | 1.5 / 2.0 / 2.5 | `tests/unit/test_product_matching_cascade.py`, `scripts/eval_voice_golden.py` | *"lal packet"* promotes after 2 confirmations; golden set `>=85%` offline / `>=90%` AI | `MATCHER_STAGE4_ENABLED` / `downgrade` | Task 1.2, VOICE-02, R-3 |
| **P1-5** | X1 STT keyterm prompting A/B spike | Add `SarvamSaarasProvider` with top-50 SKU keyterms; run A/B vs Gemini STT on `>=50` noisy shop clips; record decision | `app/services/stt_client.py`, `scripts/eval_stt_ab.py`, `docs/sarthi-plan/x1_stt_ab_report.md` | P1-4 | P1-6,7 | M | 1.0 / 1.5 / 2.0 | `tests/unit/test_stt_sarvam_mock.py` | Mocked Sarvam timeout falls back to Web Speech; A/B metrics table & go/no-go logged | `STT_PROVIDER=gemini\|sarvam` | X1, C2, T2, R-9 |
| **P1-6** | Khata behavioural credit-risk warning | Implement FIFO unpaid-age & repayment cycle calc in `khata_engine.py`; attach `credit_warning` on `DraftBill`; fix `alerts.py` aging | `app/services/khata_engine.py`, `app/services/billing_engine.py`, `app/services/chat_cart_engine.py`, `app/routes/alerts.py` | P0B-3,7 | P1-1..5 | M | 1.0 / 1.5 / 2.0 | `tests/unit/test_khata_credit_warning.py` | Balance `>500` & overdue `>14d` returns structured `credit_warning`; pure `Decimal` | `ENABLE_CREDIT_WARNING` / revert | Task 1.3, A12 |
| **P1-7** | Disambiguation chips, credit badge & T1/T2 setup | Render interactive disambiguation chips & credit-warning badge in `index.html`; emit `stt_latency_ms`, `llm_provider_used`, `match_tier` logs; write T1 pilot script | `app/templates/index.html`, `static/js/chotu.js`, `docs/sarthi-plan/pilot_t1_script.md` | P1-3,4,6 | — | S | 1.0 / 1.0 / 1.5 | Manual UI checklist + JS unit tests | Ambiguous voice match shows clickable chips; credit badge visible on draft | Feature flag / revert | T1, T2, R-2, R-3 |

## 6. Edge Cases & Failure Handling
- **Gemini 429 / 503 / Hang:** 4s timeout triggers circuit breaker -> Claude -> `local_intent_parser.py`; never blocks counter.
- **Sarvam TTS & STT outage:** Falls back to browser `speechSynthesis` and Web Speech / text input seamlessly.
- **Ambiguous category (*"tel"*) or out-of-range option (*"teesra"* on 2 options):** Returns `AMBIGUOUS` with top-3 chips; invalid index asks again cleanly without mutating cart.
- **Duplicate synonym race:** `IntegrityError` on `uq_synonym_store_term_product` handled via upsert/increment.

## 7. Security & Data Integrity Checklist
- [x] `chosen_product_id` in `/voice/feedback` & `customer_id` in `get_customer_credit_warning` verified against `g.current_store_id`.
- [x] `udhaar_alerts` & `cost_price` gated to `OWNER` role.
- [x] Zero `float` in `normalizer.py` or `khata_engine.py`.

## 8. Test Plan
- **Extend:** `test_voice_pipeline.py` (clean `monkeypatch` for `VOICE_PIPELINE_MODE`), `test_stt_fix.py`, `test_disambiguation.py`, `test_chotu_accuracy.py`.
- **New:** `test_normalizer.py`, `test_local_intent_parser.py`, `test_llm_fallback.py` (end-to-end route tests with Gemini+Claude mocked down), `test_product_matching_cascade.py`, `test_stt_sarvam_mock.py`, `test_khata_credit_warning.py`.
- **CI Threshold:** Golden utterance set `>=85%` offline intent+qty accuracy, `<200ms` local fallback latency.

## 9. Risks, Assumptions, Open Questions
- **Risk:** Raising auto-match threshold from `70` to `88` could increase disambiguation prompts initially; mitigated by Stage-4 popularity/history boost and 2-tap synonym promotion.
- **Open Question:** Q3 (`06_open_questions.md`) — Confirm STT provider preference if X1 A/B shows Sarvam keyterms win at higher per-minute cost.

## 10. Rollback & Feature-Flag Strategy
- `STT_PROVIDER` (`gemini`/`sarvam`), `MATCHER_STAGE4_ENABLED`, `ENABLE_CREDIT_WARNING` allow instant per-feature rollback without redeploying.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 1 (Resilient Voice and Counter Operations)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/services/ai_orchestration.py`, `app/services/stt_client.py`, `app/services/product_matching.py`, `app/services/khata_engine.py`, `app/routes/voice.py`, `static/js/chotu.js`, and `app/templates/index.html` BEFORE editing.
> 2. Reuse `ProductMatchingEngine._normalize_multilingual`, `chat_fast_matcher.py`, and `SarvamTTSClient`; do NOT rewrite the Flask app or add LangGraph/multi-agent frameworks.
> 3. Work on branch `feat/phase-1-resilient-voice` in small commits (`P1-1` through `P1-7`).
> 4. Write tests BEFORE or WITH each task (including mocked 503/timeout LLM/STT down-tests and `Decimal` normalizer tests).
> 5. Run `pytest -q`, `node --test tests/js/test_chotu_controller.test.js`, and `python scripts/eval_voice_golden.py` after final edit; verify `>=85%` offline golden accuracy and 100% exit criteria.
> 6. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 7. If live Sarvam/Gemini keys are unavailable for X1 A/B real-audio evaluation, complete the adapter + mock tests and **STOP and report the missing audio/API credentials instead of fabricating A/B metrics.**

