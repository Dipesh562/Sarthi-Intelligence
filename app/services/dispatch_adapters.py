from __future__ import annotations

import re
from decimal import Decimal
from typing import Dict
from urllib.parse import quote

from app.models import PurchaseOrder, Store
from app.utils.decimal_math import money_str, to_money, to_qty


def _normalize_whatsapp_digits(phone: str | None) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10:
        return f"91{digits}"
    return digits


class WhatsAppDeepLinkAdapter:
    """
    Zero-cost WhatsApp dispatch adapter (X7 / R-2):
    Builds a localized Purchase Order summary and https://wa.me/<digits>?text=... URL
    so the authenticated OWNER reviews and taps Send from their own phone.
    """

    @staticmethod
    def build_po_dispatch_payload(po: PurchaseOrder, *, lang: str = "hi") -> Dict[str, str]:
        store = Store.query.get(po.store_id)
        store_name = store.name if store else f"Store #{po.store_id}"
        sup_name = po.supplier.name if po.supplier else "Supplier"
        phone_digits = _normalize_whatsapp_digits(po.supplier.phone_whatsapp if po.supplier else None)

        l = (lang or "hi").strip().lower()
        lines = []
        for idx, it in enumerate(po.items, start=1):
            pname = it.product.name if it.product else f"Item #{it.product_id}"
            unit = it.product.unit if it.product else "unit"
            qty_s = str(to_qty(it.ordered_qty).normalize())
            rate_s = money_str(to_money(it.quoted_unit_cost))
            tot_s = money_str(to_money(it.line_total_inr))
            lines.append(f"{idx}. {pname} - {qty_s} {unit} @ ₹{rate_s} = ₹{tot_s}")

        items_block = "\n".join(lines)
        total_s = money_str(to_money(po.total_estimated_inr))

        if l.startswith("mr"):
            header = f"नमस्कार {sup_name} जी, *{store_name}* कडून नवीन ऑर्डर ({po.po_number}):"
            footer = f"अंदाजित एकूण रक्कम: ₹{total_s}\nकृपया कन्फर्म करा."
        elif l.startswith("en"):
            header = f"Hello {sup_name}, Purchase Order *{po.po_number}* from *{store_name}*:"
            footer = f"Estimated Total: INR {total_s}\nPlease confirm availability & delivery."
        else:
            header = f"नमस्ते {sup_name} जी, *{store_name}* की तरफ से ऑर्डर ({po.po_number}):"
            footer = f"अनुमानित कुल राशि: ₹{total_s}\nकृपया कन्फर्म करें।"

        message_text = f"{header}\n\n{items_block}\n\n{footer}"
        encoded = quote(message_text, safe="")
        wa_url = f"https://wa.me/{phone_digits}?text={encoded}" if phone_digits else f"https://wa.me/?text={encoded}"
        return {
            "po_id": po.id,
            "po_number": po.po_number,
            "phone_digits": phone_digits,
            "language": "mr" if l.startswith("mr") else ("en" if l.startswith("en") else "hi"),
            "formatted_text": message_text,
            "wa_me_url": wa_url,
        }
