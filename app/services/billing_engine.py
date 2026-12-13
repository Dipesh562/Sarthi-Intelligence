import json
import hashlib
import threading
import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import g, has_request_context

IST_TZ = timezone(timedelta(hours=5, minutes=30))
_SQLITE_CONFIRM_LOCK = threading.RLock()
from app.extensions import db
from app.models import Product, Inventory, Transaction, TransactionItem, KhataEntry, InventoryMovement, DraftBill, IdempotencyKey, Customer, Store
from app.services.khata_engine import KhataEngine
from app.utils.decimal_math import decimal_json_dumps, money_str, qty_str, to_money, to_qty

class BillingEngine:
    @staticmethod
    def create_draft_bill(store_id: int, items: list, customer_id: int = None) -> dict:
        """
        Create a draft bill from validated items.
        Items input format: [{'product_id': 1, 'quantity': 2.0}]
        Returns draft_bill_id, line_items, subtotal, total, and warnings if stock is insufficient.
        """
        if not items or len(items) == 0:
            raise ValueError("EMPTY_ITEM_LIST")

        if customer_id is not None:
            cust_obj = Customer.query.filter_by(customer_id=customer_id, store_id=store_id).first()
            if not cust_obj:
                raise ValueError(f"CUSTOMER_NOT_FOUND:{customer_id}")

        draft_bill_id = str(uuid.uuid4())
        line_items = []
        warnings = []
        subtotal = Decimal('0.00')

        for item in items:
            product_id = item.get('product_id')
            requested_qty = to_qty(item.get('quantity', 1))

            product = Product.query.filter_by(product_id=product_id, store_id=store_id, is_active=True).first()
            if not product:
                raise ValueError(f"PRODUCT_NOT_FOUND:{product_id}")

            available_stock = to_qty(product.inventory.quantity_on_hand) if product.inventory else to_qty(0)
            if available_stock < requested_qty:
                warnings.append({
                    "code": "INSUFFICIENT_STOCK",
                    "product_id": product_id,
                    "product_name": product.name,
                    "requested": requested_qty,
                    "available": available_stock
                })

            unit_price = to_money(product.price)
            line_total = to_money(requested_qty * unit_price)
            subtotal = to_money(subtotal + line_total)

            line_items.append({
                "product_id": product_id,
                "name": product.name,
                "unit": product.unit,
                "quantity": requested_qty,
                "unit_price": unit_price,
                "line_total": line_total
            })

        now = datetime.now(timezone.utc)
        draft_obj = DraftBill(
            draft_bill_id=draft_bill_id,
            store_id=store_id,
            customer_id=customer_id,
            line_items_json=decimal_json_dumps(line_items),
            subtotal=subtotal,
            total=subtotal,
            warnings_json=decimal_json_dumps(warnings),
            created_at=now,
            updated_at=now,
        )
        db.session.add(draft_obj)
        db.session.commit()

        result = draft_obj.to_dict()
        result["credit_warning"] = BillingEngine._resolve_credit_warning(store_id, customer_id)
        return result

    @staticmethod
    def _resolve_credit_warning(store_id: int, customer_id: int = None):
        if customer_id is None:
            return None
        from config import Config
        if not getattr(Config, "ENABLE_CREDIT_WARNING", True):
            return None
        return KhataEngine.get_customer_credit_warning(store_id, customer_id)

    @staticmethod
    def get_draft_bill(draft_bill_id: str, store_id: int) -> dict:
        draft_obj = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if not draft_obj:
            return None
        result = draft_obj.to_dict()
        result["credit_warning"] = BillingEngine._resolve_credit_warning(store_id, draft_obj.customer_id)
        return result

    @staticmethod
    def void_draft_bill(draft_bill_id: str, store_id: int) -> bool:
        draft_obj = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if draft_obj:
            db.session.delete(draft_obj)
            db.session.commit()
            return True
        return False

    @staticmethod
    def remove_last_line_item(draft_bill_id: str, store_id: int, commit: bool = True) -> dict:
        """
        Removes the most recently added line item from a draft bill and recalculates total.
        """
        draft_obj = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if not draft_obj:
            return None
        line_items = json.loads(draft_obj.line_items_json) if draft_obj.line_items_json else []
        if line_items:
            line_items.pop()
        subtotal = to_money(sum((to_money(item.get('line_total', 0)) for item in line_items), Decimal('0.00')))
        draft_obj.line_items_json = decimal_json_dumps(line_items)
        draft_obj.subtotal = subtotal
        draft_obj.total = subtotal
        draft_obj.updated_at = datetime.now(timezone.utc)
        if commit:
            db.session.commit()
        return draft_obj.to_dict()

    @staticmethod
    def confirm_bill(store_id: int, user_id: int, draft_bill_id: str, payment_status: str, customer_id: int = None, idempotency_key: str = None) -> dict:
        """
        Finalise a bill as a single atomic DB transaction.
        Deducts stock, creates transaction & item rows, and creates Khata entry if on Udhaar.
        Supports idempotency key (API_SPEC.md §5).
        """
        if not idempotency_key:
            raise ValueError("IDEMPOTENCY_KEY_REQUIRED")

        http_managed = has_request_context() and getattr(g, "active_idempotency_key", None) == idempotency_key
        sqlite_guard = _SQLITE_CONFIRM_LOCK if db.engine.dialect.name == "sqlite" else nullcontext()

        with sqlite_guard:
            if not http_managed:
                existing_idem = IdempotencyKey.query.filter_by(
                    store_id=store_id, idempotency_key=idempotency_key
                ).first()
                if existing_idem and existing_idem.response_status == 200:
                    return json.loads(existing_idem.response_body)

            draft_obj = DraftBill.query.filter_by(
                draft_bill_id=draft_bill_id, store_id=store_id
            ).with_for_update().first()
            if not draft_obj:
                raise ValueError("DRAFT_BILL_NOT_FOUND")

            draft = draft_obj.to_dict()
            effective_customer_id = customer_id or draft.get('customer_id')
            cust_obj = None
            if effective_customer_id is not None:
                cust_obj = Customer.query.filter_by(customer_id=effective_customer_id, store_id=store_id).first()
                if not cust_obj:
                    raise ValueError("CUSTOMER_NOT_FOUND")
            norm_payment_status = 'udhaar' if str(payment_status or '').lower() in ('udhaar', 'credit') else 'paid'
            if norm_payment_status == 'udhaar' and not effective_customer_id:
                raise ValueError("CUSTOMER_REQUIRED_FOR_UDHAAR")

            line_items = draft['line_items']
            total_amount = to_money(draft['total'])

            try:
                # Step 1: Aggregate duplicate SKUs and lock Inventory rows in ascending product_id order
                agg_qty = {}
                first_item_name = {}
                for item in line_items:
                    pid = int(item['product_id'])
                    req_q = to_qty(item['quantity'])
                    agg_qty[pid] = to_qty(agg_qty.get(pid, to_qty(0)) + req_q)
                    if pid not in first_item_name:
                        first_item_name[pid] = item['name']

                sorted_pids = sorted(agg_qty.keys())
                locked_inv_map = {}
                for pid in sorted_pids:
                    inv = Inventory.query.filter_by(product_id=pid).with_for_update().first()
                    total_req = agg_qty[pid]
                    if not inv or to_qty(inv.quantity_on_hand) < total_req:
                        available = qty_str(inv.quantity_on_hand) if inv else "0"
                        raise ValueError(
                            f"INSUFFICIENT_STOCK:{pid}:{first_item_name[pid]}:{qty_str(total_req)}:{available}"
                        )
                    locked_inv_map[pid] = inv

                # Step 2: Generate daily invoice number atomically in IST (Asia/Kolkata = UTC+05:30) under row lock
                ist_now = datetime.now(IST_TZ)
                ist_date_iso = ist_now.strftime('%Y-%m-%d')
                ist_date_compact = ist_now.strftime('%Y%m%d')
                store_obj = Store.query.filter_by(store_id=store_id).with_for_update().first()
                if not store_obj:
                    raise ValueError("STORE_NOT_FOUND")
                if store_obj.daily_invoice_date != ist_date_iso:
                    store_obj.daily_invoice_date = ist_date_iso
                    store_obj.daily_invoice_seq = 1
                else:
                    store_obj.daily_invoice_seq = (store_obj.daily_invoice_seq or 0) + 1
                invoice_number = f"INV-{ist_date_compact}-{store_obj.daily_invoice_seq:04d}"

                # Step 3: Create Transaction row
                txn = Transaction(
                    store_id=store_id,
                    customer_id=effective_customer_id,
                    total=total_amount,
                    payment_status=norm_payment_status,
                    invoice_number=invoice_number,
                    created_by_user_id=user_id
                )
                db.session.add(txn)
                db.session.flush()

                # Step 4: Create TransactionItem rows & deduct stock
                for item in line_items:
                    product_id = item['product_id']
                    qty = Decimal(str(item['quantity']))
                    u_price = Decimal(str(item['unit_price']))
                    l_total = Decimal(str(item['line_total']))

                    ti = TransactionItem(
                        txn_id=txn.txn_id,
                        product_id=product_id,
                        quantity=qty,
                        unit_price=u_price,
                        line_total=l_total
                    )
                    db.session.add(ti)

                    inv = locked_inv_map[int(product_id)]
                    previous_stock = to_qty(inv.quantity_on_hand)
                    inv.quantity_on_hand = to_qty(previous_stock - qty)

                    # Log signed inventory movement (negative quantity on SALE)
                    movement = InventoryMovement(
                        store_id=store_id,
                        product_id=product_id,
                        movement_type='SALE',
                        quantity=to_qty(-qty),
                        previous_stock=previous_stock,
                        new_stock=inv.quantity_on_hand,
                        reason=f"Sale Invoice {invoice_number}"
                    )
                    db.session.add(movement)

                # Step 5: If Udhaar, add Khata credit entry
                new_khata_balance = None
                if norm_payment_status == 'udhaar':
                    KhataEngine.add_credit_entry(
                        customer_id=effective_customer_id,
                        store_id=store_id,
                        user_id=user_id,
                        amount=total_amount,
                        txn_id=txn.txn_id
                    )
                    db.session.flush()
                    new_khata_balance = to_money(KhataEngine.get_customer_balance(effective_customer_id))

                # Remove draft bill from DB
                db.session.delete(draft_obj)

                response_payload = {
                    "message": "Bill confirmed successfully.",
                    "txn_id": txn.txn_id,
                    "invoice_number": invoice_number,
                    "total": to_money(total_amount),
                    "payment_status": payment_status,
                    "customer_id": effective_customer_id,
                    "customer_name": cust_obj.name if cust_obj else None,
                    "customer_phone": cust_obj.phone if cust_obj else None,
                    "new_khata_balance": new_khata_balance
                }

                # Cache idempotency result in DB when not already managed by HTTP middleware
                if not http_managed:
                    req_hash = hashlib.sha256(
                        f"confirm:{store_id}:{draft_bill_id}:{norm_payment_status}:{effective_customer_id}".encode("utf-8")
                    ).hexdigest()
                    idempotency_obj = IdempotencyKey(
                        store_id=store_id,
                        idempotency_key=idempotency_key,
                        endpoint="/internal/billing/confirm",
                        request_hash=req_hash,
                        response_status=200,
                        response_body=decimal_json_dumps(response_payload),
                        created_at=datetime.now(timezone.utc),
                        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
                    )
                    db.session.add(idempotency_obj)
                db.session.commit()

                return response_payload

            except Exception as e:
                db.session.rollback()
                raise e
