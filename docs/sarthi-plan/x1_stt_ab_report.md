# X1 Fair STT A/B Evaluation Report (Gemini STT vs Sarvam Saaras v4)

**Status:** `BLOCKED_INSUFFICIENT_CLIPS` (0 / 50 real shop audio clips present in repository; live keys unconfigured in CI/test environment)  
**Date:** 2026-12-13  
**Branch:** `feat/phase-1-resilient-voice` (`P1-5`)

## 1. Fair A/B Protocol Implemented
1. Both `GeminiSTTProvider` and `SarvamSaarasProvider` implement `STTProvider` in [stt_client.py](file:///D:/projectss/Sarthi%20Intelligence/app/services/stt_client.py).
2. `get_store_stt_vocabulary(store_id, limit=50, max_chars=64)` extracts up to 50 active SKUs sorted by store sales velocity plus confirmed/curated `ProductSynonym` terms (`<= 64` chars each).
3. **Symmetry / Fairness Guarantee:** Both Sarvam (`keyterms` multipart field) and Gemini (`Store vocabulary keyterms: ...` prompt suffix) receive the **exact same 50-term list** (`test_fair_vocabulary_parity_between_gemini_and_sarvam` in [test_stt_sarvam_mock.py](file:///D:/projectss/Sarthi%20Intelligence/tests/unit/test_stt_sarvam_mock.py)).

## 2. Live Execution Gap (Anti-Fabrication Record)
- Running `python scripts/eval_stt_ab.py` cleanly reports `BLOCKED_INSUFFICIENT_CLIPS`: `0` audio files exist under `eval/stt_audio_manifest.yaml` (requires `>= 50` recorded noisy kirana audio clips) and live `SARVAM_API_KEY` / `GEMINI_API_KEY` are not supplied for paid live transcription.
- Per project rules, **no synthetic/fabricated accuracy, WER, latency, or vendor cost numbers are recorded.**

## 3. Operator Runbook to Complete X1 Measurement
1. Populate `eval/stt_audio_manifest.yaml` with `>= 50` real shop `.wav`/`.webm` clips (`audio_path`, `expected_transcript`, `expected_product_id`, `language_hint`).
2. Supply `GEMINI_API_KEY` and `SARVAM_API_KEY` in environment.
3. Run:
   ```bash
   python scripts/eval_stt_ab.py --manifest eval/stt_audio_manifest.yaml
   ```
4. **Measured Go/No-Go Rule:** Keep `STT_PROVIDER=sarvam` only if Sarvam achieves strictly higher `product_top1_accuracy` (`>= +3pp`) OR lower `item_error_rate` within acceptable `p95_latency_ms` (`<= 1500ms`) and projected monthly cost at `50 / 150 / 300` commands/day (`project_monthly_cost_inr`). Otherwise stay on `STT_PROVIDER=gemini` (default).
