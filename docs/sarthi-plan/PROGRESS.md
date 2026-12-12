# Sarthi Intelligence — Planning & Execution Progress

**Plan Run Status:** Complete (all 18 planning docs under `docs/sarthi-plan/`)  
**Current Implementation Phase:** **Phase 0A — Safety Net and Model Hygiene** (Branch: `feat/phase-0a-safety-net`)  
**Updated:** 2026-12-12

## Phase 0A Task Progress (`P0A-1` .. `P0A-6`)
- [x] `P0A-1`: 160-utterance multilingual golden dataset (`eval/voice_golden.yaml`) + schema validator (`tests/unit/test_voice_golden_schema.py`)
- [x] `P0A-2`: Golden evaluation harness (`scripts/eval_voice_golden.py`) + smoke test (`tests/test_voice_golden_smoke.py`)
- [x] `P0A-3`: Model IDs externalized to `Config` + Pydantic `response_schema` validation + regression tests (`tests/unit/test_model_config_and_schema.py`)
- [x] `P0A-4`: `X-Request-ID` structured JSON logging middleware (`app/middleware/logging_middleware.py`) + Sentry `send_default_pii=False` + `print()` cleanup (`tests/unit/test_request_id_logging.py`)
- [x] `P0A-5`: GitHub Actions CI workflow (`.github/workflows/ci.yml`), `pyproject.toml`, and `tests/unit/test_ci_config.py`
- [x] `P0A-6`: Canonical `/api/v1/*` contract map (`docs/sarthi-plan/api_contract_v1.md`), `docs/sarthi-plan/startup_checklist.md`, and `tests/unit/test_api_contract_sync.py`

## Phase 0A Recorded Baseline Metrics
- **Test Counts:** `265` pytest (up from `255` baseline) + `8` Node JS tests + `47/47` Brain SQL golden queries (`10/10` attacks blocked)
- **Voice Golden Baseline (`scripts/eval_voice_golden.py --mode offline`, 160 utterances):**
  - Intent Accuracy: `81.87%` (`131/160`)
  - Qty + Unit Exact Match: `67.52%` (`106/157`)
  - Top-1 SKU Accuracy: `64.63%` (`95/147`)
  - Ambiguous Detection: `90.00%` (`9/10`)
  - Latency: `~5.4ms` avg / `~12.8ms` p95
