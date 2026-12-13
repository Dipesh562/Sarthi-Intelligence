from __future__ import annotations

import io
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app import create_app
from app.extensions import db
from app.models import Inventory, Product, User
from app.services.bill_ocr_service import BillOCRProvider, BillOCRService
from config import Config
from scripts.eval_bill_ocr import evaluate_bill_ocr_cases


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_bill_ocr_draft_never_mutates_stock_and_handles_outage(app):
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "OCR Store", "name": "Owner", "phone": "9011122233", "password": "pass"},
    )
    prod = Product(store_id=1, name="Fortune Oil 1L", normalized_name="fortune oil 1l", unit="packet", price=Decimal("150.00"), is_active=True)
    db.session.add(prod)
    db.session.flush()
    db.session.add(Inventory(product_id=prod.product_id, quantity_on_hand=Decimal("10.000"), low_stock_threshold=Decimal("2.000")))
    db.session.commit()

    # Feature flag default false -> 503 FEATURE_DISABLED
    disabled_res = client.post(
        "/api/v1/inventory/stock-in/ocr-draft",
        data={"file": (io.BytesIO(b"\xff\xd8\xff\xe0MOCKJPEG"), "bill.jpg")},
        content_type="multipart/form-data",
    )
    assert disabled_res.status_code == 503
    assert disabled_res.get_json()["error"]["code"] == "FEATURE_DISABLED"

    # Mocked Gemini OCR returns DRAFT matched lines without mutating Inventory (R-2)
    class _OkProv(BillOCRProvider):
        name = "gemini"

        def extract(self, file_bytes, filename=None):
            return {
                "supplier_name": "Metro Cash",
                "lines": [{"product_hint": "Fortune Oil", "quantity": 24, "unit": "packet", "unit_cost_price": 135.0, "confidence": 0.92}],
            }

    draft = BillOCRService.extract_draft_lines(1, b"\xff\xd8\xff\xe0MOCKJPEG", "bill.jpg", provider=_OkProv())
    assert draft["status"] == "DRAFT"
    assert draft["requires_owner_confirmation"] is True
    assert draft["draft_lines"][0]["matched_product_id"] == prod.product_id
    assert draft["draft_lines"][0]["quantity"] == Decimal("24.000")
    assert draft["draft_lines"][0]["unit_cost_price"] == Decimal("135.00")
    assert db.session.get(Inventory, prod.product_id).quantity_on_hand == Decimal("10.000")

    # Provider timeout / outage falls back gracefully to manual_entry_required (R-9)
    with patch.object(Config, "ENABLE_BILL_OCR", True), \
         patch("app.services.bill_ocr_service.GeminiMultimodalOCRProvider.extract", side_effect=TimeoutError("OCR timeout")):
        res_down = client.post(
            "/api/v1/inventory/stock-in/ocr-draft",
            data={"file": (io.BytesIO(b"\xff\xd8\xff\xe0MOCKJPEG"), "bill.jpg")},
            content_type="multipart/form-data",
        )
        assert res_down.status_code == 200
        data = res_down.get_json()["data"]
        assert data["status"] == "DRAFT"
        assert data["manual_entry_required"] is True
        assert data["error"] == "OCR_UNAVAILABLE"


def test_eval_bill_ocr_harness_computes_go_no_go_on_injected_providers():
    class _MockOCR(BillOCRProvider):
        def __init__(self, rate):
            self._rate = rate

        def extract(self, file_bytes, filename=None):
            return {
                "supplier_name": "Metro",
                "lines": [{"product_hint": "Sugar", "quantity": 10, "unit": "kg", "unit_cost_price": self._rate, "confidence": 0.9}],
            }

    cases = [
        {
            "file_bytes": b"MOCKBILL123",
            "filename": "b1.jpg",
            "bill_type": "printed",
            "expected_lines": [{"quantity": "10", "unit_cost_price": "40.00"}],
        }
    ]
    report = evaluate_bill_ocr_cases(cases, providers={"gemini": _MockOCR(40.0), "sarvam": _MockOCR(38.0)})
    assert report["arms"]["gemini"]["printed_line_qty_rate_accuracy"] == 1.0
    assert report["arms"]["gemini"]["go_gate_passed"] is True
    assert report["arms"]["sarvam"]["printed_line_qty_rate_accuracy"] == 0.0
    assert report["arms"]["sarvam"]["go_gate_passed"] is False
