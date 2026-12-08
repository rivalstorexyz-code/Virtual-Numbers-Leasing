"""Public service health and status."""
from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sse_starlette.sse import EventSourceResponse

from app.config import GUEST_MODE
from app.core.storage import STORE, refresh
from app.core.state import START_TIME, fmt_uptime, now_iso
from app.core.keepalive import KA_STATE, add_subscriber, remove_subscriber


router = APIRouter()


# ══════════════════════════════════════════════════════════════
# /health
# ══════════════════════════════════════════════════════════════
@router.get("/health")
async def health():
    return {"status": "ok", "timestamp": now_iso()}


# ══════════════════════════════════════════════════════════════
# /api/v1/system/health-check
# ══════════════════════════════════════════════════════════════
@router.get("/api/v1/system/health-check")
async def health_check():
    from app.main import app
    return {
        "status": "healthy",
        "version": app.version,
        "uptime": fmt_uptime(time.time() - START_TIME),
        "timestamp": now_iso(),
    }


# ══════════════════════════════════════════════════════════════
# /api/v1/system/version
# ══════════════════════════════════════════════════════════════
@router.get("/api/v1/system/version")
async def system_version():
    from app.main import app
    return {"version": app.version}


# ══════════════════════════════════════════════════════════════
# /api/v1/system/whoami
# ══════════════════════════════════════════════════════════════
@router.get("/api/v1/system/whoami")
async def whoami(request: Request):
    refresh()
    if GUEST_MODE:
        return {
            "has_session": False,
            "customer_id": None,
            "customer_in_store": False,
            "email": None,
            "name": "زائر",
            "customers_count": len(STORE["customers"]),
            "guest_mode": True,
        }
    cid = request.session.get("customer_id")
    customer_exists = cid in STORE["customers"] if cid else False
    return {
        "has_session": bool(request.session),
        "customer_id": cid,
        "customer_in_store": customer_exists,
        "email": request.session.get("email"),
        "name": request.session.get("name"),
        "customers_count": len(STORE["customers"]),
    }


# ══════════════════════════════════════════════════════════════
# /status
# ══════════════════════════════════════════════════════════════
@router.get("/status", response_class=HTMLResponse)
async def status_page(request: Request):
    from app.main import app
    uptime = fmt_uptime(time.time() - START_TIME)
    history = KA_STATE["history"][-20:]
    rows = "".join(
        f"<tr><td>{h['time']}</td>"
        f"<td style='color:{'green' if h['ok'] else 'red'}'>"
        f"{'✓ OK' if h['ok'] else '✗ FAIL'}</td></tr>"
        for h in reversed(history)
    ) or "<tr><td colspan=2>لا توجد بيانات بعد</td></tr>"

    html = f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>حالة الخدمة — جمال سولوشنز</title>
  <style>
    body {{ font-family: system-ui; padding: 2rem; background:#f8fafc; color:#1e293b; }}
    .card {{ background:#fff; border-radius:12px; padding:1.5rem; box-shadow:0 1px 3px rgba(0,0,0,.08); max-width:720px; margin:auto 0 1rem; }}
    h1 {{ font-size:1.25rem; margin:0 0 1rem; }}
    table {{ width:100%; border-collapse:collapse; font-size:14px; }}
    td {{ padding:8px; border-bottom:1px solid #e2e8f0; }}
    .meta {{ display:flex; gap:1rem; margin-bottom:1rem; font-size:14px; color:#475569; flex-wrap:wrap; }}
    .ok  {{ color:#16a34a; font-weight:600; }}
    .bad {{ color:#dc2626; font-weight:600; }}
    .badge {{ display:inline-block; background:#dbeafe; color:#1e40af; padding:2px 8px; border-radius:6px; font-size:12px; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>🩺 حالة الخدمة <span class="badge">v{app.version}</span></h1>
    <div class="meta">
      <span>Uptime: <b>{uptime}</b></span>
      <span>Ping ✓: <b class="ok">{KA_STATE['ping_count']}</b></span>
      <span>Fail ✗: <b class="bad">{KA_STATE['fail_count']}</b></span>
    </div>
    <h2 style="font-size:1rem;margin:1rem 0 .5rem;color:#475569;">آخر عمليات الفحص</h2>
    <table><thead><tr><th align="right">الوقت</th><th align="right">الحالة</th></tr></thead>
    <tbody>{rows}</tbody></table>
  </div>
</body>
</html>"""
    return HTMLResponse(html)


# ══════════════════════════════════════════════════════════════
# /api/v1/system/keepalive-status
# ══════════════════════════════════════════════════════════════
@router.get("/api/v1/system/keepalive-status")
async def keepalive_status():
    from app.config import KA_INTERVAL
    elapsed = int(time.time() - START_TIME)
    KA_STATE["uptime"] = fmt_uptime(elapsed)
    KA_STATE["next_ping_in"] = max(0, KA_INTERVAL - (elapsed % KA_INTERVAL))
    return JSONResponse(KA_STATE)


# ══════════════════════════════════════════════════════════════
# /api/v1/system/events (SSE)
# ══════════════════════════════════════════════════════════════
@router.get("/api/v1/system/events")
async def sse_events(request: Request):
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    add_subscriber(queue)

    async def event_generator():
        elapsed = int(time.time() - START_TIME)
        KA_STATE["uptime"] = fmt_uptime(elapsed)
        yield {"event": "status", "data": json.dumps(KA_STATE, default=str)}

        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield payload
                except asyncio.TimeoutError:
                    yield {"event": "heartbeat", "data": str(int(time.time()))}
        finally:
            remove_subscriber(queue)

    return EventSourceResponse(event_generator())
