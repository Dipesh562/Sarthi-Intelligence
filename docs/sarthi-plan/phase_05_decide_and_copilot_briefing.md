# Phase 5 — Decide: Reorder, Dead-Stock Cash Reallocation & Morning Copilot

**Timeline Target:** ~1.4 calendar weeks | **Effort:** Low `7.0` / Likely `9.5` / High `13.0` ideal-days

---

## 1. Objective and Merchant Value
Turn forecasts into plain-language daily decisions: tell the shopkeeper exactly how much to reorder, which overstocked slow-movers NOT to buy (freeing trapped cash), and deliver a 30-second spoken Morning Copilot Briefing in Hindi, Marathi, English, or Hinglish where every number is 100% traceable to store metrics.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 3 (`data_maturity`) and Phase 4 (`forecast_engine`) exit gates passed.
- **Exit Criteria (Phase Gate):**
  1. `app/constants/stock_bands.py` defines explicit bands (`CRITICAL`, `URGENT`, `NORMAL`, `POSTPONED 14–30d`, `DEAD_STOCK_AVOID >30d & >= INR 500`) per C5.
  2. `decision_engine.py` computes deterministic `Decimal` target reorder quantities (`Q_order` rounded to `MOQ` / `pack_multiple`) and pairs dead-stock savings with urgent fast-movers.
  3. Multilingual XAI template generator (`hi`/`mr`/`en`/`hinglish`) renders plain-language `"why"` strings whose numbers are 100% verified against formula inputs (R-4); LLM wording (if enabled) passes numeric verification gate.
  4. `GET /api/v1/intelligence/briefing` + PWA Morning Copilot Card + 30-second `SarvamTTSClient` audio playback work end-to-end (with native synthesis fallback when Sarvam is down).
  5. `copilot_recommendations` table (`007_decision_recommendations.py`) persists shown recommendations for acceptance tracking.

## 3. Current State (Audit Evidence)
- **Decision Engine & Copilot (`DECIDE-01`, `DECIDE-02`):** `PLANNED` — `decision_engine.py`, `stock_bands.py`, `copilot_recommendations`, and `/api/v1/intelligence/briefing` do not exist.

## 4. Design
- **Stock Coverage Bands (`app/constants/stock_bands.py`, C5):**
  - `CRITICAL_STOCKOUT`: `days_remaining <= lead_time_days + 1`
  - `URGENT_REORDER`: `lead_time_days + 1 < days_remaining <= lead_time_days + 3`
  - `NORMAL_REORDER`: `lead_time_days + 3 < days_remaining <= 14`
  - `POSTPONED_BAND`: `14 < days_remaining <= 30` (excluded from urgent/buy-now; shown as healthy buffer)
  - `DEAD_STOCK_AVOID`: `days_remaining > 30 AND trapped_capital_inr >= Decimal('500.00')`.
- **Database Migration `007_decision_recommendations.py`:**
  - `copilot_recommendations`: `id` (PK), `store_id` (FK), `product_id` (FK nullable), `customer_id` (FK nullable), `briefing_date` (`Date`), `action_type` (`REORDER_URGENT`, `AVOID_DEAD_STOCK`, `KHATA_OVERDUE`, `MARGIN_ALERT`), `priority_rank` (`Integer`), `recommended_qty` (`Numeric(12,3)` nullable), `rupee_impact` (`Numeric(12,2)`), `explanation_context` (`JSON`), `explanation_text` (`Text`), `merchant_action` (`SHOWN`, `ACCEPTED`, `MODIFIED`, `DISMISSED`, `IGNORED`), `acted_at` (`DateTime(timezone=True)` nullable), `created_at` (`DateTime(timezone=True)`). Index: `ix_copilot_rec_store_date (store_id, briefing_date)`.
  - **Downgrade:** Drop `copilot_recommendations`.
- **Decision Engine (`app/services/decision_engine.py`):**
  - **Data Maturity Gate:** If `TIER_0_COLD` -> returns factual briefing only (low-stock count via static threshold + Khata overdue + margin alerts), **zero** velocity-based reorder quantities (R-5).
  - **Reorder Formula:** `Q_raw = max(0, (V_blend * (L + C) * Decimal('1.25')) - (stock + incoming_po))` (default `C=7`, `L=2` when supplier unlinked). Round up to `max(moq, ceil(Q_raw / pack_mult) * pack_mult)`.
  - **Dead-Stock Reallocation:** Flags `DEAD_STOCK_AVOID`, sets `recommended_order_qty = 0`, computes `avoided_spend_inr`, and pairs with top urgent SKUs.
  - **Multilingual XAI Templates (`app/services/xai_templates.py`):** Deterministic templates in `hi`, `mr`, `en`, `hinglish` injecting exact `V_blend`, `current_stock`, `lead_time`, `rupee_impact` from `explanation_context`.
  - **Morning Briefing (`generate_morning_briefing`):** Ranks top 3–5 actions across urgent stockouts, dead-stock cash traps, overdue Khata (`>14d`), and open `MarginAlert`s; generates concise `<30s` TTS script (`<=380` chars) and caches audio key via `SarvamTTSClient`.
- **API Contracts (`/api/v1/*`):**
  - `GET /api/v1/intelligence/briefing?lang=hi` — Auth: `OWNER` | Resp `200`: `{briefing_date, data_maturity, data_source: "LIVE"|"DEMO_SEED", actions:[{id, action_type, priority_rank, product_id, rupee_impact, explanation_text, explanation_context, merchant_action}], tts_script, tts_audio_url_or_base64}`.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P5-1** | Stock bands module & reorder `Q_order` engine | Create `stock_bands.py` (C5) & `decision_engine.py` reorder formula with MOQ/pack rounding | `app/constants/stock_bands.py`, `app/services/decision_engine.py` | P4-3 | P5-3 | M | 1.5 / 2.0 / 2.5 | `tests/unit/test_decision_reorder.py` | Exact `Decimal` `Q_order`; `14–30d` classified `POSTPONED_BAND` consistently | None / `git revert` | Task 5.1, C5, R-1 |
| **P5-2** | Dead-stock detector & cash reallocation | Flag `>30d` & `>= INR 500`, compute `avoided_spend_inr`, pair saved cash with urgent fast-movers | `app/services/decision_engine.py` | P5-1 | P5-3 | S | 1.0 / 1.5 / 2.0 | `tests/unit/test_dead_stock_reallocation.py` | Overstocked biscuit SKU gets `recommended_qty=0`, saved INR paired to urgent staple | None / `git revert` | Task 5.1, DECIDE-01 |
| **P5-3** | Multilingual XAI templates (`hi/mr/en/hinglish`) | Build `xai_templates.py` + numeric input-consistency assertion helper (`verify_xai_numbers`) | `app/services/xai_templates.py` | — | P5-1,2 | M | 1.0 / 1.5 / 2.0 | `tests/unit/test_decision_engine_xai.py` | Every number in rendered XAI text matches `explanation_context` inputs 100% | None / `git revert` | Task 5.1, R-4 |
| **P5-4** | Morning Briefing API, `007` schema, UI card & TTS | Create `007_decision_recommendations.py`, `GET /api/v1/intelligence/briefing`, Copilot UI card in `index.html`, and 30s `SarvamTTSClient` audio button | `migrations/versions/007_*.py`, `app/models/intelligence.py`, `app/routes/intelligence.py`, `app/templates/index.html` | P5-1,2,3; P1-6 | P5-5 | L | 2.0 / 2.5 / 3.5 | `tests/integration/test_morning_briefing.py` | Returns 3–5 ranked actions + `<30s` script; Sarvam-down mocks fall back to native synthesis | `ENABLE_COPILOT_BRIEFING` / `downgrade` | Task 5.2, DECIDE-02, R-9 |
| **P5-5** | Cold-start & low-DCS suppression gate tests | Verify `TIER_0_COLD` suppresses aggressive reorder quantities and surfaces factual-only briefing | `app/services/decision_engine.py`, `tests/unit/test_decision_cold_start.py` | P5-1,4 | — | S | 1.0 / 1.5 / 2.0 | `tests/unit/test_decision_cold_start.py` | `<7d` store or `DCS < 0.60` outputs 0 velocity reorders and `LOW_DATA_CONFIDENCE` notice | None / `git revert` | R-5, C6 |

## 6. Edge Cases & Failure Handling
- **Cold-start store (`TIER_0_COLD`):** Suppresses velocity reorders; returns factual low-stock + Khata + margin alerts (R-5).
- **Empty store (0 alerts/stockouts):** Returns encouraging concise summary (*"Sab maal theek hai"*), never crashes on empty list.
- **Sarvam TTS timeout/5xx:** Briefing API still returns `tts_script` (`200 OK`), frontend triggers `speakTextNative()` (R-9).

## 7. Security & Data Integrity Checklist
- [x] `GET /api/v1/intelligence/briefing` is `OWNER`-only (`HELPER` gets `403`).
- [x] All reorder & cash calculations use `Decimal`; zero LLM arithmetic.
- [x] `copilot_recommendations` strictly `store_id`-scoped.

## 8. Test Plan
- **New:** `test_decision_reorder.py`, `test_dead_stock_reallocation.py`, `test_decision_engine_xai.py`, `test_morning_briefing.py`, `test_decision_cold_start.py`.

## 9. Risks, Assumptions, Open Questions
- **Risk:** TTS script exceeding 30s (`~380` chars); enforce hard cap at 3 top actions in `tts_script` while returning up to 5 actions visually.

## 10. Rollback & Feature-Flag Strategy
- `ENABLE_COPILOT_BRIEFING` hides UI card & API gracefully; `flask db downgrade` drops `copilot_recommendations`.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 5 (Decide: Reorder, Dead-Stock Cash Reallocation & Morning Copilot)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/services/forecast_engine.py`, `app/services/khata_engine.py`, `app/services/sarvam_tts_client.py`, `app/routes/intelligence.py`, and `app/templates/index.html` BEFORE editing.
> 2. Reuse `SarvamTTSClient` and `get_store_data_maturity()`. Keep XAI 100% deterministic (`xai_templates.py`).
> 3. Work on branch `feat/phase-5-decide` in small commits (`P5-1` through `P5-5`).
> 4. Write tests BEFORE or WITH each task (band consistency C5, dead-stock >= INR 500, XAI number traceability, cold-start gating, Sarvam-down fallback).
> 5. Run `pytest -q` and `flask db upgrade`/`downgrade`; verify every exit criterion.
> 6. Update `docs/sarthi-plan/api_contract_v1.md` and `docs/sarthi-plan/PROGRESS.md`.
> 7. If any forecast input column is missing from `DailySKUState`, **STOP and report the schema gap instead of inventing fields.**

