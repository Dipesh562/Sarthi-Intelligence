from __future__ import annotations

from decimal import Decimal

from scripts.backtest_forecasts import run_backtest_suite


def test_backtest_harness_deterministic_c9_metrics():
    rep_1 = run_backtest_suite()
    rep_2 = run_backtest_suite()

    assert rep_1 == rep_2
    assert rep_1["fixture_count"] == 4
    assert rep_1["seasonal_1d_comparison"]["tier2_beats_tier1_1d"] is True

    # Verify Syntetos-Boylan SBA_CROSTON beats plain CENSORED_MA on Intermittent SKU
    res_map = {(r["pattern"], r["model"]): r for r in rep_1["results"]}
    assert res_map[("INTERMITTENT", "SBA_CROSTON")]["mae"] < res_map[("INTERMITTENT", "CENSORED_MA")]["mae"]
    assert res_map[("LUMPY", "TSB")]["mae"] <= res_map[("LUMPY", "CENSORED_MA")]["mae"]

    for row in rep_1["results"]:
        assert isinstance(row["mae"], Decimal)
        assert isinstance(row["simulated_excess_stock_inr"], Decimal)
        assert row["origins"] > 0
