# X4 Bill-Photo Extraction Spike Report (Maal Aaya OCR)

**Status:** `NO-GO (BLOCKED ON DATA)` — `ENABLE_BILL_OCR=false` remains off by default.  
**Date:** 2026-12-13  
**Branch:** `feat/phase-2-data-health` (`P2-2`)

## 1. Architecture & Non-Negotiable Safety Built
- **Service:** [bill_ocr_service.py](file:///D:/projectss/Sarthi%20Intelligence/app/services/bill_ocr_service.py) implements `BillOCRProvider` (`GeminiMultimodalOCRProvider`, `SarvamDocumentOCRProvider`) with `OCRBillSchema` Pydantic validation, `8.0s` network timeouts (`R-9`), and pure `Decimal` quantities/rates (`R-1`).
- **Endpoint:** `POST /api/v1/inventory/stock-in/ocr-draft` (`OWNER`-only, behind `ENABLE_BILL_OCR=false`) strictly emits `status: "DRAFT"` with `requires_owner_confirmation: true` and **never auto-commits inventory or prices** (`R-2`).
- **Outage Fallback:** On provider timeout or 5xx error, returns `200` `DRAFT` with `manual_entry_required: true` and `error: "OCR_UNAVAILABLE"` (`R-9`).

## 2. Spike Measurement Gap (Anti-Fabrication Record)
- Repository scan confirmed **0 real distributor bill images/PDFs** (`>= 30` printed + handwritten bills required by X4).
- Running `python scripts/eval_bill_ocr.py` outputs `BLOCKED_INSUFFICIENT_BILLS` and refuses to generate fabricated accuracy numbers.

## 3. Go/No-Go Gate Criteria (When Sample Bills Are Supplied)
1. Collect `>= 30` real distributor bills (mix of printed thermal/A4 and handwritten kachha bills) under `eval/bill_ocr_manifest.yaml`.
2. Run `python scripts/eval_bill_ocr.py --manifest eval/bill_ocr_manifest.yaml`.
3. **Go Condition:** Flip `ENABLE_BILL_OCR=true` only if winning provider achieves `>= 80%` line-item qty + rate accuracy on printed bills AND `<= 8000ms` p95 latency. Until then, keep `ENABLE_BILL_OCR=false`.
