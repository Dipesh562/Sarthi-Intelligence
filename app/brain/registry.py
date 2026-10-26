from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Set, Tuple

# Supported Logical View Names
ALLOWED_LOGICAL_VIEWS = {
    'v_sales',
    'v_sale_items',
    'v_products',
    'v_stock_moves',
    'v_customers',
    'v_khata_entries',
    'v_price_changes',
}

ALLOWED_NAMED_PARAMS = {
    ':today',
    ':yesterday',
    ':week_start',
    ':month_start',
    ':last_month_start',
    ':last_month_end',
    ':days_ago_7',
    ':days_ago_30',
    ':year_start',
    ':product_id_hint',
    ':customer_id_hint',
}

def get_ist_parameters(now_utc: datetime = None) -> Dict[str, Any]:
    """
    Computes all standard named parameters in Indian Standard Time (IST = UTC + 05:30).
    """
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    now_ist = now_utc.astimezone(ist_tz)
    today = now_ist.date()

    yesterday = today - timedelta(days=1)
    # week_start is Monday (0 = Monday in Python)
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    
    # Last month start & end
    last_month_end = month_start - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)

    days_ago_7 = today - timedelta(days=7)
    days_ago_30 = today - timedelta(days=30)
    year_start = today.replace(month=1, day=1)

    return {
        "today": today.isoformat(),
        "yesterday": yesterday.isoformat(),
        "week_start": week_start.isoformat(),
        "month_start": month_start.isoformat(),
        "last_month_start": last_month_start.isoformat(),
        "last_month_end": last_month_end.isoformat(),
        "days_ago_7": days_ago_7.isoformat(),
        "days_ago_30": days_ago_30.isoformat(),
        "year_start": year_start.isoformat(),
    }

class ViewRegistry:
    """
    Maintains SQL definitions for all logical views per dialect (SQLite vs PostgreSQL).
    Generates CTE (Common Table Expression) wrappers to scope queries strictly to the active store.
    """

    @classmethod
    def get_view_sql(cls, view_name: str, dialect: str = 'sqlite') -> str:
        dialect = dialect.lower() if dialect else 'sqlite'
        is_pg = 'postgres' in dialect

        if view_name == 'v_sales':
            if is_pg:
                return (
                    "SELECT "
                    "t.txn_id, "
                    "t.invoice_number, "
                    "(t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')::DATE AS sale_date_ist, "
                    "(EXTRACT(ISODOW FROM (t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')) - 1)::INT AS weekday_ist, "
                    "EXTRACT(HOUR FROM (t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata'))::INT AS hour_ist, "
                    "to_char(t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM') AS month_key, "
                    "t.total, "
                    "t.payment_status, "
                    "t.customer_id, "
                    "c.name AS customer_name, "
                    "u.name AS cashier_name "
                    "FROM transactions t "
                    "LEFT JOIN customers c ON c.customer_id = t.customer_id "
                    "LEFT JOIN users u ON u.user_id = t.created_by_user_id "
                    "WHERE t.store_id = :store_id AND t.voided_at IS NULL"
                )
            else:
                return (
                    "SELECT "
                    "t.txn_id, "
                    "t.invoice_number, "
                    "date(datetime(t.created_at, '+330 minutes')) AS sale_date_ist, "
                    "(CAST(strftime('%w', datetime(t.created_at, '+330 minutes')) AS INTEGER) + 6) % 7 AS weekday_ist, "
                    "CAST(strftime('%H', datetime(t.created_at, '+330 minutes')) AS INTEGER) AS hour_ist, "
                    "strftime('%Y-%m', datetime(t.created_at, '+330 minutes')) AS month_key, "
                    "t.total, "
                    "t.payment_status, "
                    "t.customer_id, "
                    "c.name AS customer_name, "
                    "u.name AS cashier_name "
                    "FROM transactions t "
                    "LEFT JOIN customers c ON c.customer_id = t.customer_id "
                    "LEFT JOIN users u ON u.user_id = t.created_by_user_id "
                    "WHERE t.store_id = :store_id AND t.voided_at IS NULL"
                )

        elif view_name == 'v_sale_items':
            if is_pg:
                return (
                    "SELECT "
                    "ti.txn_id, "
                    "(t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')::DATE AS sale_date_ist, "
                    "(EXTRACT(ISODOW FROM (t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')) - 1)::INT AS weekday_ist, "
                    "EXTRACT(HOUR FROM (t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata'))::INT AS hour_ist, "
                    "to_char(t.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM') AS month_key, "
                    "ti.product_id, "
                    "p.name AS product_name, "
                    "p.brand, "
                    "p.category, "
                    "p.unit, "
                    "ti.quantity, "
                    "ti.unit_price, "
                    "ti.line_total, "
                    "p.cost_price, "
                    "CASE WHEN p.cost_price IS NOT NULL THEN ti.line_total - (ti.quantity * p.cost_price) ELSE NULL END AS line_profit "
                    "FROM transactions t "
                    "JOIN transaction_items ti ON ti.txn_id = t.txn_id "
                    "JOIN products p ON p.product_id = ti.product_id "
                    "WHERE t.store_id = :store_id AND t.voided_at IS NULL"
                )
            else:
                return (
                    "SELECT "
                    "ti.txn_id, "
                    "date(datetime(t.created_at, '+330 minutes')) AS sale_date_ist, "
                    "(CAST(strftime('%w', datetime(t.created_at, '+330 minutes')) AS INTEGER) + 6) % 7 AS weekday_ist, "
                    "CAST(strftime('%H', datetime(t.created_at, '+330 minutes')) AS INTEGER) AS hour_ist, "
                    "strftime('%Y-%m', datetime(t.created_at, '+330 minutes')) AS month_key, "
                    "ti.product_id, "
                    "p.name AS product_name, "
                    "p.brand, "
                    "p.category, "
                    "p.unit, "
                    "ti.quantity, "
                    "ti.unit_price, "
                    "ti.line_total, "
                    "p.cost_price, "
                    "CASE WHEN p.cost_price IS NOT NULL THEN ti.line_total - (ti.quantity * p.cost_price) ELSE NULL END AS line_profit "
                    "FROM transactions t "
                    "JOIN transaction_items ti ON ti.txn_id = t.txn_id "
                    "JOIN products p ON p.product_id = ti.product_id "
                    "WHERE t.store_id = :store_id AND t.voided_at IS NULL"
                )

        elif view_name == 'v_products':
            return (
                "SELECT "
                "p.product_id, "
                "p.name AS product_name, "
                "p.name, "
                "p.normalized_name, "
                "p.brand, "
                "p.category, "
                "p.unit, "
                "p.price AS selling_price, "
                "p.price, "
                "p.cost_price, "
                "CASE WHEN p.price > 0 AND p.cost_price IS NOT NULL THEN ROUND(((p.price - p.cost_price) / p.price) * 100.0, 2) ELSE NULL END AS margin_pct, "
                "COALESCE(i.quantity_on_hand, 0) AS current_stock, "
                "COALESCE(i.quantity_on_hand, 0) AS quantity_on_hand, "
                "COALESCE(i.low_stock_threshold, 0) AS min_threshold, "
                "COALESCE(i.low_stock_threshold, 0) AS low_stock_threshold, "
                "CASE WHEN COALESCE(i.quantity_on_hand, 0) <= COALESCE(i.low_stock_threshold, 0) THEN 1 ELSE 0 END AS is_low_stock, "
                "CASE "
                "WHEN COALESCE(i.quantity_on_hand, 0) <= 0 THEN 'out_of_stock' "
                "WHEN COALESCE(i.quantity_on_hand, 0) <= COALESCE(i.low_stock_threshold, 0) THEN 'low_stock' "
                "ELSE 'in_stock' "
                "END AS stock_status, "
                "p.is_active "
                "FROM products p "
                "LEFT JOIN inventory i ON i.product_id = p.product_id "
                "WHERE p.store_id = :store_id"
            )

        elif view_name == 'v_stock_moves':
            if is_pg:
                return (
                    "SELECT "
                    "im.movement_id, "
                    "(im.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')::DATE AS movement_date_ist, "
                    "im.product_id, "
                    "p.name AS product_name, "
                    "p.brand, "
                    "p.category, "
                    "im.movement_type, "
                    "im.quantity, "
                    "im.previous_stock, "
                    "im.new_stock, "
                    "im.reason "
                    "FROM inventory_movements im "
                    "JOIN products p ON p.product_id = im.product_id "
                    "WHERE im.store_id = :store_id"
                )
            else:
                return (
                    "SELECT "
                    "im.movement_id, "
                    "date(datetime(im.created_at, '+330 minutes')) AS movement_date_ist, "
                    "im.product_id, "
                    "p.name AS product_name, "
                    "p.brand, "
                    "p.category, "
                    "im.movement_type, "
                    "im.quantity, "
                    "im.previous_stock, "
                    "im.new_stock, "
                    "im.reason "
                    "FROM inventory_movements im "
                    "JOIN products p ON p.product_id = im.product_id "
                    "WHERE im.store_id = :store_id"
                )

        elif view_name == 'v_customers':
            if is_pg:
                return (
                    "SELECT "
                    "c.customer_id, "
                    "c.name AS customer_name, "
                    "c.name, "
                    "COALESCE(kb.balance, 0) AS total_balance, "
                    "COALESCE(kb.balance, 0) AS balance, "
                    "COALESCE(tb.bills_count, 0) AS bills_count, "
                    "COALESCE(tb.total_billed, 0) AS total_billed, "
                    "(tb.last_purchase_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')::DATE AS last_purchase_date_ist "
                    "FROM customers c "
                    "LEFT JOIN ("
                    "  SELECT customer_id, SUM(CASE WHEN type = 'credit' THEN amount WHEN type = 'payment' THEN -amount ELSE 0 END) AS balance "
                    "  FROM khata_entries WHERE store_id = :store_id GROUP BY customer_id"
                    ") kb ON kb.customer_id = c.customer_id "
                    "LEFT JOIN ("
                    "  SELECT customer_id, COUNT(*) AS bills_count, SUM(total) AS total_billed, MAX(created_at) AS last_purchase_at "
                    "  FROM transactions WHERE store_id = :store_id AND voided_at IS NULL GROUP BY customer_id"
                    ") tb ON tb.customer_id = c.customer_id "
                    "WHERE c.store_id = :store_id"
                )
            else:
                return (
                    "SELECT "
                    "c.customer_id, "
                    "c.name AS customer_name, "
                    "c.name, "
                    "COALESCE(kb.balance, 0) AS total_balance, "
                    "COALESCE(kb.balance, 0) AS balance, "
                    "COALESCE(tb.bills_count, 0) AS bills_count, "
                    "COALESCE(tb.total_billed, 0) AS total_billed, "
                    "date(datetime(tb.last_purchase_at, '+330 minutes')) AS last_purchase_date_ist "
                    "FROM customers c "
                    "LEFT JOIN ("
                    "  SELECT customer_id, SUM(CASE WHEN type = 'credit' THEN amount WHEN type = 'payment' THEN -amount ELSE 0 END) AS balance "
                    "  FROM khata_entries WHERE store_id = :store_id GROUP BY customer_id"
                    ") kb ON kb.customer_id = c.customer_id "
                    "LEFT JOIN ("
                    "  SELECT customer_id, COUNT(*) AS bills_count, SUM(total) AS total_billed, MAX(created_at) AS last_purchase_at "
                    "  FROM transactions WHERE store_id = :store_id AND voided_at IS NULL GROUP BY customer_id"
                    ") tb ON tb.customer_id = c.customer_id "
                    "WHERE c.store_id = :store_id"
                )

        elif view_name == 'v_khata_entries':
            if is_pg:
                return (
                    "SELECT "
                    "k.entry_id, "
                    "k.customer_id, "
                    "c.name AS customer_name, "
                    "k.type AS entry_type, "
                    "k.amount, "
                    "(k.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')::DATE AS entry_date_ist, "
                    "t.invoice_number "
                    "FROM khata_entries k "
                    "JOIN customers c ON c.customer_id = k.customer_id "
                    "LEFT JOIN transactions t ON t.txn_id = k.txn_id "
                    "WHERE k.store_id = :store_id"
                )
            else:
                return (
                    "SELECT "
                    "k.entry_id, "
                    "k.customer_id, "
                    "c.name AS customer_name, "
                    "k.type AS entry_type, "
                    "k.amount, "
                    "date(datetime(k.created_at, '+330 minutes')) AS entry_date_ist, "
                    "t.invoice_number "
                    "FROM khata_entries k "
                    "JOIN customers c ON c.customer_id = k.customer_id "
                    "LEFT JOIN transactions t ON t.txn_id = k.txn_id "
                    "WHERE k.store_id = :store_id"
                )

        elif view_name == 'v_price_changes':
            if is_pg:
                return (
                    "SELECT "
                    "pcl.id, "
                    "(pcl.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Kolkata')::DATE AS change_date_ist, "
                    "pcl.product_id, "
                    "p.name AS product_name, "
                    "p.brand, "
                    "p.category, "
                    "pcl.old_price, "
                    "pcl.new_price, "
                    "pcl.new_price - pcl.old_price AS price_delta, "
                    "u.name AS changed_by_name "
                    "FROM price_change_log pcl "
                    "JOIN products p ON p.product_id = pcl.product_id "
                    "LEFT JOIN users u ON u.user_id = pcl.changed_by_user_id "
                    "WHERE pcl.store_id = :store_id"
                )
            else:
                return (
                    "SELECT "
                    "pcl.id, "
                    "date(datetime(pcl.created_at, '+330 minutes')) AS change_date_ist, "
                    "pcl.product_id, "
                    "p.name AS product_name, "
                    "p.brand, "
                    "p.category, "
                    "pcl.old_price, "
                    "pcl.new_price, "
                    "pcl.new_price - pcl.old_price AS price_delta, "
                    "u.name AS changed_by_name "
                    "FROM price_change_log pcl "
                    "JOIN products p ON p.product_id = pcl.product_id "
                    "LEFT JOIN users u ON u.user_id = pcl.changed_by_user_id "
                    "WHERE pcl.store_id = :store_id"
                )

        raise ValueError(f"Unknown logical view: {view_name}")

    @classmethod
    def assemble_query(cls, user_sql: str, referenced_views: Set[str], dialect: str = 'sqlite') -> str:
        """
        Assembles a fully scoped query by prepending WITH clauses for all referenced views.
        Ensures base tables and other store data are completely unreachable.
        """
        if not referenced_views:
            return user_sql

        # Order views deterministically
        ordered_views = sorted(list(referenced_views))
        cte_parts = []
        for v in ordered_views:
            if v in ALLOWED_LOGICAL_VIEWS:
                v_sql = cls.get_view_sql(v, dialect=dialect)
                cte_parts.append(f"{v} AS (\n  {v_sql}\n)")

        cte_clause = "WITH " + ",\n".join(cte_parts) + "\n"
        return cte_clause + user_sql
