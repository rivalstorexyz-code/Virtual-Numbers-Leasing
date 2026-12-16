import json
from unittest.mock import patch
import pytest
from app.services.customer_privacy import customer_error, normalized_delivery_rate
from app.services.catalog import public_catalog
from app.services.sim5 import select_best_operator, calculate_sale_price


@pytest.mark.parametrize('detail',[
    'الكود غير كافٍ. المطلوب: $0.42، المتاح: $0.23',
    '5SIM not enough balance', 'خطأ من https://5sim.net/v1/user/check',
    'SIM5_API_KEY missing', 'رصيدك غير كافٍ 2.50 USD',
])
def test_customer_errors_hide_supplier_and_money(detail):
    safe=customer_error(detail)
    assert safe!=detail
    assert not any(x in safe.lower() for x in ['5sim','sim5','$','0.42','0.23','usd','https://'])


def test_arabic_sms_message_not_confused_with_currency_abbreviation():
    message='تعذّر إرسال رسالة التحقق حاليًا'
    assert customer_error(message)==message
    assert customer_error('السعر 2 ر.س')!='السعر 2 ر.س'


@pytest.mark.parametrize('value, expected',[(99.99,99.99),(0,0),('85.5',85.5),
    (None,None),('',None),('nan',None),('inf',None),(-1,None),(101,None),(True,None)])
def test_rate_validation_preserves_zero_and_never_invents_a_percentage(value,expected):
    assert normalized_delivery_rate(value)==expected


def test_catalog_keeps_delivery_rate_but_no_upstream_operational_fields():
    raw=dict(ok=True,fetched_at='2026-12-10T00:00:00Z',countries=[dict(slug='brazil',code='BR',
       name='Brazil',min_price=.42,services=[dict(id='blizzard',name='blizzard',icon='icon',
       count=280,available=True,cost=.42,fivesim_cost=.3,operator='Vodafone',rate=92.5)])])
    with patch('app.services.catalog.HIDE_PRICES_FROM_CUSTOMERS',True):
        result=public_catalog(raw)
    service=result['countries'][0]['services'][0]
    assert service['delivery_rate']==92.5
    assert not {'cost','fivesim_cost','rate'} & service.keys()
    assert service['operator'] == 'Vodafone'
    assert 'min_price' not in result['countries'][0]
    assert '.42' not in json.dumps(result)
    assert raw['countries'][0]['services'][0]['operator']=='Vodafone'

def test_catalog_never_shows_supplier_as_operator():
    raw=dict(ok=True,fetched_at='now', countries=[dict(slug='england', code='GB',
        name='England', services=[dict(id='whatsapp', name='WhatsApp',
        icon='icon', count=1, available=True, cost=.5,
        fivesim_cost=.3, operator='5sim-virtual51', rate=80)])])
    with patch('app.services.catalog.HIDE_PRICES_FROM_CUSTOMERS', True):
        service = public_catalog(raw)['countries'][0]['services'][0]
    assert service['delivery_rate'] == 80
    assert 'operator' not in service
    assert 'cost' not in service


def test_best_rate_wins_even_when_more_expensive():
    best = select_best_operator({
        'cheap': {'cost': .20, 'count': 9, 'rate': 0},
        'expensive': {'cost': 1.50, 'count': 1, 'rate': 97.5},
        'other': {'cost': .45, 'count': 10, 'rate': 75},
    })
    assert best['operator'] == 'expensive'
    assert best['rate'] == 97.5
    assert best['fivesim_cost'] == 1.50
    assert best['cost'] == calculate_sale_price(1.50)


def test_zero_rate_beats_unknown_and_unavailable_offer_is_ignored():
    best = select_best_operator({
        'unknown': {'cost': .20, 'count': 2, 'rate': None},
        'zero': {'cost': .30, 'count': 2, 'rate': 0},
        'unavailable': {'cost': .10, 'count': 0, 'rate': 99},
    })
    assert best['operator'] == 'zero'
    assert best['rate'] == 0


def test_ignored_any_selector_and_tie_breaker():
    best = select_best_operator({
        'any': {'cost': .10, 'count': 50, 'rate': 100},
        'carrier1': {'cost': .55, 'count': 3, 'rate': 90},
        'carrier2': {'cost': .32, 'count': 4, 'rate': 90},
    })
    assert best['operator'] == 'carrier2'


def test_all_rates_missing_falls_back_to_cheapest_and_display_unknown():
    best = select_best_operator({
        'carrier1': {'cost': .6, 'count': 7, 'rate': None},
        'carrier2': {'cost': .2, 'count': 5, 'rate': 'nan'},
    })
    assert best['operator'] == 'carrier2'
    assert best['rate'] is None


def test_invalid_prices_and_no_stock_never_win():
    best = select_best_operator({
        'nan-price': {'cost': float('nan'), 'count': 50, 'rate': 100},
        'zero-stock': {'cost': .1, 'count': 0, 'rate': 100},
        'valid': {'cost': .4, 'count': 4, 'rate': 1},
    })
    assert best['operator'] == 'valid'
    assert select_best_operator({'none': {'cost': .1, 'count': 0, 'rate': 100}}) is None
