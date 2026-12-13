from __future__ import annotations

from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.extensions import db
from app.models import Customer, Inventory, Product, ProductSynonym, Store, Transaction, TransactionItem, User
from app.services.product_matching import ProductMatchingEngine


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_synonym_promotion_requires_two_confirmations_and_handles_uniqueness(app):
    store = Store(name="Promo Store")
    db.session.add(store)
    db.session.flush()

    p1 = Product(store_id=store.store_id, name="Brooke Bond Red Label Tea 250g", normalized_name="brooke bond red label tea 250g", unit="packet", price=Decimal("140.00"))
    p2 = Product(store_id=store.store_id, name="Tata Tea Gold 250g", normalized_name="tata tea gold 250g", unit="packet", price=Decimal("150.00"))
    db.session.add_all([p1, p2])
    db.session.commit()

    # 1st confirmation -> evidence_count == 1 (probation: +15 boost, NOT Stage-1 auto-match yet)
    s1 = ProductMatchingEngine.record_merchant_correction(store.store_id, "lal packet", p1.product_id)
    assert s1.evidence_count == 1
    r1 = ProductMatchingEngine.match_product(store.store_id, "lal packet")
    assert r1["stage"] != "stage1_synonym"

    # 2nd confirmation -> promoted to Stage-1 direct match
    s2 = ProductMatchingEngine.record_merchant_correction(store.store_id, "lal packet", p1.product_id)
    assert s2.evidence_count == 2
    r2 = ProductMatchingEngine.match_product(store.store_id, "lal packet")
    assert r2["matched"] is True
    assert r2["stage"] == "stage1_synonym"
    assert r2["product"].product_id == p1.product_id

    # Unique constraint rejects duplicate (store_id, term, maps_to_product_id) row
    dup = ProductSynonym(
        store_id=store.store_id,
        term="lal packet",
        maps_to_product_id=p1.product_id,
        evidence_count=1,
        is_auto_learned=True,
    )
    db.session.add(dup)
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()


def test_confidence_thresholds_and_stage4_customer_velocity_context(app):
    store = Store(name="Stage4 Store")
    db.session.add(store)
    db.session.flush()

    owner = User(store_id=store.store_id, name="Owner", phone="9444444444", password_hash="h", role="owner")
    cust = Customer(store_id=store.store_id, name="Ramesh", phone="9555555555")
    p1 = Product(store_id=store.store_id, name="Fortune Refined Sunflower Oil 1L", normalized_name="fortune refined sunflower oil 1l", category="Oil", brand="Fortune", unit="packet", price=Decimal("145.00"))
    p2 = Product(store_id=store.store_id, name="Dhara Refined Sunflower Oil 1L", normalized_name="dhara refined sunflower oil 1l", category="Oil", brand="Dhara", unit="packet", price=Decimal("150.00"))
    db.session.add_all([owner, cust, p1, p2])
    db.session.flush()
    db.session.add_all([
        Inventory(product_id=p1.product_id, quantity_on_hand=Decimal("10"), low_stock_threshold=Decimal("2")),
        Inventory(product_id=p2.product_id, quantity_on_hand=Decimal("10"), low_stock_threshold=Decimal("2")),
    ])
    db.session.commit()

    # Unknown score < 65 -> not found
    miss = ProductMatchingEngine.match_product(store.store_id, "zzzzxyyqqw")
    assert miss["matched"] is False
    assert miss["needs_clarification"] is False

    # Tight score between two sunflower oils -> clarifies (margin < 10)
    ambig = ProductMatchingEngine.match_product(store.store_id, "refined sunflower oil")
    assert ambig["matched"] is False
    assert ambig["needs_clarification"] is True
    assert len(ambig["candidates"]) == 2

    # Stage 4 ranking puts customer's + store's favorite brand candidate first in candidate list
    txn = Transaction(store_id=store.store_id, customer_id=cust.customer_id, total=Decimal("450.00"), payment_status="paid", invoice_number="INV-S4-1", created_by_user_id=owner.user_id)
    db.session.add(txn)
    db.session.flush()
    db.session.add(TransactionItem(txn_id=txn.txn_id, product_id=p2.product_id, quantity=Decimal("3"), unit_price=Decimal("150.00"), line_total=Decimal("450.00")))
    db.session.commit()

    ranked = ProductMatchingEngine.match_product(store.store_id, "refined sunflower oil", customer_id=cust.customer_id)
    assert ranked["candidates"][0]["product_id"] == p2.product_id
