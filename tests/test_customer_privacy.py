import json
from unittest.mock import patch
import pytest
from app.services.customer_privacy import customer_error, normalized_delivery_rate
from app.services.catalog import public_catalog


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
       count=280,available=True,cost=.42,fivesim_cost=.3,operator='secret-provider',rate=92.5)])])
    with patch('app.services.catalog.HIDE_PRICES_FROM_CUSTOMERS',True):
        result=public_catalog(raw)
    service=result['countries'][0]['services'][0]
    assert service['delivery_rate']==92.5
    assert not {'cost','fivesim_cost','operator','rate'} & service.keys()
    assert 'min_price' not in result['countries'][0]
    assert '.42' not in json.dumps(result)
    assert raw['countries'][0]['services'][0]['operator']=='secret-provider'
