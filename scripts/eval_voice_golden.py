#!/usr/bin/env python3
"""
Golden Utterance Evaluation Harness (X2) for Vyapar Saarthi Voice Pipeline.

Evaluates `eval/voice_golden.yaml` offline against the deterministic pipeline
(multilingual normalization, local fast intent matcher, fallback parser, and
ProductMatchingEngine) or optionally `--mode live` against configured LLMs.

Usage:
    python scripts/eval_voice_golden.py
    python scripts/eval_voice_golden.py --mode offline --output-json eval_report.json
"""

import argparse
import csv
import json
import math
import os
import sys
import time
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy.pool import StaticPool

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, PROJECT_ROOT)

from app import create_app
from app.extensions import db
from app.models import Inventory, Product, ProductSynonym, Store, User
from app.services.ai_orchestration import AIOrchestrationService
from app.services.chat_fast_matcher import match_local_fast_intent
from app.services.product_matching import ProductMatchingEngine


def _seed_catalog_from_csv(store_id: int) -> Dict[int, int]:
    """Seeds the 22 demo kirana SKUs and synonyms from seed/seed_inventory.csv."""
    csv_path = os.path.join(PROJECT_ROOT, "seed", "seed_inventory.csv")
    csv_id_to_db_id: Dict[int, int] = {}

    with open(csv_path, "r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            csv_pid = int(row["product_id"])
            prod = Product(
                store_id=store_id,
                name=row["name"].strip(),
                normalized_name=Product.normalize_product_name(row["name"].strip()),
                category=row["category"].strip(),
                brand=row["brand"].strip(),
                unit=row["unit"].strip(),
                price=Decimal(row["price"]),
                is_active=True,
            )
            db.session.add(prod)
            db.session.flush()
            csv_id_to_db_id[csv_pid] = prod.product_id

            inv = Inventory(
                product_id=prod.product_id,
                quantity_on_hand=Decimal(row["quantity_on_hand"]),
                low_stock_threshold=Decimal(row["low_stock_threshold"]),
            )
            db.session.add(inv)

            aliases = [a.strip() for a in (row.get("aliases") or "").split("|") if a.strip()]
            for alias in aliases:
                db.session.add(
                    ProductSynonym(
                        store_id=store_id,
                        term=alias.lower(),
                        maps_to_product_id=prod.product_id,
                        evidence_count=3,
                        is_auto_learned=False,
                    )
                )

    db.session.commit()
    return csv_id_to_db_id


def _map_fast_tool_to_intent(tool_name: str) -> str:
    if tool_name in ("tool_sales_query", "tool_top_products", "tool_low_stock_query", "tool_list_udhaar_customers", "tool_khata_balance"):
        return "business_query"
    if tool_name == "tool_stock_query":
        return "check_stock"
    if tool_name in ("tool_remove_last_item", "tool_remove_cart_item", "tool_clear_cart", "tool_undo_last_cart_edit", "tool_cart_summary", "tool_last_bill", "tool_confirm_bill"):
        return "cart_control"
    return "create_bill"


def _predict_offline(utterance: str) -> Dict[str, Any]:
    tool_calls, free_reply = match_local_fast_intent(utterance, session=None)
    if tool_calls is not None:
        if len(tool_calls) > 0:
            intent = _map_fast_tool_to_intent(tool_calls[0]["tool"])
            items = []
            if tool_calls[0]["tool"] == "tool_stock_query":
                pname = tool_calls[0]["params"].get("product_name", "")
                if pname:
                    items = [{"raw_text": pname, "quantity": 1.0, "unit": "pc"}]
            return {"intent": intent, "items": items}
        if free_reply:
            return {"intent": "business_query", "items": []}

    return AIOrchestrationService._fallback_parser(utterance)


def _normalize_unit(u: Optional[str]) -> str:
    if not u:
        return "pc"
    u = u.strip().lower()
    mapping = {
        "liter": "litre",
        "liters": "litre",
        "litres": "litre",
        "l": "litre",
        "kilo": "kg",
        "kilogram": "kg",
        "pkt": "packet",
        "packets": "packet",
        "g": "gram",
        "grams": "gram",
        "pcs": "pc",
        "piece": "pc",
        "pieces": "pc",
    }
    return mapping.get(u, u)


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def evaluate_voice_golden(
    mode: str = "offline",
    golden_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Runs the golden voice evaluation suite and returns structured metrics."""
    dataset_path = golden_path or os.path.join(PROJECT_ROOT, "eval", "voice_golden.yaml")
    with open(dataset_path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    utterances = data.get("utterances", [])

    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_ENGINE_OPTIONS": {
                "poolclass": StaticPool,
                "connect_args": {"check_same_thread": False},
            },
            "SEED_DEMO": False,
        }
    )

    latencies_ms: List[float] = []
    intent_correct = 0
    qty_unit_total = 0
    qty_unit_exact = 0
    sku_total = 0
    sku_top1_correct = 0
    ambig_total = 0
    ambig_detected = 0

    by_language: Dict[str, Dict[str, int]] = defaultdict(lambda: {"total": 0, "intent_ok": 0})
    by_category: Dict[str, Dict[str, int]] = defaultdict(lambda: {"total": 0, "intent_ok": 0})

    with app.app_context():
        db.create_all()
        store = Store(name="Golden Eval Kirana", address="Pune, MH")
        db.session.add(store)
        db.session.flush()
        user = User(store_id=store.store_id, phone="9000000001", name="Eval Owner", role="owner")
        user.set_password("test1234")
        db.session.add(user)
        db.session.commit()

        csv_id_to_db_id = _seed_catalog_from_csv(store.store_id)

        for case in utterances:
            lang = case["language"]
            cat = case["category"]
            by_language[lang]["total"] += 1
            by_category[cat]["total"] += 1

            t0 = time.perf_counter()
            if mode == "live":
                prev_mode = os.environ.get("VOICE_PIPELINE_MODE")
                os.environ["VOICE_PIPELINE_MODE"] = "ai_first"
                try:
                    parsed = AIOrchestrationService.understand_transcript(case["utterance"])
                finally:
                    if prev_mode is None:
                        os.environ.pop("VOICE_PIPELINE_MODE", None)
                    else:
                        os.environ["VOICE_PIPELINE_MODE"] = prev_mode
            else:
                parsed = _predict_offline(case["utterance"])

            pred_intent = parsed.get("intent", "")
            pred_items = parsed.get("items") or []

            if pred_intent == case["expected_intent"]:
                intent_correct += 1
                by_language[lang]["intent_ok"] += 1
                by_category[cat]["intent_ok"] += 1

            # Evaluate item qty/unit + product matching
            for idx, exp_item in enumerate(case.get("expected_items") or []):
                qty_unit_total += 1
                pred_item = pred_items[idx] if idx < len(pred_items) else None
                if pred_item:
                    try:
                        qty_ok = abs(float(pred_item.get("quantity", 0)) - float(exp_item["qty"])) < 1e-6
                    except (TypeError, ValueError):
                        qty_ok = False
                    unit_ok = _normalize_unit(pred_item.get("unit")) == _normalize_unit(exp_item["unit"])
                    if qty_ok and unit_ok:
                        qty_unit_exact += 1

                raw_query = (pred_item or {}).get("raw_text") or exp_item["product_hint"]
                match_res = ProductMatchingEngine.match_product(store.store_id, raw_query)

                if exp_item["expected_match_status"] == "matched":
                    sku_total += 1
                    expected_db_pid = csv_id_to_db_id[int(exp_item["expected_product_id"])]
                    if match_res.get("matched") and match_res.get("product") and match_res["product"].product_id == expected_db_pid:
                        sku_top1_correct += 1
                elif exp_item["expected_match_status"] == "ambiguous":
                    ambig_total += 1
                    if match_res.get("needs_clarification") or not match_res.get("matched"):
                        ambig_detected += 1

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)

        db.session.remove()

    total = len(utterances)
    return {
        "mode": mode,
        "total_cases": total,
        "intent_accuracy": round(intent_correct / total, 4) if total else 0.0,
        "qty_unit_exact_match": round(qty_unit_exact / qty_unit_total, 4) if qty_unit_total else 0.0,
        "top1_sku_accuracy": round(sku_top1_correct / sku_total, 4) if sku_total else 0.0,
        "ambiguous_detection_rate": round(ambig_detected / ambig_total, 4) if ambig_total else 0.0,
        "p95_latency_ms": round(_percentile(latencies_ms, 95.0), 2),
        "avg_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0,
        "counts": {
            "intent_correct": intent_correct,
            "qty_unit_exact": qty_unit_exact,
            "qty_unit_total": qty_unit_total,
            "sku_top1_correct": sku_top1_correct,
            "sku_total": sku_total,
            "ambig_detected": ambig_detected,
            "ambig_total": ambig_total,
        },
        "by_language": {
            k: {"total": v["total"], "intent_accuracy": round(v["intent_ok"] / v["total"], 4)}
            for k, v in sorted(by_language.items())
        },
        "by_category": {
            k: {"total": v["total"], "intent_accuracy": round(v["intent_ok"] / v["total"], 4)}
            for k, v in sorted(by_category.items())
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Vyapar Saarthi Golden Voice Evaluation Harness")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--output-json", default=None, help="Optional path to save JSON metrics")
    parser.add_argument("--min-intent-acc", type=float, default=0.0)
    parser.add_argument("--min-sku-acc", type=float, default=0.0)
    args = parser.parse_args()

    metrics = evaluate_voice_golden(mode=args.mode)

    print("=" * 70)
    print(f"Vyapar Saarthi - Golden Voice Evaluation ({metrics['mode'].upper()})")
    print(f"Total Utterances      : {metrics['total_cases']}")
    print(f"Intent Accuracy       : {metrics['intent_accuracy'] * 100:.2f}% ({metrics['counts']['intent_correct']}/{metrics['total_cases']})")
    print(f"Qty + Unit Exact Match: {metrics['qty_unit_exact_match'] * 100:.2f}% ({metrics['counts']['qty_unit_exact']}/{metrics['counts']['qty_unit_total']})")
    print(f"Top-1 SKU Accuracy    : {metrics['top1_sku_accuracy'] * 100:.2f}% ({metrics['counts']['sku_top1_correct']}/{metrics['counts']['sku_total']})")
    print(f"Ambiguous Detection   : {metrics['ambiguous_detection_rate'] * 100:.2f}% ({metrics['counts']['ambig_detected']}/{metrics['counts']['ambig_total']})")
    print(f"Latency (Avg / p95)   : {metrics['avg_latency_ms']:.2f}ms / {metrics['p95_latency_ms']:.2f}ms")
    print("=" * 70)

    if args.output_json:
        with open(args.output_json, "w", encoding="utf-8") as fh:
            json.dump(metrics, fh, indent=2)

    if metrics["intent_accuracy"] < args.min_intent_acc or metrics["top1_sku_accuracy"] < args.min_sku_acc:
        print("FAIL: Golden evaluation below configured minimum thresholds.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

