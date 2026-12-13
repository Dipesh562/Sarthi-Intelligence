from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Optional
from sqlalchemy import func, case
from app.extensions import db
from app.models import KhataEntry, Customer
from app.utils.decimal_math import money_str, to_money


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class KhataEngine:
    @staticmethod
    def get_customer_balance(customer_id: int) -> Decimal:
        """
        Derive customer balance from ledger history (PRD §14, DATABASE_SCHEMA.md §5).
        Balance = SUM(credit) - SUM(payment)
        Never read from a stored column!
        """
        result = db.session.query(
            func.coalesce(func.sum(case((KhataEntry.type == 'credit', KhataEntry.amount), else_=0)), 0) -
            func.coalesce(func.sum(case((KhataEntry.type == 'payment', KhataEntry.amount), else_=0)), 0)
        ).filter(KhataEntry.customer_id == customer_id).scalar()

        return Decimal(str(result or 0))

    @staticmethod
    def add_credit_entry(customer_id: int, store_id: int, user_id: int, amount: Decimal, txn_id: int = None) -> KhataEntry:
        entry = KhataEntry(
            customer_id=customer_id,
            store_id=store_id,
            txn_id=txn_id,
            amount=amount,
            type='credit',
            recorded_by_user_id=user_id
        )
        db.session.add(entry)
        return entry

    @staticmethod
    def add_payment_entry(customer_id: int, store_id: int, user_id: int, amount: Decimal) -> KhataEntry:
        entry = KhataEntry(
            customer_id=customer_id,
            store_id=store_id,
            amount=amount,
            type='payment',
            recorded_by_user_id=user_id
        )
        db.session.add(entry)
        return entry

    @staticmethod
    def get_customer_credit_summary(
        store_id: int,
        customer_id: int,
        as_of: Optional[datetime] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        FIFO Khata credit-risk summary scoped strictly to (store_id, customer_id) in pure Decimal.
        Computes current balance, oldest unpaid debit age in days, and integer average repayment cycle.
        """
        customer = Customer.query.filter_by(customer_id=customer_id, store_id=store_id).first()
        if not customer:
            return None

        now_utc = _ensure_utc(as_of) if as_of else datetime.now(timezone.utc)
        entries = (
            KhataEntry.query.filter_by(store_id=store_id, customer_id=customer_id)
            .order_by(KhataEntry.created_at.asc(), KhataEntry.entry_id.asc())
            .all()
        )

        credits = []
        payments = []
        total_credit = Decimal("0.00")
        total_payment = Decimal("0.00")

        for e in entries:
            amt = to_money(e.amount)
            ts = _ensure_utc(e.created_at) if e.created_at else now_utc
            if e.type == "credit":
                credits.append({"amount": amt, "created_at": ts})
                total_credit = to_money(total_credit + amt)
            elif e.type == "payment":
                payments.append({"amount": amt, "created_at": ts})
                total_payment = to_money(total_payment + amt)

        balance = to_money(total_credit - total_payment)

        # FIFO match payments against chronological credits for unpaid aging & repayment cycle
        repayment_cycles = []
        pay_idx = 0
        pay_left = payments[0]["amount"] if payments else Decimal("0.00")
        oldest_unpaid_at: Optional[datetime] = None

        for cr in credits:
            cr_rem = cr["amount"]
            last_pay_ts: Optional[datetime] = None
            while cr_rem > Decimal("0.00") and pay_idx < len(payments):
                if pay_left <= Decimal("0.00"):
                    pay_idx += 1
                    if pay_idx < len(payments):
                        pay_left = payments[pay_idx]["amount"]
                    continue
                applied = cr_rem if pay_left >= cr_rem else pay_left
                cr_rem = to_money(cr_rem - applied)
                pay_left = to_money(pay_left - applied)
                last_pay_ts = payments[pay_idx]["created_at"]

            if cr_rem > Decimal("0.00") and oldest_unpaid_at is None:
                oldest_unpaid_at = cr["created_at"]
            elif cr_rem <= Decimal("0.00") and last_pay_ts is not None:
                delta_days = max(0, (last_pay_ts - cr["created_at"]).days)
                repayment_cycles.append(delta_days)

        oldest_unpaid_days = 0
        if balance > Decimal("0.00") and oldest_unpaid_at is not None:
            oldest_unpaid_days = max(0, (now_utc - oldest_unpaid_at).days)

        avg_repayment_days: Optional[int] = (
            int(sum(repayment_cycles) // len(repayment_cycles)) if repayment_cycles else None
        )

        risk_level = "LOW"
        if balance > Decimal("500.00") and oldest_unpaid_days > 14:
            risk_level = "HIGH" if (oldest_unpaid_days > 30 or balance > Decimal("2000.00")) else "MEDIUM"

        return {
            "customer_id": customer_id,
            "customer_name": customer.name,
            "balance": balance,
            "oldest_unpaid_days": oldest_unpaid_days,
            "avg_repayment_days": avg_repayment_days,
            "risk_level": risk_level,
        }

    @staticmethod
    def get_customer_credit_warning(
        store_id: int,
        customer_id: int,
        as_of: Optional[datetime] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Returns structured credit_warning ONLY when outstanding balance > INR 500.00
        and oldest unpaid FIFO credit > 14 days; otherwise returns None.
        """
        summary = KhataEngine.get_customer_credit_summary(store_id, customer_id, as_of=as_of)
        if not summary:
            return None

        if summary["balance"] > Decimal("500.00") and summary["oldest_unpaid_days"] > 14:
            return {
                "customer_id": customer_id,
                "customer_name": summary["customer_name"],
                "balance": summary["balance"],
                "oldest_unpaid_days": summary["oldest_unpaid_days"],
                "avg_repayment_days": summary["avg_repayment_days"],
                "risk_level": summary["risk_level"],
                "message": (
                    f"{summary['customer_name']} has ₹{money_str(summary['balance'])} "
                    f"pending for {summary['oldest_unpaid_days']} days."
                ),
            }
        return None
