import json
import uuid
import hashlib
from decimal import Decimal
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from app.extensions import db
from app.models import DraftBill, DraftBillUndoLog, Product, Inventory
from app.services.billing_engine import BillingEngine
from app.services.product_matching import ProductMatchingEngine
from app.services.chat_formatters import format_cart_summary_reply
from app.utils.decimal_math import decimal_json_dumps, money_str, qty_str, to_money, to_qty

class ChatCartEngine:
    @staticmethod
    def _compute_hash(line_items_json: str) -> str:
        """Returns sha256 hash of line_items_json."""
        return hashlib.sha256((line_items_json or '[]').encode('utf-8')).hexdigest()

    @staticmethod
    def _save_undo_snapshot(draft_bill_id: str, store_id: int, turn_id: Optional[str], action_label: str, before_items_json: str, after_hash: str, commit: bool = False):
        """Saves pre-modification snapshot to DraftBillUndoLog with after_hash (same-tx when commit=False)."""
        entry = DraftBillUndoLog(
            turn_id=turn_id or str(uuid.uuid4()),
            draft_bill_id=draft_bill_id,
            store_id=store_id,
            action_label=action_label,
            line_items_json=before_items_json,
            after_hash=after_hash,
            created_at=datetime.now(timezone.utc)
        )
        db.session.add(entry)
        if commit:
            db.session.commit()

    @classmethod
    def add_item_to_bill(cls, store_id: int, items: List[Dict[str, Any]], draft_bill_id: Optional[str] = None, turn_id: Optional[str] = "turn_default") -> Dict[str, Any]:
        """Adds one or more items to an active draft bill, creating one if none exists."""
        draft = None
        if draft_bill_id:
            draft = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()

        if not draft:
            # Create fresh draft bill directly (flushed inside the single turn commit)
            new_draft_id = f"draft_{uuid.uuid4().hex[:16]}"
            now = datetime.now(timezone.utc)
            draft = DraftBill(
                draft_bill_id=new_draft_id,
                store_id=store_id,
                customer_id=None,
                line_items_json='[]',
                subtotal=Decimal('0.00'),
                total=Decimal('0.00'),
                warnings_json='[]',
                created_at=now,
                updated_at=now,
            )
            db.session.add(draft)
            db.session.flush()

        before_json = draft.line_items_json or '[]'
        current_items = json.loads(before_json)

        for it in items:
            p_name = it.get('name') or it.get('product_name')
            p_qty = to_qty(it.get('quantity', 1))

            match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=p_name)
            if not match.get("matched") or not match.get("product"):
                continue

            product = match["product"]
            unit_price = to_money(product.price)
            line_total = to_money(p_qty * unit_price)

            # Check if item already exists in draft -> increment quantity
            existing_idx = next((i for i, item in enumerate(current_items) if item.get('product_id') == product.product_id), None)
            if existing_idx is not None:
                updated_qty = to_qty(to_qty(current_items[existing_idx]['quantity']) + p_qty)
                updated_total = to_money(updated_qty * unit_price)
                current_items[existing_idx]['quantity'] = updated_qty
                current_items[existing_idx]['unit_price'] = unit_price
                current_items[existing_idx]['line_total'] = updated_total
            else:
                current_items.append({
                    "product_id": product.product_id,
                    "name": product.name,
                    "unit": product.unit,
                    "quantity": p_qty,
                    "unit_price": unit_price,
                    "line_total": line_total
                })

        new_subtotal = to_money(sum((to_money(i['line_total']) for i in current_items), Decimal('0.00')))
        new_json = decimal_json_dumps(current_items)
        draft.line_items_json = new_json
        draft.subtotal = new_subtotal
        draft.total = new_subtotal
        draft.updated_at = datetime.now(timezone.utc)

        after_hash = cls._compute_hash(new_json)
        cls._save_undo_snapshot(
            draft_bill_id=draft.draft_bill_id,
            store_id=store_id,
            turn_id=turn_id,
            action_label="add_item",
            before_items_json=before_json,
            after_hash=after_hash,
            commit=False
        )
        db.session.commit()

        res = draft.to_dict()
        added_names = [it.get('name') or it.get('product_name', 'item') for it in items]
        summary_str = ", ".join(added_names)
        reply_msg = f"{summary_str} bill mein add ho gaya. Naya total ₹{new_subtotal:,.0f} hai."
        res.update({
            "status": "success",
            "action": "add_item_to_bill",
            "reply": reply_msg,
            "message": reply_msg,
            "draft_bill": draft.to_dict()
        })
        return res

    @classmethod
    def remove_last_item(cls, store_id: int, draft_bill_id: str = None, turn_id: Optional[str] = "turn_default") -> Dict[str, Any]:
        """Removes the most recently added line item from active draft."""
        draft = None
        if draft_bill_id:
            draft = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if not draft:
            draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.updated_at.desc(), DraftBill.created_at.desc()).first()

        if not draft:
            return {
                "status": "not_found",
                "action": "remove_last_item",
                "success": False,
                "error": "DRAFT_NOT_FOUND",
                "error_code": "DRAFT_NOT_FOUND",
                "message": "Koi active bill nahi mila.",
                "reply": "Koi active bill nahi mila."
            }

        before_json = draft.line_items_json or '[]'
        items = json.loads(before_json)
        if not items:
            return {
                "status": "cart_empty",
                "action": "remove_last_item",
                "success": False,
                "error": "CART_EMPTY",
                "error_code": "CART_EMPTY",
                "message": "Cart pehle se khali hai.",
                "reply": "Cart pehle se khali hai."
            }

        res = BillingEngine.remove_last_line_item(draft.draft_bill_id, store_id, commit=False)
        if not res:
            return {
                "status": "failed",
                "action": "remove_last_item",
                "success": False,
                "error": "FAILED_TO_REMOVE",
                "error_code": "FAILED_TO_REMOVE",
                "message": "Item remove nahi ho saka.",
                "reply": "Item remove nahi ho saka."
            }

        after_json = decimal_json_dumps(res.get('line_items', []))
        after_hash = cls._compute_hash(after_json)
        cls._save_undo_snapshot(
            draft_bill_id=draft.draft_bill_id,
            store_id=store_id,
            turn_id=turn_id,
            action_label="remove_last_item",
            before_items_json=before_json,
            after_hash=after_hash,
            commit=False
        )
        db.session.commit()
        new_tot = to_money(res.get('total', 0))
        reply_msg = f"Aakhri item hata diya. Bill ka naya total ₹{new_tot:,.0f} hai."
        res.update({
            "status": "success",
            "action": "remove_last_item",
            "success": True,
            "reply": reply_msg,
            "message": reply_msg,
            "draft_bill": res
        })
        return res

    @classmethod
    def update_cart_item_quantity(cls, store_id: int, draft_bill_id: str = None, product_name: str = "", quantity: Any = 1, turn_id: Optional[str] = "turn_default") -> Dict[str, Any]:
        """Updates the quantity of a specified product in the draft bill."""
        draft = None
        if draft_bill_id:
            draft = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if not draft:
            draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.updated_at.desc(), DraftBill.created_at.desc()).first()

        if not draft:
            return {
                "status": "not_found",
                "action": "update_cart_item_quantity",
                "success": False,
                "error": "DRAFT_NOT_FOUND",
                "error_code": "DRAFT_NOT_FOUND",
                "message": "Draft bill not found.",
                "reply": "Draft bill not found."
            }

        before_json = draft.line_items_json or '[]'
        items = json.loads(before_json)

        match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=product_name)
        target_pid = match["product"].product_id if (match.get("matched") and match.get("product")) else None

        qty_dec = to_qty(quantity)
        updated = False
        new_items = []
        for it in items:
            if (target_pid and it.get('product_id') == target_pid) or (product_name.lower() in it.get('name', '').lower()):
                if qty_dec > 0:
                    unit_price = to_money(it.get('unit_price', 0))
                    it['quantity'] = qty_dec
                    it['unit_price'] = unit_price
                    it['line_total'] = to_money(qty_dec * unit_price)
                    new_items.append(it)
                # If quantity <= 0, item is dropped
                updated = True
            else:
                new_items.append(it)

        if not updated:
            return {
                "status": "not_found",
                "action": "update_cart_item_quantity",
                "success": False,
                "error": "ITEM_NOT_IN_CART",
                "error_code": "ITEM_NOT_IN_CART",
                "message": f"'{product_name}' cart me nahi mila.",
                "reply": f"'{product_name}' cart me nahi mila."
            }

        new_subtotal = to_money(sum((to_money(i['line_total']) for i in new_items), Decimal('0.00')))
        new_json = decimal_json_dumps(new_items)
        draft.line_items_json = new_json
        draft.subtotal = new_subtotal
        draft.total = new_subtotal
        draft.updated_at = datetime.now(timezone.utc)

        after_hash = cls._compute_hash(new_json)
        cls._save_undo_snapshot(
            draft_bill_id=draft.draft_bill_id,
            store_id=store_id,
            turn_id=turn_id,
            action_label=f"update_qty:{product_name}:{qty_str(qty_dec)}",
            before_items_json=before_json,
            after_hash=after_hash,
            commit=False
        )
        db.session.commit()
        res = draft.to_dict()
        reply_msg = f"{product_name} ki quantity {qty_str(qty_dec)} kar di. Naya total ₹{new_subtotal:,.0f} hai."
        res.update({
            "status": "success",
            "action": "update_cart_item_quantity",
            "success": True,
            "reply": reply_msg,
            "message": reply_msg,
            "draft_bill": draft.to_dict()
        })
        return res

    @classmethod
    def remove_cart_item(cls, store_id: int, draft_bill_id: str = None, target: Any = None, quantity: Any = None, turn_id: Optional[str] = "turn_default", lang: str = "hi", cart_snapshot: Optional[List[dict]] = None) -> Dict[str, Any]:
        """
        Removes an item by product name or position relative to turn snapshot.
        e.g. target="Surf Excel" or target=1 (1st from end / last item).
        Supports quantity deduction, ambiguity detection, and empty cart handling.
        """
        draft = None
        if draft_bill_id:
            draft = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if not draft:
            draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.updated_at.desc(), DraftBill.created_at.desc()).first()

        if not draft:
            return {
                "status": "not_found",
                "action": "remove_cart_item",
                "success": False,
                "error": "DRAFT_NOT_FOUND",
                "error_code": "DRAFT_NOT_FOUND",
                "message": "Koi active bill nahi mila.",
                "reply": "Koi active bill nahi mila."
            }

        before_json = draft.line_items_json or '[]'
        items = json.loads(before_json)
        if not items:
            return {
                "status": "cart_empty",
                "action": "remove_cart_item",
                "success": False,
                "error": "CART_EMPTY",
                "error_code": "CART_EMPTY",
                "message": "Cart pehle se khali hai.",
                "reply": "Cart pehle se khali hai."
            }

        index_to_remove = None

        # Check if target is numeric position (e.g. 1 means 1st from end = last item)
        try:
            pos = int(target)
            if 1 <= pos <= len(items):
                index_to_remove = len(items) - pos
        except (ValueError, TypeError):
            pass

        # If not position, search by product name with ambiguity detection
        if index_to_remove is None:
            target_str = str(target or '').lower().strip()
            if not target_str:
                return {
                    "status": "not_found",
                    "action": "remove_cart_item",
                    "success": False,
                    "error": "ITEM_NOT_FOUND",
                    "error_code": "ITEM_NOT_FOUND",
                    "message": "Item ka naam nahi diya gaya.",
                    "reply": "Item ka naam nahi diya gaya."
                }

            # Find matching items
            matching_indices = []
            for idx, it in enumerate(items):
                it_name = it.get('name', '').lower()
                if target_str in it_name or it_name in target_str:
                    matching_indices.append(idx)

            if not matching_indices:
                # Try ProductMatchingEngine
                match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=target_str)
                if match.get("matched") and match.get("product"):
                    target_pid = match["product"].product_id
                    for idx, it in enumerate(items):
                        if it.get('product_id') == target_pid:
                            matching_indices.append(idx)

            if not matching_indices:
                return {
                    "status": "not_found",
                    "action": "remove_cart_item",
                    "success": False,
                    "error": "ITEM_NOT_FOUND",
                    "error_code": "ITEM_NOT_FOUND",
                    "target": target,
                    "message": f"Is bill mein '{target}' nahi hai.",
                    "reply": f"Is bill mein '{target}' nahi hai."
                }

            # Rule D: Ambiguity safety
            distinct_names = {items[i].get('name') for i in matching_indices}
            if len(distinct_names) > 1:
                names_list = list(distinct_names)
                return {
                    "status": "needs_clarification",
                    "action": "remove_cart_item",
                    "success": False,
                    "error": "AMBIGUOUS_ITEM",
                    "error_code": "AMBIGUOUS_ITEM",
                    "matches": names_list,
                    "message": f"Kaunsi {target} hatani hai? Kripya item select karein ({', '.join(names_list)}).",
                    "reply": f"Kaunsi {target} hatani hai? Kripya item select karein ({', '.join(names_list)})."
                }

            index_to_remove = matching_indices[0]

        if index_to_remove is None or index_to_remove < 0 or index_to_remove >= len(items):
            return {
                "status": "not_found",
                "action": "remove_cart_item",
                "success": False,
                "error": "ITEM_NOT_FOUND",
                "error_code": "ITEM_NOT_FOUND",
                "message": f"Is bill mein '{target}' nahi hai.",
                "reply": f"Is bill mein '{target}' nahi hai."
            }

        target_item = items[index_to_remove]
        item_name = target_item.get('name', str(target))
        current_qty = to_qty(target_item.get('quantity', 1))

        qty_to_remove = to_qty(quantity) if quantity is not None else None
        if qty_to_remove is not None and Decimal('0') < qty_to_remove < current_qty:
            new_item_qty = to_qty(current_qty - qty_to_remove)
            unit_price = to_money(target_item.get('unit_price', 0))
            target_item['quantity'] = new_item_qty
            target_item['unit_price'] = unit_price
            target_item['line_total'] = to_money(new_item_qty * unit_price)
            qty_removed = qty_to_remove
            fully_removed = False
        else:
            items.pop(index_to_remove)
            qty_removed = current_qty
            fully_removed = True

        new_subtotal = to_money(sum((to_money(i['line_total']) for i in items), Decimal('0.00')))
        new_json = decimal_json_dumps(items)
        draft.line_items_json = new_json
        draft.subtotal = new_subtotal
        draft.total = new_subtotal
        draft.updated_at = datetime.now(timezone.utc)

        after_hash = cls._compute_hash(new_json)
        cls._save_undo_snapshot(
            draft_bill_id=draft.draft_bill_id,
            store_id=store_id,
            turn_id=turn_id,
            action_label=f"remove_item:{target}:{qty_str(qty_removed)}",
            before_items_json=before_json,
            after_hash=after_hash,
            commit=False
        )
        db.session.commit()

        qty_rem_str = qty_str(qty_removed)
        if fully_removed:
            if lang == 'mr':
                reply_msg = f"{item_name} काढले. बिलाची नवीन एकूण ₹{new_subtotal:,.0f} आहे."
            elif lang == 'en':
                reply_msg = f"Removed {item_name}. New bill total is ₹{new_subtotal:,.0f}."
            else:
                reply_msg = f"{item_name} hata diya. Bill ka naya total ₹{new_subtotal:,.0f} hai."
        else:
            if lang == 'mr':
                reply_msg = f"{item_name} चे {qty_rem_str} प्रमाण कमी केले. बिलाची नवीन एकूण ₹{new_subtotal:,.0f} आहे."
            elif lang == 'en':
                reply_msg = f"Reduced {item_name} by {qty_rem_str}. New bill total is ₹{new_subtotal:,.0f}."
            else:
                reply_msg = f"{item_name} se {qty_rem_str} hata diya. Bill ka naya total ₹{new_subtotal:,.0f} hai."

        result = draft.to_dict()
        result.update({
            "status": "success",
            "action": "remove_cart_item",
            "success": True,
            "item_removed": item_name,
            "quantity_removed": qty_removed,
            "fully_removed": fully_removed,
            "new_total": new_subtotal,
            "new_subtotal": new_subtotal,
            "draft_bill": draft.to_dict(),
            "reply": reply_msg,
            "message": reply_msg
        })
        return result

    @classmethod
    def undo_last_cart_edit(cls, store_id: int, draft_bill_id: str = None) -> Dict[str, Any]:
        """
        Rolls back the whole last turn's cart edits.
        Checks after_hash tamper detection and restores before_state directly.
        """
        draft = None
        if draft_bill_id:
            draft = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if not draft:
            draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.updated_at.desc(), DraftBill.created_at.desc()).first()

        if not draft:
            return {
                "status": "not_found",
                "action": "undo_last_cart_edit",
                "success": False,
                "error": "DRAFT_NOT_FOUND",
                "error_code": "DRAFT_NOT_FOUND",
                "message": "Draft bill not found.",
                "reply": "Draft bill not found."
            }

        current_hash = cls._compute_hash(draft.line_items_json or '[]')

        last_entry = DraftBillUndoLog.query.filter_by(
            draft_bill_id=draft.draft_bill_id, store_id=store_id
        ).order_by(DraftBillUndoLog.log_id.desc()).first()

        if not last_entry:
            return {
                "status": "no_undo",
                "action": "undo_last_cart_edit",
                "success": False,
                "error": "NO_UNDO",
                "error_code": "NO_UNDO",
                "message": "Koi undo available nahi hai.",
                "reply": "Koi undo available nahi hai."
            }

        # Tamper check
        if last_entry.after_hash != current_hash:
            return {
                "status": "failed",
                "action": "undo_last_cart_edit",
                "success": False,
                "error": "DRAFT_CHANGED",
                "error_code": "DRAFT_CHANGED",
                "message": "Cart baad me badal chuka hai. Undo nahi kiya ja sakta.",
                "reply": "Cart baad me badal chuka hai. Undo nahi kiya ja sakta."
            }

        # Restore snapshot
        draft.line_items_json = last_entry.line_items_json
        restored_items = json.loads(last_entry.line_items_json or '[]')
        new_subtotal = sum(Decimal(str(i.get('line_total', 0))) for i in restored_items)
        draft.subtotal = new_subtotal
        draft.total = new_subtotal
        draft.updated_at = datetime.now(timezone.utc)

        # Delete all undo log entries for this turn
        DraftBillUndoLog.query.filter_by(turn_id=last_entry.turn_id).delete()
        db.session.commit()

        reply_msg = f"Pichla cart action undo ho gaya. Naya total ₹{to_money(new_subtotal):,.0f} hai."
        return {
            "status": "success",
            "action": "undo_last_cart_edit",
            "success": True,
            "message": reply_msg,
            "reply": reply_msg,
            "draft": draft.to_dict(),
            "draft_bill": draft.to_dict()
        }

    @classmethod
    def clear_cart(cls, store_id: int, draft_bill_id: str = None, turn_id: Optional[str] = "turn_default") -> Dict[str, Any]:
        """
        Empties line items (sets items=[], subtotal=0) without voiding draft row.
        Logs an undo row so clear_cart is fully undoable!
        """
        draft = None
        if draft_bill_id:
            draft = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
        if not draft:
            draft = DraftBill.query.filter_by(store_id=store_id).order_by(DraftBill.updated_at.desc(), DraftBill.created_at.desc()).first()

        if not draft:
            return {
                "status": "not_found",
                "action": "clear_cart",
                "success": False,
                "error": "DRAFT_NOT_FOUND",
                "error_code": "DRAFT_NOT_FOUND",
                "message": "Draft bill not found.",
                "reply": "Draft bill not found."
            }

        before_json = draft.line_items_json or '[]'
        new_json = '[]'
        draft.line_items_json = new_json
        draft.subtotal = Decimal('0.00')
        draft.total = Decimal('0.00')
        draft.updated_at = datetime.now(timezone.utc)

        after_hash = cls._compute_hash(new_json)
        cls._save_undo_snapshot(
            draft_bill_id=draft.draft_bill_id,
            store_id=store_id,
            turn_id=turn_id,
            action_label="clear_cart",
            before_items_json=before_json,
            after_hash=after_hash,
            commit=False
        )
        db.session.commit()

        res = draft.to_dict()
        res.update({
            "status": "success",
            "action": "clear_cart",
            "success": True,
            "message": "Cart khali kar diya gaya.",
            "reply": "Cart khali kar diya gaya.",
            "draft_bill": draft.to_dict()
        })
        return res
