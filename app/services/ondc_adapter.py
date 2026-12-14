from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from config import Config
from app.models import PurchaseOrder
from app.utils.decimal_math import money_str, to_money, to_qty


class ONDCAdapterStub:
    """
    Offline Beckn Protocol v1.2 draft adapter stub (R-8 / Parking Lot).
    Validates schema locally and NEVER performs outbound ONDC network calls.
    """

    BECKN_VERSION = "1.2.0"

    @staticmethod
    def build_beckn_select_payload(po: PurchaseOrder) -> Dict[str, Any]:
        if not getattr(Config, "ENABLE_ONDC_STUB", True):
            raise RuntimeError("ONDC stub is disabled.")

        seller_id = po.supplier.ondc_seller_id if po.supplier and po.supplier.ondc_seller_id else "unassigned-seller"
        beckn_items = []
        for it in po.items:
            beckn_items.append(
                {
                    "id": str(it.product_id),
                    "descriptor": {"name": it.product.name if it.product else f"SKU-{it.product_id}"},
                    "quantity": {"count": str(to_qty(it.ordered_qty))},
                    "price": {"currency": "INR", "value": money_str(to_money(it.quoted_unit_cost))},
                }
            )

        return {
            "mode": "OFFLINE_STUB_ONLY",
            "context": {
                "domain": "ONDC:RET10",
                "action": "select",
                "core_version": ONDCAdapterStub.BECKN_VERSION,
                "transaction_id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{po.store_id}:{po.po_number}")),
                "message_id": str(uuid.uuid4()),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
            "message": {
                "order": {
                    "provider": {"id": seller_id},
                    "items": beckn_items,
                    "quote": {"price": {"currency": "INR", "value": money_str(to_money(po.total_estimated_inr))}},
                }
            },
        }
