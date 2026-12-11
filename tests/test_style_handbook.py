"""Sổ tay phối đồ: owner notes -> AI draft -> owner edit/on -> pushed to hermes-sales
-> bot reads one section on demand with the read-only style_guide tool."""
import copy,io,json
from pathlib import Path
import pytest
import handbook,handbook_store,merly_tools,tool_evidence,run_sales,audit_instance
import sales_gateway as gateway
import hermes_client as client
from test_gateway import configured
from test_client import approved,responses
from test_stock_probe import http_probe,fetch
from test_stock_options import source

BODY='- Váy đỏ: hợp giày kem, nude hoặc đen bóng; tránh giày đỏ khác tông.\n- Chân bè: ưu tiên mũi vuông hoặc mũi tròn, gót vuông 3–5cm.\n\nNên hỏi khách:\n- Chị mặc váy màu gì?\n- Chị quen đi gót cao bao nhiêu?'
TOPIC={'slug':'phoi-mau-vay-do','title':'Phối giày với váy đỏ','description':'Dùng khi khách mặc váy đỏ hoặc hỏi giày màu gì hợp váy đỏ.','body':BODY}

@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.setenv('MERLY_HANDBOOK_PATH',str(tmp_path/'handbook.json'))
    return tmp_path/'handbook.json'

def test_store_rules(store):
    assert handbook_store.load()==[]
    v=handbook_store.save([TOPIC]);assert len(v)==16 and handbook_store.load()==[TOPIC]
    bad=[dict(TOPIC,body=BODY+'\nGiá chỉ 299k'),dict(TOPIC,body=BODY+'\nxem https://merlyshoes.com'),dict(TOPIC,slug='Váy Đỏ'),dict(TOPIC,title='x'),{**TOPIC,'extra':1}]
    for t in bad:
        with pytest.raises(handbook_store.Invalid):handbook_store.save([t])
    with pytest.raises(handbook_store.Invalid,match='duplicate_slug'):handbook_store.save([TOPIC,TOPIC])
    assert handbook_store.load()==[TOPIC]

def test_style_guide_tool_reads_index_or_section(store):
    assert merly_tools.dispatch('style_guide',{})=={'status':'not_configured','topics':[]}
    handbook_store.save([TOPIC])
    index=merly_tools.dispatch('style_guide',{})
    assert index['status']=='approved' and index['topics']==[{'topic':'phoi-mau-vay-do','title':TOPIC['title'],'description':TOPIC['description']}]
    sec=merly_tools.dispatch('style_guide',{'topic':'phoi-mau-vay-do'})
    assert sec['status']=='approved' and sec['text']==BODY and 'search_products' in sec['note']
    miss=merly_tools.dispatch('style_guide',{'topic':'khong-co'})
    assert miss['topic_not_found']=='khong-co' and miss['topics']
    with pytest.raises(merly_tools.Invalid):merly_tools.dispatch('style_guide',{'topic':'x','product_id':1})
    call={'name':'mcp__merly__style_guide','arguments':'{"topic":"phoi-mau-vay-do"}'}
    for data in (sec,index,{'status':'not_configured','topics':[]}):
        assert tool_evidence.usable(call,{'status':'completed','output':json.dumps(data,ensure_ascii=False)},0)

def writer(text,seen=None):
    def write(instructions,body):
        if seen is not None:seen.update(instructions=instructions,body=body)
        return text
    return write

def test_draft_edit_activate_and_sync(configured,monkeypatch):
    seen={};pushed=[]
    out=handbook.draft('váy đỏ thì đi giày kem hoặc đen bóng, chân bè chọn mũi vuông gót vuông',writer(json.dumps({**{k:TOPIC[k] for k in ('title','description','body')},'slug':'phoi-mau-vay-do'},ensure_ascii=False),seen))
    assert out['status']=='draft' and out['slug']=='phoi-mau-vay-do'
    assert 'giữ đúng ý' in seen['instructions'] and 'KHÔNG ghi tên mẫu' in seen['instructions'] and 'GHI CHÚ CỦA CHỦ SHOP' in seen['body']
    assert handbook.context()==''  # drafts never reach the bot
    second=handbook.draft('ghi chú khác đủ dài để AI soạn một mục mới',writer(json.dumps({'title':'Phối giày với váy đỏ','description':TOPIC['description'],'body':BODY},ensure_ascii=False)))
    assert second['slug']=='phoi-giay-voi-vay-do'
    handbook.set_status(out['id'],'active',pushed.append)
    assert pushed==[[TOPIC]] and handbook.status()['in_sync']
    block=handbook.context()
    assert 'STYLE_HANDBOOK' in block and '- phoi-mau-vay-do: Phối giày với váy đỏ — '+TOPIC['description'] in block and BODY not in block
    with pytest.raises(handbook_store.Invalid,match='no_money_or_percent'):handbook.edit(out['id'],{**TOPIC,'body':BODY+'\nGiảm 10%'})
    def down(topics):raise client.HermesError('handbook_sync_failed')
    handbook.edit(out['id'],{**TOPIC,'title':'Phối giày cùng váy đỏ'},down)
    state=handbook.status();assert not state['in_sync'] and state['error']=='handbook_sync_failed'
    handbook.sync(pushed.append);assert handbook.status()['in_sync'] and pushed[-1][0]['title']=='Phối giày cùng váy đỏ'
    handbook.sync(lambda t:pytest.fail('already in sync'))
    monkeypatch.setattr(handbook,'MAX_TOPICS',1)
    with pytest.raises(handbook_store.Invalid,match='too_many_active'):handbook.set_status(second['id'],'active',pushed.append)

@pytest.mark.parametrize('raw,code',[('không phải json','writer_invalid'),(json.dumps({'not_handbook':'đây là yêu cầu tính năng'}),'not_handbook'),
    (json.dumps({'title':'Phối giày','description':'Dùng khi khách hỏi giá rẻ.','body':BODY+' giá 299k'}),'writer_invalid')])
def test_draft_rejects(configured,raw,code):
    with pytest.raises(handbook_store.Invalid,match=code):handbook.draft('một ghi chú đủ dài cho bài kiểm tra',writer(raw))
    with pytest.raises(handbook_store.Invalid,match='notes_length'):handbook.draft('ngắn',writer(raw))

def api(method,path,body=None,key='P'*40):
    raw=json.dumps(body).encode() if body is not None else b'';out={}
    env={'REQUEST_METHOD':method,'PATH_INFO':path,'QUERY_STRING':'','CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'HTTP_AUTHORIZATION':'Bearer '+key,'wsgi.input':io.BytesIO(raw)}
    def start(status,headers):out.update(status=status)
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

def test_admin_api(configured,monkeypatch):
    pushed=[];monkeypatch.setattr(client,'push_handbook',lambda t:pushed.append(t) or 'v')
    monkeypatch.setattr(client,'write_lesson',writer(json.dumps({k:TOPIC[k] for k in ('slug','title','description','body')},ensure_ascii=False)))
    assert api('GET','/api/admin/handbook',key='x'*40)['status'].startswith('401')
    d=api('GET','/api/admin/handbook')['body'];assert d['topics']==[] and d['sync']['in_sync'] and pushed==[[]]
    tid=api('POST','/api/admin/handbook/draft',{'notes':'váy đỏ đi giày kem hoặc đen bóng nhé'})['body']['id']
    r=api('POST','/api/admin/handbook/status',{'id':tid,'status':'active'})['body'];assert r['status']=='active' and r['sync']['in_sync'] and pushed[-1]==[TOPIC]
    assert api('POST','/api/admin/handbook/edit',{'id':tid,'title':'Giá 99k','description':TOPIC['description'],'body':BODY})['body']['error']=='no_money_or_percent'
    assert api('POST','/api/admin/handbook/edit',{'id':tid,**{k:TOPIC[k] for k in ('title','description')},'body':BODY+'\n- Thêm ý mới.'})['body']['body'].endswith('Thêm ý mới.')
    assert api('POST','/api/admin/handbook/delete',{'id':tid})['body']['deleted']==tid and pushed[-1]==[]
    assert api('POST','/api/admin/handbook/delete',{'id':tid})['status'].startswith('404')
    assert api('POST','/api/admin/handbook/status',{'id':'1','status':'active'})['status'].startswith('400')

def test_index_reaches_chat_instructions(approved,configured,monkeypatch):
    handbook.draft('ghi chú phối váy đỏ đủ dài',writer(json.dumps({k:TOPIC[k] for k in ('slug','title','description','body')},ensure_ascii=False)))
    tid=handbook.listing()[0]['id'];handbook.set_status(tid,'active')
    seen=[];monkeypatch.setattr(client,'audit',lambda:True)
    data=responses();data['output'][-1]['content'][0]['text']='Dạ chị mặc váy màu gì ạ?'
    monkeypatch.setattr(client,'request',lambda path,p:seen.append(copy.deepcopy(p)) or data)
    client.chat('mặc váy đỏ thì đi giày gì','merly-sales:web:style')
    assert 'STYLE_HANDBOOK' in seen[0]['instructions'] and 'phoi-mau-vay-do' in seen[0]['instructions'] and BODY not in seen[0]['instructions']

def test_probe_saves_pushed_handbook(http_probe,store):
    url=http_probe.replace('/stock','/handbook')
    assert fetch(url,{'topics':[TOPIC]})[0]==200 and handbook_store.load()==[TOPIC]
    assert fetch(url,{'topics':[dict(TOPIC,body=BODY+' 50%')]})==(400,{'error':'no_money_or_percent'})
    assert fetch(url,{'topics':[TOPIC]},'wrong')[0]==401 and fetch(url,{'x':1})[0]==400
    assert handbook_store.load()==[TOPIC]

def test_existing_volume_gets_style_guide_allowlisted(tmp_path):
    import hermes_yaml as y
    c=json.loads(Path('hermes-config.template.json').read_text())
    assert c['mcp_servers']['merly']['tools']['include'][-1]=='style_guide'
    audit_instance.check_config(c)
    old=copy.deepcopy(c);old['mcp_servers']['merly']['tools']['include']=run_sales.PREVIOUS_MERLY_TOOLS[:]
    p=tmp_path/'config.yaml';p.write_text(y.safe_dump(old))
    assert run_sales.ensure_style_guide_tool(tmp_path)
    after=y.safe_load(p.read_text());audit_instance.check_config(after)
    assert after['mcp_servers']['merly']['tools']['include'][-1]=='style_guide' and not run_sales.ensure_style_guide_tool(tmp_path)
    other=copy.deepcopy(old);other['mcp_servers']['merly']['tools']['include']=['search_products','create_order']
    p.write_text(y.safe_dump(other));assert not run_sales.ensure_style_guide_tool(tmp_path)

def test_packaged():
    root=Path(__file__).resolve().parent.parent
    for name in ('Dockerfile.hermes','Dockerfile.adapter'):assert 'handbook.py handbook_store.py' in (root/name).read_text()
    assert '!handbook.py' in (root/'.dockerignore').read_text() and '!handbook_store.py' in (root/'.dockerignore').read_text()
