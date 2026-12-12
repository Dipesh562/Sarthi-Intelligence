from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Optional

from flask.json.provider import DefaultJSONProvider

MONEY_QUANT = Decimal("0.01")
QTY_QUANT = Decimal("0.001")


def to_decimal(val: Any, *, default: Optional[Decimal] = None) -> Decimal:
    """Safely parse numeric input into a finite Decimal without float math."""
    if val is None or (isinstance(val, str) and not val.strip()):
        if default is not None:
            return default
        raise ValueError("Numeric value is required.")
    if isinstance(val, bool):
        raise ValueError("Boolean value cannot be converted to Decimal.")
    if isinstance(val, Decimal):
        dec = val
    else:
        raw = val.strip() if isinstance(val, str) else str(val)
        try:
            dec = Decimal(raw)
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError(f"Invalid numeric value: {val!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"Non-finite numeric value: {val!r}")
    return dec


def to_money(val: Any, *, default: Optional[Decimal] = None) -> Decimal:
    """Parse and round a monetary value to 2 decimal places (ROUND_HALF_UP)."""
    if (val is None or (isinstance(val, str) and not val.strip())) and default is not None:
        return default.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    return to_decimal(val).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def to_qty(val: Any, *, default: Optional[Decimal] = None) -> Decimal:
    """Parse and round a quantity value to 3 decimal places (ROUND_HALF_UP)."""
    if (val is None or (isinstance(val, str) and not val.strip())) and default is not None:
        return default.quantize(QTY_QUANT, rounding=ROUND_HALF_UP)
    return to_decimal(val).quantize(QTY_QUANT, rounding=ROUND_HALF_UP)


def money_str(val: Any) -> str:
    """Format monetary value as fixed 2-decimal string (e.g. '43.50')."""
    return f"{to_money(val):.2f}"


def qty_str(val: Any) -> str:
    """Format quantity cleanly without trailing fractional zeros (e.g. '2', '0.25')."""
    q = to_qty(val)
    normalized = format(q, "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized or "0"


def decimal_sign(val: Decimal) -> str:
    """Helper returning normalized Decimal string safe for JSON number emission."""
    if not val.is_finite():
        raise ValueError("Cannot serialize non-finite Decimal to JSON.")
    return format(val, "f")


def decimal_json_dumps(
    obj: Any,
    *,
    sort_keys: bool = False,
    ensure_ascii: bool = True,
    default_fn: Any = None,
) -> str:
    """Serialize obj to JSON preserving Decimal as exact numeric literals without float()."""
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, Decimal):
        return decimal_sign(obj)
    if isinstance(obj, int):
        return str(obj)
    if isinstance(obj, float):
        return json.dumps(obj, allow_nan=False)
    if isinstance(obj, str):
        return json.dumps(obj, ensure_ascii=ensure_ascii)
    if isinstance(obj, (list, tuple)):
        inner = ",".join(
            decimal_json_dumps(item, sort_keys=sort_keys, ensure_ascii=ensure_ascii, default_fn=default_fn)
            for item in obj
        )
        return f"[{inner}]"
    if isinstance(obj, dict):
        items = sorted(obj.items(), key=lambda kv: str(kv[0])) if sort_keys else obj.items()
        parts = []
        for k, v in items:
            key_json = json.dumps(str(k), ensure_ascii=ensure_ascii)
            val_json = decimal_json_dumps(v, sort_keys=sort_keys, ensure_ascii=ensure_ascii, default_fn=default_fn)
            parts.append(f"{key_json}:{val_json}")
        return "{" + ",".join(parts) + "}"
    if default_fn is not None:
        converted = default_fn(obj)
        return decimal_json_dumps(converted, sort_keys=sort_keys, ensure_ascii=ensure_ascii, default_fn=default_fn)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


class DecimalJSONProvider(DefaultJSONProvider):
    """
    Flask JSONProvider that emits Decimal values as exact JSON numeric literals
    without converting via float(). Preserves exact scale and avoids binary float drift.
    """

    def dumps(self, obj: Any, **kwargs: Any) -> str:
        sort_keys = bool(kwargs.pop("sort_keys", self.sort_keys))
        ensure_ascii = bool(kwargs.pop("ensure_ascii", self.ensure_ascii))
        return decimal_json_dumps(
            obj,
            sort_keys=sort_keys,
            ensure_ascii=ensure_ascii,
            default_fn=self.default,
        )
