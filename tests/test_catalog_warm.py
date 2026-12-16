"""Catalog stays fresh in the stock-probe process (root cause of "một phần kho")."""
import time,threading
import pytest
import merly_tools,stock_probe
cat=merly_tools.catalog

def test_probe_process_keeps_catalog_warm(monkeypatch):
    started=[]
    monkeypatch.setattr(cat,'start',lambda:started.append(True))
    class Dummy:
        def serve_forever(self):pass
    monkeypatch.setattr(stock_probe,'make_server',lambda *a,**k:Dummy())
    stock_probe.start()
    assert started==[True]

class Clock:
    """Fake monotonic clock for the catalog module only: the test never depends on the runner's uptime
    (time.monotonic() counts from boot; a GitHub runner can start the suite < 60 s after boot)."""
    def __init__(self, now): self.now = float(now)
    def monotonic(self): return self.now


@pytest.mark.parametrize('runner_uptime', [10, 45, 60, 120, 3400])
@pytest.mark.parametrize('age,since_attempt,expect', [
    (200, None, False),   # still fresh: no refresh
    (250, None, True),    # past REFRESH_AFTER, last attempt an hour ago: refresh before the 300 s window closes
    (250, 61, True),      # past REFRESH_AFTER, last attempt outside the 60 s cooldown: refresh
    (250, 60, False),     # cooldown still in force (strictly > 60 s required)
    (250, 30, False),     # cooldown still in force
])
def test_refresh_starts_before_freshness_window_closes(monkeypatch, runner_uptime, age, since_attempt, expect):
    # The real clock is moved to `runner_uptime` too, to show it no longer matters.
    monkeypatch.setattr(time, 'monotonic', lambda base=time.monotonic() - runner_uptime, real=time.monotonic: real() - base)
    clock = Clock(1_000_000)          # the catalog's own clock, far from any boot time
    monkeypatch.setattr(cat, 'time', clock)
    synced = threading.Event()
    monkeypatch.setattr(cat, 'sync', lambda: synced.set())
    monkeypatch.setattr(cat, 'UPDATED', clock.now - age)
    monkeypatch.setattr(cat, 'LOADING', False)
    monkeypatch.setattr(cat, 'ATTEMPT', clock.now - (since_attempt if since_attempt is not None else 3600))
    monkeypatch.setattr(cat, 'PRODUCTS', [])
    cat.snapshot()
    assert synced.wait(1 if expect else 0.2) is expect
    assert cat.LOADING is expect      # a refresh in flight blocks a second one
    assert cat.REFRESH_AFTER < 300


# --- One download for both processes (stock probe leads, AI tool server reads) ---
import json,os
import catalog_store

def product(pid=1,price='450000',qty=3):
    return {'id':pid,'title':'Giày mẫu 1514','handle':'m1514','status':'active','options':[],'images':[],
            'variants':[{'id':pid*10,'sku':'1514-38','title':'Đen / 38','option1':'Đen','option2':'38','price':price,'inventory_quantity':qty}]}

@pytest.fixture
def snapshot_file(tmp_path,monkeypatch):
    path=tmp_path/'catalog.json';monkeypatch.setenv('CATALOG_CACHE_PATH',str(path))
    for name,value in (('PRODUCTS',[]),('UPDATED',0),('LOADING',False),('ATTEMPT',0),('LOADED_STAMP',None),('LEADER',True)):
        monkeypatch.setattr(cat,name,value)
    return path

def test_mcp_tool_server_reads_instead_of_downloading():
    import mcp_server,inspect
    assert 'catalog.start(leader=False)' in inspect.getsource(mcp_server.main)

def test_snapshot_keeps_price_and_stock_hint_for_the_reading_process(snapshot_file):
    catalog_store.save([product()])
    rows,age=catalog_store.load()
    assert rows[0]['variants'][0]['price']=='450000' and rows[0]['variants'][0]['inventory_quantity']==3 and age<5

def test_follower_never_downloads_while_the_file_is_fresh(snapshot_file,monkeypatch):
    monkeypatch.setattr(cat,'LEADER',False)
    monkeypatch.setattr(cat,'sync',lambda:pytest.fail('follower must not download'))
    catalog_store.save([product()]);cat.restore()
    monkeypatch.setattr(cat,'UPDATED',time.monotonic()-(cat.REFRESH_AFTER+60))  # past the leader's refresh age
    assert cat.snapshot()[0]['id']==1

def test_follower_downloads_itself_when_the_leader_stops(snapshot_file,monkeypatch):
    synced=threading.Event()
    monkeypatch.setattr(cat,'LEADER',False);monkeypatch.setattr(cat,'sync',synced.set)
    monkeypatch.setattr(cat,'UPDATED',time.monotonic()-(cat.FOLLOWER_FALLBACK+1));monkeypatch.setattr(cat,'ATTEMPT',time.monotonic()-3600)
    cat.snapshot();assert synced.wait(1)

def test_unchanged_file_is_not_read_again_but_a_new_one_is(snapshot_file,monkeypatch):
    reads=[];real=catalog_store.load
    monkeypatch.setattr(catalog_store,'load',lambda:reads.append(1) or real())
    catalog_store.save([product(price='450000')])
    cat.restore();cat.restore();cat.restore()
    assert len(reads)==1
    time.sleep(0.01);catalog_store.save([product(price='399000')]);os.utime(snapshot_file,ns=(time.time_ns(),time.time_ns()+1))
    cat.restore()
    assert len(reads)==2 and cat.PRODUCTS[0]['variants'][0]['price']=='399000'

def test_leader_does_not_read_back_its_own_download(snapshot_file,monkeypatch):
    import haravan_client
    monkeypatch.setattr(haravan_client,'get',lambda resource,params:{'products':[product()] if params['page']==1 else []})
    monkeypatch.setattr(catalog_store,'load',lambda:pytest.fail('own file must not be re-read'))
    cat.sync()
    assert cat.PRODUCTS[0]['id']==1 and cat.ERROR is None and json.loads(snapshot_file.read_text())['products'][0]['id']==1
    cat.restore()
