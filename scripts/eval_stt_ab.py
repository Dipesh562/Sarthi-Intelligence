#!/usr/bin/env python3
"""
X1 Fair STT A/B Evaluation Harness: Gemini STT vs Sarvam Saaras v4.

Fairness invariant:
  BOTH GeminiSTTProvider and SarvamSaarasProvider receive the IDENTICAL
  top-50 store vocabulary keyterms (<=64 chars each) from `get_store_stt_vocabulary()`.

Safety / anti-fabrication rule:
  Requires >= 50 real recorded audio clips and valid provider credentials unless
  invoked directly in unit tests with injected providers. Refuses to fabricate
  A/B metrics when audio clips or credentials are unavailable.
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
from typing import Any, Dict, List, Optional, Tuple

import yaml

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import create_app
from app.services.local_intent_parser import LocalIntentParser
from app.services.product_matching import ProductMatchingEngine
from app.services.stt_client import GeminiSTTProvider, SarvamSaarasProvider, STTProvider, get_store_stt_vocabulary
from config import Config


MIN_REAL_CLIPS = 50


def _token_error_rate(reference: str, hypothesis: str) -> float:
    """Normalized word-level edit distance (WER / item error rate)."""
    ref_tokens = [t for t in (reference or "").lower().split() if t]
    hyp_tokens = [t for t in (hypothesis or "").lower().split() if t]
    if not ref_tokens:
        return 0.0 if not hyp_tokens else 1.0

    dp = [[0] * (len(hyp_tokens) + 1) for _ in range(len(ref_tokens) + 1)]
    for i in range(len(ref_tokens) + 1):
        dp[i][0] = i
    for j in range(len(hyp_tokens) + 1):
        dp[0][j] = j

    for i in range(1, len(ref_tokens) + 1):
        for j in range(1, len(hyp_tokens) + 1):
            cost = 0 if ref_tokens[i - 1] == hyp_tokens[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)

    return dp[-1][-1] / float(len(ref_tokens))


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def project_monthly_cost_inr(inr_per_100_cmds: Decimal) -> Dict[str, str]:
    """Computes projected 30-day INR cost at 50 / 150 / 300 commands/day using Decimal."""
    out: Dict[str, str] = {}
    for cmds_per_day in (50, 150, 300):
        monthly_cmds = Decimal(cmds_per_day * 30)
        monthly_inr = ((monthly_cmds / Decimal("100")) * inr_per_100_cmds).quantize(Decimal("0.01"))
        out[f"{cmds_per_day}_cmds_per_day_inr"] = str(monthly_inr)
    return out


def evaluate_stt_ab_cases(
    cases: List[Dict[str, Any]],
    store_id: int,
    vocabulary: List[str],
    providers: Optional[Dict[str, STTProvider]] = None,
    cost_per_100_cmds_inr: Optional[Dict[str, Decimal]] = None,
) -> Dict[str, Any]:
    """
    Runs a fair side-by-side A/B evaluation passing identical `vocabulary` (<=50 terms, <=64 chars)
    to every provider.
    """
    vocab = [v[:64].strip() for v in vocabulary if v and v.strip()][:50]
    provider_map = providers or {
        "gemini": GeminiSTTProvider(),
        "sarvam": SarvamSaarasProvider(),
    }
    costs = cost_per_100_cmds_inr or {
        # Configurable placeholder rates when live vendor billing quotes are supplied externally
        "gemini": Decimal("0.00"),
        "sarvam": Decimal("0.00"),
    }

    report: Dict[str, Any] = {
        "total_clips": len(cases),
        "vocabulary_count": len(vocab),
        "arms": {},
    }

    for arm_name, prov in provider_map.items():
        latencies_ms: List[float] = []
        top1_hits = 0
        top1_total = 0
        wer_scores: List[float] = []
        errors = 0

        for case in cases:
            audio_bytes = case.get("audio_bytes") or Path(case["audio_path"]).read_bytes()
            t0 = time.perf_counter()
            res = prov.transcribe(
                audio_bytes,
                filename=case.get("filename") or case.get("audio_path"),
                language_hint=case.get("language_hint", "hi-IN"),
                vocabulary=vocab,
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

            if res.get("error"):
                errors += 1
                wer_scores.append(1.0)
                if case.get("expected_product_id") is not None:
                    top1_total += 1
                continue

            hyp = res.get("transcript", "")
            wer_scores.append(_token_error_rate(case.get("expected_transcript", ""), hyp))

            exp_pid = case.get("expected_product_id")
            if exp_pid is not None:
                top1_total += 1
                parsed = LocalIntentParser.parse(hyp)
                items = parsed.get("items") or []
                query = items[0]["raw_text"] if items else hyp
                match = ProductMatchingEngine.match_product(store_id, query)
                if match.get("matched") and match.get("product") and match["product"].product_id == exp_pid:
                    top1_hits += 1

        inr_100 = costs.get(arm_name, Decimal("0.00"))
        report["arms"][arm_name] = {
            "product_top1_accuracy": round(top1_hits / top1_total, 4) if top1_total else 0.0,
            "item_error_rate": round(sum(wer_scores) / len(wer_scores), 4) if wer_scores else 0.0,
            "p95_latency_ms": round(_percentile(latencies_ms, 95.0), 2),
            "errors": errors,
            "inr_per_100_cmds": str(inr_100),
            "monthly_projections": project_monthly_cost_inr(inr_100),
        }

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="X1 Fair STT A/B Harness (Gemini vs Sarvam Saaras v4)")
    parser.add_argument("--manifest", default=os.path.join(PROJECT_ROOT, "eval", "stt_audio_manifest.yaml"))
    args = parser.parse_args()

    if not os.path.exists(args.manifest):
        print(f"BLOCKED_INSUFFICIENT_CLIPS: manifest not found at {args.manifest}. Need >= {MIN_REAL_CLIPS} real shop audio clips.")
        return 0

    data = yaml.safe_load(open(args.manifest, "r", encoding="utf-8")) or {}
    clips = data.get("clips") or []
    existing = [c for c in clips if c.get("audio_path") and os.path.exists(c["audio_path"])]

    if len(existing) < MIN_REAL_CLIPS:
        print(
            f"BLOCKED_INSUFFICIENT_CLIPS: found {len(existing)} existing audio clips; "
            f"need >= {MIN_REAL_CLIPS} recorded shop clips for statistically valid X1 A/B evaluation."
        )
        return 0

    gemini_ok = bool(Config.GEMINI_API_KEY and not Config.GEMINI_API_KEY.startswith("mock"))
    sarvam_ok = bool(Config.SARVAM_API_KEY and not Config.SARVAM_API_KEY.startswith("mock"))
    if not (gemini_ok and sarvam_ok):
        print("BLOCKED_NO_CREDENTIALS: both GEMINI_API_KEY and SARVAM_API_KEY are required for live X1 A/B evaluation.")
        return 0

    app = create_app({"TESTING": True})
    with app.app_context():
        store_id = int(data.get("store_id", 1))
        vocab = get_store_stt_vocabulary(store_id, limit=50, max_chars=64)
        report = evaluate_stt_ab_cases(existing, store_id=store_id, vocabulary=vocab)
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
