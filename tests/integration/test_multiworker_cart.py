from __future__ import annotations

from unittest.mock import patch

import pytest

from app import create_app
from app.extensions import db
from app.models import DraftBill
from app.services.cart_session import MerchantCartSession
from app.services.chat_cart_engine import ChatCartEngine


@pytest.fixture
def shared_db_uri(tmp_path):
    db_file = tmp_path / "multiworker_cart.db"
    return f"sqlite:///{db_file.as_posix()}"


def _make_worker(uri: str):
    return create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": uri})


def test_multiworker_cart_and_disambiguation_persist_across_processes(shared_db_uri):
    app_a = _make_worker(shared_db_uri)
    with app_a.app_context():
        db.create_all()

    client_a = app_a.test_client()
    client_a.post(
        "/api/v1/auth/register_owner",
        json={
            "store_name": "Worker Kirana",
            "name": "Owner W",
            "phone": "9933445566",
            "password": "pass",
        },
    )
    client_a.post(
        "/api/v1/products",
        json={"name": "Tata Salt 1kg", "unit": "packet", "price": "28.00", "quantity_on_hand": "15"},
    )
    client_a.post(
        "/api/v1/products",
        json={"name": "Fortune Mustard Oil 1L", "unit": "bottle", "price": "160.00", "quantity_on_hand": "10"},
    )
    client_a.post(
        "/api/v1/products",
        json={"name": "Fortune Soyabean Oil 1L", "unit": "bottle", "price": "140.00", "quantity_on_hand": "10"},
    )

    # Worker A sets last item reference & disambiguation state in DB
    with app_a.app_context():
        MerchantCartSession.set_last_item(
            1,
            {"product_id": 1, "name": "Tata Salt 1kg", "raw_text": "salt", "quantity": 1},
        )
        draft_id = MerchantCartSession.set_disambiguation_state(
            1,
            {
                "clarifications": [{"raw_text": "tel", "candidates": [{"product_id": 2}, {"product_id": 3}]}],
                "partial_matched_items": [],
            },
        )

    # Completely independent Worker B reads DB-persisted session & disambiguation state
    app_b = _make_worker(shared_db_uri)
    with app_b.app_context():
        ref = MerchantCartSession.resolve_reference(1, "item")
        assert ref is not None
        assert ref["name"] == "Tata Salt 1kg"

        disambig = MerchantCartSession.get_disambiguation_state(1, draft_bill_id=draft_id)
        assert disambig is not None
        assert disambig["clarifications"][0]["raw_text"] == "tel"

        res = ChatCartEngine.add_item_to_bill(
            store_id=1,
            items=[{"name": "Tata Salt 1kg", "quantity": 2}],
            draft_bill_id=draft_id,
            turn_id="turn_worker_b",
        )
        assert res["status"] == "success"
        assert res["total"] == 56.0


def test_chat_cart_engine_single_commit_atomic(shared_db_uri):
    app_obj = _make_worker(shared_db_uri)
    with app_obj.app_context():
        db.create_all()

    c = app_obj.test_client()
    c.post(
        "/api/v1/auth/register_owner",
        json={
            "store_name": "Atomic Cart Store",
            "name": "Owner A",
            "phone": "9944556677",
            "password": "pass",
        },
    )
    c.post(
        "/api/v1/products",
        json={"name": "Parle G", "unit": "packet", "price": "10.00", "quantity_on_hand": "50"},
    )

    with app_obj.app_context():
        with patch.object(db.session, "commit", wraps=db.session.commit) as spy_commit:
            res = ChatCartEngine.add_item_to_bill(
                store_id=1,
                items=[{"name": "Parle G", "quantity": 3}],
                turn_id="single_commit_turn",
            )
            assert res["status"] == "success"
            assert spy_commit.call_count == 1
        assert DraftBill.query.filter_by(store_id=1).count() == 1
