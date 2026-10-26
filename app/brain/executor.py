import time
from decimal import Decimal
from datetime import date, datetime
from typing import Dict, Any, Set, List, Optional
from sqlalchemy import text
from app.extensions import db
from app.brain.registry import ViewRegistry, get_ist_parameters
from config import Config

class ExecutionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

class SQLExecutor:
    """
    Safe read-only execution engine with strict defense-in-depth.
    PostgreSQL: SET TRANSACTION READ ONLY + SET LOCAL statement_timeout
    SQLite: PRAGMA query_only=ON + progress-handler interrupt
    """

    @classmethod
    def execute(
        cls,
        sanitized_user_sql: str,
        referenced_views: Set[str],
        store_id: int,
        extra_params: Optional[Dict[str, Any]] = None,
        now_utc: Optional[datetime] = None
    ) -> Dict[str, Any]:
        start_time = time.perf_counter()

        dialect = db.engine.name.lower()
        assembled_sql = ViewRegistry.assemble_query(
            sanitized_user_sql,
            referenced_views,
            dialect=dialect
        )

        # Build bound parameters
        bound_params = get_ist_parameters(now_utc=now_utc)
        bound_params["store_id"] = store_id
        if extra_params:
            for k, v in extra_params.items():
                clean_k = k[1:] if k.startswith(':') else k
                bound_params[clean_k] = v

        timeout_ms = getattr(Config, 'BRAIN_SQL_TIMEOUT_MS', 3000)
        max_rows = getattr(Config, 'BRAIN_SQL_MAX_ROWS', 200)

        # Execute on connection
        raw_rows = []
        col_names = []

        try:
            with db.engine.connect() as conn:
                # 1. PostgreSQL Defense-in-depth
                if 'postgres' in dialect:
                    conn.execute(text("SET TRANSACTION READ ONLY;"))
                    conn.execute(text(f"SET LOCAL statement_timeout = {timeout_ms};"))

                # 2. SQLite Defense-in-depth
                elif 'sqlite' in dialect:
                    conn.execute(text("PRAGMA query_only = ON;"))
                    # Setup progress handler interrupt for sqlite raw connection
                    raw_conn = getattr(conn, 'connection', None)
                    if raw_conn and hasattr(raw_conn, 'dbapi_connection'):
                        dbapi_conn = raw_conn.dbapi_connection
                        if hasattr(dbapi_conn, 'set_progress_handler'):
                            deadline = time.monotonic() + (timeout_ms / 1000.0)
                            def _progress_callback():
                                if time.monotonic() > deadline:
                                    return 1  # Interrupt sqlite query
                                return 0
                            dbapi_conn.set_progress_handler(_progress_callback, 1000)

                try:
                    # Execute
                    result = conn.execute(text(assembled_sql), bound_params)
                    col_names = list(result.keys()) if result.returns_rows else []
                    if result.returns_rows:
                        raw_rows = result.fetchall()
                finally:
                    if 'sqlite' in dialect:
                        try:
                            # Reset progress handler
                            raw_conn = getattr(conn, 'connection', None)
                            if raw_conn and hasattr(raw_conn, 'dbapi_connection'):
                                dbapi_conn = raw_conn.dbapi_connection
                                if hasattr(dbapi_conn, 'set_progress_handler'):
                                    dbapi_conn.set_progress_handler(None, 0)
                            conn.execute(text("PRAGMA query_only = OFF;"))
                        except Exception:
                            pass
                    elif 'postgres' in dialect:
                        try:
                            conn.rollback()
                        except Exception:
                            pass

        except Exception as e:
            err_str = str(e)
            if 'timeout' in err_str.lower() or 'interrupt' in err_str.lower() or 'canceling statement' in err_str.lower():
                raise ExecutionError("QUERY_TIMEOUT", f"Query exceeded maximum allowed execution time ({timeout_ms}ms).")
            if 'readonly' in err_str.lower() or 'read-only' in err_str.lower() or 'permission' in err_str.lower():
                raise ExecutionError("READ_ONLY_VIOLATION", f"Read-only enforcement prevented state modification: {err_str}")
            raise ExecutionError("DB_EXECUTION_ERROR", f"Database error during query execution: {err_str}")

        elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        # Format rows & detect column types
        formatted_rows: List[Dict[str, Any]] = []
        truncated = len(raw_rows) >= max_rows

        for r in raw_rows:
            row_dict = {}
            for col, val in zip(col_names, r):
                if isinstance(val, Decimal):
                    row_dict[col] = str(val)
                elif isinstance(val, (date, datetime)):
                    row_dict[col] = val.isoformat()
                else:
                    row_dict[col] = val
            formatted_rows.append(row_dict)

        # Detect column types
        columns_meta = []
        for col in col_names:
            c_lower = col.lower()
            if any(term in c_lower for term in ['revenue', 'sales', 'profit', 'total', 'price', 'amount', 'balance', 'cost']):
                col_type = 'currency'
            elif any(term in c_lower for term in ['date', 'day']):
                col_type = 'date'
            elif any(term in c_lower for term in ['count', 'qty', 'quantity', 'hour', 'weekday', 'threshold']):
                col_type = 'number'
            else:
                col_type = 'text'
            columns_meta.append({"name": col, "type": col_type})

        # Safe params (exclude internal store_id from display)
        safe_params = {k: v for k, v in bound_params.items() if k != "store_id"}

        return {
            "columns": columns_meta,
            "rows": formatted_rows,
            "row_count": len(formatted_rows),
            "truncated": truncated,
            "elapsed_ms": elapsed_ms,
            "assembled_sql": assembled_sql,
            "shown_sql": sanitized_user_sql,
            "params_used": safe_params
        }
