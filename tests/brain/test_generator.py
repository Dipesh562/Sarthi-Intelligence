import pytest
from unittest.mock import patch, MagicMock
from app.brain.generator import BrainSQLGenerator

def test_clean_sql_output():
    # Markdown block
    raw1 = "```sql\nSELECT * FROM v_sales;\n```"
    assert BrainSQLGenerator._clean_sql_output(raw1) == "SELECT * FROM v_sales"

    # Trailing semicolon
    raw2 = "SELECT total FROM v_sales WHERE sale_date_ist = :today;"
    assert BrainSQLGenerator._clean_sql_output(raw2) == "SELECT total FROM v_sales WHERE sale_date_ist = :today"

    # Raw block without lang tag
    raw3 = "```\nSELECT * FROM v_products\n```"
    assert BrainSQLGenerator._clean_sql_output(raw3) == "SELECT * FROM v_products"

@patch('app.brain.generator.call_gemini_with_backoff')
def test_generator_single_shot_success(mock_call):
    mock_call.return_value = "SELECT invoice_number, total FROM v_sales WHERE sale_date_ist = :today"

    res = BrainSQLGenerator.generate_sql("Aaj ka total sale kitna hua?")
    assert res["success"] is True
    assert "v_sales" in res["referenced_views"]
    assert res["error"] is None
    assert res["llm_calls_made"] == 1

@patch('app.brain.generator.call_gemini_with_backoff')
def test_generator_repair_loop(mock_call):
    # First response invalid (queries base table 'transactions'), second response repaired (queries 'v_sales')
    mock_call.side_effect = [
        "SELECT * FROM transactions WHERE sale_date = :today",
        "SELECT * FROM v_sales WHERE sale_date_ist = :today"
    ]

    res = BrainSQLGenerator.generate_sql("Today's sales?")
    assert res["success"] is True
    assert "v_sales" in res["referenced_views"]
    assert res["llm_calls_made"] == 2
    assert mock_call.call_count == 2

@patch('app.brain.generator.call_gemini_with_backoff')
def test_generator_double_rejection_fails_cleanly(mock_call):
    # Both initial and repair return disallowed table
    mock_call.side_effect = [
        "SELECT * FROM users",
        "SELECT * FROM transactions"
    ]

    res = BrainSQLGenerator.generate_sql("Show users")
    assert res["success"] is False
    assert "VALIDATION_FAILED" in res["error"]
    assert res["llm_calls_made"] == 2
