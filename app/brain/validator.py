import re
from typing import Tuple, Set, Optional
import sqlglot
from sqlglot import exp
from app.brain.registry import ALLOWED_LOGICAL_VIEWS, ALLOWED_NAMED_PARAMS
from config import Config

ALLOWED_FUNCTIONS = {
    'SUM', 'COUNT', 'AVG', 'MIN', 'MAX', 'ROUND', 'ABS', 
    'COALESCE', 'NULLIF', 'CASE', 'LOWER', 'UPPER', 'CAST', 
    'LENGTH', 'IFNULL'
}

DISALLOWED_KEYWORDS = [
    'pg_sleep', 'load_extension', 'readfile', 'attach', 'pragma',
    'information_schema', 'sqlite_master', 'sqlite_schema', 'into', 'for update'
]

class ValidationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

class SQLValidator:
    """
    sqlglot AST-based SQL Validator.
    Enforces a strict deny-by-default policy on all generated queries.
    """

    @classmethod
    def validate(cls, raw_sql: str) -> Tuple[bool, Optional[str], Set[str], str]:
        """
        Validates the incoming SQL string.
        Returns:
            (is_valid: bool, error_code: Optional[str], referenced_views: Set[str], sanitized_sql: str)
        """
        if not raw_sql or not raw_sql.strip():
            return False, "EMPTY_QUERY", set(), ""

        cleaned = raw_sql.strip()

        # 1. Max length
        if len(cleaned) > 2000:
            return False, "QUERY_TOO_LONG", set(), ""

        # 2. Reject comments
        if '--' in cleaned or '/*' in cleaned or '*/' in cleaned:
            return False, "COMMENTS_NOT_ALLOWED", set(), ""

        # 3. Reject disallowed keywords/tokens
        cleaned_lower = cleaned.lower()
        for kw in DISALLOWED_KEYWORDS:
            if re.search(r'\b' + re.escape(kw) + r'\b', cleaned_lower):
                return False, f"DISALLOWED_KEYWORD_{kw.upper().replace(' ', '_')}", set(), ""

        # 4. Parse statements via sqlglot
        try:
            statements = sqlglot.parse(cleaned)
        except Exception as parse_err:
            return False, f"SQL_PARSE_ERROR: {str(parse_err)[:50]}", set(), ""

        if not statements or len(statements) != 1:
            return False, "MULTIPLE_STATEMENTS_NOT_ALLOWED", set(), ""

        stmt = statements[0]
        if stmt is None:
            return False, "EMPTY_QUERY", set(), ""

        # 5. Must be a SELECT or UNION expression
        if not isinstance(stmt, (exp.Select, exp.Union)):
            return False, "NON_SELECT_STATEMENT", set(), ""

        # 6. Reject user-defined CTEs (WITH clause)
        if stmt.args.get("with_") or stmt.find(exp.With):
            return False, "WITH_CLAUSE_NOT_ALLOWED", set(), ""

        # 7. Traverse AST nodes for strict security inspection
        referenced_views: Set[str] = set()
        join_count = 0

        for node in stmt.walk():
            # Disallow window functions
            if isinstance(node, (exp.Window, exp.WindowSpec)):
                return False, "WINDOW_FUNCTIONS_NOT_ALLOWED", set(), ""

            # Count joins
            if isinstance(node, exp.Join):
                join_count += 1
                if join_count > 5:
                    return False, "TOO_MANY_JOINS", set(), ""

            # Check table nodes
            if isinstance(node, exp.Table):
                # Disallow schema qualification (e.g. public.users, main.sqlite_master)
                if node.db or node.catalog:
                    return False, "SCHEMA_QUALIFIED_NAMES_NOT_ALLOWED", set(), ""
                
                table_name = node.name.lower()
                if table_name not in ALLOWED_LOGICAL_VIEWS:
                    return False, f"DISALLOWED_TABLE_{table_name.upper()}", set(), ""
                
                referenced_views.add(table_name)

            # Check functions (excluding standard operators, connectors, and case branches)
            if isinstance(node, (exp.Func, exp.Anonymous)) and not isinstance(node, (exp.Connector, exp.Binary, exp.Case, exp.If)):
                if isinstance(node, exp.Anonymous):
                    func_name = str(node.this).upper()
                else:
                    sql_fn = getattr(node, 'sql_name', None)
                    func_name = sql_fn().upper() if callable(sql_fn) else (node.key.upper() if hasattr(node, 'key') and node.key else '')
                if func_name and func_name not in ALLOWED_FUNCTIONS:
                    return False, f"DISALLOWED_FUNCTION_{func_name}", set(), ""

            # Check identifiers for non-ASCII or dangerous characters
            if isinstance(node, exp.Identifier):
                name = node.this
                if not isinstance(name, str) or not name.isascii() or not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', name):
                    return False, "UNSAFE_IDENTIFIER", set(), ""

        if not referenced_views:
            return False, "NO_LOGICAL_VIEWS_REFERENCED", set(), ""

        # 8. Extract & Validate named parameters
        # In sqlglot, parameters appear as exp.Parameter or colon placeholders
        for node in stmt.walk():
            if isinstance(node, exp.Parameter):
                param_name = f":{node.name}" if not str(node.name).startswith(':') else str(node.name)
                if param_name not in ALLOWED_NAMED_PARAMS:
                    return False, f"UNRECOGNIZED_PARAMETER_{param_name.upper()}", set(), ""
            elif isinstance(node, exp.Var) and str(node.this).startswith(':'):
                param_name = str(node.this)
                if param_name not in ALLOWED_NAMED_PARAMS:
                    return False, f"UNRECOGNIZED_PARAMETER_{param_name.upper()}", set(), ""

        # Additional regex scan for unparsed :param tokens outside quotes
        # (sqlglot string literals are exp.Literal, so colons in strings are safe)
        sql_text = stmt.sql()
        extracted_colon_params = re.findall(r'(?<![:\w]):([a-zA-Z_][a-zA-Z0-9_]*)', sql_text)
        for cp in extracted_colon_params:
            full_p = f":{cp}"
            if full_p not in ALLOWED_NAMED_PARAMS:
                return False, f"UNRECOGNIZED_PARAMETER_{full_p.upper()}", set(), ""

        # 9. Force LIMIT <= BRAIN_SQL_MAX_ROWS
        max_rows = getattr(Config, 'BRAIN_SQL_MAX_ROWS', 200)
        limit_node = stmt.args.get("limit")
        if limit_node is None:
            stmt = stmt.limit(max_rows)
        else:
            try:
                current_limit_val = int(limit_node.expression.this)
                if current_limit_val > max_rows:
                    stmt = stmt.limit(max_rows)
            except Exception:
                stmt = stmt.limit(max_rows)

        sanitized_sql = stmt.sql()
        return True, None, referenced_views, sanitized_sql
