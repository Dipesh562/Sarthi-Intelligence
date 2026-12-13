from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from app.services.chat_fast_matcher import match_local_fast_intent
from app.services.normalizer import (
    UNIT_ALIASES,
    extract_qty_and_unit,
    normalize_devanagari_digits,
    normalize_multilingual,
)
from app.utils.decimal_math import to_money, to_qty


# Action / query Devanagari terms mapped to clean search/intent keywords
_DEVANAGARI_INTENT_MAP: Dict[str, str] = {
    "पक्का": "pakka",
    "करा": "karo",
    "करो": "karo",
    "हटा": "hatao",
    "हटाओ": "hatao",
    "पिछला": "last",
    "आइटम": "item",
    "बिल": "bill",
    "जमा": "jama",
    "उधार": "udhaar",
    "उधारी": "udhaar",
    "खाता": "khata",
    "खाते": "khata",
    "बाकी": "baaki",
    "बैलेंस": "balance",
    "बताओ": "batao",
    "कितना": "kitna",
    "किती": "kiti",
    "कितने": "kitne",
    "रुपये": "rupaye",
    "रुपए": "rupaye",
    "आया": "aaya",
    "आयी": "aaya",
    "आली": "aaya",
    "आले": "aaya",
    "रेट": "rate",
    "खरेदी": "kharedi",
    "दर": "rate",
    "मांगा": "maanga",
    "मागितला": "maanga",
    "नहीं": "nahi",
    "नव्हता": "nahi",
    "था": "tha",
    "पण": "par",
    "स्टॉक": "stock",
    "शिल्लक": "stock",
    "बचा": "bacha",
    "बिक्री": "sale",
    "विक्री": "sale",
    "कमाई": "sale",
    "एकूण": "total",
    "कुल": "total",
    "आजची": "aaj ki",
    "आज": "aaj",
    "ग्राहक": "customer",
    "गिऱ्हाइकाने": "customer ne",
    "कोणाची": "kiska",
    "सर्वात": "sabse",
    "जास्त": "zyada",
    "आणि": "aur",
    "ने": "ne",
    "का": "ka",
    "की": "ki",
    "के": "ke",
    "चे": "ka",
    "से": "se",
    "में": "me",
    "मे": "me",
    "ने": "ne",
    "किए": "kiye",
    "दिले": "dile",
    "केले": "kele",
    "बनाओ": "banao",
    "दो": "do",
    "है": "hai",
    "आहे": "hai",
    "झाली": "hui",
    "हुई": "hui",
    "हुए": "hue",
    "रमेश": "ramesh",
    "सुरेश": "suresh",
    "महेश": "mahesh",
    "संजय": "sanjay",
    "अमित": "amit",
    "राहुल": "rahul",
}

_NOISE_WORDS = frozenset({
    "ke", "ko", "me", "pe", "ka", "ki", "hai", "aur", "and",
    "do", "de", "bhi", "ek", "ne", "se", "karo", "kara", "kijiye",
    "rupaye", "rupees", "rs", "inr", "likho", "daal", "dalna",
    "bhaiya", "ji", "please", "add", "to", "for", "create", "bill", "credit",
})

_UNIT_TOKENS = "|".join(
    sorted((re.escape(k) for k in UNIT_ALIASES.keys() if k.isascii()), key=len, reverse=True)
)


_DEVANAGARI_INTENT_MAP.update({
    "खात्यात": "khate",
    "उधारीवर": "udhaar",
    "टाक": "likho",
    "लिहा": "likho",
    "लिखा": "likho",
    "भैया": "bhaiya",
    "संतोष": "santosh",
    "प्रिया": "priya",
})

def _normalize_intent_text(utterance: str) -> str:
    """Normalizes Devanagari digits/intent cues + multilingual SKU/unit words cleanly."""
    if not utterance:
        return ""
    text = normalize_devanagari_digits(utterance.strip())
    # Handle attached Marathi suffixes like "महेशने", "महेशच्या", "संतोषच्या"
    text = re.sub(r"([\u0900-\u097F]+)च्या\b", r"\1 ke", text)
    text = re.sub(r"([\u0900-\u097F]+)ने\b", r"\1 ne", text)
    text = re.sub(r"([\u0900-\u097F]+)चे\b", r"\1 ka", text)

    tokens = []
    for tok in re.split(r"(\s+|[,?।!]+)", text):
        if not tok or re.match(r"^[\s,?।!]+$", tok):
            if tok and "," in tok:
                tokens.append(",")
            elif tok and not tok.isspace():
                continue
            else:
                tokens.append(" ")
            continue
        clean_tok = tok.strip("।.,!?\"'")
        if clean_tok in _DEVANAGARI_INTENT_MAP:
            tokens.append(_DEVANAGARI_INTENT_MAP[clean_tok])
        else:
            tokens.append(tok)

    merged = "".join(tokens)
    norm = normalize_multilingual(merged)
    return re.sub(r"\s+", " ", norm).strip()


def _parse_decimal_safe(val: str, default: Decimal = Decimal("1")) -> Decimal:
    try:
        d = Decimal(str(val))
        return d if d > Decimal("0") else default
    except (InvalidOperation, ValueError):
        return default


def _split_item_chunks(text: str) -> List[str]:
    """Splits multi-item text cleanly without breaking decimal numbers like 0.25."""
    return [
        c.strip()
        for c in re.split(r",|\baur\b|\band\b|\bani\b|(?<!\.)(?=\b\d+(?:\.\d+)?\b)", text)
        if c and c.strip()
    ]


def _extract_items_decimal(text: str, raw_fallback: str) -> List[Dict[str, Any]]:
    """Extracts structured items with pure Decimal quantities."""
    items: List[Dict[str, Any]] = []
    for chunk in _split_item_chunks(text):
        parsed = extract_qty_and_unit(chunk)
        raw_item = re.sub(
            r"\b(ke|ko|me|pe|ka|ki|hai|aur|and|ani|do|de|bhi|likho|chahiye|dena|bhaiya|ji|please)\b",
            " ",
            parsed.get("item_text") or "",
            flags=re.IGNORECASE,
        )
        raw_item = re.sub(r"\s+", " ", raw_item).strip()
        qty = parsed.get("quantity")
        if not isinstance(qty, Decimal):
            qty = to_qty(qty if qty is not None else Decimal("1"))
        unit = parsed.get("unit") or "pc"

        if raw_item and raw_item.lower() not in _NOISE_WORDS and (len(raw_item) > 1 or raw_item.isalnum()):
            items.append(
                {
                    "raw_text": raw_item,
                    "quantity": qty,
                    "unit": unit,
                    "is_reference": raw_item.lower() in {"more", "aur", "add more", "do more", "2 more", "aur do"},
                }
            )

    if not items and raw_fallback.strip():
        clean = re.sub(r"\s+", " ", raw_fallback.strip())
        if clean and clean.lower() not in _NOISE_WORDS:
            items.append({"raw_text": clean, "quantity": Decimal("1"), "unit": "pc", "is_reference": False})
    return items


class LocalIntentParser:
    """
    Tier-3 deterministic multilingual intent & entity parser (zero LLM dependency).
    Covers counter billing (with udhaar/credit attribution), cart control,
    Khata payment & balance queries, stock checks, Maal Aaya (stock-in),
    Nahi Tha (lost-sale), and business queries using pure Decimal quantities.
    """

    @staticmethod
    def parse(utterance: str, session: Any = None) -> Dict[str, Any]:
        if not utterance or not utterance.strip():
            return {
                "intent": "create_bill",
                "items": [],
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.0"),
                "needs_clarification": True,
                "tool_calls": [],
                "match_tier": "tier3_local",
            }

        norm_text = _normalize_intent_text(utterance)
        t_lower = norm_text.lower()

        # ── 1. Fast chat matcher delegation for explicit fast commands ──
        fast_tools, fast_reply = match_local_fast_intent(norm_text, session=session)
        if fast_tools is not None:
            if len(fast_tools) > 0:
                tool_name = fast_tools[0]["tool"]
                params = fast_tools[0].get("params") or {}
                if tool_name in {
                    "tool_confirm_bill",
                    "tool_remove_last_item",
                    "tool_remove_cart_item",
                    "tool_clear_cart",
                    "tool_undo_last_cart_edit",
                    "tool_cart_summary",
                    "tool_last_bill",
                }:
                    return {
                        "intent": "cart_control",
                        "items": [],
                        "customer_name": None,
                        "payment_status": "paid",
                        "amount": None,
                        "rate": None,
                        "confidence": Decimal("0.90"),
                        "needs_clarification": False,
                        "tool_calls": fast_tools,
                        "match_tier": "tier3_fast",
                    }
                if tool_name == "tool_stock_query":
                    pname = params.get("product_name", "")
                    items = [{"raw_text": pname, "quantity": Decimal("1"), "unit": "pc", "is_reference": False}] if pname else []
                    return {
                        "intent": "check_stock",
                        "items": items,
                        "customer_name": None,
                        "payment_status": "paid",
                        "amount": None,
                        "rate": None,
                        "confidence": Decimal("0.88"),
                        "needs_clarification": False,
                        "tool_calls": fast_tools,
                        "match_tier": "tier3_fast",
                    }
                if tool_name in {
                    "tool_sales_query",
                    "tool_top_products",
                    "tool_low_stock_query",
                    "tool_list_udhaar_customers",
                    "tool_khata_balance",
                }:
                    return {
                        "intent": "business_query",
                        "items": [],
                        "customer_name": params.get("customer_name"),
                        "payment_status": "paid",
                        "amount": None,
                        "rate": None,
                        "confidence": Decimal("0.88"),
                        "needs_clarification": False,
                        "tool_calls": fast_tools,
                        "match_tier": "tier3_fast",
                    }
            elif fast_reply:
                return {
                    "intent": "business_query",
                    "items": [],
                    "customer_name": None,
                    "payment_status": "paid",
                    "amount": None,
                    "rate": None,
                    "confidence": Decimal("0.90"),
                    "needs_clarification": False,
                    "tool_calls": [],
                    "reply_text": fast_reply,
                    "match_tier": "tier3_fast",
                }

        # ── 2. Cart control (Hindi/Marathi/Hinglish confirmations & removals) ──
        if re.search(r"\b(bill\s+pakka\s+karo|confirm\s+bill|pakka\s+karo|bill\s+confirm|bill\s+banao|checkout|save\s+bill)\b", t_lower):
            return {
                "intent": "cart_control",
                "items": [],
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.88"),
                "needs_clarification": False,
                "tool_calls": [{"tool": "tool_confirm_bill", "params": {}}],
                "match_tier": "tier3_local",
            }
        if re.search(r"\b(last\s+item\s+hatao|pichla\s+item\s+hatao|remove\s+last\s+item)\b", t_lower):
            return {
                "intent": "cart_control",
                "items": [],
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.88"),
                "needs_clarification": False,
                "tool_calls": [{"tool": "tool_remove_last_item", "params": {}}],
                "match_tier": "tier3_local",
            }
        m_remove = re.search(
            r"^(?:bill\s+se\s+|cart\s+se\s+)?(?:(\d+(?:\.\d+)?)\s+(?:" + _UNIT_TOKENS + r"\s+)?)?([a-z0-9\s]+?)\s+(?:hatao|hata\s+do|nikalo|remove\s+karo)$",
            t_lower,
        )
        if m_remove:
            qty = _parse_decimal_safe(m_remove.group(1), Decimal("1")) if m_remove.group(1) else None
            target = (m_remove.group(2) or "").strip()
            params = {"target": target}
            if qty is not None:
                params["quantity"] = qty
            return {
                "intent": "cart_control",
                "items": [],
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.85"),
                "needs_clarification": False,
                "tool_calls": [{"tool": "tool_remove_cart_item", "params": params}],
                "match_tier": "tier3_local",
            }

        # ── 3. Lost sale ("Nahi Tha") ──
        if re.search(r"\b(nahi\s+tha|out\s+of\s+stock|lost\s+sale|stock\s+me\s+nahi|par\s+nahi|nahi\s+hai\s+stock)\b", t_lower) or (
            "maanga" in t_lower and "nahi" in t_lower
        ):
            item_text = re.sub(
                r"\b(customer\s+ne|lost\s+sale|maanga|par|tha|nahi|out\s+of\s+stock|stock\s+me|hai)\b",
                " ",
                t_lower,
            )
            item_text = re.sub(r"\s+", " ", item_text).strip(" ,.")
            parsed_ls = extract_qty_and_unit(item_text)
            ls_raw = re.sub(r"\b(ke|ko|me|pe|ka|ki|hai|do|de|bhi)\b", " ", parsed_ls.get("item_text") or item_text).strip()
            ls_raw = re.sub(r"\s+", " ", ls_raw)
            items = [{"raw_text": ls_raw or item_text, "quantity": parsed_ls.get("quantity", Decimal("1")), "unit": parsed_ls.get("unit", "pc"), "is_reference": False}] if (ls_raw or item_text) else []
            return {
                "intent": "nahi_tha",
                "items": items,
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.85"),
                "needs_clarification": False,
                "tool_calls": [],
                "match_tier": "tier3_local",
            }

        # ── 4. Stock-in ("Maal Aaya") ──
        if re.search(r"\b(aaya|kharedi|received)\b", t_lower) and re.search(r"\b(rate|at)\b|\d+", t_lower):
            rate_val: Optional[Decimal] = None
            m_rate = re.search(r"\b(?:kharedi\s+rate|rate|at)\s+(\d+(?:\.\d+)?)\b", t_lower)
            if m_rate:
                rate_val = to_money(m_rate.group(1))
                item_text = t_lower[: m_rate.start()].strip()
            else:
                item_text = t_lower
            item_text = re.sub(r"\b(received|maal|aaya|kharedi|rate|rupaye)\b", " ", item_text)
            item_text = re.sub(r"\s+", " ", item_text).strip()
            items = _extract_items_decimal(item_text, item_text)
            return {
                "intent": "maal_aaya",
                "items": items,
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": rate_val,
                "confidence": Decimal("0.85"),
                "needs_clarification": False,
                "tool_calls": [],
                "match_tier": "tier3_local",
            }

        # ── 5. Khata payment receipt ("Rahul ne 500 jama kiye", "Priya paid 200") ──
        has_payment_verb = bool(
            re.search(r"\b(jama|chukaya|chukaye|dile|diye|diya|paid|payment|received\s+from|vasool|wapas)\b", t_lower)
        )
        if has_payment_verb:
            m_from = re.search(r"(?:record\s+)?(\d+(?:\.\d+)?)\s*(?:payment|rupaye)?\s*(?:from|se)\s+([a-z]+)", t_lower)
            m_subj = re.search(r"\b([a-z]+)\s+(?:ne|paid)\b.*?(\d+(?:\.\d+)?)", t_lower)
            m_rev = re.search(r"\b([a-z]+)\s+se\s+(\d+(?:\.\d+)?)\b", t_lower)
            cust_name = None
            amount_dec: Optional[Decimal] = None
            if m_from:
                amount_dec = to_money(m_from.group(1))
                cust_name = m_from.group(2).capitalize()
            elif m_subj:
                cust_name = m_subj.group(1).capitalize()
                amount_dec = to_money(m_subj.group(2))
            elif m_rev:
                cust_name = m_rev.group(1).capitalize()
                amount_dec = to_money(m_rev.group(2))
            if amount_dec is not None:
                return {
                    "intent": "record_payment",
                    "items": [],
                    "customer_name": cust_name,
                    "payment_status": "paid",
                    "amount": amount_dec,
                    "rate": None,
                    "confidence": Decimal("0.87"),
                    "needs_clarification": cust_name is None,
                    "tool_calls": (
                        [{"tool": "tool_khata_payment", "params": {"customer_name": cust_name, "amount": amount_dec}}]
                        if cust_name
                        else []
                    ),
                    "match_tier": "tier3_local",
                }

        # ── 6. Business query (Khata balance / total sales / udhaar list) ──
        if re.search(r"\b(sabse\s+zyada\s+udhaar|kiska\s+udhaar|udhaar\s+list)\b", t_lower) or (
            "udhaar" in t_lower and "kiska" in t_lower
        ):
            return {
                "intent": "business_query",
                "items": [],
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.85"),
                "needs_clarification": False,
                "tool_calls": [{"tool": "tool_list_udhaar_customers", "params": {"operation": "max", "limit": 1}}],
                "match_tier": "tier3_local",
            }
        if re.search(r"\b(sale|bikri|galla|bill\s+kitne)\b", t_lower) and re.search(r"\b(aaj|kal|total|kitni|kitne|today|yesterday)\b", t_lower):
            return {
                "intent": "business_query",
                "items": [],
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.85"),
                "needs_clarification": False,
                "tool_calls": [{"tool": "tool_sales_query", "params": {"date_range": "yesterday" if "kal" in t_lower or "yesterday" in t_lower else "today"}}],
                "match_tier": "tier3_local",
            }
        # Credit/Khata balance query ONLY when no SKU quantity+unit+likho billing phrase exists
        has_billing_unit = bool(re.search(rf"\b\d+(?:\.\d+)?\s*(?:{_UNIT_TOKENS})\b", t_lower))
        if (
            not has_billing_unit
            and "likho" not in t_lower
            and re.search(r"\b(udhaar|khata|credit|balance|baaki)\b", t_lower)
            and re.search(r"\b(kitna|kiti|balance|batao|check|hai|baaki|of)\b", t_lower)
        ):
            m_cname = re.search(r"\b([a-z]+)\s+(?:ka|ki|ke)\s+(?:kitna\s+)?(?:udhaar|khata|balance|credit|baaki)\b", t_lower) or re.search(
                r"\b(?:balance|udhaar|khata)\s+of\s+([a-z]+)\b", t_lower
            )
            cname = m_cname.group(1).capitalize() if m_cname and m_cname.group(1) not in {"kiska", "customer", "total"} else None
            return {
                "intent": "business_query",
                "items": [],
                "customer_name": cname,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.84"),
                "needs_clarification": False,
                "tool_calls": (
                    [{"tool": "tool_khata_balance", "params": {"customer_name": cname}}]
                    if cname
                    else [{"tool": "tool_list_udhaar_customers", "params": {}}]
                ),
                "match_tier": "tier3_local",
            }

        # ── 7. Stock check ("maggi ka stock kitna bacha hai", "check stock of tata salt") ──
        if re.search(r"\b(stock|kitna\s+bacha|kitna\s+hai|kiti\s+stock|check\s+stock)\b", t_lower):
            prod_text = re.sub(
                r"\b(check\s+stock\s+of|check\s+stock|ka|ki|ke|stock|kitna|kiti|bacha|hai|available|of)\b",
                " ",
                t_lower,
            )
            prod_text = re.sub(r"\s+", " ", prod_text).strip()
            items = [{"raw_text": prod_text, "quantity": Decimal("1"), "unit": "pc", "is_reference": False}] if prod_text else []
            return {
                "intent": "check_stock",
                "items": items,
                "customer_name": None,
                "payment_status": "paid",
                "amount": None,
                "rate": None,
                "confidence": Decimal("0.86"),
                "needs_clarification": False,
                "tool_calls": (
                    [{"tool": "tool_stock_query", "params": {"product_name": prod_text}}]
                    if prod_text
                    else [{"tool": "tool_low_stock_query", "params": {}}]
                ),
                "match_tier": "tier3_local",
            }

        # ── 8. Create bill (default counter operation) ──
        payment_status = "udhaar" if re.search(r"\b(udhaar|khata|khate|credit)\b", t_lower) else "paid"
        customer_name = None
        working_text = norm_text

        # Handle English prefixes: "create credit bill for Priya ...", "add 2 ... to Rahul khata"
        m_en_cust = re.search(r"\b(?:create\s+(?:credit\s+)?bill\s+for|bill\s+for)\s+([a-zA-Z]+)\b", working_text, re.IGNORECASE)
        if m_en_cust:
            customer_name = m_en_cust.group(1).capitalize()
            working_text = re.sub(
                r"\b(?:create\s+(?:credit\s+)?bill\s+for|bill\s+for)\s+[a-zA-Z]+\b",
                " ",
                working_text,
                flags=re.IGNORECASE,
            )
        m_to_khata = re.search(r"\bto\s+([a-zA-Z]+)\s+(?:khata|khate|account)\b", working_text, re.IGNORECASE)
        if m_to_khata:
            customer_name = customer_name or m_to_khata.group(1).capitalize()
            working_text = re.sub(r"\bto\s+[a-zA-Z]+\s+(?:khata|khate|account)\b", " ", working_text, flags=re.IGNORECASE)

        cust_match = re.search(r"\b([a-zA-Z]+)\s+(?:ke\s+khate|ke\s+khata|ke\s+udhaar|ko|ka)(?:\s+(?:me|pe))?\b", working_text, re.IGNORECASE)
        if cust_match and cust_match.group(1).lower() not in {"kilo", "gram", "litre", "liter", "packet"}:
            customer_name = customer_name or cust_match.group(1).capitalize()
            working_text = re.sub(
                r"\b[a-zA-Z]+\s+(?:ke\s+khate|ke\s+khata|ke\s+udhaar|ko|ka)(?:\s+(?:me|pe))?\b",
                " ",
                working_text,
                flags=re.IGNORECASE,
            )

        working_text = re.sub(r"\b(udhaar|khata|khate|credit|paid|online|cash|likho|create|bill|add)\b", " ", working_text, flags=re.IGNORECASE)
        working_text = re.sub(r"\s+", " ", working_text).strip()

        items = _extract_items_decimal(working_text, utterance)
        return {
            "intent": "create_bill",
            "items": items,
            "customer_name": customer_name,
            "payment_status": payment_status,
            "amount": None,
            "rate": None,
            "confidence": Decimal("0.82") if items else Decimal("0.60"),
            "needs_clarification": False,
            "tool_calls": [],
            "match_tier": "tier3_local",
        }
