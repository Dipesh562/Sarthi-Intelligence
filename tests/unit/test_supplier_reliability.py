from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

from app.services.supplier_engine import compute_supplier_ewma_scores


def test_zero_float_and_zero_llm_in_procurement_modules():
    for path_str in (
        "app/services/supplier_engine.py",
        "app/services/smart_buy_engine.py",
        "app/services/dispatch_adapters.py",
        "app/services/ondc_adapter.py",
        "app/routes/procurement.py",
    ):
        src = Path(path_str).read_text(encoding="utf-8")
        tree = ast.parse(src)
        float_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float"
        ]
        assert float_calls == [], f"Unexpected float() in {path_str}: {float_calls}"
        assert "gemini" not in src.lower() and "anthropic" not in src.lower()


def test_adr_c7_ewma_reliability_updates_full_and_partial_delivery():
    # Case 1: Full delivery, 2 days late (score=60), 80/100 delivered (80), 4% price hike (score=80)
    # Full delivery fraction = 0.80 -> eff_lambda = 0.25 * 0.80 = 0.2000
    res = compute_supplier_ewma_scores(
        old_on_time=Decimal("85.00"),
        old_fulfillment=Decimal("90.00"),
        old_price_stability=Decimal("90.00"),
        actual_days=4,
        promised_days=2,
        total_ordered_qty=Decimal("100.000"),
        total_received_qty=Decimal("80.000"),
        price_pairs=[(Decimal("100.00"), Decimal("104.00"))],
    )
    # on_time: 0.20*60 + 0.80*85 = 12 + 68 = 80.00
    assert res["on_time_delivery_rate"] == Decimal("80.00")
    # fulfillment: 0.20*80 + 0.80*90 = 16 + 72 = 88.00
    assert res["fulfillment_rate"] == Decimal("88.00")
    # price: 0.20*80 + 0.80*90 = 88.00
    assert res["price_stability_score"] == Decimal("88.00")
    # composite: 0.45*80 + 0.35*88 + 0.20*88 = 36 + 30.8 + 17.6 = 84.40
    assert res["composite_reliability_score"] == Decimal("84.40")

    # Case 2: Exact on-time full delivery at quoted price boosts reliability cleanly
    boost = compute_supplier_ewma_scores(
        old_on_time=Decimal("80.00"),
        old_fulfillment=Decimal("80.00"),
        old_price_stability=Decimal("80.00"),
        actual_days=2,
        promised_days=2,
        total_ordered_qty=Decimal("50.000"),
        total_received_qty=Decimal("50.000"),
        price_pairs=[(Decimal("50.00"), Decimal("50.00"))],
    )
    assert boost["on_time_delivery_rate"] == Decimal("85.00")
    assert boost["fulfillment_rate"] == Decimal("85.00")
    assert boost["price_stability_score"] == Decimal("85.00")
    assert boost["composite_reliability_score"] == Decimal("85.00")
