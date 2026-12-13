import pytest
from app.brain.summarizer import BrainSummarizer, format_indian_currency

def test_format_indian_currency():
    assert format_indian_currency(0) == "₹0.00"
    assert format_indian_currency(50) == "₹50.00"
    assert format_indian_currency(1250.5) == "₹1,250.50"
    assert format_indian_currency(123456.78) == "₹1,23,456.78"
    assert format_indian_currency(10000000) == "₹1,00,00,000.00"
    assert format_indian_currency(-450.0) == "-₹450.00"

def test_summarize_empty_results():
    cols = [{"name": "total", "type": "currency"}]
    assert "नाही" in BrainSummarizer.summarize([], cols, language="mr")
    assert "नहीं मिला" in BrainSummarizer.summarize([], cols, language="hi")
    assert "No records found" in BrainSummarizer.summarize([], cols, language="en")

def test_summarize_single_row_sales():
    cols = [
        {"name": "total_revenue", "type": "currency"},
        {"name": "bills_count", "type": "number"}
    ]
    rows = [{"total_revenue": "12500.00", "bills_count": 15}]

    mr_sum = BrainSummarizer.summarize(rows, cols, language="mr")
    assert "₹12,500.00" in mr_sum
    assert "15 बिले" in mr_sum

    hi_sum = BrainSummarizer.summarize(rows, cols, language="hi")
    assert "₹12,500.00" in hi_sum
    assert "15 बिल" in hi_sum

    en_sum = BrainSummarizer.summarize(rows, cols, language="en")
    assert "₹12,500.00" in en_sum
    assert "15 bills" in en_sum

def test_summarize_single_row_profit():
    cols = [{"name": "total_profit", "type": "currency"}]
    rows = [{"total_profit": "3450.00"}]

    mr_sum = BrainSummarizer.summarize(rows, cols, language="mr")
    assert "नफा" in mr_sum
    assert "₹3,450.00" in mr_sum

    hi_sum = BrainSummarizer.summarize(rows, cols, language="hi")
    assert "मुनाफा" in hi_sum
    assert "₹3,450.00" in hi_sum

def test_summarize_single_row_udhaar():
    cols = [{"name": "total_balance", "type": "currency"}]
    rows = [{"total_balance": "850.00"}]

    mr_sum = BrainSummarizer.summarize(rows, cols, language="mr")
    assert "बाकी" in mr_sum
    assert "₹850.00" in mr_sum

    hi_sum = BrainSummarizer.summarize(rows, cols, language="hi")
    assert "उधारी" in hi_sum
    assert "₹850.00" in hi_sum

def test_summarize_multi_row_products():
    cols = [
        {"name": "product_name", "type": "text"},
        {"name": "total_sold", "type": "number"}
    ]
    rows = [
        {"product_name": "Tata Salt", "total_sold": 45},
        {"product_name": "Maggi", "total_sold": 30},
        {"product_name": "Fortune Oil", "total_sold": 12}
    ]

    mr_sum = BrainSummarizer.summarize(rows, cols, language="mr")
    assert "3 उत्पादने" in mr_sum
    assert "Tata Salt" in mr_sum

    en_sum = BrainSummarizer.summarize(rows, cols, language="en")
    assert "3 products found" in en_sum
    assert "Tata Salt" in en_sum


def test_none_amounts_and_stock_valuation_labels():
    cols_sales = [{"name": "total_sales", "type": "currency"}, {"name": "bill_count", "type": "number"}]
    out_none = BrainSummarizer.summarize([{"total_sales": None, "bill_count": None}], cols_sales, language="mr")
    assert "None" not in out_none
    assert "₹0.00" in out_none

    cols_val = [{"name": "total_inventory_cost", "type": "currency"}]
    out_val = BrainSummarizer.summarize([{"total_inventory_cost": "1155.00"}], cols_val, language="en")
    assert "valuation" in out_val.lower()
    assert "sales" not in out_val.lower()
    assert "₹1,155.00" in out_val

    ok_good, _ = BrainSummarizer.verify_numbers_in_summary("Total stock valuation is ₹1,155.00.", [{"total_inventory_cost": "1155.00"}], language="en")
    assert ok_good is True

    ok_bad, safe = BrainSummarizer.verify_numbers_in_summary("Total sales is ₹9,999.00.", [{"total_inventory_cost": "1155.00"}], language="en")
    assert ok_bad is False
    assert "9,999" not in safe
