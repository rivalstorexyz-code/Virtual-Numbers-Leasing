"""التحقق من أكواد الشحن (endpoint عام)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.config import GUEST_MODE, HIDE_PRICES_FROM_CUSTOMERS
from app.core.storage import STORE, refresh, persist_now
from voucher_lifecycle import reconcile_expired
from app.services.sim5 import sim5_get
from app.deps import get_current_customer
from app.models.schemas import VoucherCheck
from app.services.sim5 import is_country_blocked, mentions_supplier
from app.services.vouchers import validate_voucher, voucher_allows


router = APIRouter()


@router.post("/api/v1/vouchers/check")
async def check_voucher_compat(payload: VoucherCheck, request: Request):
    """
    يتحقق أن الكود:
      - موجود
      - غير مستخدم/معطّل
      - غير منتهي
      - (اختياري) يصلح للزوج (country, service) المطلوب

    لا يستهلك الكود — آمن للاستدعاء من واجهة الزبون.
    """
    refresh()
    if not GUEST_MODE:
        await get_current_customer(request)

    if await reconcile_expired(STORE, sim5_get, payload.code):
        persist_now()
    v = validate_voucher(payload.code)
    pairs = v["allowed_pairs"]
    selected_pair = None

    if payload.country and payload.service:
        c = payload.country.strip().lower()
        s = payload.service.strip().lower()

        if is_country_blocked(c):
            raise HTTPException(400, "هذه الدولة غير متاحة")

        if not voucher_allows(v, c, s):
            pairs_str = ", ".join(f"{p['country']}/{p['service']}" for p in pairs) or "بدون قيود"
            raise HTTPException(
                403,
                f"هذا الكود لا يصلح لـ {c}/{s}. يصلح لـ: {pairs_str}",
            )
        selected_pair = {"country": c, "service": s}

    label = v.get("label") or ""
    note = v.get("note") or ""
    return {
        "ok": True,
        "code": v["code"],
        **({} if HIDE_PRICES_FROM_CUSTOMERS else {"value": v["value"]}),
        "label": "" if mentions_supplier(label) else label,
        "expires_at": v["expires_at"],
        "allowed_pairs": pairs,
        "is_merged": len(pairs) > 1,
        "note": "" if mentions_supplier(note) else note,
        "selected_pair": selected_pair,
    }
