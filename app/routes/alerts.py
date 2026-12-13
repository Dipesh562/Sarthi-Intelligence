from flask import Blueprint, jsonify
from flask_login import login_required, current_user
from app.models import Product, Customer, MarginAlert
from app.services.khata_engine import KhataEngine
from app.utils.decorators import get_active_store_id

alerts_bp = Blueprint('alerts', __name__, url_prefix='/api/v1/alerts')

@alerts_bp.route('', methods=['GET'])
@login_required
def get_dashboard_alerts():
    """
    GET /api/v1/alerts (M14: In-App Low-Stock & Payment-Due Alerts)
    Surfaces low-stock items and aging Udhaar balances on the dashboard.
    """
    # 1. Low stock alerts
    from app.utils.decimal_math import to_money, to_qty
    products = Product.query.filter_by(store_id=get_active_store_id(), is_active=True).all()
    low_stock_alerts = []
    for p in products:
        if p.inventory and p.inventory.is_low_stock:
            low_stock_alerts.append({
                "product_id": p.product_id,
                "name": p.name,
                "quantity_on_hand": to_qty(p.inventory.quantity_on_hand),
                "low_stock_threshold": to_qty(p.inventory.low_stock_threshold),
                "unit": p.unit
            })

    # 2. Payment due / Udhaar & Margin Guard alerts (Owner only; helpers receive empty list)
    udhaar_alerts = []
    margin_alerts = []
    if getattr(current_user, 'role', None) == 'owner':
        store_id = get_active_store_id()
        customers = Customer.query.filter_by(store_id=store_id).all()
        for c in customers:
            summary = KhataEngine.get_customer_credit_summary(store_id, c.customer_id)
            if summary and summary["balance"] > 0:
                udhaar_alerts.append({
                    "customer_id": c.customer_id,
                    "name": c.name,
                    "phone": c.phone,
                    "outstanding_balance": summary["balance"],
                    "oldest_unpaid_days": summary["oldest_unpaid_days"],
                    "avg_repayment_days": summary["avg_repayment_days"],
                    "risk_level": summary["risk_level"],
                })

        open_margins = (
            MarginAlert.query.filter_by(store_id=store_id, status='OPEN')
            .order_by(MarginAlert.created_at.desc())
            .all()
        )
        margin_alerts = [m.to_dict() for m in open_margins]

    return jsonify({
        "low_stock_alerts": low_stock_alerts,
        "udhaar_alerts": udhaar_alerts,
        "margin_alerts": margin_alerts,
        "total_alerts": len(low_stock_alerts) + len(udhaar_alerts) + len(margin_alerts),
    }), 200
