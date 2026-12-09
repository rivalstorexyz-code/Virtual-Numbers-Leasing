"""No network or database: supplier replies are explicit asynchronous mocks."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from voucher_lifecycle import is_expired, reconcile_expired, release_cancelled
from voucher_retention import prune_used_vouchers


def state():
    now = datetime.now(timezone.utc)
    voucher = dict(id=1, code='OFFLINE-ONLY', value=6, status='reserved', attempts=3,
                   reserved_order_id=1, used_on={'country': 'usa', 'service': 'whatsapp'})
    order = dict(id=1, sim5_id=100, customer_id=1, phone='+10000000000',
                 paid_by_voucher=voucher['code'], status='PENDING', price=6,
                 fivesim_cost=5, profit=1, country_slug='usa', service_id='whatsapp',
                 created_at=(now-timedelta(minutes=16)).isoformat(),
                 expires=(now-timedelta(minutes=1)).isoformat())
    store = dict(vouchers=[voucher], orders=[order], sms=[], transactions=[],
                 customers=[dict(id=1, balance=0)], numbers=[dict(id=1, sim5_id=100, status='active')],
                 owner_wallet=dict(total_profit=1, reserved_for_5sim=5))
    return store, voucher, order


def run(store, provider, code='OFFLINE-ONLY'):
    return asyncio.run(reconcile_expired(store, provider, code))


def test_expired_deadline_cancels_before_30_minutes_and_preserves_attempts():
    store, v, o = state()
    provider = AsyncMock(side_effect=[dict(id=100, status='PENDING', sms=[]),
                                     dict(id=100, status='CANCELED', sms=[])])
    assert run(store, provider)
    assert [c.args[0] for c in provider.call_args_list] == ['/user/check/100','/user/cancel/100']
    assert v['status'] == 'retry' and v['attempts'] == 3 and v['reserved_order_id'] is None
    assert v['status_events'][-1]['pair'] == {'country':'usa','service':'whatsapp'}
    assert store['owner_wallet'] == dict(total_profit=0, reserved_for_5sim=0)
    assert store['customers'][0]['balance'] == 0
    assert store['numbers'][0]['status'] == 'cancelled'
    assert not run(store, provider)  # Reloads cannot double refund or append attempts.
    assert provider.call_count == 2


@pytest.mark.parametrize('response', [dict(status='PENDING'), dict(status='FINISHED'),
                                     dict(status='TIMEOUT'), None, 'cancelled',
                                     dict(id=999,status='CANCELED'),
                                     RuntimeError('offline supplier')])
def test_unconfirmed_cancellation_never_releases(response):
    store, v, o = state()
    provider = AsyncMock(side_effect=[dict(status='PENDING'),response])
    run(store, provider)
    assert v['status']=='reserved' and v['reserved_order_id']==1
    assert store['owner_wallet']['reserved_for_5sim']==5


@pytest.mark.parametrize('during_cancel', [False, True])
def test_late_sms_wins_over_timeout_or_cancellation(during_cancel):
    store, v, o = state()
    sms=dict(id=7,code='123456',text='offline test',created_at='2026-12-09T00:00:00Z')
    reply=dict(id=100,status='CANCELED',sms=[sms])
    provider=AsyncMock(side_effect=[dict(status='PENDING'),reply] if during_cancel else [reply])
    assert run(store, provider)
    assert v['status']=='used' and v['used_at'] and v['attempts']==3
    assert len(store['sms'])==1
    assert provider.call_count==(2 if during_cancel else 1)
    assert not release_cancelled(store,o)


def test_current_reservation_and_unrelated_code_make_no_calls():
    store,v,o=state();o['expires']=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat()
    provider=AsyncMock()
    assert not run(store,provider)
    o['expires']='2000-01-01T00:00:00Z'
    assert not run(store,provider,'ANOTHER-CODE')
    provider.assert_not_called()


def test_confirmed_already_cancelled_order_released_without_recancelling():
    store,v,o=state();provider=AsyncMock(return_value=dict(status='CANCELED',sms=[]))
    assert run(store,provider) and v['status']=='retry'
    assert provider.call_count==1


def test_supplier_extended_deadline_prevents_early_cancellation():
    store,v,o=state()
    provider=AsyncMock(return_value=dict(status='PENDING',expires=(datetime.now(timezone.utc)+timedelta(minutes=3)).isoformat()))
    assert run(store,provider) and v['status']=='reserved'
    assert provider.call_count==1 and not is_expired(o)


def test_missing_provider_deadline_uses_legacy_deadline():
    store,v,o=state();o['expires']=None
    assert not is_expired(o)
    o['created_at']='2000-01-01T00:00:00Z'
    assert is_expired(o)


def test_refresh_while_waiting_does_not_lose_reconciliation():
    store,v,o=state()
    async def provider(path, **kwargs):
        replacement=deepcopy(store)
        store.clear();store.update(replacement)
        return dict(status='CANCELED',sms=[])
    assert run(store,provider)
    assert store['vouchers'][0]['status']=='retry'
    assert store['orders'][0]['voucher_release_settled']


def test_concurrent_completed_reservation_cannot_be_released_by_old_reply():
    store,v,o=state()
    async def provider(path, **kwargs):
        v['status']='used';v['used_at']=datetime.now(timezone.utc).isoformat()
        v['reserved_order_id']=None
        return dict(status='CANCELED',sms=[])
    assert not run(store,provider)
    assert v['status']=='used' and store['owner_wallet']['reserved_for_5sim']==5


def test_disable_preserves_used_history_and_retention_but_not_attempt_deletion():
    store,v,o=state()
    v.update(status='disabled',used_at=(datetime.now(timezone.utc)-timedelta(days=46)).isoformat(),
             sale_price_sar=10,supplier_actual_usd=5,gateway_fee_estimate_sar=1)
    attempted=deepcopy(v);attempted.update(code='ATTEMPT',status='retry',used_at=None)
    store['vouchers'].append(attempted)
    assert prune_used_vouchers(store)
    assert store['vouchers']==[attempted]
    assert store['voucher_archive'][0]['quantity']==1
    assert store['voucher_archive'][0]['sale_sar']==10
