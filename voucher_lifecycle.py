"""Shared voucher settlement; no purchase calls and no release on local time alone."""
from datetime import datetime, timezone, timedelta

CANCELLED = {"CANCELED", "CANCELLED", "REFUNDED"}

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def _next_id(items):
    return max((i["id"] for i in items), default=0) + 1

def record_status(voucher: dict, status: str) -> None:
    """Append an immutable audit entry for each new voucher state change."""
    timestamp = now_iso()
    voucher["status_updated_at"] = timestamp
    voucher.setdefault("status_events", []).append({
        "status": status, "at": timestamp, "attempts": int(voucher.get("attempts") or 0),
        "pair": dict(voucher.get("used_on") or {})
    })


def voucher_for_order(STORE: dict, order: dict) -> dict | None:
    code = order.get("paid_by_voucher")
    if not code:
        return None
    return next((v for v in STORE["vouchers"] if v.get("code") == code), None)


def mark_used(STORE: dict, order: dict) -> bool:
    """Consume only after a real SMS arrives from the supplier."""
    v = voucher_for_order(STORE, order)
    if not v or v.get("status") != "reserved":
        return False
    if v.get("reserved_order_id") != order["id"]:
        return False
    v["status"] = "used"
    v["supplier_actual_usd"] = float(order.get("fivesim_cost") or 0)
    v["used_on"] = {"country": order["country_slug"], "service": order["service_id"]}
    record_status(v, "used")
    v["used_at"] = now_iso()
    v["reserved_order_id"] = None
    v["used_on"] = {"country": order["country_slug"], "service": order["service_id"]}
    # Give change from the prepaid voucher only after successful SMS delivery.
    if not order.get("voucher_remainder_settled"):
        remaining = round(float(v["value"]) - float(order["price"]), 2)
        if remaining > 0:
            customer = next((c for c in STORE["customers"].values() if c.get("id") == order["customer_id"]), None) if isinstance(STORE["customers"], dict) else next((c for c in STORE["customers"] if c.get("id") == order["customer_id"]), None)
            if customer:
                customer["balance"] += remaining
                STORE["transactions"].append({
                    "id": _next_id(STORE["transactions"]),
                    "customer_id": order["customer_id"],
                    "type": "voucher_remainder",
                    "description": f"باقي كود {v['code']} بعد وصول الرسالة",
                    "amount": remaining,
                    "balance_after": customer["balance"],
                    "created_at": now_iso(),
                    "date": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                })
        order["voucher_remainder_settled"] = True
    return True


def release_cancelled(STORE: dict, order: dict) -> bool:
    """Never release a voucher on a local timeout alone."""
    if order.get("status") not in CANCELLED:
        return False
    v = voucher_for_order(STORE, order)
    if not v or v.get("status") != "reserved" or v.get("reserved_order_id") != order["id"]:
        return False
    if any(s.get("order_id") == order["id"] for s in STORE["sms"]):
        return False
    v["status"] = "retry"
    record_status(v, "retry")
    v["reserved_order_id"] = None
    v["used_by"] = None
    v["used_at"] = None
    v["used_on"] = None
    v["last_failure"] = "لم تصل رسالة SMS"
    v["last_failure_at"] = now_iso()
    if not order.get("voucher_release_settled"):
        STORE["owner_wallet"]["total_profit"] -= order.get("profit", 0.0)
        STORE["owner_wallet"]["reserved_for_5sim"] -= order.get("fivesim_cost", 0.0)
        order["voucher_release_settled"] = True
    return True


def _datetime(value):
    try:
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    except (ValueError, TypeError):
        return None


def is_expired(order, now=None):
    now = now or datetime.now(timezone.utc)
    # Use the supplier's deadline, falling back only for legacy orders without one.
    deadline = _datetime(order.get("expires"))
    created = _datetime(order.get("created_at"))
    return bool((deadline and deadline <= now) or
                (not deadline and created and created + timedelta(minutes=30) <= now))


def _import_sms(store, order, data):
    messages = data.get("sms") or []
    for sms in messages:
        if not isinstance(sms, dict):
            continue
        if any(s.get("order_id") == order["id"] and
               s.get("sim5_id") == sms.get("id") and
               s.get("created_at") == sms.get("created_at") for s in store["sms"]):
            continue
        store["sms"].append({
            "id": _next_id(store["sms"]), "sim5_id": sms.get("id"),
            "customer_id": order["customer_id"], "order_id": order["id"],
            "phone": order.get("phone"), "sender": sms.get("sender", ""),
            "text": sms.get("text", ""), "code": sms.get("code", ""),
            "created_at": sms.get("created_at") or now_iso(), "read": False,
        })
    return bool(messages or any(s.get("order_id") == order["id"] for s in store["sms"]))


def _current_reservation(store, code, order_id):
    voucher = next((v for v in store.get("vouchers", []) if v.get("code") == code), None)
    if not voucher or voucher.get("status") != "reserved" or voucher.get("reserved_order_id") != order_id:
        return None
    return next((o for o in store.get("orders", []) if o.get("id") == order_id
                 and o.get("paid_by_voucher") == code), None)


async def reconcile_expired(store, provider_get, code=None):
    """Read-triggered reconciliation on admin and customer views, even after a closed tab.

    Only expired reservations are examined. Failures leave the reservation intact;
    a confirmed cancellation is required before reusing the prepaid code.
    """
    changed = False
    code = code.strip().upper() if code else None
    for voucher in list(store.get("vouchers", [])):
        if voucher.get("status") != "reserved" or (code and voucher.get("code") != code):
            continue
        order = next((o for o in store.get("orders", [])
                      if o.get("id") == voucher.get("reserved_order_id")
                      and o.get("paid_by_voucher") == voucher.get("code")), None)
        if not order or not order.get("sim5_id") or not is_expired(order):
            continue
        try:
            data = await provider_get(f"/user/check/{order['sim5_id']}", auth=True, timeout=5.0)
            # Another request may have refreshed/replaced STORE while awaiting the supplier.
            order = _current_reservation(store, voucher["code"], order["id"])
            if order is None:
                continue
            if not isinstance(data, dict) or not isinstance(data.get("sms") or [], list):
                continue
            if data.get("id") is not None and str(data["id"]) != str(order["sim5_id"]):
                continue
            if _import_sms(store, order, data):
                order["status"] = "RECEIVED"
                changed = mark_used(store, order) or changed
                continue
            # A still-active, renewed supplier deadline must not be cancelled early.
            if data.get("expires") and _datetime(data["expires"]):
                order["expires"] = data["expires"]
                changed = True
            if data.get("status") not in CANCELLED:
                if not is_expired(order):
                    continue
                data = await provider_get(f"/user/cancel/{order['sim5_id']}", auth=True, timeout=5.0)
                order = _current_reservation(store, voucher["code"], order["id"])
                if order is None:
                    continue
                if not isinstance(data, dict) or not isinstance(data.get("sms") or [], list):
                    continue
                if data.get("id") is not None and str(data["id"]) != str(order["sim5_id"]):
                    continue
                if _import_sms(store, order, data):
                    order["status"] = "RECEIVED"
                    changed = mark_used(store, order) or changed
                    continue
            if data.get("status") in CANCELLED:
                order["status"] = data["status"]
                changed = release_cancelled(store, order) or changed
                for number in store.get("numbers", []):
                    if number.get("sim5_id") == order["sim5_id"]:
                        number["status"] = "cancelled"
        except Exception:
            # Never treat an unreachable supplier, malformed reply or 404 as cancellation.
            continue
    return changed


