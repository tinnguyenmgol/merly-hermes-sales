"""The chat widget must never block the shop's own cart/checkout on phones."""
import io,json,urllib.error
from pathlib import Path
import pytest
import vendor.haravan_client as hc
from catalog_facets import color_matches

EMBED=(Path(__file__).resolve().parents[1]/'public-web'/'embed.js').read_text()

def test_closed_launcher_sits_below_shop_popups():
    assert 'z-index:var(--merly-z,999)' in EMBED and "open?'2147483000':'999'" in EMBED

def test_teaser_skipped_with_cart_items_hidden_on_buy_clicks_and_times_out():
    assert "fetch('/cart.js'" in EMBED and 'cartHasItems()' in EMBED
    assert 'thêm vào giỏ|mua ngay|thanh toán' in EMBED and 'TEASER_SHOW=12000' in EMBED
    assert "host.style.visibility=covered?'hidden':''" in EMBED

def test_skin_color_means_nude_tones_not_leather():
    assert color_matches('màu da','Nude') and color_matches('màu da','Màu Da') and color_matches('màu da','Be')
    assert not color_matches('màu da','Đen Da Bóng')

class Resp(io.BytesIO):
    def __enter__(self):return self
    def __exit__(self,*a):return False

def test_rate_limited_read_retried_once(monkeypatch):
    calls=[]
    class Opener:
        def open(self,req,timeout):
            calls.append(req.full_url)
            if len(calls)==1:raise urllib.error.HTTPError(req.full_url,429,'slow down',{},None)
            return Resp(json.dumps({'products':[]}).encode())
    monkeypatch.setenv('HARAVAN_ACCESS_TOKEN','t'*20)
    monkeypatch.setattr(hc.urllib.request,'build_opener',lambda *a:Opener())
    monkeypatch.setattr(hc.time,'sleep',lambda s:None)
    assert hc.get('products',{'limit':1})=={'products':[]} and len(calls)==2

def test_rate_limit_not_retried_past_the_turn_budget(monkeypatch):
    calls=[]
    class Opener:
        def open(self,req,timeout):
            calls.append(1);raise urllib.error.HTTPError(req.full_url,429,'slow down',{},None)
    monkeypatch.setenv('HARAVAN_ACCESS_TOKEN','t'*20)
    monkeypatch.setattr(hc.urllib.request,'build_opener',lambda *a:Opener())
    monkeypatch.setattr(hc.time,'sleep',lambda s:pytest.fail('no time left to wait'))
    with hc.request_deadline(hc.time.monotonic()+1.5):
        with pytest.raises(hc.HaravanError,match='haravan_http_429'):hc.get('products',{'limit':1})
    assert len(calls)==1
