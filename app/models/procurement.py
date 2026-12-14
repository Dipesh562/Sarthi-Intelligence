from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from app.extensions import db
from app.utils.decimal_math import to_money, to_qty


class Supplier(db.Model):
    __tablename__ = 'suppliers'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    name = db.Column(db.String(255), nullable=False)
    phone_whatsapp = db.Column(db.String(32), nullable=True)
    ondc_seller_id = db.Column(db.String(128), nullable=True)
    default_lead_time_days = db.Column(db.Integer, nullable=False, default=2)
    min_order_value_inr = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    delivery_fee_inr = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    on_time_delivery_rate = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("85.00"))
    fulfillment_rate = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("90.00"))
    price_stability_score = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("90.00"))
    composite_reliability_score = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("88.00"))
    total_orders_completed = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    products = db.relationship('SupplierProduct', backref='supplier', cascade='all, delete-orphan')

    __table_args__ = (
        db.Index('ix_suppliers_store_active', 'store_id', 'is_active'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "name": self.name,
            "phone_whatsapp": self.phone_whatsapp,
            "ondc_seller_id": self.ondc_seller_id,
            "default_lead_time_days": self.default_lead_time_days,
            "min_order_value_inr": to_money(self.min_order_value_inr),
            "delivery_fee_inr": to_money(self.delivery_fee_inr),
            "on_time_delivery_rate": to_money(self.on_time_delivery_rate),
            "fulfillment_rate": to_money(self.fulfillment_rate),
            "price_stability_score": to_money(self.price_stability_score),
            "composite_reliability_score": to_money(self.composite_reliability_score),
            "total_orders_completed": self.total_orders_completed,
            "is_active": bool(self.is_active),
        }


class SupplierProduct(db.Model):
    __tablename__ = 'supplier_products'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    supplier_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('suppliers.id'), nullable=False)
    product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('products.product_id'), nullable=False)
    quoted_unit_cost = db.Column(db.Numeric(12, 2), nullable=False)
    moq_qty = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("1.000"))
    pack_size_multiple = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("1.000"))
    lead_time_days = db.Column(db.Integer, nullable=False, default=2)
    last_purchased_at = db.Column(db.DateTime(timezone=True), nullable=True)

    product = db.relationship('Product', foreign_keys=[product_id])

    __table_args__ = (
        db.UniqueConstraint('store_id', 'supplier_id', 'product_id', name='uq_supplier_product'),
        db.Index('ix_supplier_products_lookup', 'store_id', 'product_id'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "supplier_id": self.supplier_id,
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else None,
            "quoted_unit_cost": to_money(self.quoted_unit_cost),
            "moq_qty": to_qty(self.moq_qty),
            "pack_size_multiple": to_qty(self.pack_size_multiple),
            "lead_time_days": self.lead_time_days,
            "last_purchased_at": self.last_purchased_at.isoformat() if self.last_purchased_at else None,
        }


class PurchaseOrder(db.Model):
    __tablename__ = 'purchase_orders'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    supplier_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('suppliers.id'), nullable=True)
    po_number = db.Column(db.String(64), nullable=False)
    status = db.Column(db.String(32), nullable=False, default='DRAFT')
    budget_cap_inr = db.Column(db.Numeric(12, 2), nullable=True)
    total_estimated_inr = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    delivery_fee_inr = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_received_inr = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    notes = db.Column(db.Text, nullable=True)
    created_by_user_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('users.user_id'), nullable=True)
    approved_by_user_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('users.user_id'), nullable=True)
    approved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    dispatched_at = db.Column(db.DateTime(timezone=True), nullable=True)
    received_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    supplier = db.relationship('Supplier', foreign_keys=[supplier_id])
    items = db.relationship('PurchaseOrderItem', backref='purchase_order', cascade='all, delete-orphan')

    __table_args__ = (
        db.UniqueConstraint('store_id', 'po_number', name='uq_po_store_number'),
        db.Index('ix_po_store_status_created', 'store_id', 'status', 'created_at'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier.name if self.supplier else "Unassigned Supplier",
            "supplier_phone_whatsapp": self.supplier.phone_whatsapp if self.supplier else None,
            "po_number": self.po_number,
            "status": self.status,
            "budget_cap_inr": to_money(self.budget_cap_inr) if self.budget_cap_inr is not None else None,
            "total_estimated_inr": to_money(self.total_estimated_inr),
            "delivery_fee_inr": to_money(self.delivery_fee_inr),
            "total_received_inr": to_money(self.total_received_inr),
            "notes": self.notes,
            "approved_by_user_id": self.approved_by_user_id,
            "approved_at": self.approved_at.isoformat() if self.approved_at else None,
            "dispatched_at": self.dispatched_at.isoformat() if self.dispatched_at else None,
            "received_at": self.received_at.isoformat() if self.received_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "items": [it.to_dict() for it in self.items],
        }


class PurchaseOrderItem(db.Model):
    __tablename__ = 'purchase_order_items'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    po_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('purchase_orders.id'), nullable=False)
    product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('products.product_id'), nullable=False)
    ordered_qty = db.Column(db.Numeric(12, 3), nullable=False)
    received_qty = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    quoted_unit_cost = db.Column(db.Numeric(12, 2), nullable=False)
    actual_unit_cost = db.Column(db.Numeric(12, 2), nullable=True)
    line_total_inr = db.Column(db.Numeric(12, 2), nullable=False)
    reason_text = db.Column(db.Text, nullable=True)

    product = db.relationship('Product', foreign_keys=[product_id])

    __table_args__ = (
        db.Index('ix_po_items_po', 'po_id', 'product_id'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "po_id": self.po_id,
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else None,
            "unit": self.product.unit if self.product else "unit",
            "ordered_qty": to_qty(self.ordered_qty),
            "received_qty": to_qty(self.received_qty),
            "quoted_unit_cost": to_money(self.quoted_unit_cost),
            "actual_unit_cost": to_money(self.actual_unit_cost) if self.actual_unit_cost is not None else None,
            "line_total_inr": to_money(self.line_total_inr),
            "reason_text": self.reason_text,
        }
