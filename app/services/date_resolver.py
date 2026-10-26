from datetime import datetime, timedelta, timezone
from typing import Tuple, Dict, Any

IST_OFFSET = timedelta(hours=5, minutes=30)
IST = timezone(IST_OFFSET)

DATE_RANGE_ENUM = [
    'today',
    'yesterday',
    'last_3_days',
    'last_7_days',
    'last_n_days',
    'this_week',
    'last_month',
    'this_month',
]

def resolve_date_range(symbolic: str, n: int = None) -> Tuple[datetime, datetime, Dict[str, str]]:
    """
    Deterministically resolves a symbolic date range into UTC start and end bounds,
    aligned to Indian Standard Time (IST) calendar days.
    
    Returns:
        (start_utc, end_utc, labels_dict)
    """
    now_ist = datetime.now(IST)
    start_of_today_ist = now_ist.replace(hour=0, minute=0, second=0, microsecond=0)
    end_of_today_ist = now_ist.replace(hour=23, minute=59, second=59, microsecond=999999)

    symbolic_clean = (symbolic or 'today').lower().strip()

    if symbolic_clean == 'today':
        start_ist = start_of_today_ist
        end_ist = end_of_today_ist
        label_hi = "Aaj"
        label_mr = "Aaj"
        label_en = "Today"

    elif symbolic_clean == 'yesterday':
        start_ist = start_of_today_ist - timedelta(days=1)
        end_ist = start_ist.replace(hour=23, minute=59, second=59, microsecond=999999)
        label_hi = "Kal"
        label_mr = "Kal"
        label_en = "Yesterday"

    elif symbolic_clean == 'last_3_days':
        # Today + 2 previous days = 3 inclusive calendar days
        start_ist = start_of_today_ist - timedelta(days=2)
        end_ist = end_of_today_ist
        date_span = f"{start_ist.strftime('%d %b')} se {end_ist.strftime('%d %b')}"
        label_hi = f"Pichle 3 din ({date_span})"
        label_mr = f"Maagil 3 divas ({date_span})"
        label_en = f"Last 3 days ({start_ist.strftime('%d %b')} – {end_ist.strftime('%d %b')})"

    elif symbolic_clean == 'last_7_days':
        # Today + 6 previous days = 7 inclusive calendar days
        start_ist = start_of_today_ist - timedelta(days=6)
        end_ist = end_of_today_ist
        date_span = f"{start_ist.strftime('%d %b')} se {end_ist.strftime('%d %b')}"
        label_hi = f"Pichle 7 din ({date_span})"
        label_mr = f"Maagil 7 divas ({date_span})"
        label_en = f"Last 7 days ({start_ist.strftime('%d %b')} – {end_ist.strftime('%d %b')})"

    elif symbolic_clean == 'last_n_days':
        num_days = int(n) if n and int(n) > 0 else 3
        start_ist = start_of_today_ist - timedelta(days=num_days - 1)
        end_ist = end_of_today_ist
        date_span = f"{start_ist.strftime('%d %b')} se {end_ist.strftime('%d %b')}"
        label_hi = f"Pichle {num_days} din ({date_span})"
        label_mr = f"Maagil {num_days} divas ({date_span})"
        label_en = f"Last {num_days} days ({start_ist.strftime('%d %b')} – {end_ist.strftime('%d %b')})"

    elif symbolic_clean == 'this_week':
        # Monday 00:00:00 IST of current week to end of today
        start_ist = start_of_today_ist - timedelta(days=now_ist.weekday())
        end_ist = end_of_today_ist
        date_span = f"{start_ist.strftime('%d %b')} se {end_ist.strftime('%d %b')}"
        label_hi = f"Is hafte ({date_span})"
        label_mr = f"Hya aathavdyat ({date_span})"
        label_en = f"This week ({start_ist.strftime('%d %b')} – {end_ist.strftime('%d %b')})"

    elif symbolic_clean == 'last_month':
        # 1st of previous month 00:00:00 to last day of previous month 23:59:59
        first_of_this_month = start_of_today_ist.replace(day=1)
        end_of_last_month = first_of_this_month - timedelta(seconds=1)
        start_of_last_month = end_of_last_month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        start_ist = start_of_last_month
        end_ist = end_of_last_month
        month_name = start_ist.strftime('%B %Y')
        label_hi = f"Pichle mahine ({month_name})"
        label_mr = f"Maagil mahinyat ({month_name})"
        label_en = f"Last month ({month_name})"

    elif symbolic_clean == 'this_month':
        start_ist = start_of_today_ist.replace(day=1)
        end_ist = end_of_today_ist
        month_name = start_ist.strftime('%B %Y')
        label_hi = f"Is mahine ({month_name})"
        label_mr = f"Hya mahinyat ({month_name})"
        label_en = f"This month ({month_name})"

    else:
        # Default fallback to today
        start_ist = start_of_today_ist
        end_ist = end_of_today_ist
        label_hi = "Aaj"
        label_mr = "Aaj"
        label_en = "Today"

    # Convert to UTC bounds for querying database
    start_utc = start_ist.astimezone(timezone.utc)
    end_utc = end_ist.astimezone(timezone.utc)

    labels = {
        "hi": label_hi,
        "mr": label_mr,
        "en": label_en,
        "hi-en": label_hi
    }

    return start_utc, end_utc, labels
