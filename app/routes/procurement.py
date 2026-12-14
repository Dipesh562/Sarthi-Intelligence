from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from flask import Blueprint, request
from flask_login import current_user

from config import Config
from app.middleware.idempotency import require_idempotency_key
from app.models import PurchaseOrder
from app.services.dispatch_adapters import WhatsAppDeepLinkAdapter
from app.services.ondc_adapter import ONDCAdapterStub
from app.services.smart_buy_engine import compute_store_smart_buy
from app.services.supplier_engine import SupplierEngine
from app.utils.decorators import get_active_store_id, require_role
from app.utils.envelope import api_error, api_success

procurement_bp = Blueprint('procurement', __name__, url_prefix='/api/v1/procurement')


def _dec_str(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _dec_str(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_dec_str(v) for v in obj]
    return obj


@procurement_bp.route('/suppliers', methods=['GET'])
@require_role('owner')
def list_suppliers():
    store_id = get_active_store_id()
    sups = SupplierEngine.list_suppliers(store_id)
    return api_success({"suppliers": _dec_str([s.to_dict() for s in sups])}, status_code=200)


@procurement_bp.route('/suppliers', methods=['POST'])
@require_role('owner')
def create_supplier():
    store_id = get_active_store_id()
    data = request.get_json(silent=True) or {}
    try:
        sup = SupplierEngine.create_supplier(store_id, data)
    except ValueError as exc:
        return api_error('VALIDATION_ERROR', str(exc), status_code=422)
    return api_success(_dec_str(sup.to_dict()), status_code=201)


@procurement_bp.route('/suppliers/<int:supplier_id>/products', methods=['POST'])
@require_role('owner')
def upsert_supplier_product(supplier_id: int):
    store_id = get_active_store_id()
    data = request.get_json(silent=True) or {}
    if 'product_id' not in data or 'quoted_unit_cost' not in data:
        return api_error('VALIDATION_ERROR', 'product_id and quoted_unit_cost are required.', status_code=422)
    try:
        link = SupplierEngine.upsert_supplier_product(store_id, supplier_id, data)
    except LookupError as exc:
        return api_error('NOT_FOUND', str(exc), status_code=404)
    except (ValueError, InvalidOperation) as exc:
        return api_error('VALIDATION_ERROR', str(exc), status_code=422)
    return api_success(_dec_str(link.to_dict()), status_code=200)


@procurement_bp.route('/smart-buy', methods=['POST'])
@require_role('owner')
def run_smart_buy():
    if not getattr(Config, 'ENABLE_SMART_BUY', True):
        return api_error('FEATURE_DISABLED', 'Smart Buy is disabled.', status_code=404)

    store_id = get_active_store_id()
    data = request.get_json(silent=True) or {}
    raw_budget = data.get('budget_inr')
    if raw_budget is None:
        return api_error('VALIDATION_ERROR', 'budget_inr is required.', status_code=422)
    try:
        budget = Decimal(str(raw_budget))
    except InvalidOperation:
        return api_error('VALIDATION_ERROR', 'budget_inr must be a valid decimal number.', status_code=422)
    if budget <= Decimal('0'):
        return api_error('VALIDATION_ERROR', 'budget_inr must be greater than 0.', status_code=422)

    include_unlinked = bool(data.get('include_unlinked_skus', True))
    raw_date = data.get('as_of_date')
    as_of = None
    if raw_date:
        try:
            as_of = date.fromisoformat(str(raw_date))
        except ValueError:
            return api_error('VALIDATION_ERROR', 'as_of_date must be YYYY-MM-DD.', status_code=422)

    plan = compute_store_smart_buy(
        store_id,
        budget,
        include_unlinked_skus=include_unlinked,
        as_of_date=as_of,
    )
    return api_success(_dec_str(plan), status_code=200)


@procurement_bp.route('/orders', methods=['GET'])
@require_role('owner')
def list_orders():
    store_id = get_active_store_id()
    orders = PurchaseOrder.query.filter_by(store_id=store_id).order_by(PurchaseOrder.created_at.desc()).limit(50).all()
    return api_success({"orders": _dec_str([o.to_dict() for o in orders])}, status_code=200)


@procurement_bp.route('/orders', methods=['POST'])
@require_role('owner')
@require_idempotency_key
def create_order():
    store_id = get_active_store_id()
    data = request.get_json(silent=True) or {}
    items = data.get('items') or []
    supplier_id = data.get('supplier_id')
    budget_cap = data.get('budget_cap_inr')
    notes = data.get('notes')
    try:
        po = SupplierEngine.create_draft_po(
            store_id,
            current_user.user_id,
            supplier_id=supplier_id,
            items=items,
            budget_cap_inr=Decimal(str(budget_cap)) if budget_cap is not None else None,
            notes=notes,
        )
    except LookupError as exc:
        return api_error('NOT_FOUND', str(exc), status_code=404)
    except (ValueError, InvalidOperation, KeyError) as exc:
        return api_error('VALIDATION_ERROR', str(exc), status_code=422)
    return api_success(_dec_str(po.to_dict()), status_code=201)


@procurement_bp.route('/orders/<int:po_id>/approve', methods=['POST'])
@require_role('owner')
@require_idempotency_key
def approve_order(po_id: int):
    store_id = get_active_store_id()
    data = request.get_json(silent=True) or {}
    lang = data.get('lang', 'hi')
    try:
        po = SupplierEngine.transition_po_status(
            store_id,
            po_id,
            'APPROVED',
            approver_user_id=current_user.user_id,
        )
    except LookupError as exc:
        return api_error('NOT_FOUND', str(exc), status_code=404)
    except ValueError as exc:
        return api_error('INVALID_STATE_TRANSITION', str(exc), status_code=409)

    dispatch = WhatsAppDeepLinkAdapter.build_po_dispatch_payload(po, lang=lang)
    ondc_stub = None
    if getattr(Config, 'ENABLE_ONDC_STUB', True):
        ondc_stub = ONDCAdapterStub.build_beckn_select_payload(po)

    payload = {
        "order": po.to_dict(),
        "wa_me_url": dispatch["wa_me_url"],
        "formatted_text": dispatch["formatted_text"],
        "ondc_stub": ondc_stub,
    }
    return api_success(_dec_str(payload), status_code=200)


@procurement_bp.route('/orders/<int:po_id>/mark-dispatched', methods=['POST'])
@require_role('owner')
@require_idempotency_key
def mark_order_dispatched(po_id: int):
    store_id = get_active_store_id()
    try:
        po = SupplierEngine.transition_po_status(store_id, po_id, 'DISPATCHED')
    except LookupError as exc:
        return api_error('NOT_FOUND', str(exc), status_code=404)
    except ValueError as exc:
        return api_error('INVALID_STATE_TRANSITION', str(exc), status_code=409)
    return api_success(_dec_str(po.to_dict()), status_code=200)


@procurement_bp.route('/orders/<int:po_id>/receive', methods=['POST'])
@require_role('owner')
@require_idempotency_key
def receive_order(po_id: int):
    """
    POST /api/v1/procurement/orders/<int:po_id>/receive (Phase 7 / P7-1)
    OWNER-only + X-Idempotency-Key atomic PO receipt -> stock-in + MarginGuard + EWMA reliability.
    """
    store_id = get_active_store_id()
    data = request.get_json(silent=True) or {}
    received_lines = data.get('received_lines') or []
    actual_days = data.get('actual_delivery_days')
    try:
        res = SupplierEngine.receive_purchase_order(
            store_id,
            current_user.user_id,
            po_id,
            received_lines,
            actual_delivery_days=int(actual_days) if actual_days is not None else None,
        )
    except LookupError as exc:
        return api_error('NOT_FOUND', str(exc), status_code=404)
    except ValueError as exc:
        msg = str(exc)
        status = 409 if "Cannot receive PO in status" in msg else 422
        code = 'INVALID_STATE_TRANSITION' if status == 409 else 'VALIDATION_ERROR'
        return api_error(code, msg, status_code=status)
    except (InvalidOperation, KeyError, TypeError) as exc:
        return api_error('VALIDATION_ERROR', str(exc), status_code=422)
    return api_success(_dec_str(res), status_code=200)
