from decimal import Decimal
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from sqlalchemy import func
from app.extensions import db
from app.models import (
    Product, Inventory, Customer, Transaction, TransactionItem,
    DraftBill, Store
)
from app.services.khata_engine import KhataEngine
from app.services.billing_engine import BillingEngine
from app.services.product_matching import ProductMatchingEngine
from app.services.date_resolver import resolve_date_range
from app.services.gemini_limiter import RoleForbiddenError
from app.services.chat_formatters import (
    format_stock_reply,
    format_sales_reply,
    format_profit_reply,
    format_low_stock_reply,
    format_khata_balance_reply,
    format_cart_summary_reply,
    format_last_bill_reply,
    format_top_products_reply,
    format_udhaar_customers_reply,
)

# Complete role mapping catalogue
TOOL_ROLES = {
    # 9 Read Tools
    'tool_stock_query':               ['owner', 'helper'],
    'tool_sales_query':               ['owner'],
    'tool_profit_query':              ['owner'],
    'tool_low_stock_query':           ['owner', 'helper'],
    'tool_khata_balance':             ['owner'],
    'tool_cart_summary':              ['owner', 'helper'],
    'tool_last_bill':                 ['owner', 'helper'],
    'tool_top_products':              ['owner'],
    'tool_list_udhaar_customers':     ['owner'],
    'tool_smart_buy_plan':            ['owner'],
    # 14 Write Tools
    'tool_manage_stock':              ['owner'],
    'tool_stock_in':                  ['owner'],
    'tool_log_lost_sale':             ['owner', 'helper'],
    'tool_set_price':                 ['owner'],
    'tool_manage_khata':              ['owner', 'helper'],  # subject to param-level check on type
    'tool_confirm_bill':              ['owner', 'helper'],
    'tool_set_bill_mode':             ['owner', 'helper'],
    'tool_send_receipt':              ['owner', 'helper'],
    'tool_add_customer':              ['owner', 'helper'],
    'tool_add_product':               ['owner'],
    'tool_add_item_to_bill':          ['owner', 'helper'],
    'tool_remove_last_item':          ['owner', 'helper'],
    'tool_update_cart_item_quantity': ['owner', 'helper'],
    'tool_remove_cart_item':          ['owner', 'helper'],
    'tool_undo_last_cart_edit':       ['owner', 'helper'],
    'tool_clear_cart':                ['owner', 'helper'],
}

READ_TOOLS = frozenset({
    'tool_stock_query',
    'tool_sales_query',
    'tool_profit_query',
    'tool_low_stock_query',
    'tool_khata_balance',
    'tool_cart_summary',
    'tool_last_bill',
    'tool_top_products',
    'tool_list_udhaar_customers',
    'tool_smart_buy_plan',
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

class ToolRouter:
    @classmethod
    def check_role(cls, tool_name: str, params: dict, user_role: str):
        """
        Enforces RBAC including multi_action expansion and parameter-level checks.
        Raises RoleForbiddenError on unauthorized tool usage.
        """
        if tool_name == 'multi_action':
            inner_actions = params.get('actions', [])
            for action in inner_actions:
                cls.check_role(action.get('tool'), action.get('params', {}), user_role)
            return

        allowed_roles = TOOL_ROLES.get(tool_name)
        if not allowed_roles or user_role not in allowed_roles:
            raise RoleForbiddenError(f"Role '{user_role}' not permitted for tool '{tool_name}'.")

        # Param-level check for manual khata credit
        if tool_name == 'tool_manage_khata':
            khata_type = (params.get('type') or '').lower().strip()
            if khata_type == 'credit' and user_role != 'owner':
                raise RoleForbiddenError(
                    "Only store owners can manually add khata credit. Helpers may only record payments."
                )

    # ─────────────────────────────────────────────────────────────────────────
    # 9 READ TOOLS IMPLEMENTATIONS
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def tool_stock_query(product_name: str, store_id: int, lang: str = 'hi') -> Dict[str, Any]:
        """Reads current on-hand inventory for a product."""
        if not product_name:
            return {"success": False, "reply": "Product ka naam bataiye."}

        match_res = ProductMatchingEngine.match_product(store_id=store_id, raw_text=product_name)
        if not match_res.get("matched") or not match_res.get("product"):
            return {
                "success": False,
                "product_found": False,
                "reply": f"'{product_name}' dukan me nahi mila."
            }

        product = match_res["product"]
        from app.utils.decimal_math import to_money, to_qty
        inv = Inventory.query.filter_by(product_id=product.product_id).first()
        qty = to_qty(inv.quantity_on_hand) if inv else to_qty(0)
        reply = format_stock_reply(product.name, qty, product.unit, lang=lang)

        return {
            "success": True,
            "product_found": True,
            "product_id": product.product_id,
            "product_name": product.name,
            "quantity_on_hand": qty,
            "unit": product.unit,
            "price": to_money(product.price),
            "reply": reply
        }

    @staticmethod
    def tool_sales_query(date_range: str, store_id: int, user_role: str, n: int = None, lang: str = 'hi') -> Dict[str, Any]:
        """Owner-only financial sales summary across an IST-aware date window."""
        ToolRouter.check_role('tool_sales_query', {}, user_role)

        start_utc, end_utc, labels = resolve_date_range(date_range, n)
        date_label = labels.get(lang, labels['hi'])

        txns = Transaction.query.filter(
            Transaction.store_id == store_id,
            Transaction.voided_at.is_(None),
            Transaction.created_at >= start_utc,
            Transaction.created_at <= end_utc
        ).all()

        from app.utils.decimal_math import to_money
        total_sales = to_money(sum((to_money(t.total) for t in txns), Decimal('0.00')))
        bill_count = len(txns)
        reply = format_sales_reply(date_label, total_sales, bill_count, lang=lang)

        return {
            "success": True,
            "date_range": date_range,
            "date_label": date_label,
            "total_sales": total_sales,
            "bill_count": bill_count,
            "reply": reply
        }

    @staticmethod
    def tool_profit_query(date_range: str, store_id: int, user_role: str, n: int = None, lang: str = 'hi') -> Dict[str, Any]:
        """Owner-only net profit query; excludes items where cost_price is NULL."""
        ToolRouter.check_role('tool_profit_query', {}, user_role)

        start_utc, end_utc, labels = resolve_date_range(date_range, n)
        date_label = labels.get(lang, labels['hi'])

        items = db.session.query(TransactionItem, Product)\
            .join(Transaction, TransactionItem.txn_id == Transaction.txn_id)\
            .join(Product, TransactionItem.product_id == Product.product_id)\
            .filter(
                Transaction.store_id == store_id,
                Transaction.voided_at.is_(None),
                Transaction.created_at >= start_utc,
                Transaction.created_at <= end_utc
            ).all()

        from app.utils.decimal_math import to_money, to_qty
        total_revenue = Decimal('0.00')
        total_cost = Decimal('0.00')
        excluded_count = 0

        for ti, prod in items:
            if prod.cost_price is None:
                excluded_count += 1
                continue
            line_rev = to_money(ti.line_total)
            line_cost = to_money(to_money(prod.cost_price) * to_qty(ti.quantity))
            total_revenue += line_rev
            total_cost += line_cost

        total_revenue = to_money(total_revenue)
        total_cost = to_money(total_cost)
        total_profit = to_money(total_revenue - total_cost)
        reply = format_profit_reply(date_label, total_profit, total_revenue, excluded_count, lang=lang)

        return {
            "success": True,
            "date_range": date_range,
            "date_label": date_label,
            "total_profit": total_profit,
            "total_revenue": total_revenue,
            "total_cost": total_cost,
            "excluded_items_count": excluded_count,
            "reply": reply
        }

    @staticmethod
    def tool_low_stock_query(store_id: int, lang: str = 'hi') -> Dict[str, Any]:
        """Finds items on or below low stock threshold (<= 5.0 units)."""
        results = db.session.query(Product, Inventory)\
            .join(Inventory, Product.product_id == Inventory.product_id)\
            .filter(
                Product.store_id == store_id,
                Product.is_active == True,
                Inventory.quantity_on_hand <= Decimal('5.0')
            ).order_by(Inventory.quantity_on_hand.asc()).all()

        from app.utils.decimal_math import to_qty
        items_list = []
        for p, inv in results:
            items_list.append({
                "product_id": p.product_id,
                "name": p.name,
                "quantity": to_qty(inv.quantity_on_hand),
                "unit": p.unit
            })

        reply = format_low_stock_reply(items_list, lang=lang)
        return {
            "success": True,
            "count": len(items_list),
            "items": items_list,
            "reply": reply
        }

    @staticmethod
    def tool_khata_balance(customer_name: str, store_id: int, user_role: str, lang: str = 'hi') -> Dict[str, Any]:
        """Owner-only khata balance lookup; rejects helper with RoleForbiddenError."""
        ToolRouter.check_role('tool_khata_balance', {}, user_role)

        if not customer_name:
            return {"success": False, "reply": "Customer ka naam bataiye."}

        cust = Customer.query.filter(
            Customer.store_id == store_id,
            Customer.name.ilike(f"%{customer_name.strip()}%")
        ).first()

        if not cust:
            return {
                "success": False,
                "customer_found": False,
                "reply": f"'{customer_name}' naam ka customer nahi mila."
            }

        from app.utils.decimal_math import to_money
        balance = to_money(KhataEngine.get_customer_balance(cust.customer_id))
        reply = format_khata_balance_reply(cust.name, balance, is_owner=(user_role == 'owner'), lang=lang)

        return {
            "success": True,
            "customer_found": True,
            "customer_id": cust.customer_id,
            "customer_name": cust.name,
            "balance": balance,
            "phone": cust.phone,
            "reply": reply
        }

    @staticmethod
    def tool_cart_summary(store_id: int, active_draft_bill_id: str = None, lang: str = 'hi') -> Dict[str, Any]:
        """Summarizes items and subtotal in the active draft cart."""
        if not active_draft_bill_id:
            reply = format_cart_summary_reply(None, lang=lang)
            return {"success": True, "has_cart": False, "line_items": [], "total": 0.0, "reply": reply}

        draft = BillingEngine.get_draft_bill(active_draft_bill_id, store_id)
        reply = format_cart_summary_reply(draft, lang=lang)

        return {
            "success": True,
            "has_cart": bool(draft and draft.get('line_items')),
            "draft_bill_id": active_draft_bill_id,
            "line_items": draft.get('line_items', []) if draft else [],
            "total": draft.get('total', 0.0) if draft else 0.0,
            "reply": reply
        }

    @staticmethod
    def tool_last_bill(store_id: int, lang: str = 'hi') -> Dict[str, Any]:
        """Fetches last finalized invoice for the store."""
        last_txn = Transaction.query.filter_by(store_id=store_id)\
            .filter(Transaction.voided_at.is_(None))\
            .order_by(Transaction.created_at.desc()).first()

        if not last_txn:
            reply = format_last_bill_reply(None, lang=lang)
            return {"success": True, "bill_found": False, "reply": reply}

        cust_name = None
        if last_txn.customer_id:
            c = db.session.get(Customer, last_txn.customer_id)
            if c:
                cust_name = c.name

        from app.utils.decimal_math import to_money
        txn_dict = {
            "txn_id": last_txn.txn_id,
            "invoice_number": last_txn.invoice_number,
            "total": to_money(last_txn.total),
            "payment_status": last_txn.payment_status,
            "customer_name": cust_name,
            "created_at": last_txn.created_at.isoformat() if last_txn.created_at else None
        }
        reply = format_last_bill_reply(txn_dict, lang=lang)

        return {
            "success": True,
            "bill_found": True,
            "transaction": txn_dict,
            "reply": reply
        }

    @staticmethod
    def tool_top_products(date_range: str, store_id: int, user_role: str, limit: int = 5, n: int = None, lang: str = 'hi') -> Dict[str, Any]:
        """Owner-only top products query sorted by revenue."""
        ToolRouter.check_role('tool_top_products', {}, user_role)

        start_utc, end_utc, labels = resolve_date_range(date_range, n)
        date_label = labels.get(lang, labels['hi'])

        top_rows = db.session.query(
            Product.product_id,
            Product.name,
            Product.unit,
            func.sum(TransactionItem.quantity).label('total_qty'),
            func.sum(TransactionItem.line_total).label('total_rev')
        ).join(Transaction, TransactionItem.txn_id == Transaction.txn_id)\
         .join(Product, TransactionItem.product_id == Product.product_id)\
         .filter(
             Transaction.store_id == store_id,
             Transaction.voided_at.is_(None),
             Transaction.created_at >= start_utc,
             Transaction.created_at <= end_utc
         )\
         .group_by(Product.product_id, Product.name, Product.unit)\
         .order_by(func.sum(TransactionItem.line_total).desc())\
         .limit(limit).all()

        from app.utils.decimal_math import to_money, to_qty
        products_list = []
        for pid, name, unit, qty, rev in top_rows:
            products_list.append({
                "product_id": pid,
                "name": name,
                "unit": unit,
                "quantity": to_qty(qty),
                "revenue": to_money(rev)
            })

        reply = format_top_products_reply(date_label, products_list, lang=lang)
        return {
            "success": True,
            "date_range": date_range,
            "date_label": date_label,
            "products": products_list,
            "reply": reply
        }

    @staticmethod
    def tool_list_udhaar_customers(
        store_id: int,
        user_role: str,
        operation: str = 'list',
        limit: int = None,
        min_balance: Any = None,
        lang: str = 'hi'
    ) -> Dict[str, Any]:
        """Owner-only query of customers with outstanding khata debt."""
        ToolRouter.check_role('tool_list_udhaar_customers', {}, user_role)

        from app.utils.decimal_math import to_money
        customers = Customer.query.filter_by(store_id=store_id).all()
        udhaar_list = []
        total_receivable = Decimal('0.00')

        for c in customers:
            bal = to_money(KhataEngine.get_customer_balance(c.customer_id))
            if bal > 0:
                udhaar_list.append({
                    "customer_id": c.customer_id,
                    "name": c.name,
                    "phone": c.phone,
                    "balance": bal
                })
                total_receivable += bal

        total_receivable = to_money(total_receivable)
        udhaar_list.sort(key=lambda x: x["balance"], reverse=True)

        winners = []
        max_balance = Decimal('0.00')
        if operation == 'max' and udhaar_list:
            max_balance = udhaar_list[0]["balance"]
            winners = [c for c in udhaar_list if c["balance"] == max_balance]

        reply = format_udhaar_customers_reply(
            customers=udhaar_list,
            total_receivable=total_receivable,
            operation=operation,
            limit=limit,
            min_balance=min_balance,
            lang=lang
        )

        return {
            "success": True,
            "operation": operation,
            "total_customers": len(udhaar_list),
            "total_receivable": total_receivable,
            "customers": udhaar_list,
            "winners": winners,
            "max_balance": max_balance,
            "reply": reply
        }

    # ─────────────────────────────────────────────────────────────────────────
    # DISPATCHER
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def execute_read_tool(
        cls,
        tool_name: str,
        params: dict,
        store_id: int,
        user_role: str,
        lang: str = 'hi',
        active_draft_bill_id: str = None
    ) -> Dict[str, Any]:
        """Dispatches an incoming read tool call to its handler."""
        cls.check_role(tool_name, params, user_role)

        if tool_name == 'tool_stock_query':
            return cls.tool_stock_query(params.get('product_name', ''), store_id, lang=lang)
        elif tool_name == 'tool_sales_query':
            return cls.tool_sales_query(
                params.get('date_range', 'today'), store_id, user_role, n=params.get('n'), lang=lang
            )
        elif tool_name == 'tool_profit_query':
            return cls.tool_profit_query(
                params.get('date_range', 'today'), store_id, user_role, n=params.get('n'), lang=lang
            )
        elif tool_name == 'tool_low_stock_query':
            return cls.tool_low_stock_query(store_id, lang=lang)
        elif tool_name == 'tool_khata_balance':
            return cls.tool_khata_balance(params.get('customer_name', ''), store_id, user_role, lang=lang)
        elif tool_name == 'tool_cart_summary':
            return cls.tool_cart_summary(store_id, active_draft_bill_id=active_draft_bill_id, lang=lang)
        elif tool_name == 'tool_last_bill':
            return cls.tool_last_bill(store_id, lang=lang)
        elif tool_name == 'tool_top_products':
            return cls.tool_top_products(
                params.get('date_range', 'today'),
                store_id,
                user_role,
                limit=params.get('limit', 5),
                n=params.get('n'),
                lang=lang
            )
        elif tool_name == 'tool_smart_buy_plan':
            budget = Decimal(str(params.get('budget_inr') or params.get('amount') or '10000'))
            from app.services.smart_buy_engine import compute_store_smart_buy

            plan = compute_store_smart_buy(store_id, budget)
            return {
                "status": "success",
                "tool": "tool_smart_buy_plan",
                "data": plan,
                "spoken_reply": plan["summary_explanation"],
                "message": plan["summary_explanation"],
            }
        elif tool_name == 'tool_list_udhaar_customers':
            return cls.tool_list_udhaar_customers(
                store_id=store_id,
                user_role=user_role,
                operation=params.get('operation', 'list'),
                limit=params.get('limit'),
                min_balance=params.get('min_balance'),
                lang=lang
            )
        else:
            raise ValueError(f"Unknown read tool: '{tool_name}'")

    @classmethod
    def fetch_before_values(cls, tool_name: str, params: dict, store_id: int) -> Any:
        """Fetches the state of the entity before execution for optimistic concurrency checks."""
        from app.utils.decimal_math import to_money, to_qty
        if tool_name == 'tool_manage_stock':
            prod_name = params.get('product_name')
            if prod_name:
                match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=prod_name)
                if match.get("matched") and match.get("product"):
                    inv = Inventory.query.filter_by(product_id=match["product"].product_id).first()
                    return to_qty(inv.quantity_on_hand) if inv else to_qty(0)
            return None

        elif tool_name == 'tool_set_price':
            prod_name = params.get('product_name')
            if prod_name:
                match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=prod_name)
                if match.get("matched") and match.get("product"):
                    return to_money(match["product"].price)
            return None

        elif tool_name == 'tool_manage_khata':
            cust_name = params.get('customer_name')
            if cust_name:
                c = Customer.query.filter(Customer.store_id == store_id, Customer.name.ilike(f"%{cust_name.strip()}%")).first()
                if c:
                    return to_money(KhataEngine.get_customer_balance(c.customer_id))
            return None

        return None

    @classmethod
    def execute(
        cls,
        tool_name: str,
        params: dict,
        store_id: int,
        user_id: int,
        user_role: str = 'owner',
        turn_id: str = None,
        idempotency_key: str = None,
        lang: str = 'hi',
        active_draft_bill_id: str = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Universal execution entrypoint for all read and write tools."""
        cls.check_role(tool_name, params, user_role)

        if tool_name in READ_TOOLS:
            return cls.execute_read_tool(
                tool_name, params, store_id, user_role, lang=lang, active_draft_bill_id=active_draft_bill_id
            )

        # Delegate to ChatWriteTools
        from app.services.chat_write_tools import ChatWriteTools
        if tool_name in ChatWriteTools.WRITE_TOOL_NAMES:
            return ChatWriteTools.execute_write_tool(
                tool_name,
                params,
                store_id=store_id,
                user_id=user_id,
                user_role=user_role,
                turn_id=turn_id,
                idempotency_key=idempotency_key,
                lang=lang,
                active_draft_bill_id=active_draft_bill_id,
                **kwargs
            )

        # Mockable/extensible hook for write tools executed by chat_executor
        handler = getattr(cls, f"write_{tool_name}", None)
        if handler:
            return handler(params, store_id=store_id, user_id=user_id, turn_id=turn_id, idempotency_key=idempotency_key, **kwargs)

        return {
            "status": "success",
            "tool": tool_name,
            "params": params,
            "message": f"Action {tool_name} executed successfully."
        }
