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
            "old_price": to_money(self.old_price),
            "new_price": to_money(self.new_price),
            "changed_by_user_id": self.changed_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
