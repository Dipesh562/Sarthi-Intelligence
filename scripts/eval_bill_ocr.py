#!/usr/bin/env python3
"""
X4 Bill-Photo OCR Evaluation Harness (Gemini Multimodal vs Sarvam Document Extract).

Safety / anti-fabrication rule:
  Requires >= 30 real distributor bills (printed + handwritten) in manifest.
  Exits with BLOCKED_INSUFFICIENT_BILLS when fewer than 30 real bills exist.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.services.bill_ocr_service import BillOCRProvider, GeminiMultimodalOCRProvider, SarvamDocumentOCRProvider
from app.utils.decimal_math import to_money, to_qty
from config import Config

MIN_REAL_BILLS = 30
GO_PRINTED_ACCURACY = 0.80
GO_P95_MS = 8000.0


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def evaluate_bill_ocr_cases(
    cases: List[Dict[str, Any]],
    providers: Optional[Dict[str, BillOCRProvider]] = None,
) -> Dict[str, Any]:
    provider_map = providers or {
        "gemini": GeminiMultimodalOCRProvider(),
        "sarvam": SarvamDocumentOCRProvider(),
    }
    report: Dict[str, Any] = {"total_bills": len(cases), "arms": {}}

    for arm_name, prov in provider_map.items():
        latencies_ms: List[float] = []
        printed_correct = 0
        printed_total = 0
        hw_correct = 0
        hw_total = 0
        errors = 0

        for bill in cases:
            bill_bytes = bill.get("file_bytes") or Path(bill["file_path"]).read_bytes()
            bill_type = bill.get("bill_type", "printed")
            expected_lines = bill.get("expected_lines") or []

            t0 = time.perf_counter()
            try:
                res = prov.extract(bill_bytes, filename=bill.get("filename") or bill.get("file_path"))
            except Exception:
                errors += 1
                res = {"lines": []}
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

            pred_lines = res.get("lines") or []
            for idx, exp in enumerate(expected_lines):
                if bill_type == "handwritten":
                    hw_total += 1
                else:
                    printed_total += 1

                if idx >= len(pred_lines):
                    continue
                pred = pred_lines[idx]
                qty_ok = to_qty(pred.get("quantity", 0)) == to_qty(exp.get("quantity", 0))
                rate_ok = (
                    pred.get("unit_cost_price") is not None
                    and to_money(pred.get("unit_cost_price")) == to_money(exp.get("unit_cost_price"))
                )
                if qty_ok and rate_ok:
                    if bill_type == "handwritten":
                        hw_correct += 1
                    else:
                        printed_correct += 1

        printed_acc = round(printed_correct / printed_total, 4) if printed_total else 0.0
        hw_acc = round(hw_correct / hw_total, 4) if hw_total else 0.0
        p95 = round(_percentile(latencies_ms, 95.0), 2)
        report["arms"][arm_name] = {
            "printed_line_qty_rate_accuracy": printed_acc,
            "handwritten_line_qty_rate_accuracy": hw_acc,
            "p95_latency_ms": p95,
            "errors": errors,
            "go_gate_passed": (printed_acc >= GO_PRINTED_ACCURACY and p95 <= GO_P95_MS),
        }

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="X4 Fair Bill-Photo OCR Spike Harness")
    parser.add_argument("--manifest", default=os.path.join(PROJECT_ROOT, "eval", "bill_ocr_manifest.yaml"))
    args = parser.parse_args()

    if not os.path.exists(args.manifest):
        print(f"BLOCKED_INSUFFICIENT_BILLS: manifest not found at {args.manifest}. Need >= {MIN_REAL_BILLS} real distributor bills.")
        return 0

    data = yaml.safe_load(open(args.manifest, "r", encoding="utf-8")) or {}
    bills = data.get("bills") or []
    existing = [b for b in bills if b.get("file_path") and os.path.exists(b["file_path"])]

    if len(existing) < MIN_REAL_BILLS:
        print(
            f"BLOCKED_INSUFFICIENT_BILLS: found {len(existing)} real bills; "
            f"need >= {MIN_REAL_BILLS} printed + handwritten bills for X4 Go/No-Go."
        )
        return 0

    report = evaluate_bill_ocr_cases(existing)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
