from __future__ import annotations

from decimal import Decimal
from typing import Dict, Optional

from app.utils.decimal_math import to_money, to_qty

# Canonical Phase 5 / C5 stock-band & reorder constants (pure Decimal, R-1)
DEFAULT_LEAD_TIME_DAYS = Decimal("2.00")
DEFAULT_COVERAGE_DAYS = Decimal("7.00")
SAFETY_STOCK_MULTIPLIER = Decimal("1.25")
NORMAL_MAX_DAYS = Decimal("14.00")
DEAD_STOCK_MIN_DAYS = Decimal("30.00")
DEAD_STOCK_MIN_CAPITAL_INR = Decimal("500.00")

STOCK_BAND_CRITICAL = "CRITICAL"
STOCK_BAND_URGENT = "URGENT"
STOCK_BAND_NORMAL = "NORMAL"
STOCK_BAND_POSTPONED = "POSTPONED"
STOCK_BAND_DEAD_STOCK_AVOID = "DEAD_STOCK_AVOID"


def compute_band_thresholds(lead_time_days: Decimal = DEFAULT_LEAD_TIME_DAYS) -> Dict[str, Decimal]:
    """
    Computes monotonic stock-band upper bounds in pure Decimal:
      - CRITICAL: days <= L + 1 (clamped <= 30)
      - URGENT:   critical_max < days <= L + 3 (clamped <= 30)
      - NORMAL:   urgent_max < days <= max(14, L + 3) (width 0 when L+3 > 14, avoiding inverted bounds)
      - POSTPONED: normal_max < days <= 30
      - DEAD_STOCK_AVOID: days > 30 AND trapped_capital >= INR 500.00
    """
    lead = to_money(lead_time_days if lead_time_days is not None else DEFAULT_LEAD_TIME_DAYS)
    if lead < Decimal("0.00"):
        lead = Decimal("0.00")

    critical_max = min(DEAD_STOCK_MIN_DAYS, lead + Decimal("1.00"))
    urgent_max = min(DEAD_STOCK_MIN_DAYS, max(critical_max, lead + Decimal("3.00")))
    normal_max = max(NORMAL_MAX_DAYS, urgent_max)
    postponed_max = max(DEAD_STOCK_MIN_DAYS, normal_max)

    return {
        "critical_max": critical_max,
        "urgent_max": urgent_max,
        "normal_max": normal_max,
        "postponed_max": postponed_max,
    }


def classify_stock_band(
    days_until_stockout: Optional[Decimal],
    trapped_capital_inr: Optional[Decimal],
    lead_time_days: Decimal = DEFAULT_LEAD_TIME_DAYS,
) -> str:
    """Classifies SKU coverage band deterministically per C5 with clamped valid intervals."""
    if days_until_stockout is None:
        return STOCK_BAND_POSTPONED

    days = to_money(days_until_stockout)
    capital = to_money(trapped_capital_inr if trapped_capital_inr is not None else Decimal("0.00"))
    th = compute_band_thresholds(lead_time_days)

    if days <= th["critical_max"]:
        return STOCK_BAND_CRITICAL
    if days <= th["urgent_max"]:
        return STOCK_BAND_URGENT
    if days <= th["normal_max"]:
        return STOCK_BAND_NORMAL
    if days <= th["postponed_max"]:
        return STOCK_BAND_POSTPONED
    if capital >= DEAD_STOCK_MIN_CAPITAL_INR:
        return STOCK_BAND_DEAD_STOCK_AVOID
    return STOCK_BAND_POSTPONED
