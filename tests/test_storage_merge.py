from copy import deepcopy
import pytest
from storage_merge import merge_store, StorageConflict

def test_stale_customer_save_preserves_new_admin_codes():
    base={'vouchers':[], 'customers':{}, 'owner_wallet':{'balance':0}}
    admin=deepcopy(base);admin['vouchers']=[{'code':'TEST-1','status':'unused'}]
    customer=deepcopy(base);customer['customers']['1']={'balance':0}
    merged=merge_store(base,customer,admin)
    assert merged['vouchers']==admin['vouchers']
    assert '1' in merged['customers']

def test_independent_code_updates_are_preserved():
    base={'vouchers':[{'code':'A','status':'unused'},{'code':'B','status':'unused'}]}
    left=deepcopy(base);right=deepcopy(base)
    left['vouchers'][0]['status']='reserved';right['vouchers'][1]['status']='used'
    assert {v['code']:v['status'] for v in merge_store(base,left,right)['vouchers']}=={'A':'reserved','B':'used'}

def test_same_code_conflict_is_rejected():
    with pytest.raises(StorageConflict):
        merge_store({'status':'unused'},{'status':'reserved'},{'status':'used'})

def test_stale_noop_and_unrelated_wallet_change_do_not_delete_codes():
    base={'vouchers':[], 'wallet':[]}
    local={'vouchers':[], 'wallet':[{'at':'today','balance':5}]}
    latest={'vouchers':[{'code':'A','status':'unused'}], 'wallet':[]}
    assert merge_store(base,local,latest)['vouchers']==latest['vouchers']
    assert merge_store(base,base,latest)==latest
def test_transactional_save_preserves_remote_and_propagates_failure(monkeypatch):
    import importlib.util, json, sys, types
    from contextlib import nullcontext
    from pathlib import Path
    state={'data':{'vouchers':[], 'customers':{}}, 'fail':False}
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def execute(self,sql,args=None):
            if sql.lstrip().startswith('INSERT INTO store_state'):
                if state['fail']: raise RuntimeError('write failed')
                state['data']=json.loads(args[1])
        def fetchone(self): return {'data':deepcopy(state['data'])}
    class Conn:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def cursor(self,**kwargs): return Cursor()
        def transaction(self): return nullcontext()
    class Pool:
        def __init__(self,**kwargs): pass
        def connection(self): return Conn()
    monkeypatch.setenv('DATABASE_URL','postgresql://offline-test')
    monkeypatch.setitem(sys.modules,'psycopg',types.ModuleType('psycopg'))
    rows=types.ModuleType('psycopg.rows');rows.dict_row=object()
    pool=types.ModuleType('psycopg_pool');pool.ConnectionPool=Pool
    monkeypatch.setitem(sys.modules,'psycopg.rows',rows)
    monkeypatch.setitem(sys.modules,'psycopg_pool',pool)
    spec=importlib.util.spec_from_file_location('offline_shared_storage',Path(__file__).resolve().parents[1]/'shared_storage.py')
    storage=importlib.util.module_from_spec(spec);spec.loader.exec_module(storage)
    local=storage.load_store()
    state['data']['vouchers'].append({'code':'REMOTE','status':'unused'})
    local['customers'][1]={'id':1}
    storage.save_now(local)
    assert state['data']['vouchers'][0]['code']=='REMOTE'
    assert '1' in state['data']['customers']
    state['fail']=True
    local['customers'][2]={'id':2}
    with pytest.raises(RuntimeError,match='write failed'): storage.save_now(local)


    state['fail']=False
    state['data']['vouchers'].extend([
        {'code':'OLD-USED','status':'used','used_at':'2000-01-01T00:00:00+00:00'},
        {'code':'OLD-NEW','status':'unused','created_at':'2000-01-01T00:00:00+00:00'},
    ])
    loaded=storage.load_store()
    assert {v['code'] for v in loaded['vouchers']} == {'REMOTE','OLD-NEW'}
    assert state['data']['voucher_archive'][0]['quantity']==1
