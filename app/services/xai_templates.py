from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List

SUPPORTED_BRIEFING_LANGS = ("en", "hi", "mr", "hinglish")

# Note: Hindi (`hi`) and Marathi (`mr`) copy below should undergo native-speaker review before pilot rollout.
_NUM_RE = re.compile(r"(?<![A-Za-z_])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![A-Za-z_])")


def normalize_briefing_lang(lang: str | None) -> str:
    raw = (lang or "hi").strip().lower()
    if raw.startswith("mr") or "marathi" in raw:
        return "mr"
    if raw.startswith("hing"):
        return "hinglish"
    if raw.startswith("en") or "english" in raw:
        return "en"
    if raw.startswith("hi") or "hindi" in raw:
        return "hi"
    return "hi"


def _fmt_num(val: Any) -> str:
    d = Decimal(str(val))
    if d == d.to_integral():
        return str(int(d))
    return format(d.normalize(), "f")


def _extract_context_numbers(obj: Any, acc: List[Decimal]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, Decimal):
        acc.append(obj)
        return
    if isinstance(obj, int):
        acc.append(Decimal(obj))
        return
    if isinstance(obj, str):
        cleaned = obj.strip().replace(",", "")
        if re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned):
            try:
                acc.append(Decimal(cleaned))
            except InvalidOperation:
                pass
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _extract_context_numbers(v, acc)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _extract_context_numbers(v, acc)


def verify_xai_numbers(rendered_text: str, explanation_context: Dict[str, Any]) -> bool:
    """
    R-4 Deterministic Number-Consistency Gate:
    Asserts every numeric token appearing in `rendered_text` matches a number
    present in `explanation_context` (after Decimal normalization).
    """
    allowed: List[Decimal] = []
    _extract_context_numbers(explanation_context, allowed)
    if not rendered_text:
        return True

    tokens = _NUM_RE.findall(rendered_text)
    for tok in tokens:
        try:
            tok_dec = Decimal(tok.replace(",", ""))
        except InvalidOperation:
            return False
        if not any(tok_dec == a for a in allowed):
            return False
    return True


def render_xai_explanation(action_type: str, ctx: Dict[str, Any], lang: str = "hi") -> str:
    """
    Renders a deterministic, plain-language explanation strictly from `ctx` numbers.
    """
    l = normalize_briefing_lang(lang)

    if action_type == "REORDER_URGENT":
        name = str(ctx.get("product_name", "Item"))
        unit = str(ctx.get("unit", "unit"))
        qty = _fmt_num(ctx.get("recommended_qty", "0"))
        stock = _fmt_num(ctx.get("current_stock", "0"))
        vel = _fmt_num(ctx.get("censored_daily_velocity", "0"))
        days = _fmt_num(ctx.get("days_until_stockout", "0"))
        lead = _fmt_num(ctx.get("lead_time_days", "2"))
        rupee = _fmt_num(ctx.get("rupee_impact", "0"))
        is_default_l = ctx.get("lead_time_source") == "DEFAULT_2D_NO_SUPPLIER"

        if l == "en":
            sup_note = f" (default {lead}d lead time; no supplier linked)" if is_default_l else f" ({lead}d supplier lead time)"
            return f"Order {qty} {unit} of {name}: {stock} {unit} left (~{days} days cover at {vel}/day){sup_note}; est. cost INR {rupee}."
        if l == "mr":
            sup_note = f" (पुरवठादार लिंक नसल्याने {lead} दिवस डिफॉल्ट)" if is_default_l else f" ({lead} दिवस पुरवठादार वेळ)"
            return f"{name} चे {qty} {unit} मागवा: सध्या {stock} {unit} शिल्लक (दररोज {vel} विक्रीनुसार ~{days} दिवस पुरेल){sup_note}; खर्च ₹{rupee}."
        if l == "hinglish":
            sup_note = f" (default {lead}d lead time, supplier link nahi hai)" if is_default_l else f" ({lead}d supplier lead time)"
            return f"{name} ka {qty} {unit} order karein: {stock} {unit} bacha hai ({vel}/din ke hisaab se ~{days} din chalega){sup_note}; kharch ₹{rupee}."
        sup_note = f" (सप्लायर लिंक न होने से {lead} दिन डिफ़ॉल्ट)" if is_default_l else f" ({lead} दिन सप्लायर समय)"
        return f"{name} का {qty} {unit} ऑर्डर करें: {stock} {unit} बचा है (रोज़ {vel} बिक्री पर ~{days} दिन चलेगा){sup_note}; अनुमानित खर्च ₹{rupee}।"

    if action_type == "AVOID_DEAD_STOCK":
        name = str(ctx.get("product_name", "Item"))
        unit = str(ctx.get("unit", "unit"))
        stock = _fmt_num(ctx.get("current_stock", "0"))
        days = _fmt_num(ctx.get("days_until_stockout", "0"))
        trapped = _fmt_num(ctx.get("avoided_spend_inr", ctx.get("rupee_impact", "0")))
        paired_name = ctx.get("paired_product_name")
        paired_qty = ctx.get("paired_recommended_qty")
        paired_qty_fmt = _fmt_num(paired_qty) if paired_qty is not None else None
        paired_unit = ctx.get("paired_unit", "unit")

        if l == "en":
            base = f"Do NOT buy {name}: {stock} {unit} in stock (~{days} days cover) tying up INR {trapped}."
            if paired_name and paired_qty_fmt is not None:
                base += f" Redirect this cash to {paired_qty_fmt} {paired_unit} of {paired_name}."
            return base
        if l == "mr":
            base = f"{name} खरेदी टाळा: {stock} {unit} साठा (~{days} दिवस पुरेल), त्यात ₹{trapped} अडकले आहेत."
            if paired_name and paired_qty_fmt is not None:
                base += f" हा पैसा {paired_name} ({paired_qty_fmt} {paired_unit}) साठी वापरा."
            return base
        if l == "hinglish":
            base = f"{name} abhi mat kharidein: {stock} {unit} stock hai (~{days} din ka cover), ₹{trapped} fasa hua hai."
            if paired_name and paired_qty_fmt is not None:
                base += f" Yeh paisa {paired_name} ke {paired_qty_fmt} {paired_unit} mein lagayein."
            return base
        base = f"{name} अभी न खरीदें: {stock} {unit} स्टॉक है (~{days} दिन चलेगा), इसमें ₹{trapped} फंसा है।"
        if paired_name and paired_qty_fmt is not None:
            base += f" यह पैसा {paired_name} के {paired_qty_fmt} {paired_unit} में लगाएं।"
        return base

    if action_type == "KHATA_OVERDUE":
        cname = str(ctx.get("customer_name", "Customer"))
        bal = _fmt_num(ctx.get("rupee_impact", ctx.get("balance", "0")))
        days = _fmt_num(ctx.get("oldest_unpaid_days", "0"))
        if l == "en":
            return f"Follow up with {cname}: INR {bal} Udhaar pending for {days} days."
        if l == "mr":
            return f"{cname} यांच्याकडून ₹{bal} उधारी {days} दिवसांपासून बाकी आहे, आठवण द्या."
        if l == "hinglish":
            return f"{cname} se ₹{bal} udhaar {days} din se baaki hai, yaad dilayein."
        return f"{cname} से ₹{bal} उधार {days} दिन से बाकी है, रिमाइंडर भेजें।"

    if action_type == "MARGIN_ALERT":
        name = str(ctx.get("product_name", "Item"))
        new_cost = _fmt_num(ctx.get("new_cost_price", "0"))
        sell = _fmt_num(ctx.get("selling_price", "0"))
        sug = _fmt_num(ctx.get("suggested_selling_price", "0"))
        if l == "en":
            return f"Margin drop on {name}: cost rose to INR {new_cost} vs price INR {sell}; suggested price INR {sug}."
        if l == "mr":
            return f"{name} चा नफा कमी झाला: खरेदी ₹{new_cost} आणि विक्री ₹{sell}; सुचवलेली किंमत ₹{sug}."
        if l == "hinglish":
            return f"{name} ka margin kam hua: nayi kharid ₹{new_cost}, bikri ₹{sell}; sujhav rate ₹{sug}."
        return f"{name} का मार्जिन घटा: नई खरीद ₹{new_cost}, बिक्री ₹{sell}; सुझाया रेट ₹{sug}।"

    # LOW_STOCK_FACTUAL (TIER_0_COLD fallback)
    name = str(ctx.get("product_name", "Item"))
    unit = str(ctx.get("unit", "unit"))
    stock = _fmt_num(ctx.get("current_stock", "0"))
    thresh = _fmt_num(ctx.get("low_stock_threshold", "0"))
    if l == "en":
        return f"Low stock on {name}: {stock} {unit} left (threshold {thresh} {unit})."
    if l == "mr":
        return f"{name} साठा कमी: {stock} {unit} शिल्लक (मर्यादा {thresh} {unit})."
    if l == "hinglish":
        return f"{name} ka stock kam hai: {stock} {unit} bacha (limit {thresh} {unit})."
    return f"{name} का स्टॉक कम है: {stock} {unit} बचा है (सीमा {thresh} {unit})।"
