"""كل تفاعل مع 5SIM (طلبات، كاش، بناء الكتالوج، الأسعار)."""
from __future__ import annotations

import asyncio
import math
import re
import time
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit
from typing import Any

import httpx

from app.config import (
    SIM5_BASE, SIM5_API_KEY, SIM5_ENABLED,
    FIVESIM_MARKUP_PERCENT,
    BLOCKED_COUNTRY_SLUGS, BLOCKED_COUNTRY_CODES,
)


# ══════════════════════════════════════════════════════════════
# Blocked countries
# ══════════════════════════════════════════════════════════════
_SUPPLIER_REFERENCE = re.compile(r"(?<![a-z0-9])(?:5[\s_-]*sim|sim[\s_-]*5)(?![a-z0-9])", re.IGNORECASE)
_SUPPLIER_HOST = (urlsplit(SIM5_BASE).hostname or "").lower()


def mentions_supplier(value: str | None) -> bool:
    text = unquote(str(value or ""))
    return bool(_SUPPLIER_REFERENCE.search(text) or (_SUPPLIER_HOST and _SUPPLIER_HOST in text.lower()))


def is_country_blocked(slug: str, code: str = "") -> bool:
    if slug and slug.strip().lower() in BLOCKED_COUNTRY_SLUGS:
        return True
    if code and code.strip().upper() in BLOCKED_COUNTRY_CODES:
        return True
    return False


# ══════════════════════════════════════════════════════════════
# Cache + lock
# ══════════════════════════════════════════════════════════════
_SIM5_CACHE: dict[str, dict] = {
    "prices": {"data": None, "at": 0.0},
    "countries": {"data": None, "at": 0.0},
}
_SIM5_LOCK = asyncio.Lock()


class Sim5Error(Exception):
    def __init__(self, status_code: int, message: str, endpoint: str = ""):
        self.status = status_code
        self.message = message
        self.endpoint = endpoint
        super().__init__(f"[{status_code}] {message} ({endpoint})")


def _sim5_explain_400(text: str) -> str:
    t = text.lower()
    if "no free phones" in t:
        return "لا توجد أرقام متاحة حاليًا لهذه الدولة/الخدمة"
    if "not enough user balance" in t:
        return "رصيد 5SIM غير كافٍ"
    if "not enough rating" in t:
        return "تقييمك في 5SIM منخفض جدًا"
    if "bad country" in t:
        return "الدولة غير مدعومة في 5SIM"
    if "bad operator" in t:
        return "المشغل غير مدعوم في 5SIM"
    if "no product" in t:
        return "الخدمة غير مدعومة في 5SIM"
    if "server offline" in t:
        return "خادم 5SIM غير متصل"
    if "select country" in t:
        return "يجب تحديد الدولة"
    if "select operator" in t:
        return "يجب تحديد المشغل"
    if "reuse not possible" in t or "reuse false" in t:
        return "إعادة استخدام الرقم غير ممكنة"
    if "reuse expired" in t:
        return "انتهت صلاحية إعادة استخدام الرقم"
    return f"خطأ من 5SIM: {text[:200]}"


async def sim5_get(path: str, auth: bool = False, timeout: float = 25.0) -> Any:
    if not SIM5_ENABLED and auth:
        raise Sim5Error(503, "5SIM غير مفعّل — SIM5_API_KEY غير مضبوط", path)

    url = f"{SIM5_BASE}{path}"
    headers = {"Accept": "application/json"}
    if auth and SIM5_API_KEY:
        headers["Authorization"] = f"Bearer {SIM5_API_KEY}"

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(url, headers=headers)
    except httpx.TimeoutException:
        raise Sim5Error(0, "انتهت مهلة الاتصال بـ 5SIM", path)
    except httpx.RequestError as e:
        raise Sim5Error(0, f"فشل الاتصال بـ 5SIM: {type(e).__name__}", path)

    if r.status_code == 200:
        # 5SIM may return HTTP 200 with a plain-text provider error.
        # Never interpret an unexpected response as a successful purchase.
        raw_text = r.text.strip()
        if not raw_text:
            raise Sim5Error(
                502,
                "رد فارغ من 5SIM؛ تحقق من سجل الطلبات لدى المورد قبل إعادة الشراء",
                path,
            )
        try:
            data = r.json()
        except ValueError:
            known_errors = (
                "no free phones", "not enough user balance", "not enough rating",
                "bad country", "bad operator", "no product", "server offline",
                "select country", "select operator", "reuse not possible",
                "reuse false", "reuse expired",
            )
            if any(message in raw_text.lower() for message in known_errors):
                raise Sim5Error(400, _sim5_explain_400(raw_text), path)
            # Do not include raw provider response: it may contain credentials/data.
            raise Sim5Error(
                502,
                "استجابة غير متوقعة من 5SIM؛ تحقق من الحجز لدى المورد قبل إعادة المحاولة",
                path,
            )
        if not isinstance(data, (dict, list)):
            raise Sim5Error(502, "صيغة رد 5SIM غير متوقعة", path)
        return data

    if r.status_code == 400:
        raise Sim5Error(400, _sim5_explain_400(r.text), path)
    if r.status_code == 401:
        raise Sim5Error(401, "مفتاح 5SIM غير صالح أو منتهي", path)
    if r.status_code == 403:
        raise Sim5Error(403, "لا تملك صلاحية لهذا الإجراء في 5SIM", path)
    if r.status_code == 404:
        raise Sim5Error(404, "العنصر غير موجود في 5SIM", path)
    if r.status_code == 429:
        raise Sim5Error(429, "تجاوزت حد الطلبات (100/ثانية) — حاول بعد قليل", path)
    if r.status_code == 503:
        raise Sim5Error(503, "5SIM مشغول حاليًا أو تجاوزت حد الطلبات", path)
    raise Sim5Error(r.status_code, f"استجابة غير متوقعة من 5SIM: {r.text[:200]}", path)


# ══════════════════════════════════════════════════════════════
# Fetch + cache
# ══════════════════════════════════════════════════════════════
async def fetch_sim5_countries(force: bool = False) -> dict:
    now = time.time()
    cached = _SIM5_CACHE["countries"]
    if not force and cached["data"] and (now - cached["at"]) < 300:
        return cached["data"]

    async with _SIM5_LOCK:
        now = time.time()
        if not force and cached["data"] and (now - cached["at"]) < 300:
            return cached["data"]
        data = await sim5_get("/guest/countries", auth=False)
        _SIM5_CACHE["countries"] = {"data": data, "at": time.time()}
        return data


async def fetch_sim5_prices(force: bool = False) -> dict:
    now = time.time()
    cached = _SIM5_CACHE["prices"]
    if not force and cached["data"] and (now - cached["at"]) < 60:
        return cached["data"]

    async with _SIM5_LOCK:
        now = time.time()
        if not force and cached["data"] and (now - cached["at"]) < 60:
            return cached["data"]
        data = await sim5_get("/guest/prices", auth=False)
        _SIM5_CACHE["prices"] = {"data": data, "at": time.time()}
        return data


# ══════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════
def iso_to_flag(iso: str) -> str:
    if not iso or len(iso) != 2:
        return "🏳️"
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in iso.upper())


_SERVICE_ICONS = {
    "whatsapp": "💬", "telegram": "✈️", "google": "🔍", "facebook": "📘",
    "twitter": "🐦", "instagram": "📷", "tiktok": "🎵", "amazon": "📦",
    "snapchat": "👻", "discord": "🎮", "uber": "🚕", "netflix": "🎬",
    "apple": "🍎", "microsoft": "🪟", "yahoo": "🟣", "steam": "🎮",
    "binance": "🟡", "coinbase": "🔵", "paypal": "🅿️", "alipay": "🅰️",
    "wechat": "💚", "line": "💚", "viber": "📞", "signal": "🔒",
    "tinder": "❤️", "bumble": "🐝", "clubhouse": "🎙️", "twitch": "🎮",
    "spotify": "🎵", "yandex": "🔴", "vk": "🔵", "ok": "🟠",
    "airbnb": "🏠", "aliexpress": "🛒", "alibaba": "🏭", "ebay": "🛍️",
    "walmart": "🛒", "target": "🎯", "bestbuy": "🛒", "costco": "🛒",
    "openai": "🤖", "chatgpt": "🤖", "claudeai": "🤖", "gemini": "✨",
    "deepseek": "🐋", "perplexity": "🔎", "poeai": "💬",
}


def service_icon(slug: str) -> str:
    return _SERVICE_ICONS.get(slug.lower(), "📱")


def calculate_sale_price(fivesim_cost: float) -> float:
    if fivesim_cost <= 0:
        return 0.0
    markup = fivesim_cost * (FIVESIM_MARKUP_PERCENT / 100.0)
    return round(fivesim_cost + markup, 2)


# ══════════════════════════════════════════════════════════════
# Choose the highest-SMS-success operator for the selected country/service.
# This choice is shared by the customer catalog and the real purchase path.
# ══════════════════════════════════════════════════════════════
def select_best_operator(operators: dict) -> dict | None:
    candidates: list[dict] = []
    for op_name, info in (operators or {}).items():
        if not isinstance(op_name, str) or not op_name.strip() or not isinstance(info, dict):
            continue
        try:
            cost = float(info.get("cost", 0))
            count = int(info.get("count", 0))
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(cost) or cost <= 0 or count <= 0:
            continue

        raw_rate = info.get("rate")
        try:
            rate = float(raw_rate) if raw_rate is not None and raw_rate != "" and not isinstance(raw_rate, bool) else None
        except (TypeError, ValueError, OverflowError):
            rate = None
        if rate is not None and (not math.isfinite(rate) or not 0 <= rate <= 100):
            rate = None

        candidates.append({
            "fivesim_cost": cost,
            "cost": calculate_sale_price(cost),
            "count": count,
            "rate": rate,
            "operator": op_name,
        })

    if not candidates:
        return None

    # "any" lets the supplier pick a potentially different operator; only use
    # it when no specific operator has stock. Otherwise the displayed rate
    # must correspond to the concrete operator requested by the purchase API.
    concrete = [item for item in candidates if item["operator"].strip().lower() != "any"]
    eligible = concrete or candidates

    # Known rate beats unknown. Highest rate always wins regardless of price;
    # cheapest is used only as a tie-breaker. Zero is a valid reported rate.
    return max(eligible, key=lambda item: (
        item["rate"] is not None,
        item["rate"] if item["rate"] is not None else -1,
        -item["fivesim_cost"],
    ))


# ══════════════════════════════════════════════════════════════
# Build live catalog
# ══════════════════════════════════════════════════════════════
async def build_live_catalog(force: bool = False) -> dict:
    if not SIM5_ENABLED:
        return {
            "ok": False, "countries": [],
            "error": "SIM5_API_KEY غير مضبوط في متغيرات البيئة",
            "error_code": None, "fetched_at": None,
        }

    try:
        raw_countries = await fetch_sim5_countries(force=force)
        raw_prices = await fetch_sim5_prices(force=force)
    except Sim5Error as e:
        return {
            "ok": False, "countries": [],
            "error": e.message, "error_code": e.status,
            "fetched_at": None,
        }

    countries_out: list[dict] = []

    for country_slug, cmeta in raw_countries.items():
        iso_raw = cmeta.get("iso") or {}
        iso = next(iter(iso_raw.keys()), "").upper() if isinstance(iso_raw, dict) else ""

        if is_country_blocked(country_slug, iso):
            continue

        prefix_raw = cmeta.get("prefix") or {}
        prefix = next(iter(prefix_raw.keys()), "") if isinstance(prefix_raw, dict) else ""
        name_en = cmeta.get("text_en") or country_slug

        country_prices = raw_prices.get(country_slug) or {}
        services: list[dict] = []

        for product_slug, operators in country_prices.items():
            best = select_best_operator(operators)

            services.append({
                "id": product_slug,
                "name": product_slug,
                "icon": service_icon(product_slug),
                "cost": best["cost"] if best else None,
                "fivesim_cost": best["fivesim_cost"] if best else None,
                "count": best["count"] if best else 0,
                "rate": best["rate"] if best else None,
                "operator": best["operator"] if best else None,
                "available": best is not None,
            })

        services.sort(key=lambda s: (not s["available"], s["cost"] or 999))
        available_services = [s for s in services if s["available"]]

        countries_out.append({
            "code": iso or country_slug,
            "slug": country_slug,
            "name": name_en,
            "flag": iso_to_flag(iso),
            "prefix": prefix,
            "services": services,
            "available": sum(s["count"] for s in available_services),
            "min_price": min((s["cost"] for s in available_services), default=None),
            "services_count": len(available_services),
        })

    countries_out.sort(key=lambda c: (-c["services_count"], c["name"]))

    return {
        "ok": True,
        "countries": countries_out,
        "error": None,
        "error_code": None,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
