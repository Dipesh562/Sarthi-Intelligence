from datetime import datetime, timezone
from app.extensions import db

class DraftBill(db.Model):
    __tablename__ = 'draft_bills'

    draft_bill_id = db.Column(db.String(64), primary_key=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    customer_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('customers.customer_id'), nullable=True)
    line_items_json = db.Column(db.Text, nullable=False)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False)
    total = db.Column(db.Numeric(12, 2), nullable=False)
    warnings_json = db.Column(db.Text, nullable=True)
    disambiguation_state = db.Column(db.Text, nullable=True)
    session_context = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    undo_logs = db.relationship('DraftBillUndoLog', backref='draft_bill', cascade="all, delete-orphan")

    def to_dict(self):
        import json
        from app.utils.decimal_math import to_money, to_qty

        raw_items = json.loads(self.line_items_json) if self.line_items_json else []
        line_items = []
        for item in raw_items:
            parsed = dict(item)
            if "quantity" in parsed and parsed["quantity"] is not None:
                parsed["quantity"] = to_qty(parsed["quantity"])
            if "unit_price" in parsed and parsed["unit_price"] is not None:
                parsed["unit_price"] = to_money(parsed["unit_price"])
            if "line_total" in parsed and parsed["line_total"] is not None:
                parsed["line_total"] = to_money(parsed["line_total"])
            line_items.append(parsed)

        raw_warnings = json.loads(self.warnings_json) if self.warnings_json else []
        warnings = []
        for w in raw_warnings:
            if isinstance(w, dict):
                pw = dict(w)
                for k in ("requested", "available"):
                    if k in pw and pw[k] is not None:
                        pw[k] = to_qty(pw[k])
                warnings.append(pw)
            else:
                warnings.append(w)

        return {
            "draft_bill_id": self.draft_bill_id,
            "store_id": self.store_id,
            "customer_id": self.customer_id,
            "line_items": line_items,
            "subtotal": to_money(self.subtotal),
            "total": to_money(self.total),
            "warnings": warnings,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class BillingIdempotency(db.Model):
    __tablename__ = 'billing_idempotency'

    id = db.Column(db.Integer, primary_key=True)
    cache_key = db.Column(db.String(128), unique=True, index=True, nullable=False)
    response_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
