from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.forecast_engine import compute_sku_forecast_from_states
from app.services.intermittent_forecast import (
    classify_demand_syntetos_boylan,
    dow_ewma_decimal,
    sba_croston_decimal,
    tsb_decimal,
)
from app.services.state_engine import TIER_0_COLD, TIER_1_VELOCITY, TIER_2_PATTERN


def test_syntetos_boylan_demand_classification():
    smooth = [Decimal("10"), Decimal("11"), Decimal("9"), Decimal("10"), Decimal("12"), Decimal("10")]
    assert classify_demand_syntetos_boylan(smooth)["classification"] == "SMOOTH"
    assert classify_demand_syntetos_boylan(smooth)["recommended_model"] == "CENSORED_MA"

    intermittent = [Decimal("0"), Decimal("0"), Decimal("5"), Decimal("0"), Decimal("0"), Decimal("5"), Decimal("0")]
    cls_int = classify_demand_syntetos_boylan(intermittent)
    assert cls_int["adi"] > Decimal("1.32")
    assert cls_int["cv2"] <= Decimal("0.49")
    assert cls_int["classification"] == "INTERMITTENT"
    assert cls_int["recommended_model"] == "SBA_CROSTON"

    lumpy = [Decimal("0"), Decimal("0"), Decimal("2"), Decimal("0"), Decimal("0"), Decimal("25"), Decimal("0"), Decimal("0"), Decimal("2")]
    cls_lump = classify_demand_syntetos_boylan(lumpy)
    assert cls_lump["adi"] > Decimal("1.32")
    assert cls_lump["cv2"] > Decimal("0.49")
    assert cls_lump["classification"] == "LUMPY"
    assert cls_lump["recommended_model"] == "TSB"


def test_sba_croston_and_tsb_pure_decimal_behavior():
    intermittent = [Decimal("0"), Decimal("0"), Decimal("6"), Decimal("0"), Decimal("0"), Decimal("6"), Decimal("0"), Decimal("0"), Decimal("6")]
    v_sba = sba_croston_decimal(intermittent, alpha=Decimal("0.20"))
    assert isinstance(v_sba, Decimal)
    # 6 units every 3 days = ~2/day; SBA bias-corrected factor (0.9) slightly below 2.0
    assert Decimal("1.5000") <= v_sba <= Decimal("2.2000")

    lumpy_decaying = [Decimal("15"), Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")]
    v_tsb = tsb_decimal(lumpy_decaying)
    assert isinstance(v_tsb, Decimal)
    # TSB decays probability toward zero during trailing zero streak
    assert Decimal("0.0000") < v_tsb < Decimal("2.5000")


def test_tier0_cold_start_suppresses_forecasts_and_tier2_requires_backtest_gate():
    ref = date(2026, 12, 10)
    rows = [
        SimpleNamespace(
            snapshot_date=ref - timedelta(days=i),
            opening_stock=Decimal("50.000"),
            units_sold=Decimal("10.000") if (ref - timedelta(days=i)).weekday() >= 4 else Decimal("4.000"),
            units_received=Decimal("0.000"),
            lost_sales_qty=Decimal("0.000"),
            was_out_of_stock=False,
        )
        for i in range(29, -1, -1)
    ]

    cold = compute_sku_forecast_from_states(rows, ref, Decimal("20.000"), store_tier=TIER_0_COLD, allow_tier2=True)
    assert cold["data_confidence_status"] == "COLD_START"
    assert cold["censored_daily_velocity"] is None
    assert cold["days_until_stockout"] is None

    # TIER_2_PATTERN without allow_tier2 (no backtest proof) stays on CENSORED_MA
    no_proof = compute_sku_forecast_from_states(rows, ref, Decimal("20.000"), store_tier=TIER_2_PATTERN, allow_tier2=False)
    assert no_proof["forecast_model_used"] == "CENSORED_MA"

    # TIER_2_PATTERN WITH allow_tier2 activates TIER2_DOW_EWMA
    with_proof = compute_sku_forecast_from_states(rows, ref, Decimal("20.000"), store_tier=TIER_2_PATTERN, allow_tier2=True)
    assert with_proof["forecast_model_used"] == "TIER2_DOW_EWMA"
    assert isinstance(dow_ewma_decimal([(r.snapshot_date, r.units_sold) for r in rows], ref, Decimal("6.0000")), Decimal)


def test_optional_statsforecast_dev_crosscheck():
    """DEV-only sanity cross-check against statsforecast if installed locally."""
    sf_methods = pytest.importorskip("statsforecast.models")
    series = [0.0, 0.0, 6.0, 0.0, 0.0, 6.0, 0.0, 0.0, 6.0, 0.0, 0.0, 6.0]
    dec_series = [Decimal(str(x)) for x in series]
    our_sba = sba_croston_decimal(dec_series, alpha=Decimal("0.20"))
    # Only verify model class exists and predicts finite range compatible with SBA
    assert hasattr(sf_methods, "CrostonSBA")
    assert Decimal("1.0000") <= our_sba <= Decimal("3.0000")
