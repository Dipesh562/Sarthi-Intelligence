from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Tuple

ADI_INTERMITTENT_THRESHOLD = Decimal("1.32")
CV2_ERRATIC_THRESHOLD = Decimal("0.49")


def classify_demand_syntetos_boylan(series: List[Decimal]) -> Dict[str, Any]:
    """
    Syntetos-Boylan (2005) demand classification on chronological daily demand series:
      - Smooth:       ADI <= 1.32 and CV^2 <= 0.49  -> CENSORED_MA
      - Intermittent: ADI >  1.32 and CV^2 <= 0.49  -> SBA_CROSTON
      - Lumpy:        ADI >  1.32 and CV^2 >  0.49  -> TSB
      - Erratic:      ADI <= 1.32 and CV^2 >  0.49  -> SBA_CROSTON
    """
    total_periods = len(series)
    nz_vals = [x for x in series if x > Decimal("0")]

    if total_periods == 0 or len(nz_vals) == 0:
        return {
            "classification": "NO_DEMAND",
            "recommended_model": "CENSORED_MA",
            "adi": Decimal("0.0000"),
            "cv2": Decimal("0.0000"),
            "nonzero_count": 0,
            "total_periods": total_periods,
        }

    adi = (Decimal(total_periods) / Decimal(len(nz_vals))).quantize(Decimal("0.0001"))
    mean_nz = sum(nz_vals, Decimal("0")) / Decimal(len(nz_vals))

    if mean_nz <= Decimal("0") or len(nz_vals) < 2:
        cv2 = Decimal("0.0000")
    else:
        var_nz = sum(((x - mean_nz) ** 2 for x in nz_vals), Decimal("0")) / Decimal(len(nz_vals))
        cv2 = (var_nz / (mean_nz ** 2)).quantize(Decimal("0.0001"))

    is_intermittent = adi > ADI_INTERMITTENT_THRESHOLD
    is_erratic = cv2 > CV2_ERRATIC_THRESHOLD

    if is_intermittent and is_erratic:
        classification = "LUMPY"
        model = "TSB"
    elif is_intermittent:
        classification = "INTERMITTENT"
        model = "SBA_CROSTON"
    elif is_erratic:
        classification = "ERRATIC"
        model = "SBA_CROSTON"
    else:
        classification = "SMOOTH"
        model = "CENSORED_MA"

    return {
        "classification": classification,
        "recommended_model": model,
        "adi": adi,
        "cv2": cv2,
        "nonzero_count": len(nz_vals),
        "total_periods": total_periods,
    }


def sba_croston_decimal(
    series: List[Decimal],
    alpha: Decimal = Decimal("0.20"),
) -> Decimal:
    """
    Syntetos-Boylan Approximation (SBA) bias-corrected Croston estimator in pure Decimal:
      forecast_per_period = (1 - alpha / 2) * (z_t / p_t)
    """
    nz_indices = [i for i, v in enumerate(series) if v > Decimal("0")]
    if not nz_indices:
        return Decimal("0.0000")

    first_idx = nz_indices[0]
    z_hat = series[first_idx]
    # Initial interval average before updating across remaining non-zero hits
    p_hat = Decimal(first_idx + 1)
    if p_hat < Decimal("1"):
        p_hat = Decimal("1")

    one_minus_alpha = Decimal("1") - alpha
    q = Decimal("1")
    for idx in range(first_idx + 1, len(series)):
        val = series[idx]
        if val > Decimal("0"):
            z_hat = (alpha * val) + (one_minus_alpha * z_hat)
            p_hat = (alpha * q) + (one_minus_alpha * p_hat)
            q = Decimal("1")
        else:
            q += Decimal("1")

    if p_hat <= Decimal("0"):
        return Decimal("0.0000")

    bias_factor = Decimal("1") - (alpha / Decimal("2"))
    forecast = (bias_factor * (z_hat / p_hat)).quantize(Decimal("0.0001"))
    return max(Decimal("0.0000"), forecast)


def tsb_decimal(
    series: List[Decimal],
    alpha_prob: Decimal = Decimal("0.20"),
    alpha_size: Decimal = Decimal("0.20"),
) -> Decimal:
    """
    Teunter-Syntetos-Babai (TSB) estimator in pure Decimal:
    Updates occurrence probability d_t every period and non-zero size z_t on demand events.
      forecast_per_period = d_t * z_t
    """
    nz_vals = [v for v in series if v > Decimal("0")]
    if not nz_vals:
        return Decimal("0.0000")

    d_hat = Decimal(len(nz_vals)) / Decimal(len(series))
    z_hat = nz_vals[0]
    one_minus_p = Decimal("1") - alpha_prob
    one_minus_s = Decimal("1") - alpha_size

    for val in series:
        occ = Decimal("1") if val > Decimal("0") else Decimal("0")
        d_hat = (alpha_prob * occ) + (one_minus_p * d_hat)
        if val > Decimal("0"):
            z_hat = (alpha_size * val) + (one_minus_s * z_hat)

    forecast = (d_hat * z_hat).quantize(Decimal("0.0001"))
    return max(Decimal("0.0000"), forecast)


def dow_ewma_decimal(
    dated_series: List[Tuple[date, Decimal]],
    target_date: date,
    base_velocity: Decimal,
    alpha: Decimal = Decimal("0.30"),
) -> Decimal:
    """
    Tier-2 Day-Of-Week EWMA adjustment blended gently with base velocity
    when store has >= 60 billing days AND backtest evidence beats Tier 1.
    """
    target_dow = target_date.weekday()
    dow_vals = [val for d, val in dated_series if d.weekday() == target_dow]
    if len(dow_vals) < 3:
        return base_velocity.quantize(Decimal("0.0001"))

    ewma = dow_vals[0]
    one_minus_a = Decimal("1") - alpha
    for val in dow_vals[1:]:
        ewma = (alpha * val) + (one_minus_a * ewma)

    blended = (Decimal("0.60") * base_velocity) + (Decimal("0.40") * ewma)
    return max(Decimal("0.0000"), blended.quantize(Decimal("0.0001")))
