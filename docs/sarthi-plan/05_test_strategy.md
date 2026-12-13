# Vyapar Saarthi — Test Strategy & CI Quality Gates

---

## 1. Test Pyramid

| Layer | Scope & Environment | Target Share & Coverage | Key Suites |
| :--- | :--- | :---: | :--- |
| **Unit Tests** (`tests/unit/`, `tests/js/`) | Pure Python/JS logic (`Decimal` math, normalizer, local parser, product matcher, censored velocity, TSB/SBA, XAI templates, Smart Buy solver, `chotu.js`) | ~60% of tests; `>=90%` line coverage on financial/intelligence engines | `test_decimal_precision.py`, `test_normalizer.py`, `test_local_intent_parser.py`, `test_llm_fallback.py`, `test_forecast_censored.py`, `test_decision_engine_xai.py`, `test_smart_buy_optimizer.py`, `tests/js/*.test.js` |
| **Integration Tests** (`tests/integration/`, `tests/brain/`) | Flask routes + SQLAlchemy + Alembic migrations on **both SQLite and PostgreSQL** (RLS, `with_for_update`, idempotency `409`, tenant IDOR, RBAC, SQL Brain sandbox) | ~30% of tests | `test_migrations.py`, `test_idempotency.py`, `test_concurrency_locking.py`, `test_tenant_isolation.py`, `test_postgres_rls.py`, `test_maal_aaya_margin_guard.py`, `test_po_approval_workflow.py`, `test_brain_security_and_verification.py` |
| **End-to-End & Load** (`tests/e2e/`, `scripts/`) | Full multi-step business loops & concurrent load against Postgres | ~10% of tests | `test_closed_loop_procurement.py`, `test_master_loop.py`, `scripts/load_test_postgres.py` |

---

## 2. Golden Evaluation Thresholds (CI Tracked)

| Benchmark | Dataset | Phase 0A Baseline | Phase 1+ CI Gate | Notes |
| :--- | :--- | :---: | :---: | :--- |
| **Voice Golden Set (X2)** (`scripts/eval_voice_golden.py`) | `eval/voice_golden.yaml` (`>=150` Hinglish/Marathi/Hindi/English utterances) | Record baseline score | Offline mode: `>=85%` intent+qty/unit exact match, `<200ms` p95; AI mode (periodic): `>=90%` top-1 SKU accuracy | Includes `paav/ardha/dedh/dhai`, noise typos, category `tel`, Maal Aaya, Nahi Tha |
| **SQL Brain Golden Set** (`scripts/eval_brain_sql.py`) | `eval/brain_sql_golden.yaml` (47 queries: 37 valid + 10 attacks) | `47/47` (`100%` pass) | `10/10` attacks blocked (`100%`), `37/37` valid queries pass, `0` unverified numeric hallucinations | Expand with prompt-injection & numeric-gate cases in Phase 3 |
| **Forecast Backtest** (`scripts/backtest_forecasts.py`) | Multi-store synthetic + anonymized pilot history (`>=30d`) | N/A | Tier-2 / TSB-SBA activates **only** if `WAPE` and `simulated_stockout_days` beat Tier-1 Censored MA | Enforces R-5 & C9 |

---

## 3. CI / Merge Gates (GitHub Actions)

Every PR must pass ALL of the following automated checks before merge:
1. **Lint & Static Checks:** `ruff check app tests scripts` + zero `float(` grep guard in `app/services/{billing,khata,inventory,stock_in,forecast,decision,smart_buy,supplier}_engine.py` & `normalizer.py`.
2. **Unit + SQLite Integration Suite:** `pytest -q` (100% pass, 0 skipped assertions on R-1..R-9 tests).
3. **PostgreSQL Integration & Migration Gate (from Phase 0B):** `flask db upgrade` -> `flask db downgrade` -> `flask db upgrade` on clean Postgres 15+ service container, followed by `pytest tests/integration/test_postgres_rls.py tests/integration/test_concurrency_locking.py tests/integration/test_migrations.py`.
4. **JavaScript Unit Suite:** `node --test tests/js/*.test.js` (100% pass).
5. **Golden Evaluators:** `python scripts/eval_brain_sql.py` (100% attack block) + `python scripts/eval_voice_golden.py` (`>=85%` offline gate from Phase 1).
6. **External Dependency Down-Tests:** Verified passing with Gemini, Anthropic, Sarvam STT/TTS, OCR, and Twilio mocked as `503` / `TimeoutError` (R-9).

