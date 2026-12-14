from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import ROUND_CEILING, Decimal
from typing import Any, Dict, List, Optional

from app.constants.stock_bands import (
    DEAD_STOCK_MIN_CAPITAL_INR,
    DEFAULT_COVERAGE_DAYS,
    DEFAULT_LEAD_TIME_DAYS,
    SAFETY_STOCK_MULTIPLIER,
    STOCK_BAND_CRITICAL,
    STOCK_BAND_DEAD_STOCK_AVOID,
    STOCK_BAND_NORMAL,
    STOCK_BAND_POSTPONED,
    STOCK_BAND_URGENT,
    classify_stock_band,
)
from app.extensions import db
from app.models import CopilotRecommendation, Customer, MarginAlert, Product
from app.services.forecast_engine import compute_store_forecasts
from app.services.khata_engine import KhataEngine
from app.services.sarvam_tts_client import SarvamTTSClient
from app.services.state_engine import IST_TZ, TIER_0_COLD, get_store_data_maturity
from app.services.xai_templates import normalize_briefing_lang, render_xai_explanation, verify_xai_numbers
from app.utils.decimal_math import to_money, to_qty

MAX_VISUAL_ACTIONS = 5
MAX_TTS_ACTIONS = 3
MAX_TTS_CHARS = 380


def compute_reorder_quantity(
    velocity: Decimal,
    current_stock: Decimal,
    incoming_po_qty: Decimal = Decimal("0.000"),
    *,
    lead_time_days: Optional[Decimal] = None,
    coverage_days: Decimal = DEFAULT_COVERAGE_DAYS,
    moq: Decimal = Decimal("1.000"),
    pack_multiple: Decimal = Decimal("1.000"),
    unit_cost: Decimal = Decimal("0.00"),
    supplier_linked: bool = False,
) -> Dict[str, Any]:
    """
    Pure-Decimal deterministic reorder calculation (R-1):
      Q_raw = max(0, V * (L + C) * 1.25 - (stock + incoming))
      Rounded UP to pack_multiple, floored by MOQ when Q_raw > 0.
    Defaults to L=2 ONLY when no supplier is linked and tags `lead_time_source`.
    """
    v = max(Decimal("0.0000"), Decimal(str(velocity)))
    stock = max(Decimal("0.000"), to_qty(current_stock))
    incoming = max(Decimal("0.000"), to_qty(incoming_po_qty))
    cov = max(Decimal("1.00"), to_money(coverage_days))

    if supplier_linked and lead_time_days is not None:
        lead = max(Decimal("0.00"), to_money(lead_time_days))
        lead_source = "SUPPLIER_LINKED"
    else:
        lead = DEFAULT_LEAD_TIME_DAYS
        lead_source = "DEFAULT_2D_NO_SUPPLIER"

    pack = max(Decimal("0.001"), to_qty(pack_multiple if pack_multiple is not None else Decimal("1.000")))
    moq_val = max(Decimal("0.000"), to_qty(moq if moq is not None else Decimal("1.000")))
    cost = max(Decimal("0.00"), to_money(unit_cost))

    target_stock = v * (lead + cov) * SAFETY_STOCK_MULTIPLIER
    raw_qty = max(Decimal("0.000"), to_qty(target_stock - (stock + incoming)))

    if raw_qty <= Decimal("0.000"):
        rec_qty = Decimal("0.000")
    else:
        packs = (raw_qty / pack).to_integral_value(rounding=ROUND_CEILING)
        rounded_pack = to_qty(packs * pack)
        rec_qty = to_qty(max(moq_val, rounded_pack))

    rupee_impact = to_money(rec_qty * cost)
    return {
        "lead_time_days": lead,
        "lead_time_source": lead_source,
        "coverage_days": cov,
        "raw_reorder_qty": raw_qty,
        "recommended_qty": rec_qty,
        "rupee_impact": rupee_impact,
    }


def evaluate_store_sku_decisions(
    store_id: int,
    as_of_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Evaluates store SKUs into C5 coverage bands, deterministic reorder quantities,
    and dead-stock cash reallocation pairings. Respects TIER_0_COLD suppression (R-5).
    """
    ref_date = as_of_date or datetime.now(IST_TZ).date()
    maturity = get_store_data_maturity(store_id, as_of_date=ref_date)

    products = (
        Product.query.filter_by(store_id=store_id, is_active=True)
        .order_by(Product.product_id.asc())
        .all()
    )
    prod_map = {p.product_id: p for p in products}

    if maturity["tier"] == TIER_0_COLD:
        low_factual = []
        for p in products:
            if p.inventory and p.inventory.is_low_stock:
                low_factual.append(
                    {
                        "action_type": "LOW_STOCK_FACTUAL",
                        "product_id": p.product_id,
                        "product_name": p.name,
                        "unit": p.unit,
                        "current_stock": to_qty(p.inventory.quantity_on_hand),
                        "low_stock_threshold": to_qty(p.inventory.low_stock_threshold),
                        "rupee_impact": to_money(p.cost_price if p.cost_price is not None else p.price),
                    }
                )
        return {
            "data_maturity": maturity,
            "data_confidence": "LOW_DATA_CONFIDENCE",
            "reorder_actions": [],
            "dead_stock_actions": [],
            "postponed_items": [],
            "low_stock_factual": low_factual,
        }

    fc_data = compute_store_forecasts(store_id, as_of_date=ref_date, persist_states=False, log_horizon=False)
    reorder_actions: List[Dict[str, Any]] = []
    dead_stock_actions: List[Dict[str, Any]] = []
    postponed_items: List[Dict[str, Any]] = []

    for item in fc_data["items"]:
        pid = item["product_id"]
        prod = prod_map.get(pid)
        if not prod:
            continue

        unit_cost = to_money(prod.cost_price if prod.cost_price is not None else prod.price)
        curr_stock = to_qty(item["current_stock"])
        incoming = to_qty(item["incoming_po_qty"])
        days_out = item["days_until_stockout"]
        vel = item["censored_velocity"] or Decimal("0.0000")
        trapped_capital = to_money(curr_stock * unit_cost)

        # Phase 5 defaults to L=2 (supplier links added in Phase 6)
        band = classify_stock_band(days_out, trapped_capital, lead_time_days=DEFAULT_LEAD_TIME_DAYS)

        if band in (STOCK_BAND_CRITICAL, STOCK_BAND_URGENT, STOCK_BAND_NORMAL) and vel > Decimal("0.0000"):
            calc = compute_reorder_quantity(
                vel,
                curr_stock,
                incoming,
                unit_cost=unit_cost,
                supplier_linked=False,
            )
            if calc["recommended_qty"] > Decimal("0.000"):
                reorder_actions.append(
                    {
                        "action_type": "REORDER_URGENT",
                        "band": band,
                        "product_id": pid,
                        "product_name": prod.name,
                        "unit": prod.unit,
                        "current_stock": curr_stock,
                        "incoming_po_qty": incoming,
                        "censored_daily_velocity": vel,
                        "days_until_stockout": days_out,
                        "lead_time_days": calc["lead_time_days"],
                        "lead_time_source": calc["lead_time_source"],
                        "recommended_qty": calc["recommended_qty"],
                        "rupee_impact": calc["rupee_impact"],
                    }
                )
        elif band == STOCK_BAND_DEAD_STOCK_AVOID and trapped_capital >= DEAD_STOCK_MIN_CAPITAL_INR:
            dead_stock_actions.append(
                {
                    "action_type": "AVOID_DEAD_STOCK",
                    "band": band,
                    "product_id": pid,
                    "product_name": prod.name,
                    "unit": prod.unit,
                    "current_stock": curr_stock,
                    "days_until_stockout": days_out,
                    "recommended_qty": Decimal("0.000"),
                    "avoided_spend_inr": trapped_capital,
                    "rupee_impact": trapped_capital,
                    "paired_product_id": None,
                    "paired_product_name": None,
                    "paired_recommended_qty": None,
                    "paired_unit": None,
                }
            )
        else:
            postponed_items.append(
                {
                    "product_id": pid,
                    "product_name": prod.name,
                    "band": band,
                    "days_until_stockout": days_out,
                    "trapped_capital_inr": trapped_capital,
                }
            )

    # Sort urgent reorders: CRITICAL first, then lowest days_until_stockout
    band_rank = {STOCK_BAND_CRITICAL: 0, STOCK_BAND_URGENT: 1, STOCK_BAND_NORMAL: 2}
    reorder_actions.sort(key=lambda x: (band_rank.get(x["band"], 9), x["days_until_stockout"] or Decimal("999")))
    dead_stock_actions.sort(key=lambda x: x["avoided_spend_inr"], reverse=True)

    # Pair dead-stock trapped cash with top urgent/critical fast movers
    urgent_pool = [r for r in reorder_actions if r["band"] in (STOCK_BAND_CRITICAL, STOCK_BAND_URGENT)] or reorder_actions
    for idx, ds in enumerate(dead_stock_actions):
        if urgent_pool:
            target = urgent_pool[idx % len(urgent_pool)]
            ds["paired_product_id"] = target["product_id"]
            ds["paired_product_name"] = target["product_name"]
            ds["paired_recommended_qty"] = target["recommended_qty"]
            ds["paired_unit"] = target["unit"]

    return {
        "data_maturity": maturity,
        "data_confidence": "READY",
        "reorder_actions": reorder_actions,
        "dead_stock_actions": dead_stock_actions,
        "postponed_items": postponed_items,
        "low_stock_factual": [],
    }


def _collect_khata_overdue_actions(store_id: int, as_of_dt: Optional[datetime] = None) -> List[Dict[str, Any]]:
    customers = Customer.query.filter_by(store_id=store_id).order_by(Customer.customer_id.asc()).all()
    out: List[Dict[str, Any]] = []
    for c in customers:
        summary = KhataEngine.get_customer_credit_summary(store_id, c.customer_id, as_of=as_of_dt)
        if summary and summary["balance"] > Decimal("0.00") and summary["oldest_unpaid_days"] > 14:
            out.append(
                {
                    "action_type": "KHATA_OVERDUE",
                    "customer_id": c.customer_id,
                    "customer_name": c.name,
                    "balance": summary["balance"],
                    "rupee_impact": summary["balance"],
                    "oldest_unpaid_days": summary["oldest_unpaid_days"],
                    "risk_level": summary["risk_level"],
                }
            )
    out.sort(key=lambda x: x["rupee_impact"], reverse=True)
    return out


def _collect_margin_alert_actions(store_id: int) -> List[Dict[str, Any]]:
    alerts = (
        MarginAlert.query.filter_by(store_id=store_id, status="OPEN")
        .order_by(MarginAlert.created_at.desc())
        .all()
    )
    out: List[Dict[str, Any]] = []
    for m in alerts:
        old_sell = to_money(m.selling_price)
        sug = to_money(m.suggested_selling_price)
        gap = to_money(max(Decimal("0.00"), sug - old_sell))
        out.append(
            {
                "action_type": "MARGIN_ALERT",
                "product_id": m.product_id,
                "product_name": m.product.name if m.product else f"Product #{m.product_id}",
                "new_cost_price": to_money(m.new_cost_price),
                "selling_price": old_sell,
                "new_margin_pct": to_money(m.new_margin_pct),
                "suggested_selling_price": sug,
                "rupee_impact": gap if gap > Decimal("0.00") else to_money(m.new_cost_price),
            }
        )
    return out


def _build_tts_script(actions: List[Dict[str, Any]], lang: str, is_cold_start: bool) -> str:
    l = normalize_briefing_lang(lang)
    top = actions[:MAX_TTS_ACTIONS]
    if not top:
        if is_cold_start:
            return (
                "Namaste ji. Abhi store ka naya data jama ho raha hai, aaj sab stock aur khata theek hai."
                if l in ("hi", "hinglish")
                else ("नमस्कार, दुकानाचा डेटा जमा होत आहे, आज सर्व ठीक आहे." if l == "mr" else "Hello, store data is warming up. Everything looks good today.")
            )
        return (
            "Namaste ji, aaj sab maal theek hai, koi urgent order nahi hai."
            if l in ("hi", "hinglish")
            else ("नमस्कार, आज सर्व माल ठीक आहे, तातडीची ऑर्डर नाही." if l == "mr" else "Good morning, everything looks good today with no urgent reorders.")
        )

    greeting = {
        "hi": "नमस्ते जी, आज के मुख्य काम: ",
        "mr": "नमस्कार, आजची महत्त्वाची कामे: ",
        "hinglish": "Namaste ji, aaj ke zaroori kaam: ",
        "en": "Good morning, top store actions: ",
    }[l]

    parts = [greeting]
    for idx, act in enumerate(top, start=1):
        snippet = f"{idx}) {act['explanation_text']} "
        candidate = "".join(parts) + snippet
        if len(candidate) <= MAX_TTS_CHARS:
            parts.append(snippet)
        else:
            break

    script = "".join(parts).strip()
    if len(script) > MAX_TTS_CHARS:
        script = script[: MAX_TTS_CHARS - 3].rsplit(" ", 1)[0] + "..."
    return script


def generate_morning_briefing(
    store_id: int,
    lang: str = "hi",
    as_of_date: Optional[date] = None,
    *,
    persist: bool = True,
    synthesize_audio: bool = True,
) -> Dict[str, Any]:
    """
    Generates ranked Morning Copilot Briefing (3-5 visual actions, <30s TTS capped at top 3),
    persists recommendations into `copilot_recommendations`, and enforces R-4/R-5/R-9.
    """
    ref_date = as_of_date or datetime.now(IST_TZ).date()
    as_of_dt = datetime(ref_date.year, ref_date.month, ref_date.day, 23, 59, 59, tzinfo=IST_TZ).astimezone(timezone.utc)
    norm_lang = normalize_briefing_lang(lang)

    sku_eval = evaluate_store_sku_decisions(store_id, as_of_date=ref_date)
    khata_actions = _collect_khata_overdue_actions(store_id, as_of_dt=as_of_dt)
    margin_actions = _collect_margin_alert_actions(store_id)

    is_cold = sku_eval["data_maturity"]["tier"] == TIER_0_COLD
    ranked: List[Dict[str, Any]] = []

    if is_cold:
        for item in sku_eval["low_stock_factual"]:
            ranked.append(item)
        ranked.extend(khata_actions)
        ranked.extend(margin_actions)
    else:
        urgent = [a for a in sku_eval["reorder_actions"] if a["band"] in (STOCK_BAND_CRITICAL, STOCK_BAND_URGENT)]
        normal = [a for a in sku_eval["reorder_actions"] if a["band"] == STOCK_BAND_NORMAL]
        # Blend priorities so the top 3-5 actions include urgent reorders, dead-stock savings, margin & khata
        ranked.extend(urgent[:2])
        ranked.extend(sku_eval["dead_stock_actions"][:1])
        ranked.extend(margin_actions[:1])
        ranked.extend(khata_actions[:1])
        # Fill remaining slots up to MAX_VISUAL_ACTIONS deterministically
        for pool in (urgent[2:], sku_eval["dead_stock_actions"][1:], normal, margin_actions[1:], khata_actions[1:]):
            for candidate in pool:
                if len(ranked) >= MAX_VISUAL_ACTIONS:
                    break
                if candidate not in ranked:
                    ranked.append(candidate)

    ranked = ranked[:MAX_VISUAL_ACTIONS]

    if persist:
        # Remove only untouched 'SHOWN' entries for this store + briefing_date to remain idempotent
        CopilotRecommendation.query.filter_by(
            store_id=store_id,
            briefing_date=ref_date,
            merchant_action="SHOWN",
        ).delete(synchronize_session=False)

    final_actions: List[Dict[str, Any]] = []
    for idx, act in enumerate(ranked, start=1):
        ctx_clean: Dict[str, Any] = {}
        for k, v in act.items():
            if isinstance(v, Decimal):
                ctx_clean[k] = str(v)
            else:
                ctx_clean[k] = v

        text = render_xai_explanation(act["action_type"], ctx_clean, lang=norm_lang)
        if not verify_xai_numbers(text, ctx_clean):
            raise ValueError(f"XAI numeric verification failed for {act['action_type']}: {text}")

        rec_qty = act.get("recommended_qty")
        rupee_imp = to_money(act.get("rupee_impact", Decimal("0.00")))

        row_id = None
        if persist:
            rec_row = CopilotRecommendation(
                store_id=store_id,
                product_id=act.get("product_id"),
                customer_id=act.get("customer_id"),
                briefing_date=ref_date,
                action_type=act["action_type"],
                priority_rank=idx,
                recommended_qty=to_qty(rec_qty) if rec_qty is not None else None,
                rupee_impact=rupee_imp,
                explanation_context=ctx_clean,
                explanation_text=text,
                merchant_action="SHOWN",
            )
            db.session.add(rec_row)
            db.session.flush()
            row_id = rec_row.id

        final_actions.append(
            {
                "id": row_id,
                "action_type": act["action_type"],
                "priority_rank": idx,
                "product_id": act.get("product_id"),
                "customer_id": act.get("customer_id"),
                "recommended_qty": str(to_qty(rec_qty)) if rec_qty is not None else None,
                "rupee_impact": str(rupee_imp),
                "explanation_context": ctx_clean,
                "explanation_text": text,
                "merchant_action": "SHOWN",
            }
        )

    if persist:
        db.session.commit()

    tts_script = _build_tts_script(final_actions, norm_lang, is_cold_start=is_cold)
    tts_audio_b64 = None
    tts_mime = None
    tts_provider = "native_speech"

    if synthesize_audio and tts_script:
        try:
            tts_res = SarvamTTSClient.synthesize_speech(tts_script, language_code=norm_lang)
            if tts_res and tts_res.get("status") == "success" and tts_res.get("audio_base64"):
                tts_audio_b64 = tts_res["audio_base64"]
                tts_mime = tts_res.get("mime_type", "audio/mp3")
                tts_provider = "sarvam"
        except Exception:
            tts_audio_b64 = None
            tts_provider = "native_speech"

    return {
        "briefing_date": ref_date.isoformat(),
        "language": norm_lang,
        "data_maturity": sku_eval["data_maturity"],
        "data_confidence": sku_eval["data_confidence"],
        "data_source": "LIVE",
        "actions": final_actions,
        "tts_script": tts_script,
        "tts_provider": tts_provider,
        "tts_audio_base64": tts_audio_b64,
        "tts_mime_type": tts_mime,
    }


def record_recommendation_action(store_id: int, rec_id: int, action: str) -> Optional[Dict[str, Any]]:
    """
    Records merchant acceptance feedback (`ACCEPTED`, `MODIFIED`, `DISMISSED`) on a CopilotRecommendation,
    strictly scoped to `store_id` (R-6). Returns None if not found in store (-> 404).
    """
    norm_action = (action or "").strip().upper()
    if norm_action not in {"ACCEPTED", "MODIFIED", "DISMISSED"}:
        raise ValueError("action must be ACCEPTED, MODIFIED, or DISMISSED.")

    rec = CopilotRecommendation.query.filter_by(store_id=store_id, id=rec_id).first()
    if not rec:
        return None

    rec.merchant_action = norm_action
    rec.acted_at = datetime.now(timezone.utc)
    db.session.commit()

    all_recs = CopilotRecommendation.query.filter_by(store_id=store_id).all()
    acted = [r for r in all_recs if r.merchant_action in {"ACCEPTED", "MODIFIED", "DISMISSED"}]
    accepted_or_mod = [r for r in acted if r.merchant_action in {"ACCEPTED", "MODIFIED"}]
    rate = (
        ((Decimal(len(accepted_or_mod)) / Decimal(len(acted))) * Decimal("100")).quantize(Decimal("0.01"))
        if acted
        else Decimal("0.00")
    )

    return {
        "recommendation": rec.to_dict(),
        "acceptance_summary": {
            "total": len(all_recs),
            "acted": len(acted),
            "accepted_or_modified": len(accepted_or_mod),
            "acceptance_rate_pct": str(rate),
        },
    }
