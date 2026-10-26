import pytest
from app import create_app
from app.extensions import db
from app.models import Store, Product, Customer
from app.brain.entity_hints import EntityHintsEngine

@pytest.fixture
def entity_app():
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
        'BRAIN_ENABLED': True
    })
    with app.app_context():
        db.create_all()

        store = Store(name="Test Kirana", address="Nagpur")
        db.session.add(store)
        db.session.commit()

        # Add products
        p1 = Product(store_id=store.store_id, name="Maggi 2-Minute Noodles", unit="packet", price=14.0)
        p2 = Product(store_id=store.store_id, name="Parle-G Glucose Biscuit 50g", unit="packet", price=5.0)
        p3 = Product(store_id=store.store_id, name="Parle-G Glucose Biscuit 250g", unit="packet", price=25.0)
        p4 = Product(store_id=store.store_id, name="Fortune Sunlite Oil 1L", unit="litre", price=145.0)

        # Add customers
        c1 = Customer(store_id=store.store_id, name="Ramesh Kumar", phone="9876543210")
        c2 = Customer(store_id=store.store_id, name="Rameshwar Sharma", phone="9876543211")
        c3 = Customer(store_id=store.store_id, name="Suresh Patil", phone="9876543212")

        db.session.add_all([p1, p2, p3, p4, c1, c2, c3])
        db.session.commit()

        yield {"store": store, "maggi": p1, "parle50": p2, "parle250": p3, "ramesh": c1, "suresh": c3}

        db.session.remove()
        db.drop_all()

def test_resolve_exact_customer(entity_app):
    store_id = entity_app["store"].store_id
    res = EntityHintsEngine.resolve_hints(store_id, "Suresh cha udhaar kiti aahe?")
    assert res["customer_hint"] is not None
    assert res["customer_hint"]["name"] == "Suresh Patil"
    assert not res["disambiguation_needed"]

def test_resolve_exact_product(entity_app):
    store_id = entity_app["store"].store_id
    res = EntityHintsEngine.resolve_hints(store_id, "Maggi kitna bika?")
    assert res["product_hint"] is not None
    assert "Maggi" in res["product_hint"]["name"]
    assert not res["disambiguation_needed"]

def test_generic_question_no_false_positive_entities(entity_app):
    store_id = entity_app["store"].store_id
    res = EntityHintsEngine.resolve_hints(store_id, "Aaj ka total sale kitna hua?")
    assert res["product_hint"] is None
    assert res["customer_hint"] is None
    assert not res["disambiguation_needed"]

def test_ambiguous_product_disambiguation(entity_app):
    store_id = entity_app["store"].store_id
    res = EntityHintsEngine.resolve_hints(store_id, "Parle biscuit kiti vikla?")
    if res.get("disambiguation_needed"):
        assert len(res["candidates"]) >= 2
        cand_names = [c["name"] for c in res["candidates"]]
        assert any("50g" in n for n in cand_names)
        assert any("250g" in n for n in cand_names)
    else:
        # If one matched with high confidence, ensure product_hint is set
        assert res["product_hint"] is not None
