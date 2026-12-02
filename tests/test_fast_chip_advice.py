"""Size chip: cards first via the Haravan shortcut, then one AI advice turn."""
import io,json,pytest
import hermes_client as client,sales_gateway as gateway,dialogue,insights,insights_report
from agent_answer import strip_product_links
from test_gateway import configured,call

ROW={'product_id':7,'variant_id':71,'title':'Giày 1676','color':'Đen Pearl','size':'38','price_vnd':495000,'available':True,'known_available':3,'inventory_complete':True,'locations':[],'product_url':'https://merlyshoes.com/products/giay-1676'}

def advise_call(cookie):
    raw=json.dumps({'advise':True}).encode();out={}
    env={'REQUEST_METHOD':'POST','PATH_INFO':'/api/chat','CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'HTTP_AUTHORIZATION':'Bearer '+'P'*40,'HTTP_COOKIE':cookie,'wsgi.input':io.BytesIO(raw)}
    def start(status,headers):out.update(status=status,headers=dict(headers))
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

def probe_with(rows):
    return lambda scope:{'reply':'Em kiểm tra rồi ạ.','model_called':False,'engine':'haravan-readonly','answer_mode':'direct_stock',
        'stock_options':{'mode':'all_options','model_code':scope['model_code'],'size':scope['size'],'complete':True,'operation_status':'complete','issues':[],'variants':rows}}

@pytest.fixture
def insights_on(configured,tmp_path,monkeypatch):
    monkeypatch.setenv('MERLY_INSIGHTS_ENABLED','1')

def test_chip_is_fast_then_one_advice_turn(insights_on,monkeypatch):
    seen=[]
    def chat(message,user,cid,advise=False):
        seen.append((message,advise))
        return {'reply':'Đen Pearl dễ phối đồ công sở. Khách mới tạo tài khoản được giảm 5%. Chị bấm "Thêm vào giỏ" nhé.','conversation_id':'resp_a',
                'stock_options':{'mode':'all_options','variants':[ROW]},'_policy_topics':['new_customer']}
    monkeypatch.setattr(client,'chat',chat);monkeypatch.setattr(client,'probe_stock',probe_with([ROW]))
    first=call('mã 1676 size 38 còn màu gì',extra={'fast':True})
    assert first['status'].startswith('200') and first['body']['advice_available'] is True and seen==[]
    assert first['body']['stock_options']['variants'][0]['variant_id']==71
    cookie=first['headers']['Set-Cookie'].split(';')[0]
    second=advise_call(cookie)
    assert second['status'].startswith('200') and second['body']['advice'] is True
    assert 'stock_options' not in second['body'] and 'Thêm vào giỏ' in second['body']['reply']
    assert len(seen)==1 and seen[0][1] is True and seen[0][0]==gateway.ADVISE_TASK
    # Only one advice per card result.
    assert advise_call(cookie)['status'].startswith('409')
    d=insights_report.dashboard(7,5)
    assert d['advice_turns']==1 and d['turns']==1 and ('Ưu đãi khách mới',1) in [tuple(x) for x in d['policy_topics']]

def test_no_advice_when_nothing_in_stock(insights_on,monkeypatch):
    monkeypatch.setattr(client,'chat',lambda *a,**k:pytest.fail('no AI for sold-out chip'))
    monkeypatch.setattr(client,'probe_stock',probe_with([{**ROW,'available':False,'known_available':0}]))
    first=call('mã 1676 size 38 còn màu gì',extra={'fast':True})
    assert first['body']['advice_available'] is False
    assert advise_call(first['headers']['Set-Cookie'].split(';')[0])['status'].startswith('409')

def test_advice_cannot_be_requested_without_cards(configured,monkeypatch):
    monkeypatch.setattr(client,'chat',lambda *a,**k:pytest.fail('advice needs a card result'))
    assert advise_call('')['status'].startswith('409')

def test_typed_stock_question_still_goes_to_ai(configured,monkeypatch):
    seen=[]
    monkeypatch.setattr(client,'chat',lambda m,*a:seen.append(m) or {'reply':'AI','conversation_id':'resp_b'})
    monkeypatch.setattr(client,'probe_stock',lambda *a:pytest.fail('typed question is AI-first'))
    r=call('mã 1676 size 38 còn màu gì')
    assert r['status'].startswith('200') and seen and 'advice_available' not in r['body']

@pytest.mark.parametrize('bad',[{'message':'x','fast':False},{'message':'x','fast':1},{'advise':False},{'advise':True,'message':'x'}])
def test_invalid_flags_rejected(configured,bad):
    raw=json.dumps(bad).encode();out={}
    env={'REQUEST_METHOD':'POST','PATH_INFO':'/api/chat','CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'HTTP_AUTHORIZATION':'Bearer '+'P'*40,'HTTP_COOKIE':'','wsgi.input':io.BytesIO(raw)}
    def start(status,headers):out.update(status=status)
    b''.join(gateway.application(env,start));assert out['status'].startswith('400')

def test_product_links_removed_when_cards_carry_them():
    text='Mẫu 1676 size 38 còn:\n- Đen Pearl: https://merlyshoes.com/products/giay-1676\n- Kem (link: https://merlyshoes.com/products/giay-1676-kem)\nChị bấm "Thêm vào giỏ" nhé.'
    out=strip_product_links(text)
    assert 'https://' not in out and '- Đen Pearl' in out and '- Kem' in out and 'Thêm vào giỏ' in out
    assert strip_product_links('Xem [mẫu đen](https://merlyshoes.com/products/x) nhé.')=='Xem mẫu đen nhé.'
    zalo='Nhắn Zalo OA Merly (https://oa.zalo.me/2969822963244380594) nhé.'
    assert strip_product_links(zalo)==zalo

def test_advice_turn_strips_links_before_guards(monkeypatch):
    from agent_answer import present
    data={'output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'Mẫu Đen Pearl hợp đi làm: https://merlyshoes.com/products/giay-1676 . Chị bấm "Thêm vào giỏ" nhé.'}]}]}
    plain=present(data,'resp_x',0)
    assert plain['answer_mode']=='evidence_guard'  # an unverified link in a normal turn is guarded
    advised=present(data,'resp_x',0,strip_links=True)
    assert advised['answer_mode']=='native' and 'https://' not in advised['reply'] and 'Thêm vào giỏ' in advised['reply']
