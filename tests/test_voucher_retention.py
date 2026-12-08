from copy import deepcopy
from datetime import datetime, timedelta, timezone
from voucher_retention import prune_used_vouchers

NOW=datetime(2026,12,8,12,tzinfo=timezone.utc)
def voucher(status='used',age=46,code='PRIVATE-TEST'):
 return dict(code=code,status=status,used_at=(NOW-timedelta(days=age)).isoformat(),label='Product',value=5,sale_price_sar=5,supplier_actual_usd=.16,gateway_fee_estimate_sar=1.2075,exchange_rate=3.95,used_on={'country':'england','service':'whatsapp'})

def test_45_day_boundary_and_new_codes_kept_indefinitely():
 rows=[voucher(age=45),voucher(age=44,code='RECENT'),voucher('unused',999,'NEW'),voucher('reserved',99,'RESERVED'),voucher('retry',99,'RETRY')]
 store={'vouchers':deepcopy(rows)}
 assert prune_used_vouchers(store,NOW)
 assert [v['code'] for v in store['vouchers']]==['RECENT','NEW','RESERVED','RETRY']
 assert store['voucher_archive'][0]['quantity']==1
 assert 'PRIVATE-TEST' not in str(store)
 assert abs(store['voucher_archive'][0]['cost_sar']-1.8395)<1e-8
 assert not prune_used_vouchers(store,NOW)

def test_missing_or_invalid_use_time_never_deletes():
 rows=[voucher(),voucher(),voucher()]
 for v,t in zip(rows,[None,'invalid','']):v['used_at']=t
 store={'vouchers':deepcopy(rows)}
 assert not prune_used_vouchers(store,NOW)
 assert store['vouchers']==rows

def test_groups_and_preserves_historical_report_totals():
 store={'vouchers':[voucher(code='A'),voucher(code='B')]}
 prune_used_vouchers(store,NOW)
 assert len(store['voucher_archive'])==1
 assert store['voucher_archive'][0]['quantity']==2
 assert store['voucher_archive'][0]['sale_sar']==10
 assert store['vouchers']==[]

def test_unknown_financial_data_not_fabricated_and_naive_time_supported():
 v=voucher();v.pop('sale_price_sar');v['used_at']='2026-01-01T00:00:00'
 store={'vouchers':[v]}
 prune_used_vouchers(store,NOW)
 assert store['voucher_archive'][0]['missing']==1
