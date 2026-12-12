from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from app.utils.decimal_math import qty_str, to_decimal, to_money

def amount_to_words(amount: Decimal, lang: str = 'hi') -> str:
    """
    Deterministic converter from monetary amount to spoken words in Hindi/Marathi/English.
    No LLM calls. Handles amounts up to 1,00,000.
    """
    amt = int(to_decimal(amount).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    if amt == 0:
        if lang == 'mr':
            return "shunya rupaye"
        elif lang == 'en':
            return "zero rupees"
        return "shunya rupaye"

    # Number words dictionary
    HI_ONES = {
        1: "ek", 2: "do", 3: "teen", 4: "chaar", 5: "paanch",
        6: "chhe", 7: "saat", 8: "aath", 9: "nau", 10: "das",
        11: "gyarah", 12: "barah", 13: "terah", 14: "chaudah", 15: "pandrah",
        16: "solah", 17: "satrah", 18: "athaarah", 19: "unnees", 20: "bees",
        25: "pachees", 30: "tees", 40: "chaalees", 50: "pachaas",
        60: "saath", 70: "sattar", 80: "assii", 90: "nabbe", 100: "sau"
    }

    MR_ONES = {
        1: "ek", 2: "don", 3: "teen", 4: "chaar", 5: "paach",
        6: "saha", 7: "saat", 8: "aath", 9: "nau", 10: "daha",
        11: "akara", 12: "baara", 13: "tera", 14: "chauda", 15: "pandra",
        16: "sola", 17: "satra", 18: "athara", 19: "ekonis", 20: "vis",
        25: "panchvis", 30: "tis", 40: "chalis", 50: "pannaas",
        60: "saath", 70: "sattar", 80: "aishi", 90: "navvad", 100: "she"
    }

    EN_ONES = {
        1: "one", 2: "two", 3: "three", 4: "four", 5: "five",
        6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten",
        11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen",
        16: "sixteen", 17: "seventeen", 18: "eighteen", 19: "nineteen", 20: "twenty",
        30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy",
        80: "eighty", 90: "ninety", 100: "hundred"
    }

    def convert_below_thousand(n: int, l: str) -> str:
        if n == 0:
            return ""
        words = []
        if n >= 100:
            hundreds = n // 100
            n %= 100
            if l == 'en':
                words.append(f"{EN_ONES.get(hundreds, str(hundreds))} hundred")
            elif l == 'mr':
                words.append(f"{MR_ONES.get(hundreds, str(hundreds))} she")
            else:
                words.append(f"{HI_ONES.get(hundreds, str(hundreds))} sau")

        if n > 0:
            mapping = MR_ONES if l == 'mr' else (EN_ONES if l == 'en' else HI_ONES)
            if n in mapping:
                words.append(mapping[n])
            else:
                tens = (n // 10) * 10
                units = n % 10
                t_word = mapping.get(tens, str(tens))
                u_word = mapping.get(units, str(units))
                words.append(f"{t_word} {u_word}")
        return " ".join(words)

    result_parts = []
    curr = amt

    # Thousands
    thousands = curr // 1000
    remainder = curr % 1000

    if thousands > 0:
        th_word = convert_below_thousand(thousands, lang)
        if lang == 'en':
            result_parts.append(f"{th_word} thousand")
        elif lang == 'mr':
            result_parts.append(f"{th_word} hajaar")
        else:
            result_parts.append(f"{th_word} hazaar")

    if remainder > 0:
        rem_word = convert_below_thousand(remainder, lang)
        if rem_word:
            result_parts.append(rem_word)

    phrase = " ".join(result_parts).strip()
    currency = "rupees" if lang == 'en' else "rupaye"
    return f"{phrase} {currency}"

def validate_and_format_amount(amount: Decimal, lang: str = 'hi') -> str:
    """
    Validates amount > 0 and <= 1,00,000 safety cap.
    Returns: 'Rs 500 (paanch sau rupaye)'
    """
    if amount <= 0:
        raise ValueError(f"Amount must be positive, got {amount}")
    if amount > Decimal('100000'):
        raise ValueError(f"Amount {amount} exceeds safety cap of Rs 1,00,000")

    words = amount_to_words(amount, lang)
    return f"Rs {to_money(amount):,.0f} ({words})"

def format_stock_reply(product_name: str, quantity: Any, unit: str, lang: str = 'hi') -> str:
    q_str = qty_str(quantity)
    if lang == 'mr':
        return f"{product_name} cha stock {q_str} {unit} aahe."
    elif lang == 'en':
        return f"{product_name} stock is {q_str} {unit}."
    return f"{product_name} ka stock {q_str} {unit} hai."

def format_sales_reply(date_label: str, total_sales: Any, bill_count: int, lang: str = 'hi') -> str:
    sales_str = f"Rs {to_money(total_sales):,.0f}"
    if lang == 'mr':
        return f"{date_label} chi bikri {sales_str} jhali ({bill_count} bills)."
    elif lang == 'en':
        return f"{date_label} sales were {sales_str} across {bill_count} bills."
    return f"{date_label} ki sale {sales_str} rahi ({bill_count} bills)."

def format_profit_reply(date_label: str, total_profit: Any, total_revenue: Any, excluded_count: int, lang: str = 'hi') -> str:
    profit_str = f"Rs {to_money(total_profit):,.0f}"
    excluded_note = ""
    if excluded_count > 0:
        if lang == 'mr':
            excluded_note = f" ({excluded_count} items bina cost price chya ahet)."
        elif lang == 'en':
            excluded_note = f" ({excluded_count} items excluded without cost price)."
        else:
            excluded_note = f" ({excluded_count} items bina cost price ke the)."

    if lang == 'mr':
        return f"{date_label} cha munafa {profit_str} aahe{excluded_note}."
    elif lang == 'en':
        return f"{date_label} profit was {profit_str}{excluded_note}."
    return f"{date_label} ka profit {profit_str} raha{excluded_note}."

def format_low_stock_reply(items: list, lang: str = 'hi') -> str:
    if not items:
        if lang == 'mr':
            return "Kontech item kami nahit. Sagle stock madhe aahe."
        elif lang == 'en':
            return "No items are low on stock. All products are well stocked."
        return "Koi bhi item kam nahi hai. Sabhi products stock me hain."

    lines = [f"{i['name']}: {qty_str(i['quantity'])} {i['unit']}" for i in items[:5]]
    items_summary = ", ".join(lines)
    if lang == 'mr':
        return f"Kami stock aslele items: {items_summary}."
    elif lang == 'en':
        return f"Low stock products: {items_summary}."
    return f"Kam stock wale items: {items_summary}."

def format_khata_balance_reply(customer_name: str, balance: Any, is_owner: bool, lang: str = 'hi') -> str:
    """
    Consistent balance visibility: Masked for helper roles.
    """
    if not is_owner:
        if lang == 'mr':
            return "Customer balance baghaychi permission fakta dukan malkala aahe."
        elif lang == 'en':
            return "Only the store owner has permission to view customer balances."
        return "Customer balance dekhne ki permission sirf store owner ko hai."

    bal_str = f"Rs {abs(balance):,.0f}"
    if balance > 0:
        if lang == 'mr':
            return f"{customer_name} kade {bal_str} baki (udhaar) aahe."
        elif lang == 'en':
            return f"{customer_name} owes {bal_str} outstanding balance."
        return f"{customer_name} ka {bal_str} baki (udhaar) hai."
    elif balance < 0:
        if lang == 'mr':
            return f"{customer_name} che {bal_str} advance jama aahe."
        elif lang == 'en':
            return f"{customer_name} has {bal_str} advance credit."
        return f"{customer_name} ka {bal_str} advance jama hai."
    else:
        if lang == 'mr':
            return f"{customer_name} cha koi hisaab baki nahi (Rs 0)."
        elif lang == 'en':
            return f"{customer_name} has zero outstanding balance (Rs 0)."
        return f"{customer_name} ka koi hisaab baki nahi hai (Rs 0)."

def format_cart_summary_reply(draft: dict, lang: str = 'hi') -> str:
    if not draft or not draft.get('line_items'):
        if lang == 'mr':
            return "Halli draft cart rikami aahe."
        elif lang == 'en':
            return "The current draft cart is empty."
        return "Abhi draft cart khali hai."

    items = draft['line_items']
    total = to_money(draft.get('total', 0))
    item_descs = [f"{it.get('name')}: {qty_str(it.get('quantity', 0))} {it.get('unit')} (Rs {to_money(it.get('line_total', 0)):,.0f})" for it in items]
    summary = "; ".join(item_descs)
    if lang == 'mr':
        return f"Cart madhe {len(items)} items ahet: {summary}. Ekun: Rs {total:,.0f}."
    elif lang == 'en':
        return f"Cart has {len(items)} items: {summary}. Total: Rs {total:,.0f}."
    return f"Cart me {len(items)} items hain: {summary}. Kul: Rs {total:,.0f}."

def format_last_bill_reply(txn: dict, lang: str = 'hi') -> str:
    if not txn:
        if lang == 'mr':
            return "Konta hi shevatacha bill sapadla nahi."
        elif lang == 'en':
            return "No previous bill found."
        return "Koi pichla bill nahi mila."

    inv = txn.get('invoice_number', 'N/A')
    total = to_money(txn.get('total', 0))
    mode = txn.get('payment_status', 'paid')
    cust = txn.get('customer_name') or "Counter Customer"

    if lang == 'mr':
        return f"Shevatche bill {inv}: {cust} sathi Rs {total:,.0f} ({mode})."
    elif lang == 'en':
        return f"Last bill {inv}: for {cust}, amount Rs {total:,.0f} ({mode})."
    return f"Aakhri bill {inv}: {cust} ke liye Rs {total:,.0f} ({mode})."

def format_top_products_reply(date_label: str, products: list, lang: str = 'hi') -> str:
    if not products:
        if lang == 'mr':
            return f"{date_label} madhe kontech product viklet nahit."
        elif lang == 'en':
            return f"No products sold during {date_label}."
        return f"{date_label} me koi product nahi bika."

    lines = [f"{p['name']} ({qty_str(p['quantity'])} {p['unit']}, Rs {to_money(p['revenue']):,.0f})" for p in products[:5]]
    res = ", ".join(lines)
    if lang == 'mr':
        return f"{date_label} che top products: {res}."
    elif lang == 'en':
        return f"Top selling products for {date_label}: {res}."
    return f"{date_label} ke top products: {res}."

def format_udhaar_customers_reply(
    customers: list,
    total_receivable: Any,
    operation: str = 'list',
    limit: int = None,
    min_balance: Any = None,
    lang: str = 'hi'
) -> str:
    if not customers:
        if lang == 'mr':
            return "कोणत्याही ग्राहकाचे उधार बाकी नाही."
        elif lang == 'en':
            return "No customers with pending credit balance."
        return "Koi bhi customer ka udhaar baki nahi hai."

    if operation == 'max':
        max_bal = max(c['balance'] for c in customers)
        winners = [c for c in customers if c['balance'] == max_bal]
        if len(winners) == 1:
            w = winners[0]
            if lang == 'mr':
                return f"{w['name']} यांचे सर्वात जास्त उधार आहे — ₹{w['balance']:,.0f}."
            elif lang == 'en':
                return f"{w['name']} has the most outstanding credit — ₹{w['balance']:,.0f}."
            return f"{w['name']} ka sabse zyada udhaar hai — ₹{w['balance']:,.0f}."
        else:
            names = " aur ".join([w['name'] for w in winners])
            if lang == 'mr':
                return f"{names} सर्वांचे सारखेच सर्वात जास्त उधार आहे — ₹{max_bal:,.0f}."
            elif lang == 'en':
                return f"Tied for most credit: {names} with ₹{max_bal:,.0f} each."
            return f"{names} sabka barabar sabse zyada udhaar hai — ₹{max_bal:,.0f}."

    if operation == 'top':
        top_n = customers[:limit or 5]
        names = ", ".join([f"{c['name']} (₹{c['balance']:,.0f})" for c in top_n])
        if lang == 'mr':
            return f"Top {len(top_n)} उधार असलेले ग्राहक: {names}."
        elif lang == 'en':
            return f"Top {len(top_n)} customers by outstanding credit: {names}."
        return f"Top {len(top_n)} udhaar wale customers: {names}."

    if operation == 'threshold':
        thresh = to_money(min_balance, default=Decimal('0.00')) if min_balance is not None else Decimal('0.00')
        filtered = [c for c in customers if c['balance'] >= thresh]
        if not filtered:
            if lang == 'mr':
                return f"₹{thresh:,.0f} पेक्षा जास्त उधार असलेला कोणताही ग्राहक नाही."
            elif lang == 'en':
                return f"No customers with credit exceeding ₹{thresh:,.0f}."
            return f"₹{thresh:,.0f} se zyada udhaar wala koi customer nahi mila."
        names = ", ".join([f"{c['name']} (₹{c['balance']:,.0f})" for c in filtered[:10]])
        if lang == 'mr':
            return f"₹{thresh:,.0f} पेक्षा जास्त उधार असलेले {len(filtered)} ग्राहक: {names}."
        elif lang == 'en':
            return f"{len(filtered)} customers with credit over ₹{thresh:,.0f}: {names}."
        return f"₹{thresh:,.0f} se zyada udhaar wale {len(filtered)} customers: {names}."

    # Default: 'list' (all customers)
    count = len(customers)
    names = ", ".join([f"{c['name']} (Rs {c['balance']:,.0f})" for c in customers[:5]])
    tot_str = f"Rs {total_receivable:,.0f}"

    if lang == 'mr':
        return f"Ekun {count} customers var {tot_str} udhaar aahe: {names}."
    elif lang == 'en':
        return f"Total {count} customers with {tot_str} pending credit: {names}."
    return f"Kul {count} customers par {tot_str} udhaar baki hai: {names}."
