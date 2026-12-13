from typing import List
from google.genai import types

def get_gemini_tool_declarations(include_phase2: bool = False) -> List[types.Tool]:
    """
    Returns the base 23 function declarations for Gemini function calling, plus
    Phase 2 Data Health declarations (`tool_stock_in`, `tool_log_lost_sale`) when `include_phase2=True`.
    """
    declarations = [
        # ─────────────────────────────────────────────────────────────────────
        # 9 READ TOOLS
        # ─────────────────────────────────────────────────────────────────────
        types.FunctionDeclaration(
            name="tool_stock_query",
            description="Query current inventory on hand for a product.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "product_name": {
                        "type": "STRING",
                        "description": "Product name or search keyword, or 'last' for previous product."
                    },
                    "product_ref": {
                        "type": "STRING",
                        "description": "Set to 'last' if user refers to previous product using pronouns."
                    }
                },
                "required": ["product_name"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_sales_query",
            description="Owner-only total sales revenue and bill count over an IST date range.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "date_range": {
                        "type": "STRING",
                        "description": "Date range: 'today', 'yesterday', 'last_3_days', 'last_7_days', 'last_n_days', 'this_week', 'last_month', 'this_month'."
                    },
                    "n": {
                        "type": "INTEGER",
                        "description": "Number of days if date_range is 'last_n_days'."
                    }
                },
                "required": ["date_range"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_profit_query",
            description="Owner-only net profit summary over an IST date range (excludes items without cost price).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "date_range": {
                        "type": "STRING",
                        "description": "Date range: 'today', 'yesterday', 'last_3_days', 'last_7_days', 'last_n_days', 'this_week', 'last_month', 'this_month'."
                    },
                    "n": {
                        "type": "INTEGER",
                        "description": "Number of days if date_range is 'last_n_days'."
                    }
                },
                "required": ["date_range"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_low_stock_query",
            description="Lists products whose inventory on hand is less than or equal to 5 units.",
            parameters={
                "type": "OBJECT",
                "properties": {}
            }
        ),
        types.FunctionDeclaration(
            name="tool_khata_balance",
            description="Owner-only lookup of a customer's outstanding khata balance.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "customer_name": {
                        "type": "STRING",
                        "description": "Customer name or 'last' for previously mentioned customer."
                    },
                    "customer_ref": {
                        "type": "STRING",
                        "description": "Set to 'last' if user refers to previous customer using pronouns."
                    }
                },
                "required": ["customer_name"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_cart_summary",
            description="Summarizes items and subtotal in the currently active billing cart.",
            parameters={
                "type": "OBJECT",
                "properties": {}
            }
        ),
        types.FunctionDeclaration(
            name="tool_last_bill",
            description="Fetches details of the most recently finalized sale invoice.",
            parameters={
                "type": "OBJECT",
                "properties": {}
            }
        ),
        types.FunctionDeclaration(
            name="tool_top_products",
            description="Owner-only list of top-selling products sorted by revenue.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "date_range": {
                        "type": "STRING",
                        "description": "Date range: 'today', 'yesterday', 'last_7_days', 'this_month'."
                    },
                    "limit": {
                        "type": "INTEGER",
                        "description": "Number of top products to return (default 5)."
                    }
                }
            }
        ),
        types.FunctionDeclaration(
            name="tool_list_udhaar_customers",
            description="Owner-only query of customer udhaar/credit ledger. Supports operation='max' (customer with highest debt), 'top' (top N customers by debt), 'threshold' (customers with debt above min_balance), or 'list' (all customers with outstanding balance).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "operation": {
                        "type": "STRING",
                        "description": "'max' for single customer with most udhaar, 'top' for top N, 'threshold' for balance filter, 'list' for all."
                    },
                    "limit": {
                        "type": "INTEGER",
                        "description": "Number of customers to return (e.g. 1 for max, 5 for top 5)."
                    },
                    "min_balance": {
                        "type": "NUMBER",
                        "description": "Minimum outstanding balance for threshold filter."
                    }
                }
            }
        ),

        # ─────────────────────────────────────────────────────────────────────
        # 14 WRITE TOOLS
        # ─────────────────────────────────────────────────────────────────────
        types.FunctionDeclaration(
            name="tool_manage_stock",
            description="Owner-only adjustment of stock in inventory. Mode: 'set', 'add', or 'subtract'. Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "product_name": {
                        "type": "STRING",
                        "description": "Name of product or 'last'."
                    },
                    "mode": {
                        "type": "STRING",
                        "description": "'set' to overwrite, 'add' to increase, 'subtract' to decrease stock."
                    },
                    "value": {
                        "type": "NUMBER",
                        "description": "Quantity value."
                    }
                },
                "required": ["product_name", "mode", "value"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_set_price",
            description="Owner-only change of product selling price. Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "product_name": {
                        "type": "STRING",
                        "description": "Name of product or 'last'."
                    },
                    "new_price": {
                        "type": "NUMBER",
                        "description": "New price in Rupees."
                    }
                },
                "required": ["product_name", "new_price"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_manage_khata",
            description="Records ledger entry. type: 'payment' (jama, allowed for helper/owner) or 'credit' (udhaar, owner-only). Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "customer_name": {
                        "type": "STRING",
                        "description": "Name of customer or 'last'."
                    },
                    "customer_ref": {
                        "type": "STRING",
                        "description": "Set to 'last' if pronoun used."
                    },
                    "amount": {
                        "type": "NUMBER",
                        "description": "Amount in Rupees (1 to 100,000)."
                    },
                    "type": {
                        "type": "STRING",
                        "description": "'payment' for cash collection (jama) or 'credit' for udhaar."
                    }
                },
                "required": ["customer_name", "amount", "type"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_confirm_bill",
            description="Finalizes active billing cart into completed invoice. payment_status: 'cash', 'upi', or 'udhaar'. Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "payment_status": {
                        "type": "STRING",
                        "description": "'cash', 'upi', or 'udhaar'."
                    },
                    "customer_name": {
                        "type": "STRING",
                        "description": "Customer name (mandatory for udhaar)."
                    }
                },
                "required": ["payment_status"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_set_bill_mode",
            description="Sets payment mode or customer on current draft bill. Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "payment_status": {
                        "type": "STRING",
                        "description": "'cash', 'upi', or 'udhaar'."
                    },
                    "customer_name": {
                        "type": "STRING",
                        "description": "Customer name if udhaar."
                    }
                },
                "required": ["payment_status"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_send_receipt",
            description="Generates WhatsApp wa.me share link for recent invoice. Immediate execution.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "customer_name": {
                        "type": "STRING",
                        "description": "Customer name (optional)."
                    },
                    "txn_id": {
                        "type": "INTEGER",
                        "description": "Transaction ID (optional)."
                    }
                }
            }
        ),
        types.FunctionDeclaration(
            name="tool_add_customer",
            description="Registers a new customer with name and phone number. Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "name": {
                        "type": "STRING",
                        "description": "Customer name."
                    },
                    "phone": {
                        "type": "STRING",
                        "description": "10-digit mobile number."
                    }
                },
                "required": ["name"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_add_product",
            description="Owner-only creation of a new product with price and initial stock. Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "name": {
                        "type": "STRING",
                        "description": "Product name."
                    },
                    "price": {
                        "type": "NUMBER",
                        "description": "Selling price."
                    },
                    "unit": {
                        "type": "STRING",
                        "description": "Unit (e.g. packet, kg, piece, liter)."
                    },
                    "opening_stock": {
                        "type": "NUMBER",
                        "description": "Initial stock quantity."
                    },
                    "cost_price": {
                        "type": "NUMBER",
                        "description": "Cost price for profit calculation."
                    }
                },
                "required": ["name", "price"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_add_item_to_bill",
            description="Adds items to draft billing cart. Immediate execution, reversible.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "items": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "name": {"type": "STRING"},
                                "quantity": {"type": "NUMBER"}
                            },
                            "required": ["name", "quantity"]
                        },
                        "description": "List of products and quantities to add."
                    }
                },
                "required": ["items"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_remove_last_item",
            description="Removes the most recently added line item from active draft cart. Immediate execution.",
            parameters={
                "type": "OBJECT",
                "properties": {}
            }
        ),
        types.FunctionDeclaration(
            name="tool_update_cart_item_quantity",
            description="Updates quantity of a product in the current active billing cart. Immediate execution.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "product_name": {
                        "type": "STRING",
                        "description": "Name of product in cart."
                    },
                    "quantity": {
                        "type": "NUMBER",
                        "description": "New quantity."
                    }
                },
                "required": ["product_name", "quantity"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_remove_cart_item",
            description="Removes a specific product or item position from current active cart. Immediate execution.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "target": {
                        "type": "STRING",
                        "description": "Product name or position (e.g. 1 for last item)."
                    },
                    "quantity": {
                        "type": "NUMBER",
                        "description": "Optional quantity to remove (if omitted, removes the entire line item)."
                    }
                },
                "required": ["target"]
            }
        ),
        types.FunctionDeclaration(
            name="tool_undo_last_cart_edit",
            description="Undoes the most recent cart edit utterance. Immediate execution.",
            parameters={
                "type": "OBJECT",
                "properties": {}
            }
        ),
        types.FunctionDeclaration(
            name="tool_clear_cart",
            description="Empties all items from active cart without voiding draft row. Requires confirmation.",
            parameters={
                "type": "OBJECT",
                "properties": {}
            }
        ),
    ]

    if include_phase2:
        declarations.extend([
            types.FunctionDeclaration(
                name="tool_stock_in",
                description="Owner-only Maal Aaya stock-in with optional purchase cost per unit. Always creates a DRAFT requiring confirmation.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "product_name": {"type": "STRING", "description": "Spoken product name"},
                        "quantity": {"type": "NUMBER", "description": "Received quantity"},
                        "unit_cost_price": {"type": "NUMBER", "description": "Optional wholesale purchase rate per unit in INR"},
                        "supplier_name": {"type": "STRING", "description": "Optional supplier/distributor name"},
                    },
                    "required": ["product_name", "quantity"]
                }
            ),
            types.FunctionDeclaration(
                name="tool_log_lost_sale",
                description="Logs an unfulfilled customer item request ('Nahi Tha') for demand forecasting. Allowed for owner and helper.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "raw_spoken_name": {"type": "STRING", "description": "Spoken item name requested by customer"},
                        "requested_qty": {"type": "NUMBER", "description": "Quantity requested (default 1)"},
                    },
                    "required": ["raw_spoken_name"]
                }
            ),
        ])

    return [types.Tool(function_declarations=declarations)]
