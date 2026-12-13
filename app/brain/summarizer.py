import re
from decimal import Decimal
from typing import List, Dict, Any, Optional, Set, Tuple
from app.utils.decimal_math import to_money

def format_indian_currency(value: Any) -> str:
    """
    Formats a numeric value using the Indian numbering system (e.g. 1,23,456.78).
    """
    if value is None or str(value).strip() == "":
        return "₹0.00"
    try:
        val = to_money(value)
    except ValueError:
        return str(value)

    is_negative = val < 0
    val = abs(val)
    parts = f"{val:.2f}".split('.')
    integer_part = parts[0]
    decimal_part = parts[1]

    if len(integer_part) > 3:
        last_three = integer_part[-3:]
        other_numbers = integer_part[:-3]
        # Group in pairs of 2 from the right
        res = ""
        while len(other_numbers) > 2:
            res = "," + other_numbers[-2:] + res
            other_numbers = other_numbers[:-2]
        formatted_int = other_numbers + res + "," + last_three
    else:
        formatted_int = integer_part

    result = f"₹{formatted_int}.{decimal_part}"
    return f"-{result}" if is_negative else result

class BrainSummarizer:
    """
    Multilingual natural language summary generator for SQL query results.
    Runs 100% locally in Python without LLM API calls, preserving shop owner privacy.
    """

    @classmethod
    def summarize(
        cls,
        rows: List[Dict[str, Any]],
        columns: List[Dict[str, str]],
        language: str = 'hi'
    ) -> str:
        lang = (language or 'hi').lower()
        if lang.startswith('mr'):
            lang_code = 'mr'
        elif lang.startswith('en'):
            lang_code = 'en'
        else:
            lang_code = 'hi'

        if not rows:
            if lang_code == 'mr':
                return "कोणताही डेटा आढळला नाही."
            elif lang_code == 'en':
                return "No records found matching your query."
            else:
                return "कोई डेटा नहीं मिला।"

        col_names = [c['name'] for c in columns]
        col_types = {c['name']: c['type'] for c in columns}

        # Case 1: Single row aggregate (e.g. Total Sales, Total Revenue, Count, Profit, Balance)
        if len(rows) == 1:
            row = rows[0]
            # Check for currency or count columns
            currency_cols = [c for c in col_names if col_types.get(c) == 'currency']
            number_cols = [c for c in col_names if col_types.get(c) == 'number']

            if currency_cols:
                main_col = currency_cols[0]
                amount_formatted = format_indian_currency(row[main_col])
                c_lower = main_col.lower()

                # Profit
                if 'profit' in c_lower or 'fayda' in c_lower or 'margin' in c_lower:
                    if lang_code == 'mr':
                        return f"एकूण नफा {amount_formatted} झाला आहे."
                    elif lang_code == 'en':
                        return f"Total profit is {amount_formatted}."
                    else:
                        return f"कुल मुनाफा {amount_formatted} हुआ है।"

                # Balance / Udhaar / Due
                elif 'balance' in c_lower or 'udhaar' in c_lower or 'due' in c_lower:
                    if lang_code == 'mr':
                        return f"एकूण बाकी रक्कम {amount_formatted} आहे."
                    elif lang_code == 'en':
                        return f"Total outstanding balance is {amount_formatted}."
                    else:
                        return f"कुल उधारी {amount_formatted} बाकी है।"

                # Inventory / Stock Valuation / Cost
                elif any(tok in c_lower for tok in ('inventory_cost', 'valuation', 'stock_value', 'cost')):
                    if lang_code == 'mr':
                        return f"स्टॉकचे एकूण मूल्य {amount_formatted} आहे."
                    elif lang_code == 'en':
                        return f"Total stock valuation is {amount_formatted}."
                    else:
                        return f"स्टॉक का कुल मूल्य {amount_formatted} है।"

                # Revenue / Sales
                else:
                    count_text = ""
                    if number_cols:
                        cnt_col = number_cols[0]
                        cnt_val = row[cnt_col] if row[cnt_col] is not None else 0
                        if lang_code == 'mr':
                            count_text = f" ({cnt_val} बिले)"
                        elif lang_code == 'en':
                            count_text = f" across {cnt_val} bills"
                        else:
                            count_text = f" ({cnt_val} बिल)"

                    if lang_code == 'mr':
                        return f"एकूण विक्री {amount_formatted} झाली{count_text}."
                    elif lang_code == 'en':
                        return f"Total sales: {amount_formatted}{count_text}."
                    else:
                        return f"कुल बिक्री {amount_formatted} हुई{count_text}।"

            elif number_cols:
                main_col = number_cols[0]
                val = row[main_col] if row[main_col] is not None else 0
                if lang_code == 'mr':
                    return f"एकूण संख्या {val} आहे."
                elif lang_code == 'en':
                    return f"Total count is {val}."
                else:
                    return f"कुल संख्या {val} है।"

        # Case 2: Multi-row list (e.g. Products list, Customers ranking, Daily breakdown)
        row_count = len(rows)
        first_row = rows[0]

        # Check for named items (Product or Customer)
        has_prod = any('product' in c.lower() or c.lower() == 'name' for c in col_names)
        has_cust = any('customer' in c.lower() for c in col_names)

        # Check for values (quantity, total, balance)
        val_col = next((c for c in col_names if col_types.get(c) in ('currency', 'number')), None)

        if has_prod and val_col:
            prod_name_col = next(c for c in col_names if 'product' in c.lower() or c.lower() == 'name')
            top_name = first_row.get(prod_name_col, '')
            top_val = first_row.get(val_col, '')
            if top_val is None or top_val == '':
                top_val_str = '₹0.00' if col_types.get(val_col) == 'currency' else '0'
            else:
                top_val_str = format_indian_currency(top_val) if col_types.get(val_col) == 'currency' else str(top_val)

            if lang_code == 'mr':
                return f"{row_count} उत्पादने सापडली. अव्वल: {top_name} ({top_val_str})."
            elif lang_code == 'en':
                return f"{row_count} products found. Top: {top_name} ({top_val_str})."
            else:
                return f"{row_count} उत्पाद मिले। शीर्ष: {top_name} ({top_val_str})।"

        if has_cust and val_col:
            cust_name_col = next(c for c in col_names if 'customer' in c.lower())
            top_name = first_row.get(cust_name_col, '')
            top_val = first_row.get(val_col, '')
            if top_val is None or top_val == '':
                top_val_str = '₹0.00' if col_types.get(val_col) == 'currency' else '0'
            else:
                top_val_str = format_indian_currency(top_val) if col_types.get(val_col) == 'currency' else str(top_val)

            if lang_code == 'mr':
                return f"{row_count} ग्राहक सापडले. सर्वाधिक: {top_name} ({top_val_str})."
            elif lang_code == 'en':
                return f"{row_count} customers found. Highest: {top_name} ({top_val_str})."
            else:
                return f"{row_count} ग्राहक मिले। सबसे ज्यादा: {top_name} ({top_val_str})।"

        # Generic multi-row count
        if lang_code == 'mr':
            return f"एकूण {row_count} नोंदी सापडल्या."
        elif lang_code == 'en':
            return f"{row_count} records found."
        else:
            return f"कुल {row_count} रिकॉर्ड मिले।"

    @classmethod
    def verify_numbers_in_summary(
        cls,
        summary_text: str,
        rows: List[Dict[str, Any]],
        language: str = 'hi',
    ) -> Tuple[bool, str]:
        """
        Numeric verification safety gate (P3-1 / R-1):
        Every numeric/currency literal in summary text MUST trace to actual values in `rows`
        (or row_count / 0 fallback). Rejects hallucinated numbers with deterministic fallback text.
        """
        if not summary_text:
            return True, summary_text

        allowed_decimals: Set[Decimal] = {Decimal("0"), Decimal("0.00"), Decimal(len(rows))}
        for row in rows:
            for val in (row or {}).values():
                if val is None or isinstance(val, bool):
                    continue
                if isinstance(val, (int, float, Decimal)):
                    try:
                        d = Decimal(str(val))
                        allowed_decimals.add(d)
                        allowed_decimals.add(d.quantize(Decimal("0.01")))
                        allowed_decimals.add(d.quantize(Decimal("1")))
                    except Exception:
                        pass
                elif isinstance(val, str):
                    for tok in re.findall(r"-?\d[\d,]*(?:\.\d+)?", val):
                        try:
                            d = Decimal(tok.replace(",", ""))
                            allowed_decimals.add(d)
                            allowed_decimals.add(d.quantize(Decimal("0.01")))
                        except Exception:
                            pass

        for raw_num in re.findall(r"(?<![A-Za-z])-?\d[\d,]*(?:\.\d+)?(?![A-Za-z])", summary_text):
            try:
                num_dec = Decimal(raw_num.replace(",", ""))
            except Exception:
                continue
            if num_dec not in allowed_decimals and num_dec.quantize(Decimal("0.01")) not in allowed_decimals:
                lang_code = (language or 'hi').lower()[:2]
                if lang_code == 'mr':
                    safe = f"एकूण {len(rows)} नोंदी सापडल्या." if rows else "कोणताही डेटा आढळला नाही."
                elif lang_code == 'en':
                    safe = f"{len(rows)} records found." if rows else "No records found matching your query."
                else:
                    safe = f"कुल {len(rows)} रिकॉर्ड मिले।" if rows else "कोई डेटा नहीं मिला।"
                return False, safe

        return True, summary_text
