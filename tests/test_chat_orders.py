"""Orders after a chat: cart attribute -> Haravan order -> /admin. Synthetic data only."""
import io,json,re
from pathlib import Path
import pytest
import chat_orders,stock_probe,public_chat,sales_gateway as gateway,insights,state
import hermes_client as client
from test_gateway import configured
from test_stock_probe import http_probe,fetch
from test_stock_options import source

REF='0123456789abcdef'
def order(i,ref=None,cart=False,total='349000.0',source='web',cancelled=None,**extra):
    attrs=[{'name':'merly_partner_code','value':'12334245'}]
    if ref:attrs.append({'name':'merly_chat','value':ref})
    if cart:attrs.append({'name':'merly_chat_cart','value':'1'})
    return {'id':i,'name':'#%d'%i,'created_at':'2026-12-1%dT10:00:00+07:00'%(i%10),'total_price':total,'source_name':source,'cancelled_at':cancelled,'financial_status':'paid','note_attributes':attrs,
            'customer':{'phone':'0900000000','email':'a@b.c'},'billing_address':{'address1':'x'},**extra}

def test_summary_counts_chat_orders_without_personal_data():
    rows=[order(1,REF,cart=True),order(2,REF),order(3),order(4,source='pos'),order(5,REF,cancelled='2026-12-11'),order(6,'not-a-key'),order(1,REF,cart=True)]
    s=chat_orders.summarize(rows,7)
    assert (s['orders_total'],s['web_orders'],s['chat_orders'],s['chat_revenue'],s['added_in_chat'],s['cancelled'])==(6,5,2,698000,1,1)
    assert [o['name'] for o in s['orders']][-1]=='#1' and all(o['session']==REF for o in s['orders'])
    flat=json.dumps(s)
    for secret in ('0900000000','a@b.c','address1','12334245','customer'):assert secret not in flat

def test_recent_pages_and_caches():
    calls=[]
    def fetch_(params):
        calls.append(params);page=params['page']
        return [order(page*100+k,REF if k==0 else None) for k in range(50 if page<3 else 7)]
    s=chat_orders.recent(7,now=1796900000,fetch=fetch_,pause=0)
    assert len(calls)==3 and s['orders_total']==107 and s['chat_orders']==3 and not s['truncated']
    assert calls[0]['status']=='any' and calls[0]['limit']==50 and 'note_attributes' in calls[0]['fields']
    assert calls[0]['created_at_min'].startswith('2026-12-') and calls[0]['created_at_min'].endswith('T00:00:00+07:00')
    chat_orders.recent(7,now=1796900100,fetch=lambda p:pytest.fail('cached'),pause=0)
    with pytest.raises(chat_orders.OrdersError):chat_orders.recent(31,fetch=fetch_)

def test_probe_endpoint_validates(http_probe,monkeypatch):
    url=http_probe.replace('/stock','/chat-orders')
    monkeypatch.setattr(chat_orders,'enabled',lambda:True)
    monkeypatch.setattr(chat_orders,'recent',lambda days:{'days':days,'chat_orders':1})
    assert fetch(url,{'days':7})==(200,{'enabled':True,'days':7,'chat_orders':1})
    for bad in ({'days':0},{'days':31},{'days':'7'},{'days':7,'x':1},{}):assert fetch(url,bad)[0]==400
    assert fetch(url,{'days':7},'wrong')[0]==401
    monkeypatch.setattr(chat_orders,'enabled',lambda:False)
    assert fetch(url,{'days':7})==(200,{'enabled':False})

def admin(path,key='P'*40):
    out={};env={'REQUEST_METHOD':'GET','PATH_INFO':path.split('?')[0],'QUERY_STRING':path.partition('?')[2],'HTTP_AUTHORIZATION':'Bearer '+key,'wsgi.input':io.BytesIO(b'')}
    def start(status,headers):out.update(status=status)
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

def test_gateway_orders_api(configured,monkeypatch):
    monkeypatch.setattr(client,'chat_orders',lambda days:{'enabled':True,'days':days,'chat_orders':2})
    assert admin('/api/admin/orders?days=30')['body']['days']==30
    for bad in ('0','31','x'):assert admin('/api/admin/orders?days='+bad)['status'].startswith('400')
    assert admin('/api/admin/orders?days=7',key='x'*40)['status'].startswith('401')
    def down(days):raise client.HermesError('stock_probe_unavailable')
    monkeypatch.setattr(client,'chat_orders',down)
    assert admin('/api/admin/orders?days=7')['body']=={'error':'orders_unavailable'}

def test_public_session_ref_matches_admin_session(configured,monkeypatch):
    monkeypatch.setenv('MERLY_PUBLIC_CHAT_ENABLED','1')
    out={};env={'PATH_INFO':'/api/public/session','REQUEST_METHOD':'GET','HTTP_COOKIE':'','wsgi.input':io.BytesIO(b'')}
    def start(status,headers):out.update(status=status,headers=dict(headers))
    d=json.loads(b''.join(gateway.application(env,start)))
    token=out['headers']['Set-Cookie'].split(';')[0].split('=',1)[1]
    assert re.fullmatch(r'[0-9a-f]{16}',d['ref'])
    assert d['ref']==insights._session(state.identity('merly_hermes_pilot='+token)[1])

def test_widget_marks_cart_and_keeps_other_attributes():
    web=Path(__file__).resolve().parent.parent/'public-web'
    embed=(web/'embed.js').read_text();page=(web/'public.js').read_text()
    assert "fetch('/cart.js'" in embed and "attributes[merly_chat]" in embed and "attributes[merly_chat_cart]" in embed
    assert embed.index("Object.entries(keep)")<embed.index("body.set('attributes[merly_chat]'")
    assert "markCart(true)" in embed and "d.type==='merly:chat'" in embed and "/^[0-9a-f]{16}$/" in embed
    assert "toParent({type:'merly:chat',ref:chatRef})" in page and page.count('tagCart()')==3

def test_packaged_in_sales_image():
    root=Path(__file__).resolve().parent.parent
    assert 'chat_orders.py' in (root/'Dockerfile.hermes').read_text() and '!chat_orders.py' in (root/'.dockerignore').read_text()
