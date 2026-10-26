#!/usr/bin/env python3
"""
Developer CLI for testing Vyapar Saarthi AI Brain text-to-SQL logic.
Allows direct execution of queries against ViewRegistry, SQLValidator, and SQLExecutor
without starting the web server or opening a browser.

Usage:
    python scripts/dev_brain_cli.py --sql "SELECT product_name, SUM(quantity) as qty FROM v_sale_items GROUP BY product_name ORDER BY qty DESC LIMIT 5"
    python scripts/dev_brain_cli.py --store-id 1 --sql "SELECT * FROM v_sales WHERE sale_date_ist = :today"
    python scripts/dev_brain_cli.py --interactive
"""

import sys
import os
import argparse
import json

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app import create_app
from app.extensions import db
from app.brain.validator import SQLValidator
from app.brain.executor import SQLExecutor, ExecutionError
from app.brain.registry import get_ist_parameters, ALLOWED_LOGICAL_VIEWS, ALLOWED_NAMED_PARAMS

def run_query(sql: str, store_id: int = 1, show_full_sql: bool = False):
    print("\n" + "=" * 60)
    print(f"INPUT SQL:\n{sql}")
    print("=" * 60)

    # 1. Validation
    is_valid, err, views, sanitized = SQLValidator.validate(sql)
    if not is_valid:
        print(f"\n[VALIDATION FAILED] Code: {err}")
        return False

    print(f"\n[VALIDATION PASSED]")
    print(f"Referenced Views : {list(views)}")
    print(f"Sanitized SQL    :\n{sanitized}")

    # 2. Execution
    try:
        result = SQLExecutor.execute(
            sanitized_user_sql=sanitized,
            referenced_views=views,
            store_id=store_id
        )
        print("\n" + "-" * 60)
        print(f"EXECUTION COMPLETED in {result['elapsed_ms']}ms (Rows: {result['row_count']}, Truncated: {result['truncated']})")
        print("-" * 60)

        if show_full_sql:
            print(f"\nASSEMBLED SQL (with CTEs):\n{result['assembled_sql']}\n")

        # Print Columns
        cols = [c['name'] for c in result['columns']]
        print(f"Columns: {cols}")
        print("-" * 60)

        # Print up to 10 rows
        for i, row in enumerate(result['rows'][:10], 1):
            print(f"Row {i:2d}: {json.dumps(row, ensure_ascii=False)}")
        if len(result['rows']) > 10:
            print(f"... and {len(result['rows']) - 10} more rows.")

        return True
    except ExecutionError as ee:
        print(f"\n[EXECUTION ERROR] Code: {ee.code}\nMessage: {str(ee)}")
        return False
    except Exception as ex:
        print(f"\n[UNEXPECTED ERROR] {type(ex).__name__}: {str(ex)}")
        return False

def interactive_mode(store_id: int):
    print("=" * 60)
    print("Vyapar Saarthi AI - Brain Dev Shell (Interactive)")
    print(f"Target Store ID: {store_id}")
    print(f"Allowed Views  : {', '.join(sorted(ALLOWED_LOGICAL_VIEWS))}")
    print(f"Type 'exit' or 'quit' to terminate.")
    print("=" * 60)

    while True:
        try:
            sql = input("\nSQL> ").strip()
            if not sql:
                continue
            if sql.lower() in ('exit', 'quit'):
                print("Exiting Brain Dev Shell. Bye!")
                break
            run_query(sql, store_id=store_id)
        except (KeyboardInterrupt, EOFError):
            print("\nExiting Brain Dev Shell.")
            break

def main():
    parser = argparse.ArgumentParser(description="Brain SQL Developer CLI")
    parser.add_argument("--sql", type=str, help="SQL query to validate and execute")
    parser.add_argument("--store-id", type=int, default=1, help="Store ID to run against (default: 1)")
    parser.add_argument("--full-sql", action="store_true", help="Print fully assembled SQL with CTEs")
    parser.add_argument("--interactive", action="store_true", help="Start interactive SQL shell")
    parser.add_argument("--show-params", action="store_true", help="Print current IST parameters")

    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        if args.show_params:
            print("Current IST Parameters:")
            print(json.dumps(get_ist_parameters(), indent=2))
            return

        if args.interactive:
            interactive_mode(args.store_id)
        elif args.sql:
            run_query(args.sql, store_id=args.store_id, show_full_sql=args.full_sql)
        else:
            parser.print_help()

if __name__ == '__main__':
    main()
