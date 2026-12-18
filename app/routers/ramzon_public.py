"""رمزون: صفحات عامة + فحص كود باستخدام الكود نفسه (بدون حساب أو حفظ جلسة)."""
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from app.config import TEMPLATES_DIR, HIDE_PRICES_FROM_CUSTOMERS
from app.core.storage import STORE, refresh, persist_now
from voucher_lifecycle import reconcile_expired
from app.services.sim5 import sim5_get
from app.services.sim5 import mentions_supplier
from app.services.vouchers import normalize_voucher_pairs

router = APIRouter()
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


class CodeStatusInput(BaseModel):
    code: str = Field(min_length=3, max_length=128)

@router.get('/check-code', response_class=HTMLResponse)
async def check_page(request: Request):
    return templates.TemplateResponse(request=request,name='ramzon_check.html',context={})

@router.get('/request-number', response_class=HTMLResponse)
async def products_page(request: Request):
    return templates.TemplateResponse(request=request,name='ramzon_products.html',context={})

@router.get('/api/v1/store-products')
async def public_products():
    refresh()
    products=[]
    for p in STORE.get('ramzon_products', []):
        if p.get("published") is not True:
            continue
        if any(mentions_supplier(p.get(key)) for key in ("title", "description", "url")):
            continue
        product = {key: p.get(key) for key in ("id", "title", "description", "image_url", "url")}
        if not HIDE_PRICES_FROM_CUSTOMERS:
            product["price"] = p.get("price")
        if mentions_supplier(product["image_url"]):
            product["image_url"] = None
        products.append(product)
    return {'products': products}

@router.post('/api/v1/vouchers/status')
async def voucher_status(payload: CodeStatusInput):
    # لا نكشف أي تفاصيل بدون الكود الكامل. لا نقبل ID الطلب كوسيلة تحقق.
    refresh()
    code=payload.code.strip().upper()
    record=next((v for v in STORE.get('vouchers', []) if v.get('code') == code), None)
    if record is None:
        raise HTTPException(status_code=404,detail='الكود غير موجود')
    if await reconcile_expired(STORE, sim5_get, code):
        persist_now()
    status=record.get('status','unused')
    expires=record.get('expires_at')
    if status in ('unused','retry') and expires:
        try:
            exp=datetime.fromisoformat(str(expires).replace('Z','+00:00'))
            if exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
            if exp < datetime.now(timezone.utc): status='expired'
        except ValueError: pass
    related=[o for o in STORE.get('orders',[]) if o.get('paid_by_voucher') == code]
    related.sort(key=lambda o:o.get('created_at') or '',reverse=True)
    order=related[0] if related else None
    result={'ok':True,'status':status,'allowed_pairs':normalize_voucher_pairs(record),'expires_at':expires,'order':None}
    if order:
        # عرض حالة آخر طلب مُخزنة في قاعدة البيانات فقط، دون إعطاء صلاحيات فحص أو إلغاء الطلب.
        result['order']={k:order.get(k) for k in ('id','country','service','phone','status','created_at','expires')}
    return result
