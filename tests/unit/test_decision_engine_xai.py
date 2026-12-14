from __future__ import annotations

from app.services.xai_templates import SUPPORTED_BRIEFING_LANGS, render_xai_explanation, verify_xai_numbers


def test_all_languages_xai_number_consistency():
    contexts = {
        "REORDER_URGENT": {
            "product_name": "Amul Milk 1L",
            "unit": "packet",
            "recommended_qty": "25.000",
            "current_stock": "4.000",
            "censored_daily_velocity": "2.50",
            "days_until_stockout": "1.6",
            "lead_time_days": "2",
            "lead_time_source": "DEFAULT_2D_NO_SUPPLIER",
            "rupee_impact": "1375.00",
        },
        "AVOID_DEAD_STOCK": {
            "product_name": "Slow Biscuit",
            "unit": "pack",
            "current_stock": "60.000",
            "days_until_stockout": "60.0",
            "avoided_spend_inr": "1800.00",
            "rupee_impact": "1800.00",
            "paired_product_name": "Amul Milk 1L",
            "paired_recommended_qty": "25.000",
            "paired_unit": "packet",
        },
        "KHATA_OVERDUE": {
            "customer_name": "Ramesh",
            "rupee_impact": "1250.50",
            "oldest_unpaid_days": 21,
        },
        "MARGIN_ALERT": {
            "product_name": "Sugar 1kg",
            "new_cost_price": "44.00",
            "selling_price": "45.00",
            "suggested_selling_price": "48.00",
        },
        "LOW_STOCK_FACTUAL": {
            "product_name": "Tata Salt",
            "unit": "kg",
            "current_stock": "2.000",
            "low_stock_threshold": "5.000",
        },
    }

    for action_type, ctx in contexts.items():
        for lang in SUPPORTED_BRIEFING_LANGS:
            rendered = render_xai_explanation(action_type, ctx, lang=lang)
            assert rendered
            assert verify_xai_numbers(rendered, ctx), f"Numeric mismatch for {action_type} [{lang}]: {rendered}"

    # Verify default L=2 reason explicitly disclosed
    en_reorder = render_xai_explanation("REORDER_URGENT", contexts["REORDER_URGENT"], lang="en")
    assert "no supplier linked" in en_reorder.lower()

    # Negative check: hallucinated number not in explanation_context fails verification
    assert verify_xai_numbers("Order 99 packets right now", contexts["REORDER_URGENT"]) is False
