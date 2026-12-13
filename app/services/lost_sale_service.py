from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, Optional

from app.extensions import db
from app.models import InventoryMovement, LostSale, Product, Transaction, VoiceSession
from app.services.product_matching import ProductMatchingEngine
from app.utils.decimal_math import to_money, to_qty


class LostSaleService:
    """
    "Nahi Tha" Lost-Sale Capture & Data Health Adoption Telemetry (Phase 2 / P2-3, P2-4).
    Strictly Decimal (R-1) and store-scoped (R-6).
    """

    @staticmethod
    def log_lost_sale(
        store_id: int,
        user_id: int,
        raw_spoken_name: str,
        requested_qty: Any = Decimal("1.000"),
        product_id: Optional[int] = None,
        source: str = "touch",
    ) -> Dict[str, Any]:
        qty_dec = to_qty(requested_qty, default=Decimal("0.000"))
        if qty_dec <= Decimal("0.000"):
            raise ValueError("INVALID_QUANTITY")

        raw_name = (raw_spoken_name or "").strip()[:255]
        matched_product: Optional[Product] = None

        if product_id is not None:
            try:
                pid_int = int(product_id)
            except (TypeError, ValueError) as err:
                raise ValueError("INVALID_PRODUCT_ID") from err
            matched_product = Product.query.filter_by(
                product_id=pid_int,
                store_id=store_id,
                is_active=True,
            ).first()
            if not matched_product:
                raise ValueError(f"PRODUCT_NOT_FOUND:{pid_int}")
            if not raw_name:
                raw_name = matched_product.name[:255]
        elif raw_name:
            match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=raw_name)
            if match.get("matched") and match.get("product"):
                matched_product = match["product"]
        else:
            raise ValueError("RAW_SPOKEN_NAME_REQUIRED")

        est_revenue = (
            to_money(qty_dec * to_money(matched_product.price))
            if matched_product is not None
            else Decimal("0.00")
        )
        src = (source or "touch").strip()[:20] or "touch"

        row = LostSale(
            store_id=store_id,
            product_id=matched_product.product_id if matched_product else None,
            raw_spoken_name=raw_name,
            requested_qty=qty_dec,
            estimated_lost_revenue=est_revenue,
            source=src,
            reported_by_user_id=user_id,
            created_at=datetime.now(timezone.utc),
        )
        db.session.add(row)
        db.session.commit()

        data = row.to_dict()
        data["lost_sale_id"] = row.id
        data["product_name"] = matched_product.name if matched_product else None
        return data

    @staticmethod
    def get_adoption_metrics(
        store_id: int,
        days: int = 7,
        as_of: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        window_days = max(1, min(int(days or 7), 90))
        now = as_of or datetime.now(timezone.utc)
        cutoff = now - timedelta(days=window_days)

        stock_in_moves = InventoryMovement.query.filter(
            InventoryMovement.store_id == store_id,
            InventoryMovement.movement_type == "STOCK_IN",
            InventoryMovement.created_at >= cutoff,
        ).all()
        lost_sales = LostSale.query.filter(
            LostSale.store_id == store_id,
            LostSale.created_at >= cutoff,
        ).all()
        voice_sessions_count = VoiceSession.query.filter(
            VoiceSession.store_id == store_id,
            VoiceSession.created_at >= cutoff,
        ).count()
        txn_count = Transaction.query.filter(
            Transaction.store_id == store_id,
            Transaction.created_at >= cutoff,
        ).count()

        stock_ins_cnt = len(stock_in_moves)
        lost_sales_cnt = len(lost_sales)

        voice_events = (
            sum(1 for m in stock_in_moves if (m.source or "").lower() == "voice")
            + sum(1 for ls in lost_sales if (ls.source or "").lower() == "voice")
            + voice_sessions_count
        )
        touch_events = (
            sum(1 for m in stock_in_moves if (m.source or "touch").lower() != "voice")
            + sum(1 for ls in lost_sales if (ls.source or "touch").lower() != "voice")
            + max(0, txn_count - voice_sessions_count)
        )
        total_events = voice_events + touch_events
        voice_pct = (
            ((Decimal(voice_events) / Decimal(total_events)) * Decimal("100")).quantize(Decimal("0.01"))
            if total_events > 0
            else Decimal("0.00")
        )

        days_dec = Decimal(window_days)
        return {
            "days": window_days,
            "stock_ins_7d": stock_ins_cnt,
            "lost_sales_7d": lost_sales_cnt,
            "daily_avg_stock_ins": (Decimal(stock_ins_cnt) / days_dec).quantize(Decimal("0.01")),
            "daily_avg_lost_sales": (Decimal(lost_sales_cnt) / days_dec).quantize(Decimal("0.01")),
            "voice_events": voice_events,
            "touch_events": touch_events,
            "voice_pct": voice_pct,
        }
