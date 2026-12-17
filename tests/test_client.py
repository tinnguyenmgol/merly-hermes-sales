import json,time
from pathlib import Path
import pytest
import hermes_client as c
import safety,audit_instance

@pytest.fixture
def approved(tmp_path,monkeypatch):
    monkeypatch.setenv('MERLY_AGENT_REPAIR_ENABLED','0')
    for k,v in {'HERMES_SALES_API_BASE':'https://sales.example.invalid/v1','HERMES_SALES_API_KEY':'K'*40,'HERMES_SALES_ISOLATION_APPROVED':'1','HERMES_CUSTOMER_DATA_APPROVED':'1','HERMES_MODEL_COST_APPROVED':'1'}.items():monkeypatch.setenv(k,v)
    monkeypatch.setenv('HERMES_PILOT_STATE_DB',str(tmp_path/'client-sessions.db'))
    p=tmp_path/'audit.json'
    record={'created_at':time.time(),'api_base':c.endpoint(),'tools':sorted(c.EXPECTED),'memory_enabled':False,'user_profile_enabled':False}
    p.write_text(json.dumps({'record':record,'signature':safety.digest(record,'K'*40)}));monkeypatch.setenv('HERMES_SALES_ATTESTATION',str(p))
    return p

def responses(status='completed'):
    return {'id':'resp_test','status':status,'output':[{'type':'reasoning','summary':[{'text':'PRIVATE'}]},{'type':'message','phase':'commentary','content':[{'type':'output_text','text':'PROGRESS'}]},{'type':'message','role':'assistant','content':[{'type':'output_text','text':'FINAL'}]}]}

def test_response_contract_and_no_reasoning_leak(approved,monkeypatch):
    calls=[]
    def request(path,payload=None):
        calls.append((path,payload))
        if path=='/capabilities':return {'platform':'hermes-agent','features':{'responses_api':True}}
        if path=='/toolsets':return {'data':[{'name':'terminal','enabled':False,'tools':['terminal']}]}
        return responses()
    monkeypatch.setattr(c,'request',request)
    out=c.chat('có mẫu nào cao 5cm ko','merly-sales:web:opaque','resp_previous')
    assert out['reply']=='FINAL'
    payload=calls[-1][1]
    assert payload['input']=='có mẫu nào cao 5cm ko' and 'previous_response_id' not in payload
    assert payload['store'] is False and payload['stream'] is False

@pytest.mark.parametrize('status',['failed','cancelled','in_progress','incomplete'])
def test_unsuccessful_not_completed(approved,monkeypatch,status):
    monkeypatch.setattr(c,'audit',lambda:True);monkeypatch.setattr(c,'request',lambda *a:responses(status))
    with pytest.raises(c.HermesError,match='turn_not_completed'):c.chat('hello','x')

def test_dangerous_instance_rejected(approved,monkeypatch):
    monkeypatch.setattr(c,'request',lambda path:{'platform':'hermes-agent','features':{'responses_api':True}} if path=='/capabilities' else {'data':[{'name':'terminal','enabled':True,'tools':['terminal']}]})
    with pytest.raises(c.HermesError,match='unsafe_enabled_toolset'):c.audit()

@pytest.mark.parametrize('base',['https://owner.invalid/p/default/v1','https://u:secret@host/v1','https://host/v1?key=x','http://localhost:8642/v1'])
def test_default_or_unsafe_endpoints_blocked(approved,monkeypatch,base):
    monkeypatch.setenv('HERMES_SALES_API_BASE',base);monkeypatch.delenv('HERMES_ALLOW_HTTP',raising=False)
    with pytest.raises(c.HermesError):c.endpoint()

def test_tampered_inventory_rejected(approved):
    data=json.loads(approved.read_text());data['record']['tools'].append('terminal');approved.write_text(json.dumps(data))
    with pytest.raises(safety.AuditError):safety.verify_attestation(c.endpoint(),'K'*40)

def test_expired_inventory_rejected(approved):
    data=json.loads(approved.read_text());record=data['record'];record['created_at']-=86401;data['signature']=safety.digest(record,'K'*40);approved.write_text(json.dumps(data))
    with pytest.raises(safety.AuditError):safety.verify_attestation(c.endpoint(),'K'*40)

def test_config_disables_cross_customer_memory():
    config=json.loads(Path('hermes-config.template.json').read_text());audit_instance.check_config(config)
    config['memory']['user_profile_enabled']=True
    with pytest.raises(ValueError):audit_instance.check_config(config)

def test_http_headers_not_payload_scope(approved,monkeypatch):
    import io
    class Opener:
        def open(self,req,timeout):
            assert req.get_header('X-hermes-session-key')=='merly-sales:web:opaque'
            body=json.loads(req.data);assert '_session_scope' not in body
            assert req.get_header('Authorization')=='Bearer '+'K'*40
            return io.BytesIO(json.dumps(responses()).encode())
    monkeypatch.setattr(c.urllib.request,'build_opener',lambda *a:Opener())
    assert c.request('/responses',{'input':'hello','_session_scope':'merly-sales:web:opaque'})['status']=='completed'

def test_default_request_uses_server_configured_model(approved,monkeypatch):
    monkeypatch.delenv('HERMES_SALES_MODEL_ALIAS',raising=False)
    monkeypatch.setattr(c,'audit',lambda:True)
    def request(path,payload):
        assert 'model' not in payload
        return responses()
    monkeypatch.setattr(c,'request',request)
    assert c.chat('test','offline-test')['reply']=='FINAL'

def test_explicit_model_selection_is_preserved(approved,monkeypatch):
    monkeypatch.setenv('HERMES_SALES_MODEL_ALIAS','explicit-owner-model')
    monkeypatch.setattr(c,'audit',lambda:True)
    def request(path,payload):
        assert payload['model']=='explicit-owner-model'
        return responses()
    monkeypatch.setattr(c,'request',request)
    assert c.chat('test','offline-test')['reply']=='FINAL'

@pytest.mark.parametrize('message,reason',[
 ('HTTP 402: Insufficient credits. Add more using https://openrouter.ai/settings/credits','provider_billing'),
 ('HTTP 401: No auth credentials found','provider_auth'),
 ('HTTP 404: No endpoints found for model','provider_model_unavailable'),
 ('HTTP 429: Rate limit exceeded','provider_rate_limit'),
 ('HTTP 503: upstream overloaded','provider_unavailable'),
 ('something odd happened','agent_error'),
 (None,'not_available')])
def test_failed_run_carries_fixed_provider_reason(approved,monkeypatch,message,reason):
    # Shapes taken from the pinned Hermes runtime when OpenRouter rejects a call.
    data=responses('failed')
    if message is not None:data['error']={'code':'agent_error','message':message}
    monkeypatch.setattr(c,'audit',lambda:True);monkeypatch.setattr(c,'request',lambda *a:data)
    with pytest.raises(c.HermesError,match='turn_not_completed') as info:c.chat('hello','x')
    assert info.value.provider_reason==reason and info.value.response_status=='failed'


def test_reasoning_effort_defaults_low_and_is_owner_adjustable(monkeypatch):
    import hermes_client
    monkeypatch.delenv('MERLY_REASONING_EFFORT',raising=False)
    assert hermes_client.reasoning_effort()=='low'
    monkeypatch.setenv('MERLY_REASONING_EFFORT','Medium');assert hermes_client.reasoning_effort()=='medium'
    monkeypatch.setenv('MERLY_REASONING_EFFORT','default');assert hermes_client.reasoning_effort() is None
    monkeypatch.setenv('MERLY_REASONING_EFFORT','ultra-think')
    import pytest
    with pytest.raises(hermes_client.HermesError):hermes_client.reasoning_effort()
