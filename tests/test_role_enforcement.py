import pytest
from app.services.chat_tools import ToolRouter
from app.services.gemini_limiter import RoleForbiddenError

def test_financial_read_tools_owner_only():
    owner_only_tools = [
        'tool_sales_query',
        'tool_profit_query',
        'tool_khata_balance',
        'tool_top_products',
        'tool_list_udhaar_customers',
    ]

    for tool in owner_only_tools:
        # Owner should succeed
        ToolRouter.check_role(tool, {}, 'owner')

        # Helper must be forbidden
        with pytest.raises(RoleForbiddenError):
            ToolRouter.check_role(tool, {}, 'helper')

def test_operational_read_tools_helper_allowed():
    helper_allowed_tools = [
        'tool_stock_query',
        'tool_low_stock_query',
        'tool_cart_summary',
        'tool_last_bill',
    ]

    for tool in helper_allowed_tools:
        ToolRouter.check_role(tool, {}, 'owner')
        ToolRouter.check_role(tool, {}, 'helper')

def test_param_level_khata_role_check():
    # Helper can record payments
    ToolRouter.check_role('tool_manage_khata', {'type': 'payment'}, 'helper')
    ToolRouter.check_role('tool_manage_khata', {'type': 'payment'}, 'owner')

    # Owner can record credit
    ToolRouter.check_role('tool_manage_khata', {'type': 'credit'}, 'owner')

    # Helper CANNOT record manual credit (owner-only)
    with pytest.raises(RoleForbiddenError) as exc_info:
        ToolRouter.check_role('tool_manage_khata', {'type': 'credit'}, 'helper')
    assert "Only store owners can manually add khata credit" in str(exc_info.value)

def test_multi_action_role_checking():
    # Multi-action where all actions are allowed for helper
    allowed_bundle = {
        'actions': [
            {'tool': 'tool_add_item_to_bill', 'params': {}},
            {'tool': 'tool_update_cart_item_quantity', 'params': {}}
        ]
    }
    ToolRouter.check_role('multi_action', allowed_bundle, 'helper')

    # Multi-action containing an owner-only action (tool_set_price)
    forbidden_bundle = {
        'actions': [
            {'tool': 'tool_add_item_to_bill', 'params': {}},
            {'tool': 'tool_set_price', 'params': {'new_price': 50}}
        ]
    }
    with pytest.raises(RoleForbiddenError):
        ToolRouter.check_role('multi_action', forbidden_bundle, 'helper')
