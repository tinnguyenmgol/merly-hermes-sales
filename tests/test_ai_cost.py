"""AI cost on /admin: tokens counted per turn (repairs + failures included), priced at write time."""
import json,sqlite3
import pytest
import insights,insights_report
import hermes_client as client
from test_client import approved,responses
from test_gateway import configured,call

def turns():
    db=sqlite3.connect(insights.path());db.row_factory=sqlite3.Row
    try:return [dict(r) for r in db.execute('SELECT * FROM turns ORDER BY id')]
    finally:db.close()

def test_usage_summed_over_every_responses_call(approved,monkeypatch):
    monkeypatch.setattr(client,'audit',lambda:True)
    monkeypatch.setattr(client,'request',lambda path,payload=None:{**responses(),'usage':{'input_tokens':12000,'output_tokens':300,'total_tokens':12300}})
    def recover(answer,payload,user,started,deadline,request,present):
        request('/responses',payload)  # one repair call
        return answer
    import turn_contract;monkeypatch.setattr(turn_contract,'recover',recover)
    out=client.chat('size 38 còn ko','merly-sales:web:x')
    assert out['_usage']=={'input_tokens':24000,'output_tokens':600,'calls':2,'missing':0}

def test_failed_turn_keeps_spent_tokens(approved,monkeypatch):
    monkeypatch.setattr(client,'audit',lambda:True)
    monkeypatch.setattr(client,'request',lambda *a:{**responses('failed'),'usage':{'input_tokens':5000,'output_tokens':10}})
    with pytest.raises(client.HermesError) as e:client.chat('x','y')
    assert e.value.usage['input_tokens']==5000

def test_bad_usage_values_ignored():
    spent={'input_tokens':0,'output_tokens':0,'calls':0,'missing':0}
    for data in ({'usage':{'input_tokens':-5,'output_tokens':'9'}},{},{'usage':{'input_tokens':True}}):client.add_usage(spent,data)
    assert spent=={'input_tokens':0,'output_tokens':0,'calls':3,'missing':1}

def test_cost_stored_per_turn_and_on_admin(configured,monkeypatch):
    usage={'input_tokens':20000,'output_tokens':1000,'calls':1,'missing':0}
    monkeypatch.setattr(client,'chat',lambda *a,**k:{'reply':'Dạ mẫu này còn size 38 ạ.','conversation_id':'resp_1','_usage':usage})
    a=call('mẫu 1676 size 38');cookie=a['headers']['Set-Cookie'].split(';')[0]
    monkeypatch.setenv('MERLY_AI_PRICE_INPUT_PER_M','2');monkeypatch.setenv('MERLY_AI_PRICE_OUTPUT_PER_M','10');monkeypatch.setenv('MERLY_AI_MODEL_LABEL','gpt-6-sol')
    call('còn màu khác ko',cookie=cookie)
    def fail(*a,**k):
        e=client.HermesError('turn_not_completed');e.usage={'input_tokens':10000,'output_tokens':0,'calls':1,'missing':0};raise e
    monkeypatch.setattr(client,'chat',fail)
    call('ship bao lâu',cookie=cookie)
    t=turns()
    # 20000*0.10/1e6 + 1000*0.50/1e6 = 0.0025 (default gpt-6-luna) ; then priced as Sol
    assert (t[0]['input_tokens'],t[0]['output_tokens'],t[0]['cost_usd'],t[0]['model'])==(20000,1000,0.0025,'gpt-6-luna')
    assert t[1]['cost_usd']==pytest.approx(0.05) and t[1]['model']=='gpt-6-sol'
    assert t[2]['status']=='failed' and t[2]['cost_usd']==pytest.approx(0.02)
    s=(lambda t,f,e:insights_report.summarize(t,f,5,e))(*insights_report.load(7))['ai_cost']
    assert s['ai_turns']==3 and s['total_usd']==pytest.approx(0.0725) and s['per_visitor_usd']==pytest.approx(0.0725)
    assert s['input_tokens']==50000 and s['month_estimate_usd']==pytest.approx(2.18,abs=0.01)
    assert s['top_turns'][0]['message']=='còn màu khác ko'
    assert s['compare'][0]['model']=='GPT-6 Sol' and s['compare'][0]['total_usd']==pytest.approx(0.12)

def test_cost_per_cart_visitor_and_untracked(configured,monkeypatch):
    insights.connect().close()
    db=sqlite3.connect(insights.path())
    with db:
        for i,(sess,cost) in enumerate((('a',0.01),('a',0.01),('b',0.02),('c',None))):
            db.execute("INSERT INTO turns(ts,day,session,turn,channel,status,engine,cost_usd,input_tokens,output_tokens,needs_clarification,lookup_incomplete,shown) VALUES(strftime('%s','now'),'2026-12-04',?,?,'web','ok','hermes',?,1,1,0,0,0)",(sess,i,cost))
        db.execute("INSERT INTO events VALUES(strftime('%s','now'),'2026-12-04','a','add_to_cart')")
    db.close()
    s=(lambda t,f,e:insights_report.summarize(t,f,5,e))(*insights_report.load(7))['ai_cost']
    assert s['cart_visitors']==1 and s['per_cart_visitor_usd']==pytest.approx(0.04) and s['untracked_turns']==1

def test_price_env_bad_values_fall_back(monkeypatch):
    monkeypatch.setenv('MERLY_AI_PRICE_INPUT_PER_M','abc');monkeypatch.setenv('MERLY_AI_PRICE_OUTPUT_PER_M','-1')
    assert insights.price()['input']==0.10 and insights.price()['output']==0.50
    assert insights.cost(None)==(None,None,None,None) and insights.cost({'calls':0})==(None,None,None,None)

def test_compare_models_env(monkeypatch):
    monkeypatch.setenv('MERLY_AI_COMPARE','GPT-6 Sol:2:10, bad, X:1:y,Astra:10:50')
    assert insights_report.compare_models()==[('GPT-6 Sol',2.0,10.0),('Astra',10.0,50.0)]

def test_old_store_gains_cost_columns(configured):
    p=insights.path();p.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(p);db.executescript(insights._SCHEMA);db.close()
    db=insights.connect();cols={r[1] for r in db.execute('PRAGMA table_info(turns)')};db.close()
    assert {'input_tokens','output_tokens','cost_usd','model'}<=cols

def test_admin_page_has_cost_section():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]/'pilot-web'
    assert 'id="cost-kpis"' in (root/'admin.html').read_text() and 'cost(d.ai_cost)' in (root/'admin.js').read_text()
