import pytest
from decimal import Decimal
import json
from app import create_app
from app.extensions import db
from app.models import Store, User, Product, Inventory, DraftBill, DraftBillUndoLog
from app.services.chat_cart_engine import ChatCartEngine
from app.services.billing_engine import BillingEngine

@pytest.fixture
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:'})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def seed_store(app):
    store = Store(name="Kisan Kirana", language_pref="hi-en")
    db.session.add(store)
    db.session.flush()

    owner = User(name="Ramesh Owner", phone="9888888888", password_hash="h", role="owner", store_id=store.store_id)
    db.session.add(owner)
    db.session.flush()

    p1 = Product(
        store_id=store.store_id, name="Surf Excel 500g", normalized_name="surf excel 500g",
        unit="packet", price=Decimal('60.00'), cost_price=Decimal('50.00')
    )
    p2 = Product(
        store_id=store.store_id, name="Sugar M-30", normalized_name="sugar m 30",
        unit="kg", price=Decimal('44.00'), cost_price=Decimal('40.00')
    )
    db.session.add_all([p1, p2])
    db.session.flush()

    inv1 = Inventory(product_id=p1.product_id, quantity_on_hand=Decimal('20.0'))
    inv2 = Inventory(product_id=p2.product_id, quantity_on_hand=Decimal('50.0'))
    db.session.add_all([inv1, inv2])
    db.session.commit()

    return {
        "store": store,
        "owner": owner,
        "p1": p1,
        "p2": p2,
    }

def test_whole_utterance_undo_restores_state(seed_store):
    store_id = seed_store["store"].store_id
    # Utterance 1: add Surf Excel
    draft1 = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[{"name": "Surf Excel", "quantity": 2.0}],
        turn_id="turn_1"
    )
    draft_id = draft1["draft_bill_id"]
    assert len(draft1["line_items"]) == 1

    # Utterance 2: add Sugar
    draft2 = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[{"name": "Sugar", "quantity": 1.0}],
        draft_bill_id=draft_id,
        turn_id="turn_2"
    )
    assert len(draft2["line_items"]) == 2

    # Undo Utterance 2
    res = ChatCartEngine.undo_last_cart_edit(store_id=store_id, draft_bill_id=draft_id)
    assert res["success"] is True
    assert len(res["draft"]["line_items"]) == 1
    assert res["draft"]["line_items"][0]["name"] == "Surf Excel 500g"
    assert res["draft"]["total"] == 120.0

def test_tamper_detection_refuses_undo_if_cart_modified(seed_store):
    store_id = seed_store["store"].store_id
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[{"name": "Surf Excel", "quantity": 1.0}],
        turn_id="turn_1"
    )
    draft_id = draft["draft_bill_id"]

    # Tamper with draft directly out of band
    draft_obj = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    tampered_items = [{"product_id": seed_store["p1"].product_id, "name": "Hacked", "quantity": 99.0, "unit_price": 60.0, "line_total": 5940.0}]
    draft_obj.line_items_json = json.dumps(tampered_items)
    db.session.commit()

    # Attempt undo -> must fail with DRAFT_CHANGED
    res = ChatCartEngine.undo_last_cart_edit(store_id=store_id, draft_bill_id=draft_id)
    assert res.get("error") == "DRAFT_CHANGED"
    assert "Cart baad me badal chuka hai" in res.get("message")

def test_clear_cart_is_undoable(seed_store):
    store_id = seed_store["store"].store_id
    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[
            {"name": "Surf Excel", "quantity": 2.0},
            {"name": "Sugar", "quantity": 3.0}
        ],
        turn_id="turn_1"
    )
    draft_id = draft["draft_bill_id"]
    assert len(draft["line_items"]) == 2

    # Clear cart
    cleared = ChatCartEngine.clear_cart(store_id=store_id, draft_bill_id=draft_id, turn_id="turn_2")
    assert len(cleared["line_items"]) == 0
    assert cleared["total"] == 0.0

    # Ensure draft row still exists (not voided)
    persisted = DraftBill.query.filter_by(draft_bill_id=draft_id).first()
    assert persisted is not None

    # Undo clear cart -> original 2 items restored!
    res = ChatCartEngine.undo_last_cart_edit(store_id=store_id, draft_bill_id=draft_id)
    assert res["success"] is True
    assert len(res["draft"]["line_items"]) == 2
    assert res["draft"]["total"] == (2 * 60.0) + (3 * 44.0)

def test_draft_bill_cascade_deletes_undo_logs_on_bill_confirmation(seed_store):
    store_id = seed_store["store"].store_id
    user_id = seed_store["owner"].user_id

    draft = ChatCartEngine.add_item_to_bill(
        store_id=store_id,
        items=[{"name": "Surf Excel", "quantity": 1.0}],
        turn_id="turn_1"
    )
    draft_id = draft["draft_bill_id"]

    # Verify undo logs exist
    logs_before = DraftBillUndoLog.query.filter_by(draft_bill_id=draft_id).count()
    assert logs_before >= 1

    # Confirm bill (deletes draft row)
    BillingEngine.confirm_bill(
        store_id=store_id,
        user_id=user_id,
        draft_bill_id=draft_id,
        payment_status="cash",
        idempotency_key="confirm_cascade_test"
    )

    # Draft should be deleted
    assert DraftBill.query.filter_by(draft_bill_id=draft_id).first() is None

    # Undo logs should be CASCADE deleted!
    logs_after = DraftBillUndoLog.query.filter_by(draft_bill_id=draft_id).count()
    assert logs_after == 0
