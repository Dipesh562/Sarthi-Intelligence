from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    Customer,
    Inventory,
    InventoryMovement,
    MarginAlert,
    Product,
    PurchaseOrder,
    Supplier,
    SupplierProduct,
    Transaction,
    TransactionItem,
    User,
)
from app.services.reconciliation_service import reconcile_store_inventory
from app.services.state_engine import IST_TZ, compute_daily_state_for_store


@pytest.fixture
def app():
    app_obj = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app_obj.app_context():
        db.create_all()
        yield app_obj
        db.session.remove()
        db.drop_all()


def test_master_loop_operate_to_learn_continuous_e2e(app):
    """
    Phase 7 / P7-4 Continuous 7-Stage Master Loop E2E (Roadmap §16):
      Seed (demo-labelled) 15 SKUs, 3 suppliers, 14d history ->
      1) Operate (Khata voice bill confirm) ->
      2) Data Health ("Nahi Tha" + "Maal Aaya" margin guard) ->
      3) Understand & Predict (DailySKUState + censored velocity + dead stock) ->
      4) Decide (Morning Briefing + XAI + acceptance) ->
      5) Procure (Smart Buy at INR 9,000 vs ~14,200+ need + OWNER approve + wa.me) ->
      6) Learn (PO receive -> stock, margin alert, EWMA, accuracy & ledger reconciliation).
    """
    client = app.test_client()
    client.post(
        "/api/v1/auth/register_owner",
        json={"store_name": "Master Loop Kirana [DEMO SEED]", "name": "Owner", "phone": "9977000111", "password": "pass"},
    )
    owner = User.query.filter_by(phone="9977000111").one()
    cust = Customer(store_id=1, name="Ramesh [Demo]", phone="9977000222")
    db.session.add(cust)

    # Seed 3 suppliers
    sup_fast = Supplier(store_id=1, name="Fast Reliable Wholesaler", phone_whatsapp="9876543210", default_lead_time_days=1, min_order_value_inr=Decimal("500.00"))
    sup_slow = Supplier(store_id=1, name="Slow Cheap Depot", phone_whatsapp="9876543211", default_lead_time_days=5, min_order_value_inr=Decimal("500.00"))
    sup_staple = Supplier(store_id=1, name="General Staple Distributor", phone_whatsapp="9876543212", default_lead_time_days=2, min_order_value_inr=Decimal("500.00"))
    db.session.add_all([sup_fast, sup_slow, sup_staple])
    db.session.flush()

    # Seed 15 SKUs: 6 urgent fast movers (~14,200+ unconstrained demand), 7 normal staples, 2 slow dead-stock SKUs
    skus = []
    for i in range(1, 16):
        if i <= 6:
            # Fast movers: low stock 4, sell ~4/day -> need ~50+ each -> >14,200 INR total need
            prod = Product(store_id=1, name=f"Fast Staple {i}", normalized_name=f"fast staple {i}", unit="kg", price=Decimal("320.00"), cost_price=Decimal("260.00"))
            init_stock = Decimal("4.000")
            daily_sale = Decimal("4.000")
        elif i <= 13:
            prod = Product(store_id=1, name=f"Medium Item {i}", normalized_name=f"medium item {i}", unit="pack", price=Decimal("80.00"), cost_price=Decimal("65.00"))
            init_stock = Decimal("20.000")
            daily_sale = Decimal("2.000")
        else:
            # Slow/Dead stock: 60 units @ cost 250 = 15,000 INR tied up, sells 1/day -> 60d cover
            prod = Product(store_id=1, name=f"Dead Stock Biscuit {i}", normalized_name=f"dead stock biscuit {i}", unit="box", price=Decimal("300.00"), cost_price=Decimal("250.00"))
            init_stock = Decimal("60.000")
            daily_sale = Decimal("1.000")

        db.session.add(prod)
        db.session.flush()
        total_sold_hist = daily_sale * Decimal("14")
        opening_hist = init_stock + total_sold_hist
        db.session.add(Inventory(product_id=prod.product_id, quantity_on_hand=init_stock, low_stock_threshold=Decimal("5.000")))
        # Opening STOCK_IN so ledger reconciles from start
        db.session.add(InventoryMovement(store_id=1, product_id=prod.product_id, movement_type="STOCK_IN", quantity=opening_hist, previous_stock=Decimal("0.000"), new_stock=opening_hist, unit_cost_price=prod.cost_price, created_at=datetime.now(timezone.utc) - timedelta(days=15)))
        skus.append((prod, daily_sale, opening_hist))

    db.session.flush()

    # Link suppliers to urgent SKU 1 (Fast wins vs Slow) and SKUs 2..6 to Staple Distributor
    p1 = skus[0][0]
    db.session.add(SupplierProduct(store_id=1, supplier_id=sup_fast.id, product_id=p1.product_id, quoted_unit_cost=Decimal("260.00"), moq_qty=Decimal("5.000"), pack_size_multiple=Decimal("5.000"), lead_time_days=1))
    db.session.add(SupplierProduct(store_id=1, supplier_id=sup_slow.id, product_id=p1.product_id, quoted_unit_cost=Decimal("248.00"), moq_qty=Decimal("5.000"), pack_size_multiple=Decimal("5.000"), lead_time_days=5))
    for prod, _, _ in skus[1:6]:
        db.session.add(SupplierProduct(store_id=1, supplier_id=sup_staple.id, product_id=prod.product_id, quoted_unit_cost=Decimal("260.00"), moq_qty=Decimal("5.000"), pack_size_multiple=Decimal("5.000"), lead_time_days=2))

    # 14 days of demo history (signed SALE movements matching exact inventory)
    today_ist = datetime.now(IST_TZ).date()
    running = {prod.product_id: open_q for prod, _, open_q in skus}
    for d_off in range(14, 0, -1):
        d_ist = today_ist - timedelta(days=d_off)
        ts = datetime(d_ist.year, d_ist.month, d_ist.day, 13, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
        db.session.add(Transaction(store_id=1, invoice_number=f"INV-ML-{d_off}", total=Decimal("2500.00"), payment_status="paid", created_by_user_id=owner.user_id, created_at=ts))
        for prod, daily_sale, _ in skus:
            prev_q = running[prod.product_id]
            next_q = prev_q - daily_sale
            running[prod.product_id] = next_q
            db.session.add(InventoryMovement(store_id=1, product_id=prod.product_id, movement_type="SALE", quantity=-daily_sale, previous_stock=prev_q, new_stock=next_q, created_at=ts))
    db.session.commit()

    assert reconcile_store_inventory(1)["is_reconciled"] is True

    # 1. OPERATE: Two-stage Draft -> Confirm Khata Sale (1 unit of Medium Item 7)
    p7 = skus[6][0]
    cr_res = client.post(
        "/api/v1/billing/create",
        json={"items": [{"product_id": p7.product_id, "quantity": "1.000"}], "customer_id": cust.customer_id},
    )
    assert cr_res.status_code == 201
    draft_id = cr_res.get_json()["draft_bill_id"]
    conf_res = client.post(
        "/api/v1/billing/confirm",
        json={"draft_bill_id": draft_id, "payment_status": "udhaar", "customer_id": cust.customer_id},
        headers={"X-Idempotency-Key": "ml-bill-1"},
    )
    assert conf_res.status_code == 200

    # 2. DATA HEALTH: Nahi Tha (lost sale) + Maal Aaya with cost spike -> MarginAlert
    lost_res = client.post("/api/v1/inventory/lost-sale", json={"product_id": p1.product_id, "raw_spoken_name": "Fast Staple 1", "requested_qty": "2.000", "source": "voice"})
    assert lost_res.status_code == 201

    p2 = skus[1][0]
    si_res = client.post("/api/v1/inventory/stock-in", json={"items": [{"product_id": p2.product_id, "quantity": "2.000", "unit_cost_price": "305.00", "supplier_name": "General Staple Distributor"}]}, headers={"X-Idempotency-Key": "ml-stockin-1"})
    assert si_res.status_code == 201
    assert len(si_res.get_json()["data"]["margin_alerts"]) == 1

    # 3. UNDERSTAND & PREDICT: Materialize state + verify forecasts & dead-stock
    for d_off in range(14, 0, -1):
        compute_daily_state_for_store(1, target_date=today_ist - timedelta(days=d_off))
    ref_res = client.post("/api/v1/intelligence/state/refresh", json={"snapshot_date": (today_ist - timedelta(days=1)).isoformat()}, headers={"X-Idempotency-Key": "ml-refresh-1"})
    assert ref_res.status_code == 200

    fc_res = client.get(f"/api/v1/intelligence/forecasts?as_of_date={(today_ist - timedelta(days=1)).isoformat()}")
    assert fc_res.status_code == 200
    assert fc_res.get_json()["data"]["data_maturity"]["tier"] == "TIER_1_VELOCITY"

    # 4. DECIDE: Morning Briefing + XAI + Recommendation Acceptance
    br_res = client.get(f"/api/v1/intelligence/briefing?lang=hi&as_of_date={(today_ist - timedelta(days=1)).isoformat()}&audio=false")
    assert br_res.status_code == 200
    br_data = br_res.get_json()["data"]
    assert 3 <= len(br_data["actions"]) <= 5
    first_rec_id = br_data["actions"][0]["id"]
    assert client.post(f"/api/v1/intelligence/recommendations/{first_rec_id}/action", json={"action": "ACCEPTED"}).status_code == 200

    # 5. PROCURE: Smart Buy under 9,000 budget vs ~14,200+ unrestricted demand -> OWNER Approve + Dispatch
    sb_res = client.post("/api/v1/procurement/smart-buy", json={"budget_inr": "9000.00", "as_of_date": (today_ist - timedelta(days=1)).isoformat()})
    assert sb_res.status_code == 200
    sb_data = sb_res.get_json()["data"]
    assert Decimal(sb_data["recommended_spend_inr"]) <= Decimal("9000.00")
    assert len(sb_data["avoid_buying_items"]) >= 1  # Dead stock held

    fast_lines = [it for it in sb_data["buy_now_items"] if it["supplier_id"] == sup_fast.id]
    assert len(fast_lines) == 1  # Fast Reliable Wholesaler beat Slow Cheap Depot!

    po_res = client.post(
        "/api/v1/procurement/orders",
        json={"supplier_id": sup_fast.id, "budget_cap_inr": "9000.00", "items": [{"product_id": fast_lines[0]["product_id"], "ordered_qty": fast_lines[0]["recommended_qty"], "quoted_unit_cost": fast_lines[0]["quoted_unit_cost"]}]},
        headers={"X-Idempotency-Key": "ml-po-create-1"},
    )
    assert po_res.status_code == 201
    po_id = po_res.get_json()["data"]["id"]
    po_item_id = po_res.get_json()["data"]["items"][0]["id"]

    app_res = client.post(f"/api/v1/procurement/orders/{po_id}/approve", json={"lang": "hi"}, headers={"X-Idempotency-Key": "ml-po-approve-1"})
    assert app_res.status_code == 200
    assert app_res.get_json()["data"]["wa_me_url"].startswith("https://wa.me/919876543210?text=")
    assert client.post(f"/api/v1/procurement/orders/{po_id}/mark-dispatched", headers={"X-Idempotency-Key": "ml-po-disp-1"}).status_code == 200

    # 6. LEARN: PO Receive -> Stock, Cost/Margin Guard, Supplier EWMA, Accuracy API & Final Ledger Reconciliation
    before_rel = Supplier.query.get(sup_fast.id).composite_reliability_score
    rcv_res = client.post(
        f"/api/v1/procurement/orders/{po_id}/receive",
        json={"received_lines": [{"po_item_id": po_item_id, "received_qty": fast_lines[0]["recommended_qty"], "actual_unit_cost": "260.00"}], "actual_delivery_days": 1},
        headers={"X-Idempotency-Key": "ml-po-rcv-1"},
    )
    assert rcv_res.status_code == 200
    assert rcv_res.get_json()["data"]["order"]["status"] == "RECEIVED"
    assert Supplier.query.get(sup_fast.id).composite_reliability_score >= before_rel

    acc_res = client.get("/api/v1/intelligence/accuracy")
    assert acc_res.status_code == 200
    assert acc_res.get_json()["data"]["recommendation_acceptance"]["accepted"] >= 1

    # Hard ledger reconciliation invariant across all 15 SKUs
    assert reconcile_store_inventory(1)["is_reconciled"] is True
