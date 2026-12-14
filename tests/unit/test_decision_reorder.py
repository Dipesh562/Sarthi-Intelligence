from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

from app.constants.stock_bands import (
    DEFAULT_LEAD_TIME_DAYS,
    STOCK_BAND_CRITICAL,
    STOCK_BAND_DEAD_STOCK_AVOID,
    STOCK_BAND_NORMAL,
    STOCK_BAND_POSTPONED,
    STOCK_BAND_URGENT,
    classify_stock_band,
    compute_band_thresholds,
)
from app.services.decision_engine import compute_reorder_quantity


def test_zero_float_and_zero_llm_in_phase5_modules():
    for path_str in (
        "app/constants/stock_bands.py",
        "app/services/xai_templates.py",
        "app/services/decision_engine.py",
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


def test_stock_band_classification_and_long_lead_time_clamping():
    # Standard L=2
    assert classify_stock_band(Decimal("2.50"), Decimal("100.00")) == STOCK_BAND_CRITICAL
    assert classify_stock_band(Decimal("4.50"), Decimal("100.00")) == STOCK_BAND_URGENT
    assert classify_stock_band(Decimal("10.00"), Decimal("100.00")) == STOCK_BAND_NORMAL
    assert classify_stock_band(Decimal("20.00"), Decimal("2000.00")) == STOCK_BAND_POSTPONED
    assert classify_stock_band(Decimal("35.00"), Decimal("500.00")) == STOCK_BAND_DEAD_STOCK_AVOID
    assert classify_stock_band(Decimal("35.00"), Decimal("499.99")) == STOCK_BAND_POSTPONED

    # Long lead time L=14 -> L+3 = 17 > 14: bounds must clamp monotonically without inversion
    th_14 = compute_band_thresholds(Decimal("14.00"))
    assert th_14["critical_max"] <= th_14["urgent_max"] <= th_14["normal_max"] <= th_14["postponed_max"]
    assert classify_stock_band(Decimal("14.50"), Decimal("300.00"), lead_time_days=Decimal("14.00")) == STOCK_BAND_CRITICAL
    assert classify_stock_band(Decimal("16.50"), Decimal("300.00"), lead_time_days=Decimal("14.00")) == STOCK_BAND_URGENT
    assert classify_stock_band(Decimal("22.00"), Decimal("300.00"), lead_time_days=Decimal("14.00")) == STOCK_BAND_POSTPONED

    # Extreme lead time L=35 -> clamped <= 30 cleanly
    th_35 = compute_band_thresholds(Decimal("35.00"))
    assert th_35["critical_max"] <= th_35["urgent_max"] <= th_35["normal_max"] <= th_35["postponed_max"]


def test_reorder_formula_decimal_moq_pack_and_default_lead_time():
    # Default L=2 when supplier unlinked:
    # V=4/day, L=2, C=7 -> 4 * 9 * 1.25 = 45.0 target; stock=10, incoming=5 -> raw=30.0
    # pack=12 -> ceil(30/12)=3 packs = 36; MOQ=24 -> max(24, 36) = 36.000
    res = compute_reorder_quantity(
        velocity=Decimal("4.0000"),
        current_stock=Decimal("10.000"),
        incoming_po_qty=Decimal("5.000"),
        moq=Decimal("24.000"),
        pack_multiple=Decimal("12.000"),
        unit_cost=Decimal("50.00"),
        supplier_linked=False,
    )
    assert res["lead_time_days"] == DEFAULT_LEAD_TIME_DAYS
    assert res["lead_time_source"] == "DEFAULT_2D_NO_SUPPLIER"
    assert res["raw_reorder_qty"] == Decimal("30.000")
    assert res["recommended_qty"] == Decimal("36.000")
    assert res["rupee_impact"] == Decimal("1800.00")

    # Supplier-linked L=4 with small raw_qty below MOQ -> bumped up to MOQ
    res_sup = compute_reorder_quantity(
        velocity=Decimal("1.0000"),
        current_stock=Decimal("12.000"),
        incoming_po_qty=Decimal("0.000"),
        lead_time_days=Decimal("4.00"),
        moq=Decimal("10.000"),
        pack_multiple=Decimal("5.000"),
        unit_cost=Decimal("20.00"),
        supplier_linked=True,
    )
    # target = 1*(4+7)*1.25 = 13.75; raw = 1.75; pack=5 -> 5; MOQ=10 -> 10.000
    assert res_sup["lead_time_source"] == "SUPPLIER_LINKED"
    assert res_sup["recommended_qty"] == Decimal("10.000")
    assert res_sup["rupee_impact"] == Decimal("200.00")
