import os
import threading
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple
from flask import Blueprint, request, jsonify, render_template, session, abort, current_app
from flask_login import login_required, current_user
from config import Config
from app.extensions import db
from app.models import Customer, Product, RateLimitEntry
from app.utils.decorators import require_role, get_active_store_id
from app.brain.registry import get_ist_parameters
from app.brain.validator import SQLValidator
from app.brain.executor import SQLExecutor, ExecutionError
from app.brain.generator import BrainSQLGenerator
from app.brain.entity_hints import EntityHintsEngine
from app.brain.summarizer import BrainSummarizer
from app.brain.models import BrainQueryLog
from app.services.query_router import BusinessAssistantQueryRouter

templates_root = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'templates'))
brain_bp = Blueprint('brain', __name__, template_folder=templates_root, url_prefix='')

@brain_bp.before_request
def _check_feature_enabled():
    if not current_app.config.get('BRAIN_ENABLED', False):
        abort(404)

# ─────────────────────────────────────────────────────────────────────────────
# Thread-safe & DB-backed User Rate Limiting (10 req/min, 100 req/day per user)
# ─────────────────────────────────────────────────────────────────────────────
class UserBrainRateLimiter:
    def __init__(self):
        self._lock = threading.RLock()
        self._minute_buckets = {}
        self._daily_buckets = {}

    def _check_window(self, key: str, cap: int, window_sec: int, now_dt: datetime) -> bool:
        entry = RateLimitEntry.query.filter_by(key=key).first()
        if not entry:
            db.session.add(RateLimitEntry(key=key, count=1, window_start=now_dt, locked_until=None))
            db.session.commit()
            return True

        ws = entry.window_start.replace(tzinfo=timezone.utc) if entry.window_start.tzinfo is None else entry.window_start
        if (now_dt - ws).total_seconds() >= window_sec:
            entry.count = 1
            entry.window_start = now_dt
            db.session.commit()
            return True

        if entry.count >= cap:
            return False

        entry.count += 1
        db.session.commit()
        return True

    def is_allowed(self, user_id: int) -> Tuple[bool, Optional[str]]:
        minute_cap = int(current_app.config.get('BRAIN_SQL_RATE_PER_MIN', 10))
        daily_cap = int(current_app.config.get('BRAIN_SQL_DAILY_CAP', 100))
        now_dt = datetime.now(timezone.utc)

        with self._lock:
            try:
                if not self._check_window(f"brain_min:{user_id}", minute_cap, 60, now_dt):
                    return False, f"Rate limit exceeded. Maximum {minute_cap} queries per minute."
                if not self._check_window(f"brain_day:{user_id}", daily_cap, 86400, now_dt):
                    return False, f"Daily limit exceeded. Maximum {daily_cap} queries per day."
                return True, None
            except Exception:
                db.session.rollback()
                now = time.time()
                user_min = [t for t in self._minute_buckets.get(user_id, []) if now - t < 60.0]
                if len(user_min) >= minute_cap:
                    return False, f"Rate limit exceeded. Maximum {minute_cap} queries per minute."
                user_day = [t for t in self._daily_buckets.get(user_id, []) if now - t < 86400.0]
                if len(user_day) >= daily_cap:
                    return False, f"Daily limit exceeded. Maximum {daily_cap} queries per day."
                user_min.append(now)
                user_day.append(now)
                self._minute_buckets[user_id] = user_min
                self._daily_buckets[user_id] = user_day
                return True, None

rate_limiter = UserBrainRateLimiter()

# ─────────────────────────────────────────────────────────────────────────────
# POST /api/v1/brain/sql/ask
# ─────────────────────────────────────────────────────────────────────────────
@brain_bp.route('/api/v1/brain/sql/ask', methods=['POST'])
@login_required
@require_role('owner')
def ask_brain_sql():
    user_id = current_user.user_id
    allowed, rate_err = rate_limiter.is_allowed(user_id)
    if not allowed:
        return jsonify({
            "status": "error",
            "error_code": "RATE_LIMIT_EXCEEDED",
            "message": rate_err
        }), 429

    data = request.get_json() or {}
    question = (data.get('question') or '').strip()
    if not question:
        return jsonify({
            "status": "error",
            "error_code": "EMPTY_QUESTION",
            "message": "Question cannot be empty."
        }), 400

    store_id = get_active_store_id()
    lang = data.get('language') or BusinessAssistantQueryRouter._resolve_language(question, store_id=store_id)

    # 1. Entity Hints Resolution
    explicit_prod_id = data.get('product_id')
    explicit_cust_id = data.get('customer_id')

    hints = {"product_hint": None, "customer_hint": None}

    if explicit_prod_id or explicit_cust_id:
        if explicit_prod_id:
            prod = Product.query.filter_by(product_id=int(explicit_prod_id), store_id=store_id).first()
            if not prod:
                return jsonify({"status": "error", "error_code": "PRODUCT_NOT_FOUND", "message": "Product not found in active store."}), 404
            hints["product_hint"] = {"id": prod.product_id, "name": prod.name}
        if explicit_cust_id:
            cust = Customer.query.filter_by(customer_id=int(explicit_cust_id), store_id=store_id).first()
            if not cust:
                return jsonify({"status": "error", "error_code": "CUSTOMER_NOT_FOUND", "message": "Customer not found in active store."}), 404
            hints["customer_hint"] = {"id": cust.customer_id, "name": cust.name}
    else:
        hints_eval = EntityHintsEngine.resolve_hints(store_id, question)
        if hints_eval.get("disambiguation_needed"):
            return jsonify({
                "status": "disambiguation_needed",
                "disambiguation_type": hints_eval["disambiguation_type"],
                "candidates": hints_eval["candidates"],
                "message": f"Multiple {hints_eval['disambiguation_type']}s matched your query. Please select one:"
            }), 200
        hints["product_hint"] = hints_eval.get("product_hint")
        hints["customer_hint"] = hints_eval.get("customer_hint")

    # 2. Text-to-SQL Generation (with Gemini & 1 retry loop)
    start_time = time.perf_counter()
    gen_result = BrainSQLGenerator.generate_sql(
        question=question,
        entity_hints=hints,
        language=lang
    )

    if not gen_result.get("success"):
        # Log failure
        elapsed_total = int((time.perf_counter() - start_time) * 1000)
        try:
            BrainQueryLog.ensure_table_exists()
            log = BrainQueryLog(
                store_id=store_id,
                user_id=user_id,
                question=question,
                language_detected=lang,
                generated_sql=gen_result.get("sql", ""),
                referenced_views="",
                execution_ms=elapsed_total,
                row_count=0,
                error_code="SQL_GENERATION_FAILED",
                error_message=gen_result.get("error")
            )
            db.session.add(log)
            db.session.commit()
        except Exception:
            pass

        return jsonify({
            "status": "error",
            "error_code": "SQL_GENERATION_FAILED",
            "message": gen_result.get("error", "Failed to generate a valid SQL query."),
            "llm_calls": gen_result.get("llm_calls_made", 0)
        }), 422

    generated_sql = gen_result["sql"]
    ref_views = gen_result["referenced_views"]

    # 3. Execution
    extra_params = {}
    if hints.get("product_hint"):
        extra_params[":product_id_hint"] = hints["product_hint"]["id"]
    if hints.get("customer_hint"):
        extra_params[":customer_id_hint"] = hints["customer_hint"]["id"]

    try:
        exec_res = SQLExecutor.execute(
            sanitized_user_sql=generated_sql,
            referenced_views=ref_views,
            store_id=store_id,
            extra_params=extra_params
        )
    except ExecutionError as ee:
        elapsed_total = int((time.perf_counter() - start_time) * 1000)
        try:
            BrainQueryLog.ensure_table_exists()
            log = BrainQueryLog(
                store_id=store_id,
                user_id=user_id,
                question=question,
                language_detected=lang,
                generated_sql=generated_sql,
                referenced_views=",".join(ref_views),
                execution_ms=elapsed_total,
                row_count=0,
                error_code=ee.code,
                error_message=str(ee)
            )
            db.session.add(log)
            db.session.commit()
        except Exception:
            pass

        http_status = 504 if ee.code == "QUERY_TIMEOUT" else 400
        return jsonify({
            "status": "error",
            "error_code": ee.code,
            "message": str(ee),
            "sql_shown": generated_sql
        }), http_status

    # 4. Summarization (1-line Python natural language response) + numeric gate
    summary_text = BrainSummarizer.summarize(
        rows=exec_res["rows"],
        columns=exec_res["columns"],
        language=lang
    )
    _, summary_text = BrainSummarizer.verify_numbers_in_summary(
        summary_text,
        exec_res["rows"],
        language=lang,
    )

    # 5. Chart hint detection
    col_types = {c["name"]: c["type"] for c in exec_res["columns"]}
    has_date = any(t == "date" for t in col_types.values())
    has_num = any(t in ("currency", "number") for t in col_types.values())
    has_text = any(t == "text" for t in col_types.values())

    if has_date and has_num and exec_res["row_count"] > 1:
        chart_hint = "line"
    elif has_text and has_num and exec_res["row_count"] > 1:
        chart_hint = "bar"
    else:
        chart_hint = "none"

    # 6. Audit Logging
    elapsed_total = int((time.perf_counter() - start_time) * 1000)
    try:
        BrainQueryLog.ensure_table_exists()
        log = BrainQueryLog(
            store_id=store_id,
            user_id=user_id,
            question=question,
            language_detected=lang,
            generated_sql=generated_sql,
            referenced_views=",".join(ref_views),
            execution_ms=exec_res["elapsed_ms"],
            row_count=exec_res["row_count"],
            error_code=None,
            error_message=None
        )
        db.session.add(log)
        db.session.commit()
    except Exception as log_ex:
        db.session.rollback()

    return jsonify({
        "status": "success",
        "question": question,
        "summary": summary_text,
        "columns": exec_res["columns"],
        "rows": exec_res["rows"],
        "row_count": exec_res["row_count"],
        "truncated": exec_res["truncated"],
        "sql_shown": exec_res["shown_sql"],
        "chart_hint": chart_hint,
        "elapsed_ms": exec_res["elapsed_ms"],
        "llm_calls": gen_result.get("llm_calls_made", 0),
        "params_used": exec_res["params_used"]
    }), 200

# ─────────────────────────────────────────────────────────────────────────────
# GET /api/v1/brain/sql/history
# ─────────────────────────────────────────────────────────────────────────────
@brain_bp.route('/api/v1/brain/sql/history', methods=['GET'])
@login_required
@require_role('owner')
def get_brain_history():
    store_id = get_active_store_id()
    limit = min(int(request.args.get('limit', 20)), 100)

    BrainQueryLog.ensure_table_exists()
    logs = BrainQueryLog.query.filter_by(store_id=store_id).order_by(BrainQueryLog.created_at.desc()).limit(limit).all()
    return jsonify({
        "status": "success",
        "history": [l.to_dict() for l in logs]
    }), 200

# ─────────────────────────────────────────────────────────────────────────────
# GET /brain/ask (UI Web Route)
# ─────────────────────────────────────────────────────────────────────────────
@brain_bp.route('/brain/ask', methods=['GET'])
@login_required
@require_role('owner')
def ask_brain_ui():
    store_id = get_active_store_id()
    return render_template('brain/ask.html', active_store_id=store_id)
