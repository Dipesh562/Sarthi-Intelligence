from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch
from urllib.parse import unquote

import pytest

from app import create_app
from app.extensions import db
from app.models import Inventory, Product, PurchaseOrder, PurchaseOrderItem, Store, Supplier
from app.services.dispatch_adapters import WhatsAppDeepLinkAdapter
from app.services.ondc_adapter import ONDCAdapterStub


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_whatsapp_deep_link_localization_and_ondc_offline_stub(app):
    s = Store(name="Ganesh Kirana", address="Pune")
    db.session.add(s)
    db.session.flush()
    sup = Supplier(store_id=s.store_id, name="Bhosale Traders", phone_whatsapp="9876543210", ondc_seller_id="ondc-bhosale-1")
    p = Product(store_id=s.store_id, name="Tata Salt 1kg", normalized_name="tata salt 1kg", unit="kg", price=Decimal("28.00"), cost_price=Decimal("22.00"))
    db.session.add_all([sup, p])
    db.session.flush()
    db.session.add(Inventory(product_id=p.product_id, quantity_on_hand=Decimal("2.000"), low_stock_threshold=Decimal("5.000")))
    po = PurchaseOrder(store_id=s.store_id, supplier_id=sup.id, po_number="PO-1-TEST", status="APPROVED", total_estimated_inr=Decimal("440.00"))
    db.session.add(po)
    db.session.flush()
    db.session.add(PurchaseOrderItem(store_id=s.store_id, po_id=po.id, product_id=p.product_id, ordered_qty=Decimal("20.000"), quoted_unit_cost=Decimal("22.00"), line_total_inr=Decimal("440.00")))
    db.session.commit()

    for lang, expected_word in (("hi", "ऑर्डर"), ("mr", "नवीन ऑर्डर"), ("en", "Purchase Order")):
        out = WhatsAppDeepLinkAdapter.build_po_dispatch_payload(po, lang=lang)
        assert out["wa_me_url"].startswith("https://wa.me/919876543210?text=")
        assert expected_word in unquote(out["wa_me_url"])
        assert "Tata Salt 1kg" in out["formatted_text"]

    # ONDC stub performs zero HTTP calls and outputs valid Beckn v1.2 draft
    with patch("requests.post", side_effect=AssertionError("Network forbidden")), patch("requests.get", side_effect=AssertionError("Network forbidden")):
        beckn = ONDCAdapterStub.build_beckn_select_payload(po)
    assert beckn["mode"] == "OFFLINE_STUB_ONLY"
    assert beckn["context"]["core_version"] == "1.2.0"
    assert beckn["context"]["action"] == "select"
    assert beckn["message"]["order"]["provider"]["id"] == "ondc-bhosale-1"
    assert beckn["message"]["order"]["items"][0]["quantity"]["count"] == "20.000"
