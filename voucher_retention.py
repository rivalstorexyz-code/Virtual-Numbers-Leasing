"""Keep unused vouchers indefinitely; aggregate used vouchers after 45 days."""
from datetime import datetime, timedelta, timezone

RETENTION_DAYS = 45
GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION public.ramzon_guard_vouchers() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (
  SELECT 1 FROM jsonb_array_elements(COALESCE(OLD.data->'vouchers','[]'::jsonb)) old_v
  WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(NEW.data->'vouchers','[]'::jsonb)) new_v WHERE new_v->>'code'=old_v->>'code')
  AND NOT CASE WHEN (old_v->>'status'='used' OR (old_v->>'status'='disabled' AND old_v->>'used_at' IS NOT NULL)) AND pg_input_is_valid(old_v->>'used_at','timestamp with time zone')
   THEN (old_v->>'used_at')::timestamptz <= CURRENT_TIMESTAMP - INTERVAL '45 days' ELSE false END
 ) THEN RAISE EXCEPTION 'RAMZON_STALE_WRITE: only vouchers used at least 45 days ago may be removed'; END IF;
 IF EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(OLD.data->'vouchers','[]'::jsonb)) old_v
  JOIN jsonb_array_elements(COALESCE(NEW.data->'vouchers','[]'::jsonb)) new_v ON new_v->>'code'=old_v->>'code'
  WHERE (old_v->>'status'='used' OR (old_v->>'status'='disabled' AND old_v->>'used_at' IS NOT NULL))
  AND (new_v->>'status' NOT IN ('used','disabled') OR new_v->>'status' IS NULL
       OR new_v->>'used_at' IS DISTINCT FROM old_v->>'used_at'))
 THEN RAISE EXCEPTION 'RAMZON_STALE_WRITE: consumed voucher cannot be reset'; END IF;
 IF (SELECT COALESCE(sum((r->>'quantity')::bigint),0) FROM jsonb_array_elements(COALESCE(OLD.data->'voucher_archive','[]'::jsonb)) r)
 > (SELECT COALESCE(sum((r->>'quantity')::bigint),0) FROM jsonb_array_elements(COALESCE(NEW.data->'voucher_archive','[]'::jsonb)) r)
 THEN RAISE EXCEPTION 'RAMZON_STALE_WRITE: archived report totals cannot be removed'; END IF;
 RETURN NEW;
END; $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='public.store_state'::regclass AND tgname='ramzon_voucher_guard') THEN
  CREATE TRIGGER ramzon_voucher_guard BEFORE UPDATE ON public.store_state FOR EACH ROW EXECUTE FUNCTION public.ramzon_guard_vouchers();
 END IF;
END; $$;
"""

def prune_used_vouchers(store, now=None):
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=RETENTION_DAYS)
    keep, removed = [], []
    for voucher in store.get('vouchers', []):
        try:
            used = datetime.fromisoformat(voucher.get('used_at') or '')
            if used.tzinfo is None: used = used.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            used = None
        if voucher.get('status') in ('used', 'disabled') and used and used <= cutoff:
            removed.append((voucher, used))
        else:
            keep.append(voucher)
    if not removed: return False
    archive = store.setdefault('voucher_archive', [])
    def key(row): return (row['day'], row['label'], row['country'], row['service'])
    groups = {key(row): row for row in archive}
    for voucher, used in removed:
        # Riyadh day for consistency with admin reports; no code or customer identifier is retained.
        pair = voucher.get('used_on') or {}
        k = (used.astimezone(timezone(timedelta(hours=3))).date().isoformat(), voucher.get('label') or 'بدون اسم', pair.get('country') or '', pair.get('service') or '')
        if k not in groups:
            row = dict(zip(('day','label','country','service'),k),quantity=0,sale_sar=0.0,cost_sar=0.0,missing=0)
            archive.append(row); groups[k] = row
        row = groups[k]; row['quantity'] += 1
        sale = voucher.get('sale_price_sar')
        supplier = voucher.get('supplier_actual_usd', voucher.get('supplier_estimate_usd'))
        fee = voucher.get('gateway_fee_actual_sar', voucher.get('gateway_fee_estimate_sar'))
        if any(x is None for x in (sale,supplier,fee)):
            row['missing'] += 1
        else:
            row['sale_sar'] += float(sale)
            row['cost_sar'] += float(supplier)*float(voucher.get('exchange_rate') or 3.95)+float(fee)
    store['vouchers'] = keep
    return True
