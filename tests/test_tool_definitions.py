import pytest
from app.services.gemini_tool_declarations import get_gemini_tool_declarations

EXPECTED_TOOLS = [
    # 9 Read Tools
    "tool_stock_query",
    "tool_sales_query",
    "tool_profit_query",
    "tool_low_stock_query",
    "tool_khata_balance",
    "tool_cart_summary",
    "tool_last_bill",
    "tool_top_products",
    "tool_list_udhaar_customers",
    # 14 Write Tools
    "tool_manage_stock",
    "tool_set_price",
    "tool_manage_khata",
    "tool_confirm_bill",
    "tool_set_bill_mode",
    "tool_send_receipt",
    "tool_add_customer",
    "tool_add_product",
    "tool_add_item_to_bill",
    "tool_remove_last_item",
    "tool_update_cart_item_quantity",
    "tool_remove_cart_item",
    "tool_undo_last_cart_edit",
    "tool_clear_cart",
]

def test_all_23_tools_declared():
    tools = get_gemini_tool_declarations()
    assert len(tools) == 1
    tool_obj = tools[0]
    declarations = tool_obj.function_declarations
    assert len(declarations) == 23

    declared_names = [fd.name for fd in declarations]
    for expected in EXPECTED_TOOLS:
        assert expected in declared_names, f"Tool {expected} missing from declarations"

def test_tool_parameters_schemas_valid():
    tools = get_gemini_tool_declarations()
    fds = {fd.name: fd for fd in tools[0].function_declarations}

    # Verify tool_manage_khata schema
    khata_fd = fds["tool_manage_khata"]
    params = khata_fd.parameters
    assert params.properties is not None
    assert "customer_name" in params.properties
    assert "amount" in params.properties
    assert "type" in params.properties

    # Verify tool_add_item_to_bill has items array
    cart_add_fd = fds["tool_add_item_to_bill"]
    cart_params = cart_add_fd.parameters
    assert "items" in cart_params.properties
