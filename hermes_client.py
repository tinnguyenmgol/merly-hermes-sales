"""Hermes Responses API client; NEVER targets owner's default instance."""
import json,os,re,secrets,time,urllib.request,urllib.error
from pathlib import Path
from urllib.parse import urlsplit
class HermesError(Exception):pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
EXPECTED={'mcp__merly__'+name for name in ('search_products','quote_variant','size_guide','get_policy','get_promotions','style_guide')}

PROVIDER_REASONS=('provider_billing','provider_auth','provider_model_unavailable','provider_rate_limit','provider_unavailable','agent_error','not_available')

def provider_reason(data):
    """Fixed category for a failed native run; the provider text is never logged.
    Hermes returns e.g. "HTTP 402: Insufficient credits" in error.message when the
    model provider rejects the call; without this the operator only sees
    turn_not_completed and cannot tell billing from a missing model.
    """
    error=data.get('error') if isinstance(data,dict) else None
    message=error.get('message') if isinstance(error,dict) else None
    if not isinstance(message,str):return 'not_available'
    text=message[:2000].casefold()
    code=re.search(r'\bhttp\s*([1-5][0-9]{2})\b',text)
    status=int(code.group(1)) if code else None
    if status==402 or re.search(r'insufficient credits|billing|quota exceeded|credits? (?:exhausted|balance)',text):return 'provider_billing'
    if status in (401,403) or re.search(r'invalid api key|unauthori[sz]ed|no auth credentials',text):return 'provider_auth'
    if status==404 or re.search(r'no endpoints found|model not found|not a valid model',text):return 'provider_model_unavailable'
    if status==429 or 'rate limit' in text:return 'provider_rate_limit'
    if (status and status>=500) or re.search(r'timed? ?out|temporarily unavailable|connection',text):return 'provider_unavailable'
    return 'agent_error'

def configured():
    return all(os.getenv(k)=='1' for k in ('HERMES_SALES_ISOLATION_APPROVED','HERMES_CUSTOMER_DATA_APPROVED','HERMES_MODEL_COST_APPROVED')) and bool(os.getenv('HERMES_SALES_API_BASE')) and bool(os.getenv('HERMES_SALES_API_KEY'))

def endpoint():
    base=os.environ.get('HERMES_SALES_API_BASE','').rstrip('/');u=urlsplit(base)
    if not u.hostname or u.username or u.password or u.query or u.fragment or not u.path.endswith('/v1') or '/p/default/' in u.path:raise HermesError('invalid_sales_endpoint')
    if u.scheme!='https' and not (u.scheme=='http' and os.getenv('HERMES_ALLOW_HTTP')=='1'):raise HermesError('https_required')
    return base

def request(path,payload=None):
    base=endpoint();headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Accept':'application/json'}
    data=None
    if payload is not None:
        payload=dict(payload);scope=payload.pop('_session_scope',None)
        timeout=payload.pop('_request_timeout',45)
        if type(timeout) not in (int,float) or not 0<timeout<=45:raise HermesError('invalid_response')
        if scope:headers['X-Hermes-Session-Key']=scope
        data=json.dumps(payload,ensure_ascii=False).encode();headers['Content-Type']='application/json'
    req=urllib.request.Request(base+path,data=data,headers=headers,method='POST' if data else 'GET')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=timeout if data else 8) as r:raw=r.read(262145)
        if len(raw)>262144:raise HermesError('response_limit')
        value=json.loads(raw)
        if not isinstance(value,dict):raise HermesError('invalid_response')
        return value
    except urllib.error.HTTPError as e:raise HermesError('hermes_http_'+str(e.code)) from None
    except TimeoutError:raise HermesError('hermes_timeout') from None
    except urllib.error.URLError as e:
        raise HermesError('hermes_timeout' if isinstance(e.reason,TimeoutError) else 'hermes_unavailable') from None
    except OSError:raise HermesError('hermes_unavailable') from None
    except (ValueError,TypeError):raise HermesError('invalid_response') from None

def audit():
    """Discovery is supplementary; dedicated-instance rights also need verification."""
    if not configured():raise HermesError('sales_not_approved_or_configured')
    cap=request('/capabilities')
    if cap.get('platform')!='hermes-agent' or cap.get('features',{}).get('responses_api') is not True:raise HermesError('responses_not_supported')
    rows=request('/toolsets').get('data')
    if not isinstance(rows,list):raise HermesError('tool_discovery_unavailable')
    # Hermes inventory can omit MCP rows. Startup audit verifies actual schemas.
    for row in rows:
        if not isinstance(row,dict):raise HermesError('invalid_tool_inventory')
        if row.get('enabled') is True and (row.get('name')!='merly' or not set(row.get('tools',[]))<=EXPECTED):raise HermesError('unsafe_enabled_toolset')
    from safety import verify_attestation,AuditError
    try:verify_attestation(endpoint(),os.environ['HERMES_SALES_API_KEY'])
    except AuditError:raise HermesError('sales_runtime_attestation_required') from None
    return True

def add_usage(spent,data):
    """Add one /responses call's token usage (Hermes sums every model call of
    the run, tool loops included) to the turn total."""
    usage=data.get('usage') if isinstance(data,dict) else None
    spent['calls']+=1
    if not isinstance(usage,dict):spent['missing']+=1;return
    for key in ('input_tokens','output_tokens'):
        value=usage.get(key)
        if type(value) is int and 0<=value<10**9:spent[key]+=value

def chat(message,user,previous_response_id='',advise=False,lessons=None):
    """One native agent run; explicit delivered history, not hidden response chains.
    previous_response_id is a compatibility/diagnostic argument, never replayed:
    native chains can contain wording the adapter did not deliver to the customer.
    """
    import dialogue,policy_knowledge,turn_contract
    deadline=time.monotonic()+50
    try:turn_contract.repair_enabled()
    except ValueError:raise HermesError('invalid_agent_settings') from None
    turn_started=time.time()
    audit()
    payload={'input':message,'instructions':Path(__file__).with_name('SYSTEM-PROMPT.md').read_text(),
             'conversation_history':dialogue.history(dialogue.sid(user)),
             'stream':False,'store':False,
             '_session_scope':user+':turn:'+secrets.token_hex(8)}
    try:knowledge,revision,approved=policy_knowledge.context(Path(__file__).parent)
    except policy_knowledge.InvalidKnowledge:raise HermesError('knowledge_context_invalid') from None
    reference_context=dialogue.size_reference_context(dialogue.sid(user))
    import lessons as owner_lessons,handbook
    payload['instructions']+=turn_contract.runtime_context()+reference_context+knowledge+owner_lessons.context(lessons)+handbook.context()
    snapshot=json.loads(knowledge.rsplit('\n',1)[-1])
    reference_links=[u for row in snapshot['policies'] for u in row.get('website_reference',{}).get('customer_links',[])]
    model=os.getenv('HERMES_SALES_MODEL_ALIAS','')
    if model:payload['model']=model
    effort=reasoning_effort()
    if effort:payload['model_options']={'reasoning_effort':effort}
    payload['_request_timeout']=min(45,max(1,deadline-time.monotonic()))
    spent={'input_tokens':0,'output_tokens':0,'calls':0,'missing':0}
    def counted(path,body=None):
        data=request(path,body)
        if path=='/responses':add_usage(spent,data);expand_stock_reports(data)
        return data
    try:data=counted('/responses',payload)
    except HermesError as exc:
        exc.usage=spent;raise
    if data.get('status')!='completed':
        exc=HermesError('turn_not_completed');exc.usage=spent
        exc.response_status=data.get('status') if data.get('status') in ('failed','cancelled','in_progress','incomplete','queued') else 'unrecognized'
        exc.provider_reason=provider_reason(data)
        raise exc
    rid=data.get('id')
    if not isinstance(rid,str) or not re.fullmatch(r'resp_[A-Za-z0-9_-]{1,120}',rid):raise HermesError('invalid_response_id')
    import functools
    from agent_answer import present
    # An advice turn follows cards already shown; links stay on the cards.
    if advise:present=functools.partial(present,strip_links=True)
    answer=present(data,rid,turn_started)
    answer=turn_contract.recover(answer,payload,user,turn_started,deadline,counted,present)
    answer['_usage']=spent
    answer['source_links']=list(dict.fromkeys(answer.get('source_links',[])+reference_links))[:64]
    answer['_history_messages']=len(payload['conversation_history'])
    answer['_size_reference_attached']=bool(reference_context)
    answer['knowledge_revision']=revision
    answer['approved_policy_topics']=approved
    return answer


def fetch_report(ref):
    """Full stock report behind a compact one the model read (stock_compact)."""
    req=urllib.request.Request('http://hermes-sales:8644/report',data=json.dumps({'ref':ref}).encode(),headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=8) as r:raw=r.read(524289)
        if len(raw)>524288:return None
        report=json.loads(raw).get('stock_report')
    except Exception:return None
    import stock_compact
    return report if isinstance(report,dict) and stock_compact.ref_of(report)==ref else None

def expand_stock_reports(data):
    """Put the full report back in place of each compact one, before any
    evidence check or card. A report that cannot be fetched stays compact and
    then fails the same checks a broken report always failed (no cards, safe reply)."""
    from tool_payload import unpack
    items=data.get('output') if isinstance(data,dict) else None
    if not isinstance(items,list):return
    names={i.get('call_id'):i.get('name') for i in items if isinstance(i,dict) and i.get('type')=='function_call'}
    for item in items:
        if not isinstance(item,dict) or item.get('type')!='function_call_output' or names.get(item.get('call_id'))!='mcp__merly__search_products':continue
        try:result=unpack(item.get('output'),'mcp__merly__search_products')
        except (TypeError,ValueError):continue
        report=result.get('stock_report') if isinstance(result,dict) else None
        ref=report.get('full_report_ref') if isinstance(report,dict) else None
        if not isinstance(ref,str):continue
        full=fetch_report(ref)
        if full is not None:item['output']=json.dumps({**result,'stock_report':full},ensure_ascii=False)

def probe_stock(scope,timeout=30):
    """Compose-only private endpoint, authenticated; no inference request."""
    if not configured():raise HermesError('sales_not_approved_or_configured')
    started=time.time()
    req=urllib.request.Request('http://hermes-sales:8644/stock',data=json.dumps(scope).encode(),headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=timeout) as r:raw=r.read(262145)
        if len(raw)>262144:raise HermesError('response_limit')
        body=json.loads(raw)
        from stock_report import validate,summary,classify
        report=validate(body['stock_report'],None,scope,turn_started=started)
        classify(report)
        return {'reply':summary(report),'stock_options':report,'engine':'haravan-readonly','model_called':False}
    except HermesError:raise
    except Exception:raise HermesError('stock_probe_unavailable') from None


CODE=re.compile(r'[A-Za-z0-9_-]{2,40}')
def nudge_offers(product_ids):
    """Website codes + gift programs covering these products (no model call)."""
    if not configured():raise HermesError('sales_not_approved_or_configured')
    req=urllib.request.Request('http://hermes-sales:8644/nudge',data=json.dumps({'product_ids':product_ids}).encode(),headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=8) as r:raw=r.read(65537)
        if len(raw)>65536:raise ValueError()
        offers=json.loads(raw)['offers']
        if not isinstance(offers,list):raise ValueError()
    except Exception:raise HermesError('stock_probe_unavailable') from None
    from stock_report import clean_offers
    out=[]
    for o in offers[:3]:
        if not isinstance(o,dict) or o.get('kind') not in ('code','gift'):continue
        clean=clean_offers([o])
        if not clean:continue
        if o['kind']=='code':
            if not isinstance(o.get('code'),str) or not CODE.fullmatch(o['code']):continue
            clean[0]['code']=o['code']
        out.append({**clean[0],'kind':o['kind']})
    return out

def push_handbook(topics):
    """Send the owner's active handbook topics to hermes-sales (style_guide reads them)."""
    if not configured():raise HermesError('sales_not_approved_or_configured')
    req=urllib.request.Request('http://hermes-sales:8644/handbook',data=json.dumps({'topics':topics},ensure_ascii=False).encode(),headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=15) as r:data=json.loads(r.read(4097))
        if not isinstance(data,dict) or not isinstance(data.get('version'),str):raise ValueError()
    except Exception:raise HermesError('handbook_sync_failed') from None
    return data['version']

def chat_orders(days):
    """Orders carrying the chat's cart attribute (probe reads Haravan; no model call)."""
    if not configured():raise HermesError('sales_not_approved_or_configured')
    req=urllib.request.Request('http://hermes-sales:8644/chat-orders',data=json.dumps({'days':days}).encode(),headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=60) as r:raw=r.read(262145)
        if len(raw)>262144:raise ValueError()
        data=json.loads(raw)
        if not isinstance(data,dict):raise ValueError()
    except Exception:raise HermesError('stock_probe_unavailable') from None
    return data

def search_catalog(scope):
    """Fixed authenticated catalog-only endpoint; never an inference call."""
    if not configured():raise HermesError('sales_not_approved_or_configured')
    req=urllib.request.Request('http://hermes-sales:8644/catalog-search',data=json.dumps(scope).encode(),headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=8) as r:raw=r.read(262145)
        if len(raw)>262144:raise ValueError()
        data=json.loads(raw)
        if not isinstance(data,dict) or data.get('status') not in ('ok','partial_metadata','catalog_loading') or not isinstance(data.get('products'),list):raise ValueError()
        rows=data['products'][:4]
        if rows:reply='Các mẫu có thuộc tính phù hợp ở dưới; có biến thể size này chưa có nghĩa còn hàng. Bạn chọn mã mẫu để Merly kiểm tra tồn mới.'
        elif data['status']=='catalog_loading':reply='Danh mục đang cập nhật. Bạn gửi mã mẫu để Merly kiểm tra trực tiếp; chưa thể kết luận hết hàng.'
        elif data['status']=='partial_metadata':reply='Merly chưa đủ dữ liệu đã xác minh về chiều cao gót để chọn đúng mẫu theo yêu cầu này. Bạn gửi mã mẫu hoặc ảnh mẫu muốn tìm nhé; đây không phải kết luận hết hàng.'
        else:reply='Chưa tìm thấy mẫu khớp trong danh mục đã kiểm tra. Đây không phải kết luận hết hàng; bạn có mã mẫu muốn Merly tra giúp không?'
        return {'reply':reply,'products':rows,'engine':'catalog-readonly','model_called':False,'stock_checked':False}
    except HermesError:raise
    except Exception:raise HermesError('stock_probe_unavailable') from None


def discover_products(scope):
    """Execute structured product criteria -> live inventory; no model call."""
    if not configured():raise HermesError('sales_not_approved_or_configured')
    started=time.time()
    req=urllib.request.Request('http://hermes-sales:8644/discover',data=json.dumps(scope).encode(),headers={'Authorization':'Bearer '+os.environ['HERMES_SALES_API_KEY'],'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=30) as r:raw=r.read(262145)
        if len(raw)>262144:raise ValueError()
        from stock_report import summary
        import product_discovery
        report=product_discovery.validate(json.loads(raw)['stock_report'],scope,started)
        return {'reply':summary(report),'stock_options':report,'engine':'criteria-live-inventory','model_called':False}
    except HermesError:raise
    except Exception:raise HermesError('stock_probe_unavailable') from None


def final_text(data):
    """Final assistant text of a /responses result (no tool evidence needed)."""
    items=data.get('output') if isinstance(data,dict) else None
    final=[i for i in items or [] if isinstance(i,dict) and i.get('type')=='message' and i.get('role','assistant')=='assistant']
    content=final[-1].get('content') if final else None
    if not isinstance(content,list):raise HermesError('invalid_answer')
    text=''.join(p['text'] for p in content if isinstance(p,dict) and p.get('type')=='output_text' and isinstance(p.get('text'),str))
    if not text.strip() or len(text)>12000:raise HermesError('invalid_answer')
    return text

REASONING_EFFORTS=('none','minimal','low','medium','high')
def reasoning_effort():
    """How long the model thinks before each step of a customer turn.
    Thinking is written out token by token and was most of each step's output
    (650-1,800 tokens for a few-line reply), so 'low' answers sooner. Set
    MERLY_REASONING_EFFORT=default to fall back to Hermes' own setting."""
    raw=os.getenv('MERLY_REASONING_EFFORT','low').strip().lower()
    if raw=='default':return None
    if raw not in REASONING_EFFORTS:raise HermesError('invalid_agent_settings')
    return raw

def write_lesson(instructions,text):
    """One model call that turns owner feedback into a lesson draft (admin only)."""
    audit()
    data=request('/responses',{'input':text,'instructions':instructions,'conversation_history':[],'stream':False,'store':False,
                               '_session_scope':'merly-sales:lesson-writer:'+secrets.token_hex(8),'_request_timeout':40,
                               **({'model':os.getenv('HERMES_SALES_MODEL_ALIAS')} if os.getenv('HERMES_SALES_MODEL_ALIAS') else {})})
    if data.get('status')!='completed':raise HermesError('turn_not_completed')
    return final_text(data)

def replay(messages,lesson_texts):
    """Re-ask past customer messages in a throwaway conversation with the given
    lessons, for the owner to compare before/after. Never touches real sessions."""
    import dialogue
    user='merly-sales:lesson-test:'+secrets.token_hex(8);out=[]
    try:
        for message in messages:
            try:
                answer=chat(message,user,'',lessons=lesson_texts)
                dialogue.record(dialogue.sid(user),message,answer)
                out.append(answer.get('reply') or '')
            except HermesError as exc:out.append('[lỗi: '+str(exc)[:40]+']')
    finally:dialogue.forget(dialogue.sid(user))
    return out
