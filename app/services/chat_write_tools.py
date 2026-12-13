import json
import uuid
import re
from urllib.parse import quote
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple

from app.extensions import db
from app.models import (
    Product, Inventory, InventoryMovement, Customer, Transaction, TransactionItem,
    DraftBill, ChatSession, PriceChangeLog
)
from app.services.inventory_engine import InventoryEngine
from app.services.khata_engine import KhataEngine
from app.services.billing_engine import BillingEngine
from app.services.product_matching import ProductMatchingEngine
from app.services.chat_cart_engine import ChatCartEngine
from app.services.gemini_limiter import RoleForbiddenError
from app.services.chat_formatters import amount_to_words, validate_and_format_amount
from app.utils.decimal_math import decimal_json_dumps, money_str, qty_str, to_money, to_qty

CONFIRM_REQUIRED_TOOLS = frozenset({
    'tool_manage_stock',
    'tool_stock_in',
    'tool_set_price',
    'tool_manage_khata',
    'tool_confirm_bill',
    'tool_set_bill_mode',
    'tool_add_customer',
    'tool_add_product',
    'tool_clear_cart',
})

IMMEDIATE_WRITE_TOOLS = frozenset({
    'tool_send_receipt',
    'tool_add_item_to_bill',
    'tool_remove_last_item',
    'tool_update_cart_item_quantity',
    'tool_remove_cart_item',
    'tool_undo_last_cart_edit',
    'tool_log_lost_sale',
})

HIGH_RISK_TOOLS = frozenset({
    'tool_manage_stock',
    'tool_stock_in',
    'tool_set_price',
    'tool_manage_khata',
    'tool_confirm_bill',
    'tool_set_bill_mode',
    'tool_add_product',
    'multi_action',
})

LOW_RISK_TOOLS = frozenset({
    'tool_add_customer',
    'tool_clear_cart',
})


class ChatWriteTools:
    """Implementation of the 14 write tools and proposal generation."""

    # ─────────────────────────────────────────────────────────────────────────
    # 14 WRITE TOOLS
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def write_tool_manage_stock(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """W1: Adjusts product stock in store using InventoryEngine."""
        if user_role != 'owner':
            raise RoleForbiddenError("Only store owners can manage stock.")

        product_name = params.get('product_name')
        mode = (params.get('mode') or 'set').lower().strip()
        value = to_qty(params.get('value', 0))

        match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=product_name)
        if not match.get("matched") or not match.get("product"):
            raise ValueError(f"Product '{product_name}' not found.")

        product = match["product"]
        inv = Inventory.query.filter_by(product_id=product.product_id).first()
        current_stock = to_qty(inv.quantity_on_hand) if inv else to_qty(0)

        if mode == 'set':
            delta = to_qty(value - current_stock)
        elif mode == 'add':
            delta = value
        elif mode == 'subtract':
            delta = to_qty(-value)
        else:
            raise ValueError(f"Invalid mode '{mode}' for tool_manage_stock.")

        InventoryEngine.adjust_stock(
            store_id=store_id,
            product_id=product.product_id,
            user_id=user_id,
            quantity_delta=delta,
            reason=f"Chotu voice/chat adjustment: {mode} {qty_str(value)}"
        )

        new_stock = to_qty(current_stock + delta)
        return {
            "success": True,
            "product_id": product.product_id,
            "product_name": product.name,
            "mode": mode,
            "old_stock": current_stock,
            "new_stock": new_stock,
            "unit": product.unit
        }

    @classmethod
    def write_tool_stock_in(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """Maal Aaya stock-in executed strictly after owner confirmation (R-2)."""
        if user_role != 'owner':
            raise RoleForbiddenError("Only store owners can record stock-in.")

        product_name = params.get('product_name')
        qty_dec = to_qty(params.get('quantity', 0))
        cost_val = params.get('unit_cost_price')
        supplier_name = params.get('supplier_name')

        match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=product_name)
        if not match.get("matched") or not match.get("product"):
            raise ValueError(f"Product '{product_name}' not found.")

        product = match["product"]
        from app.services.stock_in_service import StockInService
        res = StockInService.process_stock_in(
            store_id=store_id,
            user_id=user_id,
            items=[{
                "product_id": product.product_id,
                "quantity": qty_dec,
                "unit_cost_price": cost_val,
                "supplier_name": supplier_name,
                "reason": "Chotu Maal Aaya confirmed stock-in",
            }],
            source="voice",
        )
        mov = res["movements"][0]
        return {
            "success": True,
            "product_id": product.product_id,
            "product_name": product.name,
            "quantity_added": mov["quantity"],
            "new_stock": mov["new_stock"],
            "unit_cost_price": mov["unit_cost_price"],
            "margin_alerts": res["margin_alerts"],
        }

    @classmethod
    def write_tool_log_lost_sale(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """Nahi Tha: logs unfulfilled demand (OWNER or HELPER)."""
        from app.services.lost_sale_service import LostSaleService
        raw_name = params.get('raw_spoken_name') or params.get('product_name') or ''
        qty = params.get('requested_qty', params.get('quantity', 1))
        return LostSaleService.log_lost_sale(
            store_id=store_id,
            user_id=user_id,
            raw_spoken_name=raw_name,
            requested_qty=qty,
            product_id=params.get('product_id'),
            source='voice',
        )

    @classmethod
    def write_tool_set_price(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """W2: Updates product price and logs to PriceChangeLog."""
        if user_role != 'owner':
            raise RoleForbiddenError("Only store owners can change prices.")

        product_name = params.get('product_name')
        new_price = to_money(params.get('new_price', 0))
        if new_price <= 0:
            raise ValueError("Price must be greater than zero.")

        match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=product_name)
        if not match.get("matched") or not match.get("product"):
            raise ValueError(f"Product '{product_name}' not found.")

        product = match["product"]
        old_price = to_money(product.price)

        is_large_change = (abs(new_price - old_price) / old_price > Decimal('0.5')) if old_price > 0 else False

        product.price = new_price
        log_entry = PriceChangeLog(
            store_id=store_id,
            product_id=product.product_id,
            old_price=old_price,
            new_price=new_price,
            changed_by_user_id=user_id
        )
        db.session.add(log_entry)
        db.session.commit()

        return {
            "success": True,
            "product_id": product.product_id,
            "product_name": product.name,
            "old_price": old_price,
            "new_price": new_price,
            "warning": "Price changed by more than 50%" if is_large_change else None
        }

    @classmethod
    def write_tool_manage_khata(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """W3: Records payment (owner/helper) or credit (owner-only) on customer ledger."""
        khata_type = (params.get('type') or 'payment').lower().strip()
        if khata_type == 'credit' and user_role != 'owner':
            raise RoleForbiddenError(
                "Only store owners can manually add khata credit. Helpers may only record payments."
            )

        customer_name = params.get('customer_name')
        amt_dec = to_money(params.get('amount', 0))
        if amt_dec <= 0 or amt_dec > Decimal('100000'):
            raise ValueError("Amount must be between 1 and 100,000.")

        amount_words = amount_to_words(amt_dec, lang=kwargs.get('lang', 'hi'))
        amount_formatted = validate_and_format_amount(amt_dec, lang=kwargs.get('lang', 'hi'))

        cust = Customer.query.filter(
            Customer.store_id == store_id,
            Customer.name.ilike(f"%{customer_name.strip()}%")
        ).first()
        if not cust:
            raise ValueError(f"Customer '{customer_name}' not found.")

        old_balance = to_money(KhataEngine.get_customer_balance(cust.customer_id))
        overpayment_warning = False

        if khata_type == 'payment':
            if amt_dec > old_balance and old_balance > 0:
                overpayment_warning = True
            KhataEngine.add_payment_entry(
                customer_id=cust.customer_id,
                store_id=store_id,
                user_id=user_id,
                amount=amt_dec
            )
        elif khata_type == 'credit':
            KhataEngine.add_credit_entry(
                customer_id=cust.customer_id,
                store_id=store_id,
                user_id=user_id,
                amount=amt_dec
            )
        else:
            raise ValueError(f"Invalid khata type '{khata_type}'. Use 'payment' or 'credit'.")

        db.session.commit()
        new_balance = to_money(KhataEngine.get_customer_balance(cust.customer_id))

        return {
            "success": True,
            "customer_id": cust.customer_id,
            "customer_name": cust.name,
            "type": khata_type,
            "amount": amt_dec,
            "amount_words": amount_words,
            "amount_formatted": amount_formatted,
            "old_balance": old_balance if user_role == 'owner' else None,
            "new_balance": new_balance if user_role == 'owner' else None,
            "overpayment_warning": overpayment_warning
        }

    @classmethod
    def write_tool_confirm_bill(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        idempotency_key: str = None,
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W4: Finalizes draft bill atomically via BillingEngine."""
        payment_status = (params.get('payment_status') or 'cash').lower().strip()
        if payment_status in ('credit', 'udhar'):
            payment_status = 'udhaar'

        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        if not draft_id:
            last_draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.created_at.desc()).first()
            if last_draft:
                draft_id = last_draft.draft_bill_id
        if not draft_id:
            raise ValueError("DRAFT_BILL_NOT_FOUND")

        customer_name = params.get('customer_name')
        customer_id = None
        if customer_name:
            cust = Customer.query.filter(
                Customer.store_id == store_id,
                Customer.name.ilike(f"%{customer_name.strip()}%")
            ).first()
            if cust:
                customer_id = cust.customer_id

        # Check udhaar customer requirement
        draft_obj = DraftBill.query.filter_by(draft_bill_id=draft_id, store_id=store_id).first()
        eff_cust_id = customer_id or (draft_obj.customer_id if draft_obj else None)
        if payment_status == 'udhaar' and not eff_cust_id:
            raise ValueError("CUSTOMER_REQUIRED_FOR_UDHAAR")

        idem_key = idempotency_key or f"confirm_{draft_id}"
        res = BillingEngine.confirm_bill(
            store_id=store_id,
            user_id=user_id,
            draft_bill_id=draft_id,
            payment_status=payment_status,
            customer_id=eff_cust_id,
            idempotency_key=idem_key
        )

        # Mask balance for helper
        if user_role != 'owner' and isinstance(res, dict):
            res['new_khata_balance'] = None

        return res

    @classmethod
    def write_tool_set_bill_mode(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W5: Updates draft payment mode and attaches customer."""
        payment_status = (params.get('payment_status') or 'cash').lower().strip()
        if payment_status in ('credit', 'udhar'):
            payment_status = 'udhaar'

        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        if not draft_id:
            last_draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.created_at.desc()).first()
            if last_draft:
                draft_id = last_draft.draft_bill_id
        if not draft_id:
            raise ValueError("DRAFT_BILL_NOT_FOUND")

        draft = DraftBill.query.filter_by(draft_bill_id=draft_id, store_id=store_id).first()
        if not draft:
            raise ValueError("Draft bill not found.")

        customer_name = params.get('customer_name')
        if customer_name:
            cust = Customer.query.filter(
                Customer.store_id == store_id,
                Customer.name.ilike(f"%{customer_name.strip()}%")
            ).first()
            if cust:
                draft.customer_id = cust.customer_id

        if payment_status == 'udhaar' and not draft.customer_id:
            return {
                "success": False,
                "needs_clarification": True,
                "message": "Udhaar ke liye customer ka naam bataiye."
            }

        # Store mode in warnings or metadata
        db.session.commit()
        return {
            "success": True,
            "draft_bill_id": draft.draft_bill_id,
            "payment_status": payment_status,
            "customer_id": draft.customer_id
        }

    @classmethod
    def write_tool_send_receipt(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """W6: Generates a wa.me share URL for the latest or specified invoice."""
        txn_id = params.get('txn_id')
        if txn_id:
            txn = Transaction.query.filter_by(txn_id=txn_id, store_id=store_id).first()
        else:
            txn = Transaction.query.filter_by(store_id=store_id)\
                .filter(Transaction.voided_at.is_(None))\
                .order_by(Transaction.created_at.desc()).first()

        if not txn:
            return {"success": False, "reply": "Koi bill nahi mila."}

        customer_name = params.get('customer_name')
        cust = None
        if customer_name:
            cust = Customer.query.filter(
                Customer.store_id == store_id,
                Customer.name.ilike(f"%{customer_name.strip()}%")
            ).first()
        elif txn.customer_id:
            cust = db.session.get(Customer, txn.customer_id)

        phone = cust.phone if cust else None
        if not phone:
            return {"success": False, "reply": "Customer ka phone number nahi mila."}

        clean_phone = re.sub(r'\D', '', phone)
        if len(clean_phone) == 10:
            clean_phone = f"91{clean_phone}"

        msg = f"Namaste! Bill #{txn.invoice_number}, Total: ₹{money_str(txn.total)}. Dhanyawad!"
        share_url = f"https://wa.me/{clean_phone}?text={quote(msg)}"

        return {
            "success": True,
            "share_url": share_url,
            "phone": phone,
            "txn_id": txn.txn_id,
            "invoice_number": txn.invoice_number,
            "reply": f"WhatsApp receipt link: {share_url}"
        }

    @classmethod
    def write_tool_add_customer(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """W7: Adds a customer, checking for duplicate name or phone."""
        name = (params.get('name') or '').strip()
        phone = (params.get('phone') or '').strip() or None
        if not name:
            raise ValueError("Customer name is required.")

        query = Customer.query.filter(Customer.store_id == store_id)
        if phone:
            existing = query.filter((Customer.name.ilike(name)) | (Customer.phone == phone)).first()
        else:
            existing = query.filter(Customer.name.ilike(name)).first()

        is_duplicate = bool(existing)
        if existing:
            cust = existing
            warning = f"Customer '{cust.name}' pehle se maujood hai."
        else:
            cust = Customer(store_id=store_id, name=name, phone=phone)
            db.session.add(cust)
            db.session.commit()
            warning = None

        return {
            "success": True,
            "customer_id": cust.customer_id,
            "name": cust.name,
            "phone": cust.phone,
            "is_duplicate": is_duplicate,
            "warning": warning
        }

    @classmethod
    def write_tool_add_product(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """W8: Owner-only creation of product and initial inventory."""
        if user_role != 'owner':
            raise RoleForbiddenError("Only store owners can add products.")

        name = (params.get('name') or '').strip()
        if not name:
            raise ValueError("Product name is required.")

        price = to_money(params.get('price', 0))
        if price <= 0:
            raise ValueError("Price must be greater than zero.")

        unit = (params.get('unit') or 'unit').strip()
        cost_price = params.get('cost_price')
        opening_stock = to_qty(params.get('opening_stock', 0), default=to_qty(0))

        existing = Product.query.filter_by(store_id=store_id, name=name, is_active=True).first()
        if existing:
            raise ValueError(f"Product '{name}' pehle se maujood hai.")

        prod = Product(
            store_id=store_id,
            name=name,
            price=price,
            unit=unit,
            cost_price=to_money(cost_price) if cost_price is not None else None,
            is_active=True
        )
        db.session.add(prod)
        db.session.flush()

        inv = Inventory(
            product_id=prod.product_id,
            quantity_on_hand=opening_stock,
            low_stock_threshold=Decimal('5.000')
        )
        db.session.add(inv)
        if opening_stock != 0:
            db.session.add(
                InventoryMovement(
                    store_id=store_id,
                    product_id=prod.product_id,
                    movement_type='STOCK_IN',
                    quantity=opening_stock,
                    previous_stock=to_qty(0),
                    new_stock=opening_stock,
                    reason="Opening stock via assistant",
                )
            )
        db.session.commit()

        return {
            "success": True,
            "product_id": prod.product_id,
            "name": prod.name,
            "price": to_money(prod.price),
            "unit": prod.unit,
            "opening_stock": opening_stock
        }

    # ─────────────────────────────────────────────────────────────────────────
    # CART TOOLS (W9–W14)
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def write_tool_add_item_to_bill(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        turn_id: str = "turn_default",
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W9: Adds items to active draft bill."""
        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        items = params.get('items', [])
        return ChatCartEngine.add_item_to_bill(
            store_id=store_id,
            items=items,
            draft_bill_id=draft_id,
            turn_id=turn_id
        )

    @classmethod
    def write_tool_remove_last_item(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        turn_id: str = "turn_default",
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W10: Removes the most recently added line item from active draft."""
        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        if not draft_id:
            last_draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.created_at.desc()).first()
            if last_draft:
                draft_id = last_draft.draft_bill_id
        return ChatCartEngine.remove_last_item(
            store_id=store_id,
            draft_bill_id=draft_id,
            turn_id=turn_id
        )

    @classmethod
    def write_tool_update_cart_item_quantity(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        turn_id: str = "turn_default",
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W11: Updates quantity of item in draft bill."""
        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        if not draft_id:
            last_draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.created_at.desc()).first()
            if last_draft:
                draft_id = last_draft.draft_bill_id
        product_name = params.get('product_name')
        quantity = to_qty(params.get('quantity', 1))
        return ChatCartEngine.update_cart_item_quantity(
            store_id=store_id,
            draft_bill_id=draft_id,
            product_name=product_name,
            quantity=quantity,
            turn_id=turn_id
        )

    @classmethod
    def write_tool_remove_cart_item(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        turn_id: str = "turn_default",
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W12: Removes item by position from end or product name."""
        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        if not draft_id:
            last_draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.created_at.desc()).first()
            if last_draft:
                draft_id = last_draft.draft_bill_id
        target = params.get('target') or params.get('position_from_end') or params.get('product_name')
        quantity = params.get('quantity')
        lang = kwargs.get('lang', 'hi')
        return ChatCartEngine.remove_cart_item(
            store_id=store_id,
            draft_bill_id=draft_id,
            target=target,
            quantity=quantity,
            turn_id=turn_id,
            lang=lang
        )

    @classmethod
    def write_tool_undo_last_cart_edit(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W13: Undoes the most recent turn's cart edits using undo snapshot."""
        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        if not draft_id:
            last_draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.created_at.desc()).first()
            if last_draft:
                draft_id = last_draft.draft_bill_id
        return ChatCartEngine.undo_last_cart_edit(
            store_id=store_id,
            draft_bill_id=draft_id
        )

    @classmethod
    def write_tool_clear_cart(
        cls,
        params: dict,
        store_id: int,
        user_id: int,
        turn_id: str = "turn_default",
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """W14: Clears cart items without deleting draft row; undoable."""
        draft_id = params.get('draft_bill_id') or active_draft_bill_id
        if not draft_id:
            last_draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.created_at.desc()).first()
            if last_draft:
                draft_id = last_draft.draft_bill_id
        return ChatCartEngine.clear_cart(
            store_id=store_id,
            draft_bill_id=draft_id,
            turn_id=turn_id
        )

    # ─────────────────────────────────────────────────────────────────────────
    # DISPATCHER & PROPOSAL GENERATION
    # ─────────────────────────────────────────────────────────────────────────

    WRITE_TOOL_NAMES = frozenset({
        'tool_manage_stock',
        'tool_stock_in',
        'tool_log_lost_sale',
        'tool_set_price',
        'tool_manage_khata',
        'tool_confirm_bill',
        'tool_set_bill_mode',
        'tool_send_receipt',
        'tool_add_customer',
        'tool_add_product',
        'tool_add_item_to_bill',
        'tool_remove_last_item',
        'tool_update_cart_item_quantity',
        'tool_remove_cart_item',
        'tool_undo_last_cart_edit',
        'tool_clear_cart',
    })

    @classmethod
    def execute_write_tool(
        cls,
        tool_name: str,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        **kwargs
    ) -> Dict[str, Any]:
        """Dispatches an incoming write tool call to its handler."""
        handler = getattr(cls, f"write_{tool_name}", None)
        if not handler:
            raise ValueError(f"Unknown write tool '{tool_name}'")
        return handler(
            params=params,
            store_id=store_id,
            user_id=user_id,
            user_role=user_role,
            **kwargs
        )

    @classmethod
    def format_action_preview(
        cls,
        tool_name: str,
        params: dict,
        store_id: int,
        user_role: str,
        lang: str = 'hi'
    ) -> str:
        """Formats localized confirmation prompt for a proposed write action."""
        if tool_name == 'tool_manage_stock':
            p_name = params.get('product_name')
            mode = (params.get('mode') or 'set').lower()
            val = to_qty(params.get('value', 0))
            match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=p_name)
            prod = match.get("product")
            unit = prod.unit if prod else "unit"
            inv = Inventory.query.filter_by(product_id=prod.product_id).first() if prod else None
            old_stock = to_qty(inv.quantity_on_hand) if inv else to_qty(0)

            if mode == 'set':
                new_stock = val
            elif mode == 'add':
                new_stock = to_qty(old_stock + val)
            else:
                new_stock = to_qty(old_stock - val)

            if lang == 'mr':
                return f"{prod.name if prod else p_name} चा साठा {qty_str(old_stock)} वरून {qty_str(new_stock)} {unit} करावा का?"
            return f"{prod.name if prod else p_name} ka stock {qty_str(old_stock)} se badal kar {qty_str(new_stock)} {unit} kar dein? Confirm karein?"

        elif tool_name == 'tool_set_price':
            p_name = params.get('product_name')
            new_price = to_money(params.get('new_price', 0))
            match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=p_name)
            prod = match.get("product")
            old_price = to_money(prod.price) if prod else Decimal('0.00')
            warn_txt = ""
            if old_price > 0 and abs(new_price - old_price) / old_price > Decimal('0.5'):
                warn_txt = " (Dhyan dein: 50% se zyada farak hai!)"

            if lang == 'mr':
                return f"{prod.name if prod else p_name} ची किंमत ₹{money_str(old_price)} वरून ₹{money_str(new_price)} करावी का?{warn_txt}"
            return f"{prod.name if prod else p_name} ka price ₹{money_str(old_price)} se badal kar ₹{money_str(new_price)} kar dein?{warn_txt} Confirm karein?"

        elif tool_name == 'tool_manage_khata':
            c_name = params.get('customer_name')
            amt_dec = to_money(params.get('amount', 0))
            k_type = (params.get('type') or 'payment').lower()
            words = amount_to_words(amt_dec, lang=lang)
            fmt_amt = validate_and_format_amount(amt_dec, lang=lang)
            type_label = "udhaar" if k_type == 'credit' else "jama"

            if lang == 'mr':
                return f"{c_name} यांच्या खात्यावर {words} ({fmt_amt}) {type_label} नोंदवावे का?"
            return f"{c_name} ke khate me {words} ({fmt_amt}) {type_label} record kar dein? Confirm karein?"

        elif tool_name == 'tool_confirm_bill':
            p_status = (params.get('payment_status') or 'cash').lower()
            if lang == 'mr':
                return f"बिल finalize करायचे का? (Payment: {p_status})"
            return f"Bill confirm kar dein? (Payment: {p_status})"

        elif tool_name == 'tool_set_bill_mode':
            p_status = (params.get('payment_status') or 'cash').lower()
            c_name = params.get('customer_name', '')
            cust_suffix = f" for {c_name}" if c_name else ""
            if lang == 'mr':
                return f"बिलाची पद्धत '{p_status}'{cust_suffix} करावी का?"
            return f"Bill mode '{p_status}'{cust_suffix} set kar dein?"

        elif tool_name == 'tool_add_customer':
            name = params.get('name')
            phone = params.get('phone') or 'N/A'
            existing = Customer.query.filter(
                Customer.store_id == store_id,
                Customer.name.ilike(name.strip())
            ).first()
            dup_warn = " (Ye naam pehle se maujood hai!)" if existing else ""
            if lang == 'mr':
                return f"नवीन ग्राहक '{name}' (फोन: {phone}) जोडावा का?{dup_warn}"
            return f"Naya customer '{name}' (Phone: {phone}) add kar dein?{dup_warn} Confirm karein?"

        elif tool_name == 'tool_add_product':
            name = params.get('name')
            price = to_money(params.get('price', 0))
            unit = params.get('unit', 'unit')
            if lang == 'mr':
                return f"नवीन उत्पादन '{name}' (किंमत: ₹{money_str(price)}, Unit: {unit}) जोडावे का?"
            return f"Naya product '{name}' (Price: ₹{money_str(price)}, Unit: {unit}) add kar dein? Confirm karein?"

        elif tool_name == 'tool_stock_in':
            p_name = params.get('product_name')
            qty_dec = to_qty(params.get('quantity', 0))
            cp_raw = params.get('unit_cost_price')
            cp_txt = f" at ₹{money_str(to_money(cp_raw))}" if cp_raw is not None else ""
            match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=p_name)
            prod = match.get("product")
            label = prod.name if prod else p_name
            unit = prod.unit if prod else "unit"
            if lang == 'mr':
                return f"माल आवक DRAFT: {label} (+{qty_str(qty_dec)} {unit}{cp_txt}) खात्यात जमा करावा का?"
            return f"Maal Aaya DRAFT: {label} +{qty_str(qty_dec)} {unit}{cp_txt} stock me add karein? Confirm karein?"

        elif tool_name == 'tool_clear_cart':
            if lang == 'mr':
                return "कार्टमधील सर्व वस्तू काढून टाकायच्या का?"
            return "Cart ke saare items hata dein? Confirm karein?"

        return f"Action {tool_name} execute karein?"

    @classmethod
    def propose_action(
        cls,
        session: ChatSession,
        action_items: List[Dict[str, Any]],
        user_role: str,
        lang: str = 'hi'
    ) -> Dict[str, Any]:
        """
        Creates a pending confirmation proposal card on session [v7].
        Resolves before-values and entity IDs optimistically.
        """
        if not action_items:
            raise ValueError("No action items to propose.")

        pending_id = f"pen_{uuid.uuid4().hex[:12]}"
        previews = []

        # Populate optimistic before values and resolved IDs
        for item in action_items:
            t_name = item.get('tool')
            p = item.get('params', {})

            if t_name in ('tool_manage_stock', 'tool_set_price'):
                p_name = p.get('product_name')
                match = ProductMatchingEngine.match_product(store_id=session.store_id, raw_text=p_name)
                if match.get("matched") and match.get("product"):
                    item['resolved_product_id'] = match["product"].product_id
                    session.last_referenced_product_id = match["product"].product_id
                    if t_name == 'tool_manage_stock':
                        inv = Inventory.query.filter_by(product_id=match["product"].product_id).first()
                        item['before'] = to_qty(inv.quantity_on_hand) if inv else to_qty(0)
                    elif t_name == 'tool_set_price':
                        item['before'] = to_money(match["product"].price)

            elif t_name == 'tool_manage_khata':
                c_name = p.get('customer_name')
                cust = Customer.query.filter(
                    Customer.store_id == session.store_id,
                    Customer.name.ilike(f"%{c_name.strip()}%")
                ).first()
                if cust:
                    item['resolved_customer_id'] = cust.customer_id
                    session.last_referenced_customer_id = cust.customer_id
                    item['before'] = to_money(KhataEngine.get_customer_balance(cust.customer_id))

            previews.append(cls.format_action_preview(t_name, p, session.store_id, user_role, lang=lang))

        composite_reply = " Aur ".join(previews)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

        session.state = 'awaiting_confirm'
        session.pending_id = pending_id
        session.pending_tool = action_items[0]['tool'] if len(action_items) == 1 else 'multi_action'
        session.pending_params = decimal_json_dumps(action_items)
        session.pending_reply = composite_reply
        session.pending_expires_at = expires_at
        db.session.commit()

        is_high_risk = any(a.get('tool') in HIGH_RISK_TOOLS for a in action_items)

        return {
            "state": "awaiting_confirm",
            "pending_id": pending_id,
            "reply": composite_reply,
            "actions": action_items,
            "expires_at": expires_at.isoformat(),
            "is_high_risk": is_high_risk
        }
