from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from config import Config
from app.models import Product, Inventory
from app.middleware.idempotency import optional_idempotency_key, require_idempotency_key
from app.services.bill_ocr_service import BillOCRService
from app.services.inventory_engine import InventoryEngine
from app.services.lost_sale_service import LostSaleService
from app.services.stock_in_service import StockInService
from app.utils.decorators import require_role, get_active_store_id
from app.utils.decimal_math import to_qty
from app.utils.envelope import api_error, api_success

inventory_bp = Blueprint('inventory', __name__, url_prefix='/api/v1/inventory')

@inventory_bp.route('', methods=['GET'])
@login_required
def get_inventory():
    """
    GET /api/v1/inventory
    Returns current stock levels for all products in the store.
    """
    products = Product.query.filter_by(store_id=get_active_store_id(), is_active=True).all()
    result = []
    for p in products:
        inv = p.inventory
        result.append({
            "product_id": p.product_id,
            "name": p.name,
            "quantity_on_hand": to_qty(inv.quantity_on_hand) if inv else to_qty(0),
            "low_stock_threshold": to_qty(inv.low_stock_threshold) if inv else to_qty(0),
            "is_low": inv.is_low_stock if inv else False
        })
    return jsonify(result), 200

@inventory_bp.route('/<int:product_id>', methods=['PATCH'])
@require_role('owner')
def adjust_inventory(product_id):
    """
    PATCH /api/v1/inventory/{product_id}
    Manual stock correction (Owner only). Writes an audit entry to inventory_adjustments.
    """
    data = request.get_json() or {}
    quantity_delta = data.get('quantity_delta')
    reason = data.get('reason')

    if quantity_delta is None or not reason:
        return jsonify({
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "quantity_delta and reason are required."
            }
        }), 400

    try:
        updated_inv = InventoryEngine.adjust_stock(
            store_id=get_active_store_id(),
            product_id=product_id,
            user_id=current_user.user_id,
            quantity_delta=quantity_delta,
            reason=reason
        )
        return jsonify({
            "message": "Stock adjusted successfully.",
            "product_id": product_id,
            "quantity_on_hand": to_qty(updated_inv.quantity_on_hand)
        }), 200
    except ValueError as ve:
        if str(ve) == "PRODUCT_NOT_FOUND":
            return jsonify({
                "error": {
                    "code": "PRODUCT_NOT_FOUND",
                    "message": f"Product with ID {product_id} not found."
                }
            }), 404
        return jsonify({
            "error": {
                "code": "ADJUSTMENT_FAILED",
                "message": str(ve)
            }
        }), 400
from app.models.inventory_movement import InventoryMovement

@inventory_bp.route('/<int:product_id>/history', methods=['GET'])
@login_required
def get_inventory_history(product_id):
    """
    GET /api/v1/inventory/{product_id}/history
    Returns inventory movement history for a product.
    """
    # Ensure product belongs to store
    product = Product.query.filter_by(product_id=product_id, store_id=get_active_store_id()).first()
    if not product:
        return jsonify({
            "error": {
                "code": "PRODUCT_NOT_FOUND",
                "message": f"Product with ID {product_id} not found."
            }
        }), 404
        
    movements = InventoryMovement.query.filter_by(
        product_id=product_id, 
        store_id=get_active_store_id()
    ).order_by(InventoryMovement.created_at.desc()).all()
    
    result = []
    for m in movements:
        result.append({
            "movement_id": m.movement_id,
            "movement_type": m.movement_type,
            "quantity": to_qty(m.quantity),
            "previous_stock": to_qty(m.previous_stock),
            "new_stock": to_qty(m.new_stock),
            "reason": m.reason,
            "created_at": m.created_at.isoformat()
        })
        
    return jsonify(result), 200


@inventory_bp.route('/stock-in', methods=['POST'])
@require_role('owner')
@require_idempotency_key
def stock_in():
    """
    POST /api/v1/inventory/stock-in (Phase 2 / P2-1)
    OWNER-only atomic "Maal Aaya" stock-in with sorted locks, unit_cost_price tracking,
    PriceChangeLog (COST), and Margin Guard alerts.
    """
    data = request.get_json() or {}
    items = data.get('items')
    source = (data.get('source') or 'touch').strip()[:20]

    if not items or not isinstance(items, list):
        return api_error('VALIDATION_ERROR', 'items array is required.', status_code=422)

    try:
        res = StockInService.process_stock_in(
            store_id=get_active_store_id(),
            user_id=current_user.user_id,
            items=items,
            source=source,
        )
        return api_success(res, status_code=201)
    except ValueError as ve:
        msg = str(ve)
        if msg.startswith('PRODUCT_NOT_FOUND'):
            return api_error('PRODUCT_NOT_FOUND', msg, status_code=404)
        if msg in ('EMPTY_ITEM_LIST', 'PRODUCT_ID_REQUIRED', 'INVALID_PRODUCT_ID', 'INVALID_QUANTITY', 'INVALID_COST_PRICE'):
            return api_error('VALIDATION_ERROR', f'Invalid stock-in payload: {msg}', status_code=422)
        return api_error('VALIDATION_ERROR', msg, status_code=400)


@inventory_bp.route('/stock-in/ocr-draft', methods=['POST'])
@require_role('owner')
def stock_in_ocr_draft():
    """
    POST /api/v1/inventory/stock-in/ocr-draft (Phase 2 / P2-2, X4)
    OWNER-only bill photo/PDF extraction behind ENABLE_BILL_OCR.
    Strictly non-mutating: returns confirmable DRAFT lines only (R-2).
    """
    if not getattr(Config, 'ENABLE_BILL_OCR', False):
        return api_error(
            'FEATURE_DISABLED',
            'Bill-photo OCR is disabled (ENABLE_BILL_OCR=false).',
            status_code=503,
        )

    file = request.files.get('file')
    if not file:
        return api_error('VALIDATION_ERROR', 'Bill file upload is required.', status_code=400)

    file_bytes = file.read()
    draft = BillOCRService.extract_draft_lines(
        store_id=get_active_store_id(),
        file_bytes=file_bytes,
        filename=file.filename,
    )
    return api_success(draft, status_code=200)


@inventory_bp.route('/lost-sale', methods=['POST'])
@require_role('owner', 'helper')
@optional_idempotency_key
def log_lost_sale():
    """
    POST /api/v1/inventory/lost-sale (Phase 2 / P2-3)
    Logs unfulfilled "Nahi Tha" customer demand (OWNER or HELPER).
    """
    data = request.get_json() or {}
    raw_name = data.get('raw_spoken_name') or data.get('product_name') or ''
    requested_qty = data.get('requested_qty', data.get('quantity', '1.000'))
    product_id = data.get('product_id')
    source = data.get('source', 'touch')

    try:
        res = LostSaleService.log_lost_sale(
            store_id=get_active_store_id(),
            user_id=current_user.user_id,
            raw_spoken_name=raw_name,
            requested_qty=requested_qty,
            product_id=product_id,
            source=source,
        )
        return api_success(res, status_code=201)
    except ValueError as ve:
        msg = str(ve)
        if msg.startswith('PRODUCT_NOT_FOUND'):
            return api_error('PRODUCT_NOT_FOUND', msg, status_code=404)
        return api_error('VALIDATION_ERROR', f'Invalid lost-sale payload: {msg}', status_code=422)


@inventory_bp.route('/adoption-metrics', methods=['GET'])
@require_role('owner')
def get_adoption_metrics():
    """
    GET /api/v1/inventory/adoption-metrics (Phase 2 / P2-4)
    OWNER-only daily stock-in, lost-sale, and voice adoption ratios.
    """
    days_raw = request.args.get('days', '7')
    try:
        days = int(days_raw)
    except ValueError:
        return api_error('VALIDATION_ERROR', 'days must be an integer.', status_code=422)

    metrics = LostSaleService.get_adoption_metrics(store_id=get_active_store_id(), days=days)
    return api_success(metrics, status_code=200)
