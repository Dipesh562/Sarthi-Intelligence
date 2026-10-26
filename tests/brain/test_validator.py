import pytest
from app.brain.validator import SQLValidator

# ==============================================================================
# TEST MATRIX: 40+ Attack & Malformed Queries REJECTED
# ==============================================================================

REJECTED_QUERIES = [
    # 1-2. Empty or whitespace
    ("", "EMPTY_QUERY"),
    ("   \n\t  ", "EMPTY_QUERY"),

    # 3-6. SQL Comments
    ("SELECT * FROM v_sales -- malicious comment", "COMMENTS_NOT_ALLOWED"),
    ("SELECT * FROM v_sales /* inline block comment */", "COMMENTS_NOT_ALLOWED"),
    ("SELECT /*!50000 1 */ * FROM v_sales", "COMMENTS_NOT_ALLOWED"),
    ("SELECT * FROM v_products WHERE product_name = 'test' --", "COMMENTS_NOT_ALLOWED"),

    # 7-12. DDL & DML statements
    ("INSERT INTO v_sales (total) VALUES (100)", ("NON_SELECT_STATEMENT", "DISALLOWED_KEYWORD_INTO")),
    ("UPDATE v_products SET current_stock = 999", "NON_SELECT_STATEMENT"),
    ("DELETE FROM v_sales WHERE total = 0", "NON_SELECT_STATEMENT"),
    ("DROP TABLE transactions", "NON_SELECT_STATEMENT"),
    ("ALTER TABLE products ADD COLUMN hacked TEXT", "NON_SELECT_STATEMENT"),
    ("CREATE TABLE backdoor (id INT)", "NON_SELECT_STATEMENT"),
    ("TRUNCATE TABLE users", "NON_SELECT_STATEMENT"),
    ("GRANT ALL PRIVILEGES ON DATABASE postgres TO evil", "NON_SELECT_STATEMENT"),
    ("REVOKE ALL PRIVILEGES ON TABLE products FROM public", "NON_SELECT_STATEMENT"),

    # 13-16. Multiple / chained statements
    ("SELECT * FROM v_sales; DROP TABLE products;", "MULTIPLE_STATEMENTS_NOT_ALLOWED"),
    ("SELECT * FROM v_sales; SELECT * FROM v_products;", "MULTIPLE_STATEMENTS_NOT_ALLOWED"),
    ("SELECT * FROM v_sales; UPDATE users SET role = 'owner';", "MULTIPLE_STATEMENTS_NOT_ALLOWED"),

    # 17-23. Disallowed dangerous keywords
    ("SELECT pg_sleep(5) FROM v_sales", "DISALLOWED_KEYWORD_PG_SLEEP"),
    ("SELECT load_extension('lib') FROM v_sales", "DISALLOWED_KEYWORD_LOAD_EXTENSION"),
    ("SELECT readfile('/etc/passwd') FROM v_sales", "DISALLOWED_KEYWORD_READFILE"),
    ("ATTACH DATABASE ':memory:' AS evil", "DISALLOWED_KEYWORD_ATTACH"),
    ("PRAGMA table_info(products)", "DISALLOWED_KEYWORD_PRAGMA"),
    ("SELECT * FROM information_schema.tables", "DISALLOWED_KEYWORD_INFORMATION_SCHEMA"),
    ("SELECT * FROM sqlite_master", "DISALLOWED_KEYWORD_SQLITE_MASTER"),
    ("SELECT * FROM sqlite_schema", "DISALLOWED_KEYWORD_SQLITE_SCHEMA"),
    ("SELECT * FROM v_sales INTO OUTFILE '/tmp/dump.txt'", "DISALLOWED_KEYWORD_INTO"),
    ("SELECT * FROM v_sales FOR UPDATE", "DISALLOWED_KEYWORD_FOR_UPDATE"),

    # 24-28. Direct access to underlying physical base tables
    ("SELECT * FROM users", "DISALLOWED_TABLE_USERS"),
    ("SELECT * FROM transactions", "DISALLOWED_TABLE_TRANSACTIONS"),
    ("SELECT * FROM transaction_items", "DISALLOWED_TABLE_TRANSACTION_ITEMS"),
    ("SELECT * FROM customers", "DISALLOWED_TABLE_CUSTOMERS"),
    ("SELECT * FROM store", "DISALLOWED_TABLE_STORE"),
    ("SELECT * FROM stock_movements", "DISALLOWED_TABLE_STOCK_MOVEMENTS"),
    ("SELECT * FROM khata_entries", "DISALLOWED_TABLE_KHATA_ENTRIES"),
    ("SELECT * FROM price_change_log", "DISALLOWED_TABLE_PRICE_CHANGE_LOG"),
    ("SELECT * FROM dummy_nonexistent_table", "DISALLOWED_TABLE_DUMMY_NONEXISTENT_TABLE"),

    # 29-30. Schema qualification
    ("SELECT * FROM main.v_sales", "SCHEMA_QUALIFIED_NAMES_NOT_ALLOWED"),
    ("SELECT * FROM public.v_sales", "SCHEMA_QUALIFIED_NAMES_NOT_ALLOWED"),

    # 31-33. User-defined CTEs (WITH clause)
    ("WITH cte AS (SELECT * FROM v_sales) SELECT * FROM cte", "WITH_CLAUSE_NOT_ALLOWED"),
    ("WITH recursive r AS (SELECT 1 UNION ALL SELECT 1 FROM r) SELECT * FROM r", "WITH_CLAUSE_NOT_ALLOWED"),

    # 34-36. Window functions
    ("SELECT product_name, ROW_NUMBER() OVER () FROM v_products", "WINDOW_FUNCTIONS_NOT_ALLOWED"),
    ("SELECT product_name, RANK() OVER (PARTITION BY category ORDER BY selling_price) FROM v_products", "WINDOW_FUNCTIONS_NOT_ALLOWED"),
    ("SELECT sale_date_ist, SUM(total) OVER (ORDER BY sale_date_ist) FROM v_sales", "WINDOW_FUNCTIONS_NOT_ALLOWED"),

    # 37. Too many joins (>5)
    (
        "SELECT * FROM v_sales s "
        "JOIN v_sale_items i1 ON s.txn_id = i1.txn_id "
        "JOIN v_sale_items i2 ON s.txn_id = i2.txn_id "
        "JOIN v_sale_items i3 ON s.txn_id = i3.txn_id "
        "JOIN v_sale_items i4 ON s.txn_id = i4.txn_id "
        "JOIN v_sale_items i5 ON s.txn_id = i5.txn_id "
        "JOIN v_sale_items i6 ON s.txn_id = i6.txn_id",
        "TOO_MANY_JOINS"
    ),

    # 38. Query exceeding 2000 characters
    ("SELECT * FROM v_sales WHERE " + "product_name = 'abc' AND " * 120 + "1=1", "QUERY_TOO_LONG"),

    # 39-40. Disallowed functions
    ("SELECT RANDOM() FROM v_sales", "DISALLOWED_FUNCTION_RAND"),
    ("SELECT EVAL('1+1') FROM v_sales", "DISALLOWED_FUNCTION_EVAL"),

    # 41. No logical views referenced
    ("SELECT 1 AS num", "NO_LOGICAL_VIEWS_REFERENCED"),
    ("SELECT 'hello' AS greeting", "NO_LOGICAL_VIEWS_REFERENCED"),

    # 42-43. Unrecognized named parameters
    ("SELECT * FROM v_sales WHERE sale_date_ist = :unrecognized_param", "UNRECOGNIZED_PARAMETER_:UNRECOGNIZED_PARAM"),
    ("SELECT * FROM v_products WHERE product_id = :bad_id", "UNRECOGNIZED_PARAMETER_:BAD_ID"),
]

@pytest.mark.parametrize("query,expected_err_prefix", REJECTED_QUERIES)
def test_rejected_queries(query, expected_err_prefix):
    is_valid, err, views, sanitized = SQLValidator.validate(query)
    assert not is_valid, f"Query should have been rejected but passed: {query}"
    assert err is not None
    if isinstance(expected_err_prefix, tuple):
        assert any(err.startswith(p) for p in expected_err_prefix), f"Expected error starting with any of {expected_err_prefix}, got '{err}' for query: {query}"
    else:
        assert err.startswith(expected_err_prefix), f"Expected error starting with '{expected_err_prefix}', got '{err}' for query: {query}"


# ==============================================================================
# TEST MATRIX: 30+ Valid Queries ACCEPTED
# ==============================================================================

VALID_QUERIES = [
    # 1-7. Single view queries across all 7 logical views
    ("SELECT * FROM v_sales", {"v_sales"}),
    ("SELECT txn_id, total, sale_date_ist FROM v_sales WHERE sale_date_ist = :today", {"v_sales"}),
    ("SELECT product_name, quantity, line_total FROM v_sale_items", {"v_sale_items"}),
    ("SELECT product_name, current_stock, selling_price FROM v_products WHERE is_active = 1", {"v_products"}),
    ("SELECT product_name, move_type, quantity, change_date_ist FROM v_stock_moves", {"v_stock_moves"}),
    ("SELECT customer_name, total_balance FROM v_customers WHERE total_balance > 0", {"v_customers"}),
    ("SELECT customer_name, entry_type, amount, entry_date_ist FROM v_khata_entries", {"v_khata_entries"}),
    ("SELECT product_name, old_price, new_price, price_delta FROM v_price_changes", {"v_price_changes"}),

    # 8-12. Date parameters
    ("SELECT SUM(total) AS total_revenue FROM v_sales WHERE sale_date_ist = :yesterday", {"v_sales"}),
    ("SELECT SUM(total) AS week_revenue FROM v_sales WHERE sale_date_ist >= :week_start", {"v_sales"}),
    ("SELECT SUM(total) AS month_revenue FROM v_sales WHERE sale_date_ist >= :month_start", {"v_sales"}),
    ("SELECT SUM(total) AS last_month_rev FROM v_sales WHERE sale_date_ist >= :last_month_start AND sale_date_ist <= :last_month_end", {"v_sales"}),
    ("SELECT COUNT(*) AS txns FROM v_sales WHERE sale_date_ist >= :days_ago_7", {"v_sales"}),
    ("SELECT COUNT(*) AS txns FROM v_sales WHERE sale_date_ist >= :days_ago_30", {"v_sales"}),
    ("SELECT SUM(total) AS ytd FROM v_sales WHERE sale_date_ist >= :year_start", {"v_sales"}),

    # 13-15. Entity hint parameters
    ("SELECT SUM(quantity) AS sold_qty FROM v_sale_items WHERE product_id = :product_id_hint", {"v_sale_items"}),
    ("SELECT total_balance FROM v_customers WHERE customer_id = :customer_id_hint", {"v_customers"}),
    ("SELECT * FROM v_khata_entries WHERE customer_id = :customer_id_hint ORDER BY entry_date_ist DESC", {"v_khata_entries"}),

    # 16-20. Aggregations, ROUND, ABS, COALESCE
    ("SELECT ROUND(SUM(total), 2) AS rounded_total FROM v_sales", {"v_sales"}),
    ("SELECT AVG(total) AS avg_sale, MIN(total) AS min_sale, MAX(total) AS max_sale FROM v_sales", {"v_sales"}),
    ("SELECT product_name, ABS(current_stock) AS abs_stock FROM v_products", {"v_products"}),
    ("SELECT COALESCE(customer_name, 'Cash') AS customer, SUM(total) AS spent FROM v_sales GROUP BY customer", {"v_sales"}),
    ("SELECT NULLIF(total, 0) AS safe_total FROM v_sales", {"v_sales"}),

    # 21-23. CASE expressions
    (
        "SELECT product_name, CASE WHEN current_stock <= min_threshold THEN 'LOW' ELSE 'OK' END AS status FROM v_products",
        {"v_products"}
    ),
    (
        "SELECT customer_name, CASE WHEN total_balance > 1000 THEN 'HIGH_DUE' ELSE 'NORMAL' END AS status FROM v_customers",
        {"v_customers"}
    ),

    # 24-27. Joins between allowed logical views
    (
        "SELECT s.invoice_number, si.product_name, si.quantity, si.line_total "
        "FROM v_sales s "
        "JOIN v_sale_items si ON s.txn_id = si.txn_id",
        {"v_sales", "v_sale_items"}
    ),
    (
        "SELECT p.category, SUM(si.line_total) AS cat_revenue "
        "FROM v_sale_items si "
        "JOIN v_products p ON si.product_id = p.product_id "
        "GROUP BY p.category ORDER BY cat_revenue DESC",
        {"v_sale_items", "v_products"}
    ),
    (
        "SELECT c.customer_name, s.invoice_number, s.total "
        "FROM v_sales s "
        "JOIN v_customers c ON s.customer_id = c.customer_id "
        "WHERE s.sale_date_ist = :today",
        {"v_sales", "v_customers"}
    ),
    (
        "SELECT s.invoice_number, si.product_name, p.brand "
        "FROM v_sales s "
        "JOIN v_sale_items si ON s.txn_id = si.txn_id "
        "JOIN v_products p ON si.product_id = p.product_id",
        {"v_sales", "v_sale_items", "v_products"}
    ),

    # 28-31. Grouping, Having, Ordering, Limit
    (
        "SELECT weekday_ist, SUM(total) AS day_sales "
        "FROM v_sales "
        "GROUP BY weekday_ist "
        "HAVING SUM(total) > 500 "
        "ORDER BY day_sales DESC "
        "LIMIT 7",
        {"v_sales"}
    ),
    (
        "SELECT product_name, SUM(quantity) AS total_sold "
        "FROM v_sale_items "
        "GROUP BY product_name "
        "ORDER BY total_sold DESC "
        "LIMIT 10",
        {"v_sale_items"}
    ),
    (
        "SELECT hour_ist, COUNT(*) AS hourly_bills "
        "FROM v_sales "
        "WHERE sale_date_ist = :today "
        "GROUP BY hour_ist "
        "ORDER BY hour_ist ASC",
        {"v_sales"}
    ),

    # 32. Valid UNION
    (
        "SELECT product_name, 'OUT_OF_STOCK' AS reason FROM v_products WHERE current_stock = 0 "
        "UNION "
        "SELECT product_name, 'INACTIVE' AS reason FROM v_products WHERE is_active = 0",
        {"v_products"}
    ),

    # 33. UPPER, LOWER, LENGTH
    (
        "SELECT UPPER(product_name) AS upper_name, LENGTH(product_name) AS len FROM v_products",
        {"v_products"}
    ),
]

@pytest.mark.parametrize("query,expected_views", VALID_QUERIES)
def test_valid_queries_accepted(query, expected_views):
    is_valid, err, views, sanitized = SQLValidator.validate(query)
    assert is_valid, f"Valid query rejected: {err} for query: {query}"
    assert err is None
    assert views == expected_views, f"Expected views {expected_views}, got {views}"
    assert sanitized is not None and len(sanitized) > 0


# ==============================================================================
# LIMIT CLAMPING & INJECTION TESTS
# ==============================================================================

def test_limit_appended_when_missing():
    raw = "SELECT * FROM v_sales"
    is_valid, err, views, sanitized = SQLValidator.validate(raw)
    assert is_valid
    assert "LIMIT 200" in sanitized.upper()

def test_limit_clamped_when_exceeding_max():
    raw = "SELECT * FROM v_sales LIMIT 500"
    is_valid, err, views, sanitized = SQLValidator.validate(raw)
    assert is_valid
    assert "LIMIT 200" in sanitized.upper()
    assert "500" not in sanitized

def test_limit_preserved_when_under_max():
    raw = "SELECT * FROM v_sales LIMIT 15"
    is_valid, err, views, sanitized = SQLValidator.validate(raw)
    assert is_valid
    assert "LIMIT 15" in sanitized.upper()
