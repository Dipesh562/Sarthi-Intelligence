import re
from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from app.services.query_router import BusinessAssistantQueryRouter
from app.utils.decorators import get_active_store_id

assistant_bp = Blueprint('assistant', __name__, url_prefix='/api/v1/assistant')

OWNER_ONLY_QUERY_PATTERNS = re.compile(
    r'\b(sale|sales|vikri|bikri|profit|nafa|munafa|margin|udhaar|udhari|khata|balance|revenue|kamai|average|avg|ausat|sarashari|top\s+selling|best\s+selling|sabse\s+zyada)\b',
    re.IGNORECASE,
)


@assistant_bp.route('/query', methods=['POST'])
@login_required
def query_assistant():
    """
    POST /api/v1/assistant/query
    Answers free-form business questions grounded strictly in store DB data (API_SPEC.md §3).
    Financial/profit/udhaar/sales intents require owner role.
    """
    data = request.get_json() or {}
    question = data.get('question')
    language = data.get('language')

    if not question:
        return jsonify({
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "question parameter is required."
            }
        }), 400

    if getattr(current_user, 'role', None) != 'owner' and OWNER_ONLY_QUERY_PATTERNS.search(question):
        return jsonify({
            "error": {
                "code": "FORBIDDEN_ROLE",
                "message": "Financial, sales, profit, and khata queries are restricted to store owners."
            }
        }), 403

    result = BusinessAssistantQueryRouter.answer_query(get_active_store_id(), question, language=language)
    return jsonify(result), 200

