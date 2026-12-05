"""Timed offer note after product cards: codes + gift programs, once per session, no AI."""
import io,json
import pytest
import public_chat,sales_gateway as gateway,dialogue,insights_report,owner_settings
import hermes_client as client
from test_gateway import configured,call

OFFERS=[{'kind':'code','code':'MER20NEW','label':'MER20NEW','benefit':'Giảm 20%','ends_on':'31/12/2026'},
        {'kind':'gift','label':'MUA 1 TẶNG 3','benefit':'Tặng kèm quà','ends_on':None}]

@pytest.fixture(autouse=True)
def fresh_settings():
    owner_settings._cache.update(values=None);yield;owner_settings._cache.update(values=None)

def admin(method,body=None,key='P'*40):
    raw=json.dumps(body).encode() if body is not None else b'';out={}
    env={'REQUEST_METHOD':method,'PATH_INFO':'/api/admin/settings','CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'HTTP_AUTHORIZATION':'Bearer '+key,'QUERY_STRING':'','wsgi.input':io.BytesIO(raw)}
    def start(status,headers):out.update(status=status)
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

def nudge_call(ids,cookie=''):
    raw=json.dumps({'nudge':True,'product_ids':ids}).encode();out={}
    env={'REQUEST_METHOD':'POST','PATH_INFO':'/api/chat','CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'HTTP_AUTHORIZATION':'Bearer '+'P'*40,'HTTP_COOKIE':cookie,'wsgi.input':io.BytesIO(raw)}
    def start(status,headers):out.update(status=status,headers=dict(headers))
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

def test_nudge_template_once_per_session_when_ai_off(configured,monkeypatch):
    owner_settings.update({'nudge_ai':False})
    monkeypatch.setattr(client,'chat',lambda *a,**k:pytest.fail('AI writing is off'))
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
    assert 'd.nudge_after' in js and 'nudge.cancel(true)' in js and "type:'merly:unread'" in js
    assert "d.type==='merly:unread'" in embed and "classList.remove('unread')" in embed and "type:'merly:opened'" in embed and "d.type==='merly:opened'" in js


AI_TEXT='Chị ơi, đôi chị vừa xem đang dùng được mã MER20NEW giảm 20% (đến 31/12/2026), chị nhập mã ở bước thanh toán nhé, kèm chương trình MUA 1 TẶNG 3 có quà tặng. Chị bấm "Thêm vào giỏ" để giữ size ạ.'

def test_ai_writes_the_note_when_faithful(configured,monkeypatch):
    monkeypatch.setattr(client,'nudge_offers',lambda ids:OFFERS)
    seen={}
    def chat(message,user,cid,advise=False,**k):
        seen.update(message=message,advise=advise)
        return {'reply':AI_TEXT,'conversation_id':'resp_n','_usage':{'input_tokens':3000,'output_tokens':80,'calls':1,'missing':0}}
    monkeypatch.setattr(client,'chat',chat)
    body=nudge_call([1])['body']
    assert body['reply']==AI_TEXT and seen['advise'] is True
    assert '- Mã MER20NEW: Giảm 20%, hạn đến 31/12/2026' in seen['message'] and 'không thêm ưu đãi nào khác' in seen['message']
    t,f,e=insights_report.load(7)
    assert insights_report.summarize(t,f,5,e)['ai_cost']['ai_turns']==1

@pytest.mark.parametrize('bad',['Chị ơi, đang có mã giảm 20% ạ, chị bấm Thêm vào giỏ nhé để giữ size.',  # code missing
    'Chị ơi, mã MER20NEW giảm 25% cho chị ạ, kèm quà, bấm Thêm vào giỏ nhé.',                            # number changed
    'Chị ơi mã MER20NEW giảm 20% đến 31/12/2026 tại https://merlyshoes.com nhé.',                       # link
    'Chị ơi, mã MER20NEW giảm 20% đến 31/12/2026, thêm giảm 30% cho đơn 2 đôi, bấm Thêm vào giỏ nhé.'])   # invented figure
def test_unfaithful_ai_wording_falls_back_to_template(configured,monkeypatch,bad):
    monkeypatch.setattr(client,'nudge_offers',lambda ids:OFFERS)
    monkeypatch.setattr(client,'chat',lambda *a,**k:{'reply':bad,'conversation_id':'r'})
    assert nudge_call([1])['body']['reply']==gateway.nudge_text(OFFERS)

def test_ai_failure_falls_back_to_template(configured,monkeypatch):
    monkeypatch.setattr(client,'nudge_offers',lambda ids:OFFERS)
    def fail(*a,**k):raise client.HermesError('hermes_timeout')
    monkeypatch.setattr(client,'chat',fail)
    assert nudge_call([1])['body']['reply']==gateway.nudge_text(OFFERS)

def test_owner_settings_api_and_effects(configured,monkeypatch):
    d=admin('GET')['body']
    assert d['settings']==owner_settings.DEFAULTS and d['limits']=={'nudge_after_seconds':[5,60]}
    assert admin('GET',key='x'*40)['status'].startswith('401')
    for bad in ({'nudge_after_seconds':3},{'nudge_after_seconds':'10'},{'nudge_ai':1},{'other':True},{}):
        assert admin('POST',bad)['status'].startswith('400')
    assert admin('POST',{'nudge_codes':False,'nudge_after_seconds':15,'nudge_ai':False})['body']['settings']['nudge_after_seconds']==15
    monkeypatch.setattr(client,'nudge_offers',lambda ids:OFFERS)
    body=nudge_call([1])['body']
    assert 'MER20NEW' not in body['reply'] and 'MUA 1 TẶNG 3' in body['reply']
    admin('POST',{'nudge_enabled':False})
    assert nudge_call([1])['body']=={'nudge':False}

def test_chat_answer_with_cards_carries_wait_time(configured,monkeypatch):
    from test_insights import discovery
    monkeypatch.setattr(client,'chat',lambda *a,**k:{'reply':'Còn hàng ạ.','conversation_id':'r1','stock_options':discovery(2)})
    assert call('giày đen size 38')['body']['nudge_after']==10
    owner_settings.update({'nudge_after_seconds':20})
    assert call('giày đen size 38')['body']['nudge_after']==20
    owner_settings.update({'nudge_enabled':False})
    assert 'nudge_after' not in call('giày đen size 38')['body']
    monkeypatch.setattr(client,'chat',lambda *a,**k:{'reply':'Dạ shop ở 2 chi nhánh ạ.','conversation_id':'r2'})
    owner_settings.update({'nudge_enabled':True})
    assert 'nudge_after' not in call('địa chỉ shop')['body']
