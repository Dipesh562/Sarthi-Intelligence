from __future__ import annotations

import random
from decimal import Decimal

from app.services.smart_buy_engine import select_best_supplier_offer, solve_smart_buy_greedy


def test_smart_buy_budget_cap_moq_dead_stock_and_lead_time_tradeoff():
    # Total unrestricted 7d target > 14,200 INR; tight budget = 9,000 INR
    skus = [
        {
            "product_id": 1,
            "product_name": "Urgent Milk 1L",
            "unit": "packet",
            "current_stock": Decimal("4.000"),
            "incoming_po_qty": Decimal("0.000"),
            "censored_daily_velocity": Decimal("10.0000"),
            "days_until_stockout": Decimal("0.40"),
            "unit_cost": Decimal("55.00"),
            "selling_price": Decimal("64.00"),
            "offers": [
                # Fast reliable supplier (1d, 55 INR) vs slow slightly cheaper supplier (5d, 52 INR)
                {
                    "supplier_id": 10,
                    "supplier_name": "Fast Dairy",
                    "quoted_unit_cost": Decimal("55.00"),
                    "moq_qty": Decimal("20.000"),
                    "pack_size_multiple": Decimal("10.000"),
                    "lead_time_days": 1,
                    "min_order_value_inr": Decimal("500.00"),
                    "delivery_fee_inr": Decimal("50.00"),
                    "composite_reliability_score": Decimal("95.00"),
                },
                {
                    "supplier_id": 11,
                    "supplier_name": "Slow Dairy",
                    "quoted_unit_cost": Decimal("52.00"),
                    "moq_qty": Decimal("20.000"),
                    "pack_size_multiple": Decimal("10.000"),
                    "lead_time_days": 5,
                    "min_order_value_inr": Decimal("500.00"),
                    "delivery_fee_inr": Decimal("0.00"),
                    "composite_reliability_score": Decimal("70.00"),
                },
            ],
        },
        {
            "product_id": 2,
            "product_name": "Atta 10kg",
            "unit": "bag",
            "current_stock": Decimal("5.000"),
            "incoming_po_qty": Decimal("0.000"),
            "censored_daily_velocity": Decimal("3.0000"),
            "days_until_stockout": Decimal("1.67"),
            "unit_cost": Decimal("350.00"),
            "selling_price": Decimal("410.00"),
            "offers": [],  # UNASSIGNED_SUPPLIER fallback
        },
        {
            "product_id": 3,
            "product_name": "Dead Stock Ghee",
            "unit": "jar",
            "current_stock": Decimal("20.000"),
            "incoming_po_qty": Decimal("0.000"),
            "censored_daily_velocity": Decimal("0.2000"),
            "days_until_stockout": Decimal("100.00"),
            "unit_cost": Decimal("500.00"),
            "selling_price": Decimal("560.00"),
            "offers": [],
        },
    ]

    # Verify lead-time wins over cheap slow supplier on urgent milk
    best_milk = select_best_supplier_offer(skus[0], skus[0]["offers"])
    assert best_milk["supplier_name"] == "Fast Dairy"

    plan = solve_smart_buy_greedy(skus, Decimal("9000.00"))
    assert plan["recommended_spend_inr"] <= Decimal("9000.00")
    assert plan["capital_saved_inr"] == Decimal("10000.00")
    assert len(plan["avoid_buying_items"]) == 1
    assert plan["avoid_buying_items"][0]["product_name"] == "Dead Stock Ghee"

    buy_map = {it["product_name"]: it for it in plan["buy_now_items"]}
    assert "Urgent Milk 1L" in buy_map
    assert buy_map["Urgent Milk 1L"]["recommended_qty"] >= Decimal("20.000")  # MOQ honored
    assert buy_map["Urgent Milk 1L"]["recommended_qty"] % Decimal("10.000") == Decimal("0")  # pack honored
    assert buy_map["Atta 10kg"]["unassigned_supplier"] is True

    # Tiny budget < single MOQ -> spend == 0.00, gracefully postponed
    tiny = solve_smart_buy_greedy(skus[:1], Decimal("100.00"))
    assert tiny["buy_now_items"] == []
    assert tiny["recommended_spend_inr"] == Decimal("0.00")
    assert len(tiny["postponed_items"]) == 1


def test_smart_buy_property_invariants_across_100_random_fixtures():
    rng = random.Random(42)
    for _ in range(100):
        budget = Decimal(str(rng.randint(500, 25000)))
        suppliers = [
            {
                "supplier_id": sid,
                "supplier_name": f"Sup-{sid}",
                "min_order_value_inr": Decimal(str(rng.choice([0, 500, 1500, 3000]))),
                "delivery_fee_inr": Decimal(str(rng.choice([0, 40, 100]))),
                "lead_time_days": rng.randint(1, 5),
                "composite_reliability_score": Decimal(str(rng.randint(60, 98))),
            }
            for sid in (1, 2, 3)
        ]
        skus = []
        for pid in range(1, rng.randint(3, 10)):
            offers = []
            for sup in rng.sample(suppliers, k=rng.randint(0, 2)):
                offers.append(
                    {
                        **sup,
                        "quoted_unit_cost": Decimal(str(rng.randint(15, 450))),
                        "moq_qty": Decimal(str(rng.choice([1, 5, 10, 12]))),
                        "pack_size_multiple": Decimal(str(rng.choice([1, 2, 5, 6]))),
                    }
                )
            stock = Decimal(str(rng.randint(0, 30)))
            vel = Decimal(str(rng.randint(1, 8)))
            days = (stock / vel).quantize(Decimal("0.01"))
            skus.append(
                {
                    "product_id": pid,
                    "product_name": f"SKU-{pid}",
                    "unit": "pc",
                    "current_stock": stock,
                    "incoming_po_qty": Decimal("0.000"),
                    "censored_daily_velocity": vel,
                    "days_until_stockout": days,
                    "unit_cost": Decimal(str(rng.randint(20, 300))),
                    "selling_price": Decimal(str(rng.randint(25, 350))),
                    "offers": offers,
                }
            )

        plan = solve_smart_buy_greedy(skus, budget)
        assert isinstance(plan["recommended_spend_inr"], Decimal)
        assert plan["recommended_spend_inr"] <= budget
        for item in plan["buy_now_items"]:
            assert item["recommended_qty"] >= item["moq_qty"]
            assert item["recommended_qty"] % item["pack_size_multiple"] == Decimal("0")
        for grp in plan["supplier_breakdown"]:
            assert grp["items_subtotal_inr"] >= grp["min_order_value_inr"]
