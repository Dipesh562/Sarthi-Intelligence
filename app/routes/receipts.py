import urllib.parse
from flask import Blueprint, request, jsonify, render_template_string
from flask_login import login_required, current_user
from app.extensions import db
from app.models import Transaction, TransactionItem, Store, Customer
from app.utils.decorators import get_active_store_id

receipts_bp = Blueprint('receipts', __name__, url_prefix='/api/v1/receipts')

RECEIPT_HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Receipt - {{ txn.invoice_number }}</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; max-width: 420px; margin: 20px auto; padding: 20px; border: 1px solid #E2E8F0; border-radius: 12px; background: #fff; box-shadow: 0 4px 12px rgba(0,0,0,0.05); }
        .header { text-align: center; border-bottom: 2px dashed #E2E8F0; padding-bottom: 15px; }
        .header h2 { margin: 0 0 6px 0; color: #111827; font-size: 20px; }
        .header p { margin: 0; color: #6B7280; font-size: 13px; }
        .details { margin: 15px 0; font-size: 13px; line-height: 1.6; color: #374151; }
        .details strong { color: #111827; }
        table { width: 100%; border-collapse: collapse; margin-top: 10px; }
        th { text-align: left; padding: 8px 4px; font-size: 12px; text-transform: uppercase; color: #6B7280; border-bottom: 1px solid #E2E8F0; }
        td { text-align: left; padding: 8px 4px; font-size: 13px; color: #1F2937; border-bottom: 1px solid #F3F4F6; }
        .right { text-align: right; }
        .total-box { border-top: 2px solid #111827; font-weight: bold; margin-top: 15px; padding-top: 10px; font-size: 16px; display: flex; justify-content: space-between; align-items: center; }
        .total-amount { color: #00B96B; font-size: 20px; font-weight: 800; }
        .status-badge { display: inline-block; padding: 2px 8px; border-radius: 9999px; font-size: 11px; font-weight: 700; text-transform: uppercase; }
        .status-paid { background: #DCFCE7; color: #16A34A; }
        .status-udhaar { background: #FEF3C7; color: #D97706; }
        .footer { text-align: center; margin-top: 20px; padding-top: 15px; border-top: 1px dashed #E2E8F0; font-size: 12px; color: #6B7280; }
        .actions { margin-top: 20px; display: flex; gap: 8px; justify-content: center; }
        .btn { display: inline-flex; align-items: center; justify-content: center; padding: 9px 16px; border-radius: 8px; font-size: 13px; font-weight: 600; text-decoration: none; border: none; cursor: pointer; transition: 0.15s ease; }
        .btn-print { background: #F3F4F6; color: #374151; }
        .btn-print:hover { background: #E5E7EB; }
        .btn-wa { background: #00B96B; color: #fff; }
        .btn-wa:hover { background: #009E5B; }
        @media print {
            body { border: none; box-shadow: none; max-width: 100%; margin: 0; padding: 0; }
            .actions { display: none; }
        }
    </style>
</head>
<body>
    <div class="header">
        <h2>{{ store.name }}</h2>
        <p>{{ store.address or 'Karvenagar, Pune' }}</p>
        {% if store.phone %}<p>Ph: +91 {{ store.phone }}</p>{% endif %}
    </div>
    <div class="details">
        <div><strong>Invoice:</strong> #{{ txn.invoice_number }}</div>
        <div><strong>Date:</strong> {{ txn.created_at.strftime('%d-%m-%Y %I:%M %p') }}</div>
        {% if customer %}
        <div><strong>Customer:</strong> {{ customer.name }} {% if customer.phone %}(+91 {{ customer.phone }}){% endif %}</div>
        {% endif %}
        <div>
            <strong>Payment:</strong> 
            <span class="status-badge {% if txn.payment_status == 'paid' %}status-paid{% else %}status-udhaar{% endif %}">
                {{ txn.payment_status }}
            </span>
        </div>
    </div>
    <table>
        <thead>
            <tr>
                <th>Item</th>
                <th>Qty</th>
                <th class="right">Price</th>
                <th class="right">Total</th>
            </tr>
        </thead>
        <tbody>
            {% for item in items %}
            <tr>
                <td>{{ item.product.name }}</td>
                <td>{{ "%.3g"|format(item.quantity) }} {{ item.product.unit }}</td>
                <td class="right">₹{{ "%.2f"|format(item.unit_price) }}</td>
                <td class="right">₹{{ "%.2f"|format(item.line_total) }}</td>
            </tr>
            {% endfor %}
        </tbody>
    </table>
    <div class="total-box">
        <span>Total Amount:</span>
        <span class="total-amount">₹{{ "%.2f"|format(txn.total) }}</span>
    </div>
    <div class="footer">
        <p>Thank you for shopping with us! 🙏</p>
        <p>Powered by Vyapar Saarthi AI</p>
    </div>
    <div class="actions">
        <button class="btn btn-print" onclick="window.print()">🖨️ Print Receipt</button>
        {% if whatsapp_url %}
        <a class="btn btn-wa" href="{{ whatsapp_url }}" target="_blank">💬 Share on WhatsApp</a>
        {% endif %}
    </div>
</body>
</html>
"""

def _clean_phone_number(raw_phone: str) -> str:
    """Extracts exactly 10 digits from user input if valid, stripping +91 or leading 0."""
    if not raw_phone:
        return ""
    digits = "".join(c for c in str(raw_phone) if c.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


@receipts_bp.route('/generate', methods=['POST'])
@login_required
def generate_receipt():
    """
    POST /api/v1/receipts/generate
    Generates a shareable receipt link and preformatted WhatsApp bill text + deep link.
    Accepts:
      - txn_id: Transaction ID (required)
      - phone: Customer WhatsApp 10-digit number (optional, overrides customer.phone)
      - send_via: 'whatsapp' | 'sms' | 'none'
    """
    data = request.get_json() or {}
    txn_id = data.get('txn_id')
    send_via = data.get('send_via', 'none')
    phone_input = data.get('phone')

    if not txn_id:
        return jsonify({
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "txn_id is required."
            }
        }), 400

    txn = Transaction.query.filter_by(txn_id=txn_id, store_id=get_active_store_id()).first()
    if not txn:
        return jsonify({
            "error": {
                "code": "TRANSACTION_NOT_FOUND",
                "message": f"Transaction with ID {txn_id} not found."
            }
        }), 404

    customer = db.session.get(Customer, txn.customer_id) if txn.customer_id else None
    store = db.session.get(Store, txn.store_id)
    items = TransactionItem.query.filter_by(txn_id=txn.txn_id).all()

    # Determine recipient phone number
    target_raw_phone = phone_input if phone_input else (customer.phone if customer else None)
    clean_phone = _clean_phone_number(target_raw_phone)

    # If explicit phone was provided or send_via is whatsapp, validate 10-digit standard
    if phone_input is not None or (send_via == 'whatsapp' and target_raw_phone):
        if not clean_phone or len(clean_phone) != 10 or clean_phone[0] not in '6789':
            return jsonify({
                "error": {
                    "code": "INVALID_PHONE_NUMBER",
                    "message": "Please enter a valid 10-digit Indian mobile number (e.g. 9876543210)."
                }
            }), 400

    receipt_url = f"/api/v1/receipts/{txn_id}/view"
    full_receipt_link = f"{request.host_url.rstrip('/')}{receipt_url}"

    # Build formatted WhatsApp receipt message
    from app.utils.decimal_math import money_str, qty_str
    store_name = store.name if store else "Vyapar Saarthi Kirana"
    items_summary_lines = []
    for item in items:
        pname = item.product.name if item.product else "Item"
        unit_str = item.product.unit if item.product else ""
        items_summary_lines.append(f"• {pname} ({qty_str(item.quantity)} {unit_str}) - ₹{money_str(item.line_total)}")
    items_block = "\n".join(items_summary_lines)

    msg_body = (
        f"🏪 *{store_name}*\n"
        f"🧾 *Invoice:* #{txn.invoice_number}\n"
        f"📅 *Date:* {txn.created_at.strftime('%d-%m-%Y %I:%M %p')}\n"
    )
    if customer:
        msg_body += f"👤 *Customer:* {customer.name}\n"
    msg_body += f"💳 *Status:* {txn.payment_status.upper()}\n"
    if items_block:
        msg_body += f"\n📦 *Items:*\n{items_block}\n"
    msg_body += (
        f"\n💰 *Total Amount: ₹{money_str(txn.total)}*\n\n"
        f"📄 *Digital Bill Link:* {full_receipt_link}\n\n"
        f"Thank you for shopping with us! 🙏"
    )

    whatsapp_url = None
    if clean_phone:
        whatsapp_url = f"https://wa.me/91{clean_phone}?text={urllib.parse.quote(msg_body)}"

    sent = False
    delivery_note = "Digital receipt generated."

    from config import Config
    if send_via in ['whatsapp', 'sms'] and Config.TWILIO_ACCOUNT_SID and Config.TWILIO_AUTH_TOKEN and clean_phone:
        try:
            from twilio.rest import Client
            twilio_client = Client(Config.TWILIO_ACCOUNT_SID, Config.TWILIO_AUTH_TOKEN)
            
            if send_via == 'whatsapp':
                from_num = getattr(Config, 'TWILIO_WHATSAPP_NUMBER', 'whatsapp:+14155238886')
                to_num = f"whatsapp:+91{clean_phone}"
                twilio_client.messages.create(body=msg_body, from_=from_num, to=to_num)
                sent = True
                delivery_note = f"WhatsApp receipt sent to +91{clean_phone}"
            else:
                from_num = getattr(Config, 'TWILIO_PHONE_NUMBER', '')
                if from_num:
                    to_num = f"+91{clean_phone}"
                    twilio_client.messages.create(body=msg_body, from_=from_num, to=to_num)
                    sent = True
                    delivery_note = f"SMS receipt sent to +91{clean_phone}"
        except Exception as twilio_err:
            import logging
            logging.getLogger(__name__).warning("Receipts Twilio delivery error: %s", twilio_err)
            delivery_note = f"Receipt link ready. Twilio dispatch notice: {twilio_err}"

    return jsonify({
        "message": "Receipt generated.",
        "receipt_url": receipt_url,
        "whatsapp_url": whatsapp_url,
        "whatsapp_text": msg_body,
        "phone": clean_phone,
        "sent": sent,
        "delivery_note": delivery_note
    }), 200


@receipts_bp.route('/<int:txn_id>/view', methods=['GET'])
@login_required
def view_receipt(txn_id):
    """
    GET /api/v1/receipts/{txn_id}/view
    Renders HTML view for receipt link (Store authenticated).
    """
    txn = Transaction.query.filter_by(txn_id=txn_id, store_id=get_active_store_id()).first()
    if not txn:
        return "Receipt Not Found", 404

    store = db.session.get(Store, txn.store_id)
    customer = db.session.get(Customer, txn.customer_id) if txn.customer_id else None
    items = TransactionItem.query.filter_by(txn_id=txn.txn_id).all()

    clean_phone = _clean_phone_number(customer.phone) if customer and customer.phone else ""
    full_receipt_link = f"{request.host_url.rstrip('/')}/api/v1/receipts/{txn_id}/view"
    
    # Pre-generate shareable text for the view template
    from app.utils.decimal_math import money_str
    store_name = store.name if store else "Vyapar Saarthi"
    msg_body = (
        f"🏪 *{store_name}* - Invoice #{txn.invoice_number}\n"
        f"Total: ₹{money_str(txn.total)} ({txn.payment_status.upper()})\n"
        f"View Bill: {full_receipt_link}"
    )
    whatsapp_url = f"https://wa.me/{('91' + clean_phone) if clean_phone else ''}?text={urllib.parse.quote(msg_body)}" if clean_phone else f"https://wa.me/?text={urllib.parse.quote(msg_body)}"

    return render_template_string(
        RECEIPT_HTML_TEMPLATE,
        txn=txn,
        store=store,
        customer=customer,
        items=items,
        whatsapp_url=whatsapp_url
    )
