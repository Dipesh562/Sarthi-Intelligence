from datetime import datetime, timezone
from app.extensions import db

class PriceChangeLog(db.Model):
    __tablename__ = 'price_change_log'

    id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        primary_key=True,
        autoincrement=True
    )
    store_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        db.ForeignKey('stores.store_id'),
        nullable=False
    )
    product_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        db.ForeignKey('products.product_id'),
        nullable=False
    )
    old_price = db.Column(db.Numeric(12, 2), nullable=False)
    new_price = db.Column(db.Numeric(12, 2), nullable=False)
    change_type = db.Column(db.String(20), nullable=False, default='SELLING')
    cost_price_old = db.Column(db.Numeric(12, 2), nullable=True)
    cost_price_new = db.Column(db.Numeric(12, 2), nullable=True)
    changed_by_user_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        db.ForeignKey('users.user_id'),
        nullable=False
    )
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    __table_args__ = (
        db.Index('idx_price_change_store', 'store_id'),
        db.Index('idx_price_change_product', 'product_id'),
    )

    def to_dict(self):
        from app.utils.decimal_math import to_money
        return {
            "id": self.id,
            "store_id": self.store_id,
            "product_id": self.product_id,
            "change_type": self.change_type,
            "old_price": to_money(self.old_price),
            "new_price": to_money(self.new_price),
            "cost_price_old": to_money(self.cost_price_old) if self.cost_price_old is not None else None,
            "cost_price_new": to_money(self.cost_price_new) if self.cost_price_new is not None else None,
            "changed_by_user_id": self.changed_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
