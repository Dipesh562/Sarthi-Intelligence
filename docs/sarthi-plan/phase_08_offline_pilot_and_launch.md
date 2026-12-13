# Phase 8 — Offline PWA, Pilot & Launch Readiness

**Timeline Target:** ~1.6 calendar weeks | **Effort:** Low `8.5` / Likely `11.5` / High `15.5` ideal-days

---

## 1. Objective and Merchant Value
Ensure counter billing keeps working during shop 4G/Wi-Fi drops via a real Service Worker + IndexedDB catalog cache and idempotent offline queue, verify system stability under concurrent load and backup/restore drills, quantify per-store monthly operating costs (including Twilio vs Meta Cloud API), and ship a repeatable pilot runbook for 3–5 real kirana stores.

## 2. Entry and Exit Criteria
- **Entry Criteria:** Phase 7 (`test_master_loop.py` green) exit gate passed.
- **Exit Criteria (Phase Gate):**
  1. Static `static/sw.js` precaches app shell & assets (replacing empty dynamic `/sw.js` pass-through); IndexedDB (`sarthi_offline_db`) stores store-scoped active catalog + synonyms (`chotu.js`/PWA).
  2. Offline Draft/Confirm mutations queue in IndexedDB with client UUID `X-Idempotency-Key` and auto-replay without duplicates on reconnect (conflicts like insufficient stock surface clear merchant resolution UI).
  3. Exact pinned `requirements.txt` / `requirements-lock.txt` verified (`pytest` split to `requirements-dev.txt`); concurrency/load test (`20` concurrent store users, 0 deadlocks/500s) and soak checks pass against Postgres.
  4. Security audit checklist signed off (headers, CSRF, RLS, PII log retention job >30d masking, Sentry release/PII scrub); Postgres `pg_dump` -> fresh restore drill verified.
  5. Per-store unit economics model (`STT + LLM + TTS + messaging`, incl. X7 Meta WhatsApp Cloud API ~INR 0.115/msg vs Twilio comparison) & T1 pilot runbook signed off.

## 3. Current State (Audit Evidence)
- **PWA / Offline (`A15`):** `PARTIAL` — `main.py:34-56` serves `/sw.js` dynamically without ever calling `caches.put()`; zero IndexedDB; zero offline queue.
- **Dependencies & Ops (`A18, A20`):** `PARTIAL` — `requirements.txt` unpinned (`>=`), mixes `pytest`, omits `qrcode`/`cryptography` & rate-limiter; PII unmasked in `ChatTurn`/`VoiceSession`; no backup drill or unit cost sheet.

## 4. Design
- **Offline PWA (`static/sw.js`, `static/js/offline_store.js`, `app/routes/main.py`):**
  - Precache versioned app shell (`/`, `/static/js/chotu.js`, `/static/js/offline_store.js`, CSS, `wake_aliases.json`) on SW `install`; clean old caches on `activate`; stale-while-revalidate for static assets, network-only for `/api/v1/*`.
  - IndexedDB `sarthi_offline_db` stores `catalog` + `synonyms` refreshed on login/online (`GET /api/v1/products?limit=2000`), enabling offline local matcher/touch POS billing (`Decimal`-safe `cents`/`paise` JS integer math or string decimal!).
  - Offline Queue: failed network `POST /api/v1/billing/confirm` saved in `pending_mutations` with generated UUID `X-Idempotency-Key`; `online` event triggers sequential FIFO sync; `409`/`422` insufficient-stock errors pause item and alert merchant visibly.
- **Security & Observability (`T2, T3`):**
  - Add `flask jobs redact-old-pii` (`>30d` masks phone numbers in `ChatActionLog`/`ChatTurn`/`VoiceSession` while preserving `customers` & accounting records).
  - Add `GET /api/v1/health/metrics` (internal/owner latency & AI fallback telemetry summary: `stt_p95_ms`, `llm_fallback_rate`, `brain_verification_pass_rate`).
  - Pin exact package versions in `requirements.txt` + separate `requirements-dev.txt`.
- **X7 Cost Model & Pilot Runbook (`docs/sarthi-plan/unit_economics_and_pilot_runbook.md`):**
  - Measure per-store monthly INR across T2 logs + benchmark Twilio vs Meta WhatsApp Cloud API direct for customer receipts.
  - Document Postgres `pg_dump` / `pg_restore` drill steps and 3–5 shop onboarding/rollback runbook.

## 5. Task List

| ID | Task | Description | Files Touched | Depends On | Parallel With | Size | Effort (L/M/H) | Tests Required | Acceptance Criteria | Flag / Rollback | Traceability |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| **P8-1** | Real SW precache + IndexedDB catalog cache | Replace no-op `/sw.js` with versioned precaching `static/sw.js`; build IndexedDB catalog & synonym cache + offline lookup | `static/sw.js`, `app/routes/main.py`, `static/js/offline_store.js`, `app/templates/index.html` | P0B-7 | P8-3,4,5 | M | 1.5 / 2.0 / 3.0 | `tests/js/test_offline_store.test.js` | App shell loads & catalog search works with network disabled | `ENABLE_OFFLINE_PWA` / revert | Task 7.2, A15 |
| **P8-2** | Idempotent offline mutation queue | Queue offline confirmations in IndexedDB with UUID `X-Idempotency-Key`, FIFO replay on reconnect, conflict UI for `409`/`422` | `static/js/offline_store.js`, `app/templates/index.html` | P8-1, P0B-4 | P8-3,4,5 | M | 1.5 / 2.5 / 3.0 | `tests/js/test_offline_queue.test.js`, `tests/integration/test_offline_replay.py` | Queued offline bill replays once on reconnect; duplicate replay returns cached 200 | `ENABLE_OFFLINE_QUEUE` / revert | Task 7.2, R-7 |
| **P8-3** | Dependency lockfile + load & soak suite | Pin `requirements.txt` + `requirements-dev.txt`; write concurrency/load script simulating 20 store workers against Postgres | `requirements.txt`, `requirements-dev.txt`, `scripts/load_test_postgres.py` | P7-4 | P8-1,2,4,5 | M | 1.5 / 2.0 / 2.5 | `scripts/load_test_postgres.py` | Zero 500s, zero deadlocks, p95 billing `<500ms` under 20 concurrent threads | None / `git revert` | A18, T2, R-7 |
| **P8-4** | Security sign-off, PII redaction & backup drill | Add `flask jobs redact-old-pii`, observability latency/fallback summary, execute & log `pg_dump`/`pg_restore` drill | `app/cli.py`, `app/routes/health.py`, `docs/sarthi-plan/security_and_backup_drill.md` | P7-4 | P8-1..3,5 | M | 1.5 / 2.0 / 2.5 | `tests/unit/test_pii_redaction.py` | PII masked in `>30d` chat/voice logs; backup restores cleanly & passes `reconcile_store_inventory` | None / `git revert` | T3, A16, A20 |
| **P8-5** | Per-store cost model & X7 WhatsApp eval | Compile measured STT/LLM/TTS/messaging cost per store/mo; compare Twilio vs Meta Cloud API (`~INR 0.115/msg`) | `docs/sarthi-plan/unit_economics_and_pilot_runbook.md` | P1-5, P6-5 | P8-1..4 | S | 1.0 / 1.5 / 2.0 | Doc calculation check | Explicit INR/store/mo table at 30/60/100 bills/day + X7 recommendation | Doc-only | X7, T2 |
| **P8-6** | Final pilot launch runbook & readiness gate | Consolidate 3–5 shop onboarding, support escalation, rollback, and T1 success tracking checklist | `docs/sarthi-plan/unit_economics_and_pilot_runbook.md` | P8-1..5 | — | S | 1.5 / 1.5 / 2.5 | Final Phase 8 checklist | All Section 15 Production-Readiness items verified green | Doc-only | T1, T4 |

## 6. Edge Cases & Failure Handling
- **Offline queue item fails due to depleted stock on reconnect:** Marked `NEEDS_REVIEW` in UI with merchant prompt (never silently dropped or auto-modified, R-2).
- **SW cache version upgrade:** `activate` purges old cache keys to avoid stale JS mismatching new `/api/v1/` payloads.

## 7. Security & Data Integrity Checklist
- [x] IndexedDB cleared on `POST /api/v1/auth/logout` and store switch (prevents shared-device tenant bleed).
- [x] PII masking job preserves accounting tables (`transactions`, `khata_entries`) untouched.
- [x] Exact pinned dependencies verified in CI.

## 8. Test Plan
- **New:** `test_offline_store.test.js`, `test_offline_queue.test.js`, `test_offline_replay.py`, `test_pii_redaction.py`, `scripts/load_test_postgres.py`.

## 9. Risks, Assumptions, Open Questions
- **Risk:** Shared counter phones where owner logs out and helper logs in -> clearing IndexedDB on logout/store switch prevents stale tenant catalog display.

## 10. Rollback & Feature-Flag Strategy
- `ENABLE_OFFLINE_QUEUE=false` reverts PWA to online-only billing while keeping read-only catalog cache.

## 11. PHASE EXECUTION PROMPT
> You are implementing **Phase 8 (Offline PWA, Pilot & Launch Readiness)** for Vyapar Saarthi in `D:\projectss\Sarthi Intelligence`.
> **Rules:**
> 1. Inspect `app/routes/main.py`, `app/templates/index.html`, `static/js/chotu.js`, `requirements.txt`, and `tests/js/test_chotu_controller.test.js` BEFORE editing.
> 2. Clear IndexedDB on logout and store switch to maintain strict tenant isolation (R-6). Use integer paise / string decimals in JS queue math (R-1).
> 3. Work on branch `feat/phase-8-launch` in small commits (`P8-1` through `P8-6`).
> 4. Write JS and Python tests BEFORE or WITH each task (offline queue replay, 409/422 conflict, PII redaction, concurrency load).
> 5. Run full `pytest -q`, `node --test tests/js/*.test.js`, and Postgres load/restore checks; verify every exit criterion.
> 6. Update `docs/sarthi-plan/unit_economics_and_pilot_runbook.md` and `docs/sarthi-plan/PROGRESS.md`.
> 7. If a live Postgres server or Meta Cloud API quote cannot be accessed locally, **STOP and document the exact gap instead of fabricating benchmark numbers.**

