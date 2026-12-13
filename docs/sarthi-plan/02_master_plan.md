# Vyapar Saarthi (Sarthi Intelligence) — Master Build Plan

**Date:** 2026-12-12  
**Planning Horizon:** 10 Sequential/Overlapping Phases (Phase 0A -> Phase 8)  
**Source of Truth:** Audited Codebase (`00_audit_report.md`) + Decisions (`01_decisions.md`)

---

## 1. Team Capacity Assumptions & Calibration

- **Team Structure:** 4 part-time student developers working alongside college coursework.
- **Per-Developer Capacity:** 12–15 effective coding hours/week = **1.75 ideal-days/week** (range: `1.5–2.0` ideal-days/week/dev), accounting for classes, exams, PR reviews, and debugging.
- **Team Throughput:** **~7.0 team ideal-days/week** (range: `6.0–8.0` ideal-days/week).
- **Phase Sizing Rule:** No phase exceeds ~3 calendar weeks (`<= 21` likely team ideal-days). Every task is `<= 1` PR and `<= 2.5` likely ideal-days.

---

## 2. Phase Overview Table

| Phase | Goal | Effort (Low / Likely / High ideal-days) | Est. Calendar (at 7 id/wk) | Exit Gate |
| :--- | :--- | :---: | :---: | :--- |
| **0A: Safety Net & Model Hygiene** | Golden voice eval set (X2), externalize model IDs (C10), CI baseline, `request_id` logs, API map, startup validation list | 5.0 / 7.0 / 9.5 | ~1.0 wk | CI green (255 py + 8 js + 47 brain + >=150 golden voice utterances baseline); 0 hardcoded model IDs |
| **0B: Production Hardening** | DB fail-fast, Alembic `001` baseline, `Decimal` everywhere, `idempotency_keys`, sorted row locks, persistent draft/cart state, `@tenant_required` + IDOR/RBAC fixes, RLS prototype (X3), last-activity cleanup | 13.5 / 18.0 / 24.5 | ~2.6 wks | Postgres test suite green; 0 float in money/qty paths; concurrent confirm, IDOR & multi-worker cart tests pass |
| **1: Resilient Voice & Counter** | Normalizer, Tier-3 local parser, LLM orchestrator + timeouts/circuit breaker, Stage-4 ranking + synonym promo, X1 STT A/B, Khata credit warning, UI chips | 8.5 / 11.5 / 15.5 | ~1.6 wks | Golden voice match >=85% offline / >=90% AI; all LLM/STT/TTS down-tests pass; X1 A/B report signed off |
| **2: Data Health Foundation** | *"Maal Aaya"* stock-in + cost/margin guard, X4 bill-photo spike, *"Nahi Tha"* lost sales, adoption metrics, complete movement ledger | 7.0 / 9.5 / 13.0 | ~1.4 wks | Stock-in margin alert & lost-sale APIs/voice tested; X4 go/no-go decided on >=30 real bills |
| **3: Understand (Brain & State)** | Brain hardening (`Tuple` fix, `sarthi_brain_ro`, RLS, `verify_numbers` gate, summarizer fixes), `daily_sku_states`, canonical `data_maturity` (C6), advisory locks, ledger reconciliation | 7.5 / 10.0 / 13.5 | ~1.4 wks | `SUM(movements) == stock` holds across all paths; Brain passes adversarial & numeric gate tests |
| **4: Predict (Demand & Stockout)** | Censored velocity (`alpha=0.80`), P95 clamping, Tier 0/1/2 + TSB/SBA (X5), `days_until_stockout`, `DemandForecastLog`, C9 metrics, backtest harness | 7.5 / 10.5 / 14.0 | ~1.5 wks | Zero-stockout censorship test passes; backtest proves Tier-2/TSB vs MA; cold-start gating verified |
| **5: Decide & Morning Copilot** | Explicit stock bands (C5), target reorder `Q_order`, dead-stock cash reallocation, multilingual XAI (R-4), morning briefing API + UI + 30s TTS, acceptance schema | 7.0 / 9.5 / 13.0 | ~1.4 wks | Briefing returns 3–5 verified actions + <30s audio; every XAI number matches inputs 100% |
| **6: Procure & Smart Buy** | Suppliers & EWMA reliability (C7), Smart Buy greedy oracle + X6 MILP/CP-SAT spike, PO state machine (`OWNER` approval + idempotency), WhatsApp `wa.me` + ONDC stub, UI modal | 10.5 / 14.0 / 19.0 | ~2.0 wks | `spend <= budget_inr` invariant holds 100%; `HELPER` PO approve returns 403; X6 benchmarked |
| **7: Learn & Close the Loop** | Atomic PO receiving -> stock-in + margin check + reliability update, forecast calibration reports, recommendation acceptance analytics, Master Loop E2E test | 5.5 / 7.5 / 10.0 | ~1.1 wks | `test_master_loop.py` passes end-to-end across Operate -> Learn |
| **8: Offline, Pilot & Launch** | SW caching + IndexedDB catalog, idempotent offline queue, load/soak tests, security review, observability dashboards, backup/restore drill, unit cost model (X7), pilot runbook | 8.5 / 11.5 / 15.5 | ~1.6 wks | Offline billing syncs cleanly; 24h soak & Postgres backup restore verified; pilot runbook approved |
| **TOTAL** | **All 10 Phases** | **80.5 / 109.0 / 147.5** | **~15.6 wks** | Full production & pilot readiness |

*Note on Calendar Compression:* With smart parallelisation across 4 developers (e.g., overlapping Phase 1 UI/STT with Phase 2 backend schemas after Phase 0B exits), wall-clock time to M4 is ~12–15 weeks.

---

## 3. Dependency Graph (Adjacency List — Zero Forward References Verified)

```yaml
dependencies:
  P0A: []
  P0B: [P0A]
  P1:  [P0B]          # Voice/counter mutations & persistent cart require P0B hardening
  P2:  [P0B, P1]      # Voice "Maal Aaya" & "Nahi Tha" build on normalizer/orchestrator + P0B Decimal/idempotency
  P3:  [P0B, P2]      # State Engine requires complete movement ledger & lost_sales (P2); Brain hardening requires P0B RLS/auth
  P4:  [P2, P3]       # HARD RULE: forecast_engine requires lost_sale_service (P2) & state_engine (P3)
  P5:  [P3, P4]       # decision_engine requires canonical data_maturity (P3) & forecasts (P4)
  P6:  [P0B, P5]      # HARD RULE: smart_buy_engine requires decision_engine (P5) & supplier_engine (P6-1); PO approval requires P0B RBAC/idempotency
  P7:  [P2, P4, P6]   # PO receive calls stock_in_service (P2) & updates reliability (P6); calibration reads forecast_logs (P4)
  P8:  [P0B, P1, P7]  # Offline queue uses P0B X-Idempotency-Key; pilot readiness follows full loop (P7)
```

**Topological Check:** `P0A < P0B < P1 < P2 < P3 < P4 < P5 < P6 < P7 < P8`. Every edge `(u -> v)` satisfies `index(u) < index(v)`. **ZERO forward references.**

---

## 4. Critical Path & Parallelisation Map (4 Part-Time Developers)

- **Critical Path (`~94` likely ideal-days):** `P0A (7.0)` -> `P0B (18.0)` -> `P1 (11.5)` -> `P2 (9.5)` -> `P3 (10.0)` -> `P4 (10.5)` -> `P5 (9.5)` -> `P6 (14.0)` -> `P7 (7.5)` -> `P8 (11.5)` (with intra-phase parallel work reducing calendar duration to ~15.6 weeks sequential, or ~13 weeks with phase tail overlap).
- **4-Developer Track Assignment:**
  - **Dev A (Backend Core & DB Lead):** Alembic baselines, Decimal conversion, `idempotency_keys`, row locking, Postgres RLS, advisory locks, PO state machine & receiving.
  - **Dev B (Voice, AI & Matching Lead):** Golden utterance eval (X2), model externalization (C10), normalizer, local parser, LLM orchestrator, Stage-4 ranking, X1 STT A/B, X4 bill OCR spike, SQL Brain hardening.
  - **Dev C (Data Science & Intelligence Lead):** Movement reconciliation, `state_engine` + `data_maturity`, censored `forecast_engine` + TSB/SBA (X5), `decision_engine` + XAI, `smart_buy_engine` + X6 solver spike, forecast calibration.
  - **Dev D (Frontend PWA, Security & Pilot Ops Lead):** `@tenant_required` + IDOR/RBAC/CSRF fixes, disambiguation chips & credit warnings, Maal Aaya / Nahi Tha UI, Copilot Briefing card, Smart Buy modal, IndexedDB offline queue, T1 shop pilot & cost model.

---

## 5. Four Demo Milestones (With Honest Seed-Data Fallbacks)

| Milestone | Earliest Unlock | What Is Demonstrated Live | Honest Seed-Data Demo Fallback |
| :--- | :--- | :--- | :--- |
| **M1: Trustworthy Counter** | End of **Phase 1** | Hinglish/Marathi voice billing (`paav/dedh`), disambiguation chips, Khata credit risk badge, two-stage Draft->Confirm, idempotent double-tap protection, LLM-down local fallback | Demo store seeded via `seed/load_seed.py` (labelled `[DEMO CATALOG]`; zero simulated sales claims) |
| **M2: Clean Data & Grounded Brain** | End of **Phase 3** | Voice/form *"Maal Aaya"* with wholesale cost & Margin Guard alert; 1-tap/voice *"Nahi Tha"* lost sale; hardened SQL Brain (`Ask Anything`) with numeric guard | 14-day realistic synthetic seed script (`seed_demo_history.py`) explicitly watermarked `SIMULATED DEMO HISTORY` |
| **M3: First Intelligence (Morning Briefing)** | End of **Phase 5** | Daily state snapshots, censored-demand stockout countdown, Dead-Stock *"Don't Buy"* cash savings, plain-language XAI, 30s Marathi/Hindi Sarvam TTS Morning Briefing | Seeded 30-day synthetic store history explicitly tagged `SEED DATA — NOT LIVE STORE FORECAST` in UI/API `meta.data_source` |
| **M4: Smart Buy & Closed Loop** | End of **Phase 7** | *"Mere paas ₹10,000 hai"* Smart Buy basket (`Buy Now`, `Postponed`, `Do Not Buy`), supplier lead-time vs price trade-off, `OWNER` PO approval -> `wa.me` WhatsApp -> PO receive -> reliability & accuracy update | Pre-seeded 3 suppliers + 30-day synthetic history tagged `DEMO SEED DATA`; budget math & constraints run 100% live |

---

## 6. Cross-Cutting Parallel Tracks (T1–T4)

| Track | Scope & Cadence | Key Deliverables & Metrics |
| :--- | :--- | :--- |
| **T1: Merchant Validation & Pilot** | Starts Phase 1 with 3–5 real neighborhood kirana shops | Observation script, weekly check-ins; targets: >=15 voice bills/store/day, voice correction rate <15%, >=80% stock-ins & >=5 lost-sales/wk logged, >=3/5 merchants rate briefing useful |
| **T2: Cost & Latency Budgets** | Measured from Phase 1 via structured telemetry | **Latency targets (p95):** Fast-matcher `<250ms`, Voice billing round-trip `<2.5s`, SQL Brain `<3.0s`, Smart Buy `<200ms`. **Cost target:** `< INR 250/store/month` total (STT + LLM + TTS + messaging) |
| **T3: Security & Privacy** | Continuous across Phase 0B, 3, 6, 8 | Threat model, PII redaction in `ChatTurn`/`VoiceSession` logs (>30d purge/masking), `.env` secret rotation checklist, Postgres RLS + `sarthi_brain_ro` verification |
| **T4: Documentation** | Updated at every phase gate | OpenAPI/Markdown endpoint contract updates (`/api/v1/*`), Alembic migration runbook, pilot operator manual |

---

## 7. What to Cut First If Time Runs Out (Protecting R-1 to R-9)

Rules **R-1 through R-9 are NEVER cut**. If college/schedule pressure forces scope reduction, cut in this exact order:
1. **Cut X4 Bill-Photo OCR** (Phase 2) -> keep voice + quick-form *"Maal Aaya"*.
2. **Cut X6 MILP/CP-SAT Solver** (Phase 6) -> ship validated Two-Pass Greedy Smart Buy baseline.
3. **Cut Tier-2 DOW-EWMA** (Phase 4) -> keep Tier-1 Censored MA + TSB/SBA intermittent estimator.
4. **Cut X1 Sarvam STT migration** (Phase 1) -> keep Gemini STT + Web Speech if Gemini meets >=85% golden accuracy.
5. **Defer Phase 8 Offline Mutation Queue** -> keep IndexedDB read-only catalog cache & online-only billing with `X-Idempotency-Key`.
6. **Keep ONDC as interface stub only** (already scoped in R-8 / Parking Lot); ship WhatsApp `wa.me` links only.

---

## 8. Parking Lot & Rejected Scope (Do Not Schedule)

- **PARKING LOT:** On-device Indic STT (`IndicConformer`/`sherpa-onnx`), foundation time-series models (`Chronos-2`/`TimesFM`) in shadow mode after 60+ real days, live ONDC Beckn network calls beyond adapter stub, vector/embedding search (revisit only if category queries fail after X1 + Stage-4), self-hosted Langfuse tracing.
- **REJECTED:** Multi-agent/LangGraph swarms, GraphRAG, speech-to-speech live APIs, autonomous purchasing without `OWNER` approval, microservices/Kubernetes, Kafka/RabbitMQ brokers.

