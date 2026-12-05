"""Timed offer note after product cards: codes + gift programs, once per session, no AI."""
import io,json
import pytest
import public_chat,sales_gateway as gateway,dialogue,insights_report
import hermes_client as client
from test_gateway import configured,call

OFFERS=[{'kind':'code','code':'MER20NEW','label':'MER20NEW','benefit':'Giảm 20%','ends_on':'31/12/2026'},
        {'kind':'gift','label':'MUA 1 TẶNG 3','benefit':'Tặng kèm quà','ends_on':None}]

def nudge_call(ids,cookie=''):
    raw=json.dumps({'nudge':True,'product_ids':ids}).encode();out={}
    env={'REQUEST_METHOD':'POST','PATH_INFO':'/api/chat','CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'HTTP_AUTHORIZATION':'Bearer '+'P'*40,'HTTP_COOKIE':cookie,'wsgi.input':io.BytesIO(raw)}
    def start(status,headers):out.update(status=status,headers=dict(headers))
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

def test_nudge_text_once_per_session_without_ai(configured,monkeypatch):
    monkeypatch.setattr(client,'chat',lambda *a,**k:pytest.fail('nudge must not call the AI'))
    asked=[]
    monkeypatch.setattr(client,'nudge_offers',lambda ids:(asked.append(ids),OFFERS)[1])
    a=nudge_call([5,3,5]);cookie=a['headers']['Set-Cookie'].split(';')[0]
    body=a['body']
    assert a['status'].startswith('200') and body['nudge'] is True and asked==[[3,5]]
    assert 'Mã MER20NEW: Giảm 20% (đến 31/12/2026), nhập mã ở bước thanh toán.' in body['reply']
    assert 'MUA 1 TẶNG 3: tặng kèm quà.' in body['reply'] and 'Thêm vào giỏ' in body['reply']
    assert nudge_call([3],cookie)['status'].startswith('409')
    t,f,e=insights_report.load(7)
    assert insights_report.summarize(t,f,5,e)['nudge_turns']==1 and insights_report.summarize(t,f,5,e)['turns']==0

def test_no_offers_does_not_use_up_the_nudge(configured,monkeypatch):
    monkeypatch.setattr(client,'nudge_offers',lambda ids:[])
    a=nudge_call([1]);cookie=a['headers']['Set-Cookie'].split(';')[0]
    assert a['body']=={'nudge':False}
    monkeypatch.setattr(client,'nudge_offers',lambda ids:OFFERS[:1])
    assert nudge_call([2],cookie)['body']['nudge'] is True

@pytest.mark.parametrize('body',[{'nudge':True},{'nudge':True,'product_ids':[]},{'nudge':True,'product_ids':['1']},{'nudge':False,'product_ids':[1]},
    {'nudge':True,'product_ids':list(range(1,14))},{'nudge':True,'product_ids':[True]},{'nudge':True,'product_ids':[1],'message':'x'}])
def test_nudge_request_shape(configured,body):
    raw=json.dumps(body).encode();out={}
    env={'REQUEST_METHOD':'POST','PATH_INFO':'/api/chat','CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'HTTP_AUTHORIZATION':'Bearer '+'P'*40,'wsgi.input':io.BytesIO(raw)}
    def start(status,headers):out.update(status=status)
    b''.join(gateway.application(env,start))
    assert out['status'].startswith('400')

def test_offer_validation_from_probe(configured,monkeypatch):
    raw=json.dumps({'offers':[OFFERS[0],{**OFFERS[0],'code':'BAD CODE<script>'},{'kind':'program','label':'X','benefit':'Giảm 30%'},OFFERS[1],{'kind':'gift','label':'<b>','benefit':'Tặng kèm quà'}]}).encode()
    class R(io.BytesIO):
        def __enter__(self):return self
        def __exit__(self,*a):return False
    class O:
        def open(self,req,timeout):
            assert req.full_url=='http://hermes-sales:8644/nudge' and json.loads(req.data)=={'product_ids':[7]};return R(raw)
    monkeypatch.setattr(client.urllib.request,'build_opener',lambda *a:O())
    out=client.nudge_offers([7])
    assert [o.get('code',o['label']) for o in out]==['MER20NEW']  # only the first 3 are read; bad code and plain program dropped

def test_public_endpoint_forwards_nudge():
    import inspect
    src=inspect.getsource(public_chat)
    assert "{'nudge':True,'product_ids':data['product_ids']}" in src

def test_page_and_embed_wiring():
    from pathlib import Path
    root=Path(gateway.__file__).with_name('public-web')
    js=(root/'public.js').read_text();embed=(root/'embed.js').read_text()
    assert 'NUDGE_AFTER=10000' in js and 'nudge.cancel(true)' in js and "type:'merly:unread'" in js
    assert "d.type==='merly:unread'" in embed and "classList.remove('unread')" in embed and "type:'merly:opened'" in embed and "d.type==='merly:opened'" in js
