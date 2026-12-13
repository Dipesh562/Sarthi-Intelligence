# Vyapar Saarthi — Architecture Decision Log (ADR)

**Status:** Proposed / Baseline for Execution  
**Date:** 2026-12-12  
**Authority Hierarchy:** Code (reality) -> Product Vision -> Technical Blueprint -> Roadmap

---

## Summary Table

| ID | Topic | Decision | Reversibility | Owner Phase |
| :--- | :--- | :--- | :--- | :--- |
| **C1** | Chat cart & Brain status | Classify both as `PARTIAL`; fix `cart_session.py` + `brain/routes.py` `Tuple` bug | High | Phase 0B / 3 |
| **C2** | STT provider | Keep **Gemini Multimodal Audio** (`stt_client.py`) as Phase 0–1 baseline; evaluate **Sarvam Saaras v4** via X1 A/B | High (adapter) | Phase 1 |
| **C3** | API prefix | Standardize ALL endpoints on **`/api/v1/*`**; update Blueprint/Roadmap new routes to `/api/v1/*` | Medium | Phase 0A |
| **C4** | Multi-store | **Freeze** multi-store features; enforce `Store.is_active` check and include in tenant-isolation tests | High | Phase 0B |
| **C5** | Stock bands | Define `URGENT`, `NORMAL`, `POSTPONED (14-30d)`, `AVOID (>30d & >= INR 500)` in one module `app/constants/stock_bands.py` | High | Phase 5 |
| **C6** | Data maturity | Single canonical `data_maturity(store_id)` returning `TIER_0_COLD` / `TIER_1_VELOCITY` / `TIER_2_PATTERN` + `DCS` | High | Phase 3 |
| **C7** | Supplier reliability | Specify exact EWMA (`lambda=0.25`) update rules for `on_time_delivery_rate`, `fulfillment_rate`, `price_stability_score` | High | Phase 6 |
| **C8** | Draft cleanup | Expire `DraftBill` & `ChatSession` by **`updated_at` (last activity)**, not `created_at` | High | Phase 0B |
| **C9** | Forecast accuracy metrics | Use **MAE, WAPE, MASE** + decision-aware stockout/excess cost; compute APE only when `actual > 0` | High | Phase 4 |
| **C10** | LLM model IDs & params | Move all model IDs to `Config`/env; remove deprecated/non-existent IDs; validate outputs via JSON schema + deterministic code | High | Phase 0A |
| **X1** | STT keyterm prompting | Time-boxed A/B of Sarvam Saaras v4 (top-50 SKU keyterms) vs Gemini STT on recorded shop audio | High (feature flag) | Phase 1 |
| **X2** | Golden-utterance eval | Build 150+ Hinglish/Marathi/Hindi/English golden utterance suite in CI (`eval/voice_golden.yaml`); Langfuse optional/later | High | Phase 0A |
| **X3** | Postgres RLS | Adopt RLS + dedicated read-only `brain_ro` DB role (no `BYPASSRLS`) as defence-in-depth alongside app validator | Medium | Phase 0B / 3 |
| **X4** | Bill-photo extraction | Time-boxed spike (Gemini multimodal vs Sarvam Document Extract) on 30 real bills -> `DRAFT` stock-in only | High | Phase 2 |
| **X5** | Forecasting models | Censored moving average baseline + TSB/SBA-Croston for intermittent SKUs; Foundation TS models in **PARKING LOT** | High | Phase 4 |
| **X6** | Smart Buy solver | Two-pass greedy as baseline & oracle; prototype `scipy.optimize.milp` (HiGHS) or OR-Tools CP-SAT; verify `spend <= budget` in `Decimal` | High | Phase 6 |
| **X7** | WhatsApp rails | PO dispatch via `wa.me` deep link (INR 0); benchmark Meta Cloud API vs Twilio for customer receipts in Phase 8 | High | Phase 6 / 8 |

---

## Detailed ADRs (C1–C10)

### ADR-C1: Status Reconciliation for Chat Cart, Disambiguation & SQL Brain
- **Context:** Product Vision §7 marks cart/disambiguation and SQL Brain `IMPLEMENTED & VERIFIED`, while Roadmap §1 marks them `PARTIAL`. Audit found `chat_cart_engine.py` uses `float` arithmetic and `cart_session.py` uses process-local RAM; `brain/routes.py` has a `NameError` (`Tuple` unimported) and uses primary DB role.
- **Options:** (1) Treat as done and build on top; (2) Mark `PARTIAL` and harden before Intelligence layers.
- **Decision:** Classify both as `PARTIAL`. Replace `cart_session.py` RAM dict and `chat_cart_engine.py` float math in Phase 0B; fix `brain/routes.py` and harden `app/brain/` in Phase 3.
- **Consequences:** Adds ~2 ideal-days in Phase 0B/3; prevents silent multi-worker cart loss and `NameError` in prod.
- **Reversibility:** High.

### ADR-C2: Speech-to-Text (STT) Provider Baseline vs. Sarvam Migration
- **Context:** Blueprint §1.1 mentions Whisper/Sarvam + Web Speech, whereas `stt_client.py` actually uses **Google Gemini Multimodal Audio**, and `index.html` uses Web Speech API primary with MediaRecorder fallback only when Web Speech is unavailable.
- **Options:** (1) Immediately rewrite `stt_client.py` to Sarvam; (2) Keep Gemini STT + Web Speech as Phase 0A baseline, fix `voice.py:38` missing `filename` bug & add timeout, then run X1 A/B against Sarvam Saaras v4 in Phase 1.
- **Decision:** Option 2. Do not rip out working Gemini STT before measuring real shop audio accuracy/latency/cost.
- **Consequences:** Zero Phase 0 disruption; objective data drives provider choice in Phase 1.
- **Reversibility:** High (`STTClient` provider interface).

### ADR-C3: Canonical API Prefix (`/api/v1/*`)
- **Context:** All 15 existing API blueprints use `/api/v1/*` (`billing`, `voice`, `chat`, etc.). Blueprint §16 & Roadmap §10.1 propose `/api/*` without `/v1`.
- **Options:** (1) Change all 15 existing routes & frontend calls to `/api/*`; (2) Keep `/api/v1/*` as the single canonical prefix for all existing and new endpoints (`/api/v1/inventory/stock-in`, `/api/v1/intelligence/*`, `/api/v1/procurement/*`).
- **Decision:** Option 2 — standardize exclusively on **`/api/v1/*`** (fixing `brain_bp` so HTML `/brain/ask` stays separate or clearly documented, and JSON APIs live under `/api/v1/brain/*`).
- **Consequences:** Zero breaking changes to `index.html` or 255 existing tests; eliminates C3 ambiguity across all phase contracts.
- **Reversibility:** Medium (URL routing).

### ADR-C4: Multi-Store Feature Freeze
- **Context:** `OwnerStore` and `/api/v1/stores/*` exist, but `User.accessible_store_ids` ignores `Store.is_active == False`, `X-Store-ID` is documented but unimplemented, and `auth.py` mixes session lookup patterns.
- **Options:** (1) Remove multi-store; (2) Build cross-store consolidated analytics; (3) Freeze multi-store features, fix `is_active` scoping bug, reject unimplemented `X-Store-ID` spoofing, and test multi-store isolation thoroughly.
- **Decision:** Option 3 — freeze multi-store UI/features (R-8 focus on single-shop mastery), fix `is_active` filter in `User.accessible_store_ids` in Phase 0B, and include multi-store owner switching in tenant-isolation tests.
- **Consequences:** Prevents security holes without expanding scope.
- **Reversibility:** High.

### ADR-C5: Explicit Stock Coverage Bands
- **Context:** Decision Engine flags dead stock at `>30` days cover; Smart Buy excludes `>14` days and puts `>30` in `avoid_buying`; the `14–30` day band was undefined.
- **Options:** (1) Leave implicit; (2) Centralize explicit configurable bands in `app/constants/stock_bands.py`.
- **Decision:** Define canonical bands in `app/constants/stock_bands.py`:
  - `CRITICAL_STOCKOUT`: `days_remaining <= lead_time_days + 1`
  - `URGENT_REORDER`: `lead_time_days + 1 < days_remaining <= lead_time_days + 3` (eligible for Smart Buy Pass 1)
  - `NORMAL_REORDER`: `lead_time_days + 3 < days_remaining <= 14` (eligible for Smart Buy Pass 2)
  - `POSTPONED_BAND`: `14 < days_remaining <= 30` (healthy buffer; excluded from Smart Buy `buy_now`, shown as `healthy_sufficient` / `postponed`)
  - `DEAD_STOCK_AVOID`: `days_remaining > 30 AND trapped_capital_inr >= Decimal('500.00')` (flagged `avoid_buying` + cash reallocation).
- **Consequences:** Eliminates ambiguity between `decision_engine.py` and `smart_buy_engine.py`.
- **Reversibility:** High (constants module).

### ADR-C6: Canonical Data Maturity & DCS Function
- **Context:** Blueprints mix Tier 0 (`<7` active days), Stage B (`day 8`), and `DCS` (`ActiveBillingDays_7d / 5 < 0.60`).
- **Options:** (1) Keep separate checks; (2) Implement one canonical `get_store_data_maturity(store_id, as_of_date)` in `app/services/state_engine.py`.
- **Decision:** Option 2. `get_store_data_maturity()` returns `DataMaturityStatus(tier, active_billing_days_total, active_billing_days_7d, dcs_score, allow_velocity_forecasts, allow_pattern_models)`:
  - `TIER_0_COLD`: `active_billing_days_total < 7` OR `dcs_score < 0.60` (factual reporting + static `low_stock_threshold` only; suppresses velocity-based reorder quantities).
  - `TIER_1_VELOCITY`: `active_billing_days_total >= 7` AND `dcs_score >= 0.60` (`7d/14d` censored velocity + TSB/SBA + Smart Buy).
  - `TIER_2_PATTERN`: `active_billing_days_total >= 60` AND `dcs_score >= 0.70` AND backtest proves `WAPE_tier2 < WAPE_tier1`.
- **Consequences:** Enforces R-5 uniformly across `forecast_engine`, `decision_engine`, `smart_buy_engine`, and Copilot briefing.
- **Reversibility:** High.

### ADR-C7: Per-Metric Supplier Reliability EWMA Rules
- **Context:** Blueprint §14.1 specifies `lambda = 0.25` for EWMA but omits the update rule for `price_stability_score` and initial cold-start handling.
- **Decision:** Define deterministic update rules in `supplier_engine.py` using `Decimal` (`LAMBDA = Decimal('0.25')`, `ONE_MINUS_LAMBDA = Decimal('0.75')`):
  - `on_time_score = max(0, 100 - 20 * max(0, actual_days - promised_days))` -> `new_on_time = 0.25 * on_time_score + 0.75 * old_on_time`
  - `fulfillment_score = min(100, (total_received_qty / total_ordered_qty) * 100)` -> `new_fulfillment = 0.25 * fulfillment_score + 0.75 * old_fulfillment`
  - `price_stability_score`: for each received PO line with a quoted price, `line_dev_pct = abs(actual_unit_cost - quoted_unit_cost) / max(0.01, quoted_unit_cost) * 100`; `order_price_score = max(0, 100 - 5 * avg_line_dev_pct)` (e.g., 2% variance = 90, 20% = 0) -> `new_price_stability = 0.25 * order_price_score + 0.75 * old_price_stability`
  - `composite_reliability_score = 0.45 * on_time + 0.35 * fulfillment + 0.20 * price_stability`.
- **Consequences:** Fully testable, deterministic, and prevents unexplained drift.
- **Reversibility:** High.

### ADR-C8: Draft & Session Cleanup by Last Activity
- **Context:** Blueprint §15 purges `draft_bills` older than `24h` from `created_at`, which can delete an active multi-turn cart created earlier in the day or kept open across shifts.
- **Decision:** Add `updated_at` (`DateTime(timezone=True)`, `onupdate=utcnow`) to `draft_bills` and purge only where `updated_at < now - 24h` (and `status == 'draft'`). Purge `idempotency_keys` where `expires_at < now` (default TTL 48h).
- **Consequences:** Active carts survive as long as the merchant interacts with them.
- **Reversibility:** High.

### ADR-C9: Intermittent-Safe Forecast Accuracy Metrics
- **Context:** Roadmap Task 4.2 uses `ape_percent` (MAPE), which divides by zero when actual daily/weekly kirana SKU demand is `0`.
- **Decision:** Track `MAE`, `WAPE` (`SUM(|actual - pred|) / max(1, SUM(actual))`), `MASE` (vs naive 7-day persistence), and decision-aware simulated metrics (`simulated_stockout_days`, `simulated_excess_stock_inr`). Store `ape_percent` as `NULL` whenever `actual_demand_qty == 0` (compute only where `actual > 0`).
- **Consequences:** Valid accuracy telemetry even for slow/intermittent SKUs.
- **Reversibility:** High.

### ADR-C10: Model ID Externalization, Gemini Migration & Schema Validation
- **Context:** `ai_orchestration.py` hardcodes `gemini-3.6-flash`, `gemini-2.5-flash`, `gemini-1.5-flash`, and `claude-3-5-sonnet-20241022`; `chat_gemini_client.py` includes `gemini-3.8-flash` and relies on `temperature=0.0`; `gemini-2.5-flash` is deprecated and routed by Google to `gemini-3.5-flash-lite` since 2026-12-01; newer Gemini models may ignore `temperature`/`top_p`/`top_k`; `claude-3-5-haiku` is superseded by `claude-haiku-5-5`.
- **Decision:**
  1. Remove ALL hardcoded model strings from services (`ai_orchestration.py`, `stt_client.py`, `chat_gemini_client.py`, `brain/generator.py`). Read exclusively from `Config` (`GEMINI_CHAT_MODEL`, `GEMINI_STT_MODEL`, `BRAIN_GEMINI_MODEL`, `ANTHROPIC_FALLBACK_MODEL` defaulting to current env-configured Haiku e.g. `claude-haiku-5-5`).
  2. Never rely on `temperature=0` for safety or determinism: enforce **Pydantic / `google.genai` `response_schema` JSON schema validation** + deterministic downstream Python validation.
  3. Add a Gemini regression suite against mocked + live-smoke responses in Phase 0A.
- **Consequences:** Model swaps require zero code edits; extraction correctness is enforced structurally.
- **Reversibility:** High (env config).

---

## Detailed ADRs (X1–X7)

### ADR-X1: STT Keyterm Prompting (Sarvam Saaras v4 A/B Experiment)
- **Context:** Kirana brand/local product names (*"Chings", "Shengdana", "Nirma"*) fail generic STT. Sarvam Saaras v4 supports up to 50 keyterms (`<=64` chars each).
- **Decision:** In Phase 1 (after X2 golden set exists), build a nightly/cached per-store top-50 SKU + confirmed synonym keyterm list and run an A/B evaluation on >=50 recorded noisy shop audio clips comparing current Gemini STT vs Sarvam Saaras v4 (with keyterms).
- **Adopt Criteria:** Adopt Sarvam as primary STT only if product-match top-1 accuracy improves by >=5% absolute OR item-level error rate drops >=15% relative, p95 latency <= 2.5s, and projected cost fits T2 budget (< INR 150/store/mo).
- **Reversibility:** High (adapter behind `STTClient` + feature flag `STT_PROVIDER`).

### ADR-X2: Golden-Utterance Evaluation Suite in CI
- **Context:** Voice accuracy across Hindi/Marathi/Hinglish fractions and noise currently has only 47 Brain SQL queries (`eval_brain_sql.py`) and small unit tests—no unified 150+ voice utterance benchmark.
- **Decision:** Create `eval/voice_golden.yaml` (>=150 utterances covering numerals, `paav/ardha/dedh/dhai`, category terms like `tel`, ambiguous items, noise typos, Maal Aaya, Nahi Tha, Khata) and `scripts/eval_voice_golden.py` run in CI (deterministic normalizer + fast matcher + local fallback parser offline; optional live LLM mode). Defer self-hosted Langfuse to Phase 8 / optional ops (do not mandate heavy infra for student team).
- **Reversibility:** High.

### ADR-X3: PostgreSQL Row-Level Security (RLS) as Defence-in-Depth
- **Context:** Billing has a proven `customer_id` cross-tenant IDOR (`A7`). App-layer `store_id` filters can be forgotten by future devs.
- **Decision:** Design and prototype Postgres RLS in Phase 0B (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY; FORCE ROW LEVEL SECURITY;` using `NULLIF(current_setting('app.current_store_id', true), '')::bigint`), set via `SET LOCAL app.current_store_id = :sid` in a SQLAlchemy `before_cursor_execute` / transaction hook, PLUS create a dedicated `sarthi_brain_ro` Postgres role (read-only `SELECT` on views/tables, `NOBYPASSRLS`) for `app/brain/executor.py` in Phase 3. Keep app-layer `@tenant_required` (`g.current_store_id`) as primary guard so SQLite tests continue working.
- **Reversibility:** Medium (migration to enable/disable RLS policies).

### ADR-X4: Bill-Photo Extraction Spike for "Maal Aaya"
- **Context:** Typing 20–40 wholesale distributor invoice lines slows down "Maal Aaya" adoption.
- **Decision:** Run a time-boxed (2 ideal-day) spike in Phase 2 evaluating **Gemini Multimodal API** (already integrated, zero new vendor) vs **Sarvam Document Extract** (~INR 1/page) on >=30 real distributor bills (printed + handwritten). Output MUST populate a `DRAFT` stock-in screen (`StockInDraft`) that the merchant edits/confirms—NEVER auto-commit.
- **Go/No-Go Gate:** Line-item qty+rate accuracy >=80% on printed bills and latency <=8s; if below gate, ship voice + quick-form "Maal Aaya" first and defer photo extraction.
- **Reversibility:** High (behind feature flag `ENABLE_BILL_OCR`).

### ADR-X5: Intermittent-SKU Forecasting (TSB / SBA-Croston)
- **Context:** Many kirana SKUs (spices, specialty biscuits, batteries) have intermittent zero-sale days where moving averages under/over-react.
- **Decision:** Keep Censored Moving Average (`7d/14d`) as Tier-1 baseline. Add **in-house pure-Python SBA (Syntetos-Boylan Approximation) / TSB (Teunter-Syntetos-Babai)** (~80 lines, `Decimal`-safe, zero heavy C/statsforecast dependency bloat on Python 3.14) evaluated against moving average on backtests with C9 metrics (`WAPE`, `MASE`, simulated stockout days). Foundation TS models (Chronos-2, TimesFM) are **PARKING LOT** only (shadow mode after 60+ real days).
- **Reversibility:** High.

### ADR-X6: Smart Buy Solver (Greedy Oracle -> MILP/CP-SAT Evaluation)
- **Context:** Kirana procurement has hard integer pack multiples, MOQs, supplier `min_order_value_inr`, and delivery fees—cases where greedy heuristics can leave budget stranded or pick suboptimal bundles.
- **Decision:** Build and ship the Blueprint's **Two-Pass Constrained Priority-Knapsack** first in Phase 6 as the deterministic baseline & correctness oracle. Then run a time-boxed prototype of **OR-Tools CP-SAT** or **`scipy.optimize.milp` (HiGHS)** (all currency converted to integer paise `int(amt * 100)`). Adopt MILP/CP-SAT only if it improves stockout-risk reduction or budget utilization on a 20-store fixture suite within `<150ms` runtime and passes a mandatory `Decimal` post-check (`SUM(line_totals) <= budget_inr`).
- **Reversibility:** High (pluggable `SolverStrategy` behind flag).

### ADR-X7: WhatsApp Dispatch & Customer Receipt Cost Optimization
- **Context:** `receipts.py` uses Twilio (paid per message, currently broken due to missing `Config.TWILIO_*`). POs do not need server-sent API messages when the merchant has WhatsApp on their phone.
- **Decision:**
  - **Purchase Orders (Phase 6):** Use **`wa.me/<phone>?text=...` deep links** (INR 0 API cost, human merchant reviews and presses send on their own WhatsApp).
  - **Customer Receipts (Phase 0B / 8):** Fix missing `Config.TWILIO_*` in Phase 0B so existing Twilio adapter doesn't crash; add a low-priority Phase 8 evaluation comparing **Meta WhatsApp Cloud API direct** (~INR 0.115/utility msg) vs Twilio vs `wa.me` share link.
- **Reversibility:** High.

---

## Explicitly Rejected & Parking Lot

- **PARKING LOT (no work scheduled):** On-device Indic STT (`IndicConformer`/`sherpa-onnx`), foundation time-series models (Chronos-2/TimesFM) in shadow mode (>60d data), ONDC live integration beyond interface stub, embedding/vector product search (revisit only if category queries still fail after X1 + Stage-4 ranking).
- **REJECTED (do not build):** Multi-agent frameworks / LangGraph swarms, GraphRAG, speech-to-speech live APIs, autonomous purchasing without `OWNER` approval, microservices/Kubernetes, Kafka/RabbitMQ message brokers.

