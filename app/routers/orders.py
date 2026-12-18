"""الطلبات: إنشاء، مزامنة، فحص، إنهاء، إلغاء."""
from __future__ import annotations

from voucher_lifecycle import record_status, voucher_for_order, mark_used, release_cancelled, reconcile_expired, is_expired

import math
import secrets
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, HTTPException, Request

from app.config import (
    SIM5_ENABLED,
    GUEST_MODE,
    GUEST_REQUIRES_VOUCHER,
    HIDE_PRICES_FROM_CUSTOMERS,
    HIDE_BALANCE_FROM_CUSTOMERS,
)
from app.core.storage import STORE, persist_now, refresh
from app.core.state import now_iso
from app.deps import get_current_customer
from app.models.schemas import OrderCreate
from app.services.sim5 import (
    sim5_get,
    Sim5Error,
    build_live_catalog,
    calculate_sale_price,
    is_country_blocked,
)
from app.services.customer_privacy import INSUFFICIENT_CODE
from app.services.catalog import CATALOG_UNAVAILABLE
from app.services.vouchers import validate_voucher, voucher_allows


router = APIRouter()


def _has_enough_money(available: float, required: float) -> bool:
    """Compare money at cent precision, without changing prices or stored values.

    A voucher stored as 0.13999999999999999 and a displayed price of 0.14
    represent the same amount. Never reject one because of float artifacts.
    """
    try:
        cent = Decimal("0.01")
        balance = Decimal(str(available)).quantize(cent, rounding=ROUND_HALF_UP)
        amount = Decimal(str(required)).quantize(cent, rounding=ROUND_HALF_UP)
        return balance.is_finite() and amount.is_finite() and 0 <= amount <= balance
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return False


# الحالات التي تُعتبر "مغلقة" — لا يجوز إلغاؤها أو إنهاؤها مرة أخرى
# 🔒 إصلاح: ثوابت مركزية لمنع الاسترداد المزدوج
CANCELLED_STATUSES = ("CANCELED", "CANCELLED", "REFUNDED")
BOOKING_UNCONFIRMED = "تعذّر تأكيد الحجز. تواصل مع الدعم قبل إعادة المحاولة."

CLOSED_STATUSES = frozenset({"CANCELED", "CANCELLED", "FINISHED", "REFUNDED", "BANNED"})


def _next_id(items: list[dict]) -> int:
    """
    🔒 إصلاح: توليد ID آمن بدل len()+1.
    len()+1 يعطي IDs مكررة بعد أي حذف أو عند التزامن.
    """
    return (max((i["id"] for i in items), default=0)) + 1


def _find_customer_order(request: Request, customer_id: int, order_id: int) -> dict | None:
    """🔒 إصلاح: مساعد موحّد لتقليل التكرار في check/finish/cancel."""
    order = next(
        (o for o in STORE["orders"]
         if o["id"] == order_id and o["customer_id"] == customer_id),
        None,
    )
    if order is None or not GUEST_MODE:
        return order
    code = order.get("paid_by_voucher")
    if code:
        provided = request.headers.get("X-Order-Code", "").strip().upper()
        return order if secrets.compare_digest(provided.encode(), code.encode()) else None
    session_ids = request.session.get("guest_order_ids", [])
    return order if order_id in session_ids else None


def _ensure_order_open(order: dict) -> None:
    """
    🔒 إصلاح: يرفض العملية على طلب مغلق.
    يمنع الاسترداد المزدوج عند تكرار الإلغاء أو إلغاء طلب منتهٍ.
    """
    if order.get("status") in CLOSED_STATUSES:
        raise HTTPException(
            400,
            "الطلب مغلق بالفعل",
        )


def _record_voucher_status(voucher, status):
    record_status(voucher, status)

def _voucher_for_order(order):
    return voucher_for_order(STORE, order)

def _mark_voucher_used_on_sms(order):
    return mark_used(STORE, order)

def _release_voucher_after_supplier_cancel(order):
    return release_cancelled(STORE, order)


def _has_sms(order: dict, provider_data: dict | None = None) -> bool:
    return bool((provider_data or {}).get("sms") or any(s.get("order_id") == order["id"] for s in STORE["sms"]))


# ══════════════════════════════════════════════════════════════
# POST /api/v1/orders
# ══════════════════════════════════════════════════════════════
@router.post("/api/v1/orders")
async def create_order(payload: OrderCreate, request: Request):
    refresh()
    if payload.voucher_code:
        if await reconcile_expired(STORE, sim5_get, payload.voucher_code):
            persist_now()
    customer = await get_current_customer(request)
    cid = customer["id"]

    if not SIM5_ENABLED:
        raise HTTPException(503, "الحجز غير متاح حاليًا")

    if GUEST_MODE and GUEST_REQUIRES_VOUCHER and not payload.voucher_code:
        raise HTTPException(400, "أدخل كود الشراء أولاً")

    # 🔒 إصلاح: حذف الفحص المكرر لـ is_country_blocked
    # كان يُستدعى قبل وبعد build_live_catalog — واحد يكفي
    if is_country_blocked(payload.country):
        raise HTTPException(400, "هذه الدولة غير متاحة")

    voucher = None
    if payload.voucher_code:
        voucher = validate_voucher(payload.voucher_code)
        # A code already associated with an open activation must not start
        # another purchase. This covers sequential requests only; for true
        # cross-instance safety an atomic database reservation is required.
        if voucher.get("status") == "reserved" or voucher.get("reserved_order_id"):
            raise HTTPException(409, "الكود مرتبط بطلب قائم؛ افحص الطلب أو ألغِه أولًا")
        if voucher.get("status") not in ("unused", "retry"):
            raise HTTPException(409, "الكود ليس متاحًا لمحاولة شراء جديدة")
        if not voucher_allows(voucher, payload.country.lower(), payload.service):
            pairs_str = ", ".join(
                f"{p['country']}/{p['service']}"
                for p in voucher["allowed_pairs"]
            )
            raise HTTPException(
                403,
                f"هذا الكود لا يصلح لـ {payload.country}/{payload.service}. "
                f"يصلح لـ: {pairs_str}",
            )

    result = await build_live_catalog()
    if not result["ok"]:
        raise HTTPException(503, CATALOG_UNAVAILABLE)

    c_slug = payload.country.lower()

    country = next(
        (c for c in result["countries"]
         if c["slug"] == c_slug or c["code"].lower() == c_slug),
        None,
    )
    if not country:
        raise HTTPException(400, "دولة غير مدعومة")

    service = next(
        (s for s in country["services"]
         if s["id"] == payload.service and s["available"]),
        None,
    )
    if not service:
        raise HTTPException(400, "خدمة غير متوفرة في هذه الدولة")

    if not service.get("operator"):
        raise HTTPException(400, "الخدمة غير متوفرة حاليًا")

    # 🔒 إصلاح: حساب sale_price المتوقع قبل الشراء
    # الكود القديم كان يشتري ثم يكتشف أن sale_price > balance فيضطر للإلغاء.
    # الآن نرفض مبكراً إن كان المتاح لا يغطي السعر النهائي المتوقع.
    expected_cost = float(service.get("fivesim_cost") or service["cost"])
    expected_sale_price = calculate_sale_price(expected_cost)

    if voucher:
        available_balance = voucher["value"]
    else:
        if HIDE_BALANCE_FROM_CUSTOMERS and GUEST_MODE:
            raise HTTPException(400, "أدخل كود الشراء أولاً")
        available_balance = customer["balance"]

    if not _has_enough_money(available_balance, expected_sale_price):
        raise HTTPException(
            400,
            INSUFFICIENT_CODE if voucher else "رصيدك غير كافٍ لإتمام الطلب. تواصل مع الدعم.",
        )

    try:
        sim5_order = await sim5_get(
            f"/user/buy/activation/{country['slug']}/{service['operator']}/{service['id']}",
            auth=True,
            timeout=30.0,
        )
    except Sim5Error as e:
        raise HTTPException(
            status_code=400 if 400 <= e.status < 500 else 503,
            detail="تعذّر حجز رقم لهذه الخدمة حاليًا" if 400 <= e.status < 500 else BOOKING_UNCONFIRMED,
        ) from e

    # Only a complete activation object is a successful supplier purchase.
    # Do NOT auto-retry or automatically call the supplier again here:
    # the first request might have created an activation despite a bad reply.
    if not isinstance(sim5_order, dict):
        raise HTTPException(502, BOOKING_UNCONFIRMED)
    if not sim5_order.get("id") or not str(sim5_order.get("phone") or "").strip():
        raise HTTPException(502, BOOKING_UNCONFIRMED)
    if sim5_order.get("product") and str(sim5_order["product"]).lower() != str(service["id"]).lower():
        raise HTTPException(502, BOOKING_UNCONFIRMED)
    if sim5_order.get("country") and str(sim5_order["country"]).lower() != str(country["slug"]).lower():
        raise HTTPException(502, BOOKING_UNCONFIRMED)

    try:
        fivesim_cost = float(sim5_order.get("price", expected_cost))
    except (TypeError, ValueError) as exc:
        raise HTTPException(502, BOOKING_UNCONFIRMED) from exc
    if not math.isfinite(fivesim_cost) or fivesim_cost < 0:
        raise HTTPException(502, BOOKING_UNCONFIRMED)
    sale_price = calculate_sale_price(fivesim_cost)
    profit = round(sale_price - fivesim_cost, 4)

    # 🔒 إصلاح: فحص ما بعد الشراء يبقى كشبكة أمان
    # (السعر الفعلي من 5SIM قد يختلف عن المتوقع)
    if voucher:
        if not _has_enough_money(voucher["value"], sale_price):
            try:
                await sim5_get(f"/user/cancel/{sim5_order['id']}", auth=True)
            except Exception:
                pass
            raise HTTPException(
                400,
                INSUFFICIENT_CODE,
            )
    else:
        if not _has_enough_money(customer["balance"], sale_price):
            try:
                await sim5_get(f"/user/cancel/{sim5_order['id']}", auth=True)
            except Exception:
                pass
            raise HTTPException(
                400,
                "رصيدك غير كافٍ لإتمام الطلب. تواصل مع الدعم.",
            )

    now = datetime.now(timezone.utc)
    order_id = _next_id(STORE["orders"])

    order = {
        "id": order_id,
        "customer_id": cid,
        "sim5_id": sim5_order.get("id"),
        "phone": sim5_order.get("phone", ""),
        "country": country["name"],
        "country_slug": country["slug"],
        "country_code": country["code"],
        "country_prefix": country.get("prefix", ""),
        "flag": country["flag"],
        "service": service["name"],
        "service_id": service["id"],
        "operator": sim5_order.get("operator", service["operator"]),
        "price": sale_price,
        "fivesim_cost": fivesim_cost,
        "profit": profit,
        "status": sim5_order.get("status", "PENDING"),
        "expires": sim5_order.get("expires"),
        "created_at": sim5_order.get("created_at", now.isoformat()),
        "sms": sim5_order.get("sms") or [],
        "paid_by_voucher": voucher["code"] if voucher else None,
        "refunded": False,  # 🔒 إصلاح: علم صريح لمنع الاسترداد المزدوج
        "voucher_remainder_settled": False,
    }
    STORE["orders"].append(order)

    STORE["numbers"].append({
        "id": _next_id(STORE["numbers"]),
        "customer_id": cid,
        "sim5_id": sim5_order.get("id"),
        "phone": order["phone"],
        "country": country["name"],
        "country_code": country["code"],
        "country_prefix": country.get("prefix", ""),
        "flag": country["flag"],
        "service": service["name"],
        "service_id": service["id"],
        "status": "active" if order["status"] in ("PENDING", "RECEIVED") else order["status"],
        "price": sale_price,
        "sms_count": 0,
        "expires": order["expires"],
        "created_at": order["created_at"],
    })

    if voucher:
        voucher["status"] = "reserved"
        voucher["attempts"] = int(voucher.get("attempts") or 0) + 1
        voucher["used_on"] = {"country": country["slug"], "service": service["id"]}
        _record_voucher_status(voucher, "reserved")
        voucher["reserved_order_id"] = order_id
        voucher["reserved_at"] = now.isoformat()
        voucher["used_by"] = cid
        voucher["used_on"] = {"country": country["slug"], "service": service["id"]}
        # Do not settle voucher or credit unused value until SMS is received.
    else:
        customer["balance"] -= sale_price

    ow = STORE["owner_wallet"]
    ow["total_profit"] += profit
    ow["reserved_for_5sim"] += fivesim_cost

    STORE["transactions"].append({
        "id": _next_id(STORE["transactions"]),
        "customer_id": cid,
        "type": "purchase",
        "description": f"شراء رقم {service['name']} — {country['name']}"
                       + (f" (كود {voucher['code']})" if voucher else ""),
        "amount": -sale_price,
        "balance_after": customer["balance"],
        "created_at": now.isoformat(),
        "date": now.strftime("%Y-%m-%d %H:%M"),
    })

    persist_now()

    if GUEST_MODE and not voucher:
        session_ids = request.session.get("guest_order_ids", [])
        request.session["guest_order_ids"] = [*session_ids[-49:], order_id]

    response = {
        "id": order_id,
        "country_slug": country["slug"],
        "service_id": service["id"],
        "phone": order["phone"],
        "status": order["status"],
        "expires": order["expires"],
        "created_at": order["created_at"],
        "service": service["name"],
        "country": country["name"],
        "country_code": country["code"],
        "country_prefix": country.get("prefix", ""),
        "flag": country["flag"],
        "paid_by_voucher": voucher["code"] if voucher else None,
    }
    if not HIDE_PRICES_FROM_CUSTOMERS:
        response["price"] = sale_price
    if not HIDE_BALANCE_FROM_CUSTOMERS:
        response["new_balance"] = customer["balance"]

    return response


# ══════════════════════════════════════════════════════════════
# GET /api/v1/orders/{order_id}/check
# ══════════════════════════════════════════════════════════════
@router.get("/api/v1/orders/{order_id}/check")
async def check_order(order_id: int, request: Request):
    refresh()
    customer = await get_current_customer(request)
    order = _find_customer_order(request, customer["id"], order_id)
    if not order or not order.get("sim5_id"):
        raise HTTPException(404, "الطلب غير موجود")

    try:
        data = await sim5_get(f"/user/check/{order['sim5_id']}", auth=True, timeout=15.0)
    except Sim5Error as exc:
        raise HTTPException(503, "تعذّر تحديث الطلب حاليًا") from exc

    if not isinstance(data, dict) or not isinstance(data.get("sms") or [], list):
        raise HTTPException(502, "تعذّر قراءة حالة الطلب حاليًا")
    status = data.get("status")
    if isinstance(status, str) and status in CLOSED_STATUSES | {"PENDING", "RECEIVED"}:
        order["status"] = status
    order["expires"] = data.get("expires", order.get("expires"))

    existing_keys = {(s.get("order_id"), s.get("created_at")) for s in STORE["sms"]}
    imported = 0
    public_sms = []
    for sms in (data.get("sms") or []):
        if not isinstance(sms, dict):
            continue
        public_sms.append({key: sms.get(key) for key in ("sender", "text", "code", "created_at")})
        key = (order_id, sms.get("created_at"))
        if key in existing_keys:
            continue
        STORE["sms"].append({
            "id": _next_id(STORE["sms"]),
            "sim5_id": sms.get("id"),
            "customer_id": customer["id"],
            "order_id": order_id,
            "phone": order["phone"],
            "sender": sms.get("sender", ""),
            "text": sms.get("text", ""),
            "code": sms.get("code", ""),
            "created_at": sms.get("created_at") or now_iso(),
            "read": False,
        })
        imported += 1

    for n in STORE["numbers"]:
        if n.get("sim5_id") == order["sim5_id"]:
            n["sms_count"] = len([s for s in STORE["sms"] if s.get("order_id") == order_id])
            if order["status"] == "RECEIVED":
                n["status"] = "active"

    if _has_sms(order, data):
        _mark_voucher_used_on_sms(order)
    else:
        if order["status"] in CANCELLED_STATUSES:
            _release_voucher_after_supplier_cancel(order)
        elif order.get("paid_by_voucher") and is_expired(order):
            await reconcile_expired(STORE, sim5_get, order["paid_by_voucher"])
        elif not order.get("paid_by_voucher"):
            created = datetime.fromisoformat((order.get("created_at") or now_iso()).replace("Z", "+00:00"))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - created >= timedelta(minutes=30) and order["status"] not in CLOSED_STATUSES:
                try:
                    cancelled = await sim5_get(f"/user/cancel/{order['sim5_id']}", auth=True)
                    if isinstance(cancelled, dict) and cancelled.get("status") in CANCELLED_STATUSES and not cancelled.get("sms"):
                        order["status"] = cancelled["status"]
                except Sim5Error:
                    pass
    persist_now()

    return {
        "ok": True,
        "status": order["status"],
        "expires": order["expires"],
        "created_at": order.get("created_at"),
        "phone": order["phone"],
        "country": order["country"],
        "service": order["service"],
        "flag": order.get("flag", ""),
        "new_sms": imported,
        "sms": public_sms,
        "voucher_status": (_voucher_for_order(order) or {}).get("status"),
    }


# ══════════════════════════════════════════════════════════════
# POST /api/v1/orders/{order_id}/finish
# ══════════════════════════════════════════════════════════════
@router.post("/api/v1/orders/{order_id}/finish")
async def finish_order(order_id: int, request: Request):
    refresh()
    customer = await get_current_customer(request)
    order = _find_customer_order(request, customer["id"], order_id)
    if not order or not order.get("sim5_id"):
        raise HTTPException(404, "الطلب غير موجود")

    # 🔒 إصلاح: منع إنهاء طلب مغلق مسبقاً
    _ensure_order_open(order)
    if not _has_sms(order):
        raise HTTPException(409, "لا يمكن إنهاء الطلب قبل وصول رسالة SMS")

    try:
        data = await sim5_get(f"/user/finish/{order['sim5_id']}", auth=True)
    except Sim5Error as exc:
        raise HTTPException(503, "تعذّر تحديث الطلب حاليًا") from exc

    if not isinstance(data, dict) or data.get("status") != "FINISHED":
        raise HTTPException(502, "تعذّر تأكيد إنهاء الطلب حاليًا")
    order["status"] = data["status"]
    persist_now()
    return {"ok": True, "status": order["status"]}


# ══════════════════════════════════════════════════════════════
# POST /api/v1/orders/{order_id}/cancel
# ══════════════════════════════════════════════════════════════
@router.post("/api/v1/orders/{order_id}/cancel")
async def cancel_order(order_id: int, request: Request):
    refresh()
    customer = await get_current_customer(request)
    order = _find_customer_order(request, customer["id"], order_id)
    if not order or not order.get("sim5_id"):
        raise HTTPException(404, "الطلب غير موجود")

    # إذا كان الطلب ملغىً مسبقاً، نُحرّر الكود بهدوء بدل رمي خطأ يمنع الاستبدال
    if order.get("status") in {"CANCELED", "CANCELLED"}:
        _release_voucher_after_supplier_cancel(order)
        persist_now()
        return {"ok": True, "status": order["status"],
                **({} if HIDE_PRICES_FROM_CUSTOMERS else {"refund": 0.0}),
                "already_canceled": True}

    # 🔒 إصلاح حرج: منع الاسترداد المزدوج
    # الكود القديم كان يسترد المبلغ في كل استدعاء، مما يسمح باستنزاف الرصيد
    _ensure_order_open(order)
    if _has_sms(order):
        raise HTTPException(409, "وصلت رسالة SMS بالفعل، لا يمكن استرجاع الكود")

    try:
        data = await sim5_get(f"/user/cancel/{order['sim5_id']}", auth=True)
    except Sim5Error as exc:
        raise HTTPException(503, "تعذّر تحديث الطلب حاليًا") from exc

    if not isinstance(data, dict) or data.get("status") not in CANCELLED_STATUSES or data.get("sms"):
        raise HTTPException(409, "تعذّر تأكيد الإلغاء. الكود ما زال مرتبطًا بالطلب.")
    order["status"] = data["status"]

    # 🔒 إصلاح: علم refunded يمنع أي استرداد لاحق حتى لو تغيرت الحالة
    if order.get("refunded"):
        persist_now()
        return {"ok": True, "status": order["status"],
                **({} if HIDE_PRICES_FROM_CUSTOMERS else {"refund": 0.0})}

    order["refunded"] = True

    refund = order["price"]
    if order.get("paid_by_voucher") and _release_voucher_after_supplier_cancel(order):
        # Restore voucher for a retry, rather than crediting a duplicate cash balance.
        refund_desc = f"استعادة كود {order['paid_by_voucher']} بعد إلغاء طلب #{order_id}"
        refund = 0.0
    else:
        customer["balance"] += refund
        refund_desc = f"استرداد طلب ملغي #{order_id}"
        if not order.get("voucher_release_settled"):
            ow = STORE["owner_wallet"]
            ow["total_profit"] -= order.get("profit", 0.0)
            ow["reserved_for_5sim"] -= order.get("fivesim_cost", 0.0)
            order["voucher_release_settled"] = True

    STORE["transactions"].append({
        "id": _next_id(STORE["transactions"]),
        "customer_id": customer["id"],
        "type": "refund",
        "description": refund_desc,
        "amount": refund,
        "balance_after": customer["balance"],
        "created_at": now_iso(),
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
    })

    for n in STORE["numbers"]:
        if n.get("sim5_id") == order["sim5_id"]:
            n["status"] = "cancelled"

    persist_now()

    return {"ok": True, "status": order["status"],
            **({} if HIDE_PRICES_FROM_CUSTOMERS else {"refund": refund})}


@router.post("/api/v1/orders/{order_id}/ban")
async def ban_order(order_id: int, request: Request):
    refresh()
    customer = await get_current_customer(request)
    order = _find_customer_order(request, customer["id"], order_id)
    if not order or not order.get("sim5_id"):
        raise HTTPException(404, "الطلب غير موجود")
    if order.get("status") == "BANNED":
        return {
            "ok": True,
            "status": "BANNED",
            "label": "الرقم محظور",
            "note": "الرقم محظور — يمكنك طلب رقم آخر من نفس الدولة والخدمة",
        }
    _ensure_order_open(order)
    if _has_sms(order):
        raise HTTPException(409, "وصلت رسالة SMS بالفعل")
    try:
        data = await sim5_get(f"/user/ban/{order['sim5_id']}", auth=True)
    except Sim5Error as exc:
        raise HTTPException(503, "تعذّر حظر الرقم حاليًا") from exc
    if not isinstance(data, dict) or data.get("status") != "BANNED" or data.get("sms"):
        raise HTTPException(409, "تعذّر تأكيد حظر الرقم. الكود ما زال مرتبطًا بالطلب.")
    order["status"] = data["status"]
    if order.get("paid_by_voucher"):
        _release_voucher_after_supplier_cancel(order)
    for n in STORE["numbers"]:
        if n.get("sim5_id") == order["sim5_id"]:
            n["status"] = "banned"
    persist_now()
    return {
        "ok": True,
        "status": order["status"],
        "label": "الرقم محظور",
        "note": "الرقم محظور — يمكنك طلب رقم آخر من نفس الدولة والخدمة",
    }
