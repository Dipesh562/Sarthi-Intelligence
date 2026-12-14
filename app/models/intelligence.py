from __future__ import annotations

from datetime import datetime, timezone
from app.extensions import db
from app.utils.decimal_math import to_money, to_qty


class LostSale(db.Model):
    __tablename__ = 'lost_sales'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('products.product_id'), nullable=True)
    raw_spoken_name = db.Column(db.String(255), nullable=False)
    requested_qty = db.Column(db.Numeric(12, 3), nullable=False, default=1)
    estimated_lost_revenue = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    source = db.Column(db.String(20), nullable=False, default='touch')
    reported_by_user_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('users.user_id'), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    product = db.relationship('Product', foreign_keys=[product_id])

    __table_args__ = (
        db.Index('ix_lost_sales_store_product_date', 'store_id', 'product_id', 'created_at'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "product_id": self.product_id,
            "raw_spoken_name": self.raw_spoken_name,
            "requested_qty": to_qty(self.requested_qty),
            "estimated_lost_revenue": to_money(self.estimated_lost_revenue),
            "source": self.source,
            "reported_by_user_id": self.reported_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class MarginAlert(db.Model):
    __tablename__ = 'margin_alerts'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('products.product_id'), nullable=False)
    old_cost_price = db.Column(db.Numeric(12, 2), nullable=True)
    new_cost_price = db.Column(db.Numeric(12, 2), nullable=False)
    selling_price = db.Column(db.Numeric(12, 2), nullable=False)
    old_margin_pct = db.Column(db.Numeric(6, 2), nullable=True)
    new_margin_pct = db.Column(db.Numeric(6, 2), nullable=False)
    suggested_selling_price = db.Column(db.Numeric(12, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False, default='OPEN')
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    product = db.relationship('Product', foreign_keys=[product_id])

    __table_args__ = (
        db.Index('ix_margin_alerts_store_status', 'store_id', 'status', 'created_at'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else None,
            "old_cost_price": to_money(self.old_cost_price) if self.old_cost_price is not None else None,
            "new_cost_price": to_money(self.new_cost_price),
            "selling_price": to_money(self.selling_price),
            "old_margin_pct": to_money(self.old_margin_pct) if self.old_margin_pct is not None else None,
            "new_margin_pct": to_money(self.new_margin_pct),
            "suggested_selling_price": to_money(self.suggested_selling_price),
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class DailySKUState(db.Model):
    __tablename__ = 'daily_sku_states'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('products.product_id'), nullable=False)
    snapshot_date = db.Column(db.Date, nullable=False)
    opening_stock = db.Column(db.Numeric(12, 3), nullable=False, default=0)
    units_sold = db.Column(db.Numeric(12, 3), nullable=False, default=0)
    units_received = db.Column(db.Numeric(12, 3), nullable=False, default=0)
    lost_sales_qty = db.Column(db.Numeric(12, 3), nullable=False, default=0)
    closing_stock = db.Column(db.Numeric(12, 3), nullable=False, default=0)
    was_out_of_stock = db.Column(db.Boolean, nullable=False, default=False)
    unit_cost_price = db.Column(db.Numeric(12, 2), nullable=True)
    unit_selling_price = db.Column(db.Numeric(12, 2), nullable=True)
    trapped_capital_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    rolling_7d_velocity = db.Column(db.Numeric(12, 4), nullable=True)
    rolling_14d_velocity = db.Column(db.Numeric(12, 4), nullable=True)
    censored_daily_velocity = db.Column(db.Numeric(12, 4), nullable=True)
    days_until_stockout = db.Column(db.Numeric(10, 2), nullable=True)
    forecast_model_used = db.Column(db.String(32), nullable=True)
    computed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    product = db.relationship('Product', foreign_keys=[product_id])

    __table_args__ = (
        db.UniqueConstraint('store_id', 'product_id', 'snapshot_date', name='uq_daily_sku_state'),
        db.Index('ix_daily_sku_state_lookup', 'store_id', 'snapshot_date', 'product_id'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "product_id": self.product_id,
            "snapshot_date": self.snapshot_date.isoformat() if self.snapshot_date else None,
            "opening_stock": to_qty(self.opening_stock),
            "units_sold": to_qty(self.units_sold),
            "units_received": to_qty(self.units_received),
            "lost_sales_qty": to_qty(self.lost_sales_qty),
            "closing_stock": to_qty(self.closing_stock),
            "was_out_of_stock": bool(self.was_out_of_stock),
            "unit_cost_price": to_money(self.unit_cost_price) if self.unit_cost_price is not None else None,
            "unit_selling_price": to_money(self.unit_selling_price) if self.unit_selling_price is not None else None,
            "trapped_capital_amount": to_money(self.trapped_capital_amount),
            "rolling_7d_velocity": self.rolling_7d_velocity,
            "rolling_14d_velocity": self.rolling_14d_velocity,
            "censored_daily_velocity": self.censored_daily_velocity,
            "days_until_stockout": to_money(self.days_until_stockout) if self.days_until_stockout is not None else None,
            "forecast_model_used": self.forecast_model_used,
            "computed_at": self.computed_at.isoformat() if self.computed_at else None,
        }


class DemandForecastLog(db.Model):
    __tablename__ = 'demand_forecast_logs'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('products.product_id'), nullable=False)
    forecast_date = db.Column(db.Date, nullable=False)
    horizon_days = db.Column(db.Integer, nullable=False, default=7)
    model_used = db.Column(db.String(64), nullable=False)
    predicted_demand_qty = db.Column(db.Numeric(12, 3), nullable=False)
    actual_demand_qty = db.Column(db.Numeric(12, 3), nullable=True)
    absolute_error = db.Column(db.Numeric(12, 3), nullable=True)
    ape_percent = db.Column(db.Numeric(8, 2), nullable=True)
    naive_baseline_error = db.Column(db.Numeric(12, 3), nullable=True)
    evaluated_at = db.Column(db.DateTime(timezone=True), nullable=True)

    product = db.relationship('Product', foreign_keys=[product_id])

    __table_args__ = (
        db.Index('ix_forecast_logs_store_prod_date', 'store_id', 'product_id', 'forecast_date'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "product_id": self.product_id,
            "forecast_date": self.forecast_date.isoformat() if self.forecast_date else None,
            "horizon_days": self.horizon_days,
            "model_used": self.model_used,
            "predicted_demand_qty": to_qty(self.predicted_demand_qty),
            "actual_demand_qty": to_qty(self.actual_demand_qty) if self.actual_demand_qty is not None else None,
            "absolute_error": to_qty(self.absolute_error) if self.absolute_error is not None else None,
            "ape_percent": to_money(self.ape_percent) if self.ape_percent is not None else None,
            "naive_baseline_error": to_qty(self.naive_baseline_error) if self.naive_baseline_error is not None else None,
            "evaluated_at": self.evaluated_at.isoformat() if self.evaluated_at else None,
        }


class CopilotRecommendation(db.Model):
    __tablename__ = 'copilot_recommendations'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False)
    product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('products.product_id'), nullable=True)
    customer_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('customers.customer_id'), nullable=True)
    briefing_date = db.Column(db.Date, nullable=False)
    action_type = db.Column(db.String(32), nullable=False)
    priority_rank = db.Column(db.Integer, nullable=False)
    recommended_qty = db.Column(db.Numeric(12, 3), nullable=True)
    rupee_impact = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    explanation_context = db.Column(db.JSON, nullable=False)
    explanation_text = db.Column(db.Text, nullable=False)
    merchant_action = db.Column(db.String(20), nullable=False, default='SHOWN')
    acted_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    product = db.relationship('Product', foreign_keys=[product_id])
    customer = db.relationship('Customer', foreign_keys=[customer_id])

    __table_args__ = (
        db.Index('ix_copilot_rec_store_date', 'store_id', 'briefing_date'),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "store_id": self.store_id,
            "product_id": self.product_id,
            "customer_id": self.customer_id,
            "briefing_date": self.briefing_date.isoformat() if self.briefing_date else None,
            "action_type": self.action_type,
            "priority_rank": self.priority_rank,
            "recommended_qty": str(to_qty(self.recommended_qty)) if self.recommended_qty is not None else None,
            "rupee_impact": str(to_money(self.rupee_impact)),
            "explanation_context": self.explanation_context,
            "explanation_text": self.explanation_text,
            "merchant_action": self.merchant_action,
            "acted_at": self.acted_at.isoformat() if self.acted_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
