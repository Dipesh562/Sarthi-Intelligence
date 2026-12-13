import csv
import io
from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from decimal import Decimal
from app.extensions import db
from app.models import Product, Inventory, InventoryMovement
from app.utils.decorators import require_role, get_active_store_id

inventory_csv_bp = Blueprint('inventory_csv', __name__, url_prefix='/api/v1/products/import')

@inventory_csv_bp.route('/preview', methods=['POST'])
@require_role('owner')
def preview_csv_import():
    """
    POST /api/v1/products/import/preview
    Parses a CSV file, validates rows, and returns a preview of valid/invalid records.
    """
    if 'file' not in request.files:
        return jsonify({
            "error": {
                "code": "MISSING_FILE",
                "message": "No file part in the request."
            }
        }), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({
            "error": {
                "code": "NO_FILE_SELECTED",
                "message": "No selected file."
            }
        }), 400

    if not file.filename.endswith('.csv'):
        return jsonify({
            "error": {
                "code": "INVALID_FILE_TYPE",
                "message": "Only CSV files are allowed."
            }
        }), 400

    try:
        raw_bytes = file.stream.read()
        try:
            text_data = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            return jsonify({
                "error": {
                    "code": "INVALID_CSV",
                    "message": "CSV file must be valid UTF-8 encoded text."
                }
            }), 400

        stream = io.StringIO(text_data, newline=None)
        csv_input = csv.DictReader(stream)
        if not csv_input.fieldnames:
            return jsonify({
                "error": {
                    "code": "INVALID_CSV",
                    "message": "CSV file is empty or missing header row."
                }
            }), 400

        # Normalize headers to lowercase and strip spaces
        headers = [h.strip().lower() for h in csv_input.fieldnames if h is not None]
        
        # We need a mapping from possible header names to our expected keys
        header_mapping = {}
        for h in headers:
            if 'name' in h and 'product' in h: header_mapping[h] = 'name'
            elif h == 'name': header_mapping[h] = 'name'
            elif 'brand' in h: header_mapping[h] = 'brand'
            elif 'category' in h: header_mapping[h] = 'category'
            elif 'selling' in h or 'price' in h and 'cost' not in h: header_mapping[h] = 'price'
            elif 'cost' in h: header_mapping[h] = 'cost_price'
            elif 'unit' in h: header_mapping[h] = 'unit'
            elif 'stock' in h and 'low' not in h: header_mapping[h] = 'stock'
            elif 'low' in h and 'threshold' in h: header_mapping[h] = 'threshold'
            elif 'sku' in h: header_mapping[h] = 'sku'
            elif 'barcode' in h: header_mapping[h] = 'barcode'
            else: header_mapping[h] = h # Keep as is if unmapped
            
        valid_rows = []
        invalid_rows = []
        
        for row_index, row in enumerate(csv_input, start=1):
            # Map the row data
            mapped_row = {header_mapping.get(k.strip().lower(), k.strip().lower()): v.strip() for k, v in row.items() if k and v}
            
            # Validation
            errors = []
            
            name = mapped_row.get('name')
            if not name:
                errors.append("Product name is required")
                
            unit = mapped_row.get('unit', 'piece')
            if not unit:
                unit = 'piece' # Default
                
            from app.utils.decimal_math import to_money, to_qty
            try:
                price_str = mapped_row.get('price')
                price = to_money(price_str) if price_str else None
                if price is None:
                    errors.append("Selling price is required")
            except ValueError:
                price = None
                errors.append(f"Invalid selling price: {mapped_row.get('price')}")

            try:
                cost_str = mapped_row.get('cost_price')
                cost_price = to_money(cost_str) if cost_str else None
            except ValueError:
                cost_price = None
                errors.append(f"Invalid cost price: {mapped_row.get('cost_price')}")

            try:
                stock_str = mapped_row.get('stock', '0')
                stock = to_qty(stock_str, default=to_qty(0))
            except ValueError:
                stock = to_qty(0)
                errors.append(f"Invalid stock value: {mapped_row.get('stock')}")

            try:
                thresh_str = mapped_row.get('threshold', '0')
                threshold = to_qty(thresh_str, default=to_qty(0))
            except ValueError:
                threshold = to_qty(0)
                errors.append(f"Invalid threshold value: {mapped_row.get('threshold')}")
                
            row_data = {
                "row_index": row_index,
                "name": name,
                "brand": mapped_row.get('brand'),
                "category": mapped_row.get('category'),
                "price": price if not errors else mapped_row.get('price'),
                "cost_price": cost_price if not errors and cost_price is not None else None,
                "unit": unit,
                "stock": stock if not errors else mapped_row.get('stock'),
                "threshold": threshold if not errors else mapped_row.get('threshold'),
                "sku": mapped_row.get('sku'),
                "barcode": mapped_row.get('barcode'),
            }
            
            if errors:
                row_data["errors"] = errors
                invalid_rows.append(row_data)
            else:
                valid_rows.append(row_data)
                
        return jsonify({
            "total_rows": len(valid_rows) + len(invalid_rows),
            "valid_count": len(valid_rows),
            "invalid_count": len(invalid_rows),
            "valid_rows": valid_rows,
            "invalid_rows": invalid_rows
        }), 200

    except Exception as e:
        import logging
        logging.getLogger(__name__).exception("CSV preview parse error: %s", e)
        return jsonify({
            "error": {
                "code": "CSV_PARSE_ERROR",
                "message": "Unable to parse CSV file. Please verify formatting."
            }
        }), 500

@inventory_csv_bp.route('/confirm', methods=['POST'])
@require_role('owner')
def confirm_csv_import():
    """
    POST /api/v1/products/import/confirm
    Takes a JSON list of validated rows and inserts them into the database.
    """
    data = request.get_json() or {}
    rows = data.get('rows', [])
    
    if not rows or not isinstance(rows, list):
        return jsonify({
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Valid rows array is required."
            }
        }), 400
        
    store_id = get_active_store_id()
    success_count = 0
    errors = []
    
    try:
        for index, row in enumerate(rows):
            name = row.get('name')
            price = row.get('price')
            unit = row.get('unit', 'piece')
            
            if not name or price is None:
                errors.append(f"Row {index}: Name and price required.")
                continue
                
            normalized_name = Product.normalize_product_name(name)
            
            # Check if product with same normalized name exists
            existing_product = Product.query.filter_by(
                store_id=store_id, 
                normalized_name=normalized_name,
                is_active=True
            ).first()
            
            if existing_product:
                errors.append(f"Row {index}: Product '{name}' already exists.")
                continue
                
            from app.utils.decimal_math import to_money, to_qty
            price_dec = to_money(price)
            cost_dec = to_money(row.get('cost_price')) if row.get('cost_price') is not None else None
            # Create product
            product = Product(
                store_id=store_id,
                name=name,
                normalized_name=normalized_name,
                unit=unit,
                price=price_dec,
                category=row.get('category'),
                brand=row.get('brand'),
                cost_price=cost_dec,
                sku=row.get('sku'),
                barcode=row.get('barcode')
            )
            db.session.add(product)
            db.session.flush() # To get product_id
            
            # Create inventory
            initial_stock = to_qty(row.get('stock', 0), default=to_qty(0))
            threshold = to_qty(row.get('threshold', 0), default=to_qty(0))
            
            inventory = Inventory(
                product_id=product.product_id,
                quantity_on_hand=initial_stock,
                low_stock_threshold=threshold
            )
            db.session.add(inventory)
            
            # If stock > 0, create movement
            if initial_stock > 0:
                movement = InventoryMovement(
                    store_id=store_id,
                    product_id=product.product_id,
                    movement_type='STOCK_IN',
                    quantity=initial_stock,
                    previous_stock=0,
                    new_stock=initial_stock,
                    reason="CSV Import"
                )
                db.session.add(movement)
                
            success_count += 1
            
        db.session.commit()
        
        return jsonify({
            "message": f"Successfully imported {success_count} products.",
            "imported_count": success_count,
            "errors": errors
        }), 201
        
    except Exception as e:
        import logging
        logging.getLogger(__name__).exception("CSV confirm import error: %s", e)
        db.session.rollback()
        return jsonify({
            "error": {
                "code": "IMPORT_FAILED",
                "message": "Failed to import CSV products. Please try again."
            }
        }), 500
