"""Customer errors must not disclose upstream identity or hidden monetary values."""
import re
import math
from app.services.sim5 import mentions_supplier

GENERIC_ERROR = "تعذّر إتمام الطلب حاليًا. حاول مرة أخرى أو تواصل مع الدعم."
INSUFFICIENT_CODE = "الكود غير كافٍ للخيار المحدد. اختر خيارًا آخر أو تواصل مع الدعم."
_MONEY = re.compile(r"\$|\b(?:USD|SAR|RUB)\b|(?<!\w)ر\.?\s*س\.?(?!\w)|ريال|دولار", re.I)


def normalized_delivery_rate(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and 0 <= value <= 100 else None


def customer_error(detail, hide_prices=True):
    if isinstance(detail, str):
        if mentions_supplier(detail):
            return GENERIC_ERROR
        if hide_prices and _MONEY.search(detail):
            return INSUFFICIENT_CODE if "كاف" in detail else GENERIC_ERROR
    return detail
