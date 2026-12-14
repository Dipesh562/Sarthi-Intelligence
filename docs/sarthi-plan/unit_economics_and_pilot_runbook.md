# Vyapar Saarthi — Unit Economics Cost Model (X7) & Pilot Launch Runbook (Phase 8 / P8-5, P8-6)

## 1. Per-Store Monthly Cost Model (`30`, `60`, `100` Bills/Day)

> **HONEST EVIDENCE BOUNDARY:** Because live vendor API billing telemetry (`SARVAM_API_KEY`, `GEMINI_API_KEY`, `TWILIO_*`, `Meta Cloud API`) is not active in this local workspace, **per-message and per-minute API charges below use benchmark reference rates ONLY and are explicitly marked UNMEASURED_LIVE until real 30-day pilot invoices are collected.** What IS measured locally is our offline parser hit rate (`99.38%` across 160 golden commands) and zero-cost dispatch architecture (`wa.me` links).

### Architectural Cost Drivers
1. **Voice Understanding (LLM Tiering):**
   - Local deterministic `local_intent_parser` (`Tier 3`) already resolves **`99.38%`** (`159/160`) of golden structured kirana intents offline at **INR 0.00**.
   - Even conservatively routing `25%` of voice commands to `Gemini 3.5 Flash-Lite` fallback (`ai_first` mode), LLM token cost remains negligible compared to STT/TTS/messaging.
2. **Purchase Order WhatsApp Dispatch (`X7`):**
   - **INR 0.00 API cost** via `WhatsAppDeepLinkAdapter` (`https://wa.me/...` merchant tap-to-send).
3. **Customer Digital Receipts (`X7` Channel Comparison at 30 / 60 / 100 Bills/Day, 30 Days):**

| Channel / Scale | 30 bills/day (900/mo) | 60 bills/day (1,800/mo) | 100 bills/day (3,000/mo) | Status |
| :--- | :--- | :--- | :--- | :--- |
| **`wa.me` Share Link (Zero-Cost Default)** | INR 0.00 | INR 0.00 | INR 0.00 | **ACTIVE / VERIFIED** |
| **Meta WhatsApp Cloud API Direct** *(ref ~INR 0.115/utility msg + 18% GST ≈ INR 0.136)* | ~INR 122 | ~INR 245 | ~INR 408 | **VENDOR_QUOTE_UNMEASURED_LIVE** |
| **Twilio WhatsApp API** *(Meta pass-through + Twilio per-msg markup)* | Live invoice required | Live invoice required | Live invoice required | **ENV_BLOCKED_NO_LIVE_TWILIO_BILL** |
| **STT + TTS (`Sarvam Saaras v4` + `Bulbul v4` cached)** | Live invoice required | Live invoice required | Live invoice required | **ENV_BLOCKED_NO_LIVE_SARVAM_BILL** |

**Recommendation (ADR-X7):** Use **`wa.me` deep links (INR 0)** for all Purchase Orders and as the default customer receipt share flow; benchmark **Meta WhatsApp Cloud API direct** over **Twilio** once pilot stores exceed `50` automated receipts/day.

---

## 2. T1 Pilot Onboarding Runbook (3–5 Kirana Stores)

### Pre-Flight Checklist (Day 0 per Store)
1. Deploy on Linux (`gunicorn`) with `FLASK_ENV=production`, `DATABASE_URL` pointing to PostgreSQL (`>=16`), `SECRET_KEY` (`>=32` chars), and `BRAIN_DATABASE_URL` connected as `sarthi_brain_ro` (`NOSUPERUSER NOBYPASSRLS`).
2. Run migrations: `flask db upgrade` (verify revision `009_procurement` at `head`).
3. Create store + owner account; import starter SKU catalog (`CSV`) with `cost_price` and `low_stock_threshold`.
4. Verify health & ledger integrity: `GET /api/v1/health/metrics` -> `ledger_reconciled: true`.
5. Schedule nightly cron jobs (`cron` / systemd timer, guarded by Postgres advisory locks):
   - `01:00 IST`: `flask jobs run-daily-state`
   - `02:00 IST`: `flask jobs cleanup-expired`
   - `03:00 IST`: `flask jobs redact-old-pii --days 30`
   - `04:00 IST`: `pg_dump` backup + off-host copy

### Feature-Flag Rollback Matrix (Instant Recovery Without Code Redeploy)
| Issue / Symptom | Flag to Toggle (`false` or `greedy`) | Effect |
| :--- | :--- | :--- |
| Offline SW/Queue cache issue on low-end phone | `ENABLE_OFFLINE_QUEUE=false` / `ENABLE_OFFLINE_PWA=false` | Disables background mutation queue while keeping normal counter billing |
| Morning Briefing formatting issue | `ENABLE_COPILOT_BRIEFING=false` | Hides `#copilot-briefing-card` & `/intelligence/briefing` (`404`) cleanly |
| Smart Buy solver anomaly | `SMART_BUY_SOLVER=greedy` or `ENABLE_SMART_BUY=false` | Keeps deterministic two-pass greedy oracle or pauses Smart Buy modal |
| Bill OCR hallucination concern | `ENABLE_BILL_OCR=false` | Keeps manual/voice `Maal Aaya` DRAFT stock-in active |
| SQL Brain query spike | `BRAIN_ENABLED=false` | Disables Text-to-SQL routes safely |

### Pilot Success Metrics (Tracked Weekly via `/api/v1/health/metrics` & `/api/v1/intelligence/accuracy`)
- **Voice Counter Adoption:** `>= 60%` of bills initiated by voice within 14 days; clarification rate tracked.
- **Data Health (`P2-4`):** Store logs *"Maal Aaya"* and *"Nahi Tha"* daily (`DCS >= 0.60` within 7 days to unlock `TIER_1_VELOCITY`).
- **Financial Integrity:** `0` ledger reconciliation discrepancies (`SUM(inventory_movements) == inventory.quantity_on_hand`).
