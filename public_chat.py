"""Public visitor adapter; existing private gateway remains server-only."""
import hashlib,hmac,io,json,os,re,secrets
import state,sqlite3
from fast_limits import limit
from http.cookies import SimpleCookie
from pathlib import Path
COOKIE='__Host-merly_public_session'
ROOT=Path(__file__).with_name('public-web')

# Public categories are fixed enums, never raw model/provider messages.
_ERROR_CATEGORIES={
    **dict.fromkeys(('hermes_timeout','hermes_http_408','hermes_http_504'),'timeout'),
    **dict.fromkeys(('invalid_response','invalid_response_id','missing_final_message','invalid_answer','turn_not_completed','response_limit'),'response_incomplete'),
    **dict.fromkeys(('invalid_agent_settings','knowledge_context_invalid','sales_not_approved_or_configured','responses_not_supported','tool_discovery_unavailable','invalid_tool_inventory','unsafe_enabled_toolset','sales_runtime_attestation_required','invalid_sales_endpoint','https_required','hermes_http_401','hermes_http_403'),'configuration'),
    'hermes_http_429':'upstream_limit',
}
# Provider rejections (billing/key/model) are operator configuration, not a
# transient glitch worth retrying; rate limits are upstream limits.
_PROVIDER_CATEGORIES={'provider_billing':'configuration','provider_auth':'configuration','provider_model_unavailable':'configuration','provider_rate_limit':'upstream_limit'}
def error_category(details):
    provider=details.get('provider_reason')
    if isinstance(provider,str) and provider in _PROVIDER_CATEGORIES:return _PROVIDER_CATEGORIES[provider]
    code=details.get('reason_code')
    if code is None:code=details.get('error')
    return _ERROR_CATEGORIES.get(code,'request_failed') if isinstance(code,str) else 'request_failed'

def enabled():return os.getenv('MERLY_PUBLIC_CHAT_ENABLED','0')=='1'
def csrf(token):return hmac.new(os.environ['PILOT_SESSION_SECRET'].encode(),('public-csrf:'+token).encode(),hashlib.sha256).hexdigest()
def visitor(env):
    try:
        c=SimpleCookie();c.load(env.get('HTTP_COOKIE',''));value=c[COOKIE].value
        return value if re.fullmatch(r'[A-Za-z0-9_-]{43}',value) else None
    except Exception:return None

def handle(env,start,forward):
    path=env.get('PATH_INFO','')
    if not enabled() or path not in ('/','/public.js','/safe-links.js','/product-images.js','/public.css','/embed.js','/merly-logo.png','/favicon.ico','/api/public/session','/api/public/chat','/api/public/event'):return None
    def result(status,data,cookie=None):
        raw=json.dumps(data,ensure_ascii=False).encode();headers=[('Content-Type','application/json; charset=utf-8'),('Content-Length',str(len(raw))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff')]
        if type(data.get('retry_after')) is int:headers.append(('Retry-After',str(data['retry_after'])))
        if cookie:headers.append(('Set-Cookie',COOKIE+'='+cookie+'; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=1800'))
        start(status,headers);return [raw]
    if path in ('/','/public.js','/safe-links.js','/product-images.js','/public.css','/embed.js','/merly-logo.png','/favicon.ico'):
        if env.get('REQUEST_METHOD')!='GET':return result('405 Method Not Allowed',{'error':'method'})
        name,mime={'/':('index.html','text/html; charset=utf-8'),'/public.js':('public.js','application/javascript; charset=utf-8'),'/safe-links.js':('safe-links.js','application/javascript; charset=utf-8'),'/product-images.js':('product-images.js','application/javascript; charset=utf-8'),'/public.css':('public.css','text/css'),'/embed.js':('embed.js','application/javascript; charset=utf-8'),'/merly-logo.png':('merly-logo.png','image/png'),'/favicon.ico':('favicon.ico','image/x-icon')}[path]
        body=(ROOT/name).read_bytes()
        csp="default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' https://product.hstatic.net https://file.hstatic.net https://cdn.hstatic.net https://theme.hstatic.net; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors https://merlyshoes.com https://www.merlyshoes.com"
        start('200 OK',[('Content-Type',mime),('Content-Length',str(len(body))),('Cache-Control','no-store'),('Content-Security-Policy',csp),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer')]);return [body]
    if len(os.getenv('PILOT_SESSION_SECRET',''))<32 or len(os.getenv('PILOT_ACCESS_KEY',''))<32:return result('503 Service Unavailable',{'error':'unavailable'})
    if path=='/api/public/session':
        if env.get('REQUEST_METHOD')!='GET':return result('405 Method Not Allowed',{'error':'method'})
        token=visitor(env) or secrets.token_urlsafe(32)
        import insights
        # Anonymous chat key (same one /admin shows). The website stores it on the
        # visitor's cart so an order placed later can be traced back to the chat.
        ref=insights._session(state.identity('merly_hermes_pilot='+token)[1])
        return result('200 OK',{'csrf':csrf(token),'ai_availability':state.availability(),'ref':ref},token)
    if env.get('REQUEST_METHOD')!='POST':return result('405 Method Not Allowed',{'error':'method'})
    expected=os.getenv('MERLY_PUBLIC_ORIGIN','https://chat.merlyshoes.com')
    if env.get('HTTP_ORIGIN')!=expected:return result('403 Forbidden',{'error':'origin'})
    token=visitor(env)
    if not token or not hmac.compare_digest(env.get('HTTP_X_MERLY_CSRF','').encode(),csrf(token).encode()):return result('403 Forbidden',{'error':'session'})
    if path=='/api/public/event':
        import insights
        try:
            if env.get('CONTENT_TYPE','').split(';')[0]!='application/json':raise ValueError()
            size=int(env.get('CONTENT_LENGTH','0'))
            if not 0<size<=256:raise ValueError()
            data=json.loads(env['wsgi.input'].read(size))
            if not isinstance(data,dict) or set(data)!={'event'} or data['event'] not in insights.EVENTS:raise ValueError()
        except (ValueError,TypeError,KeyError):return result('400 Bad Request',{'error':'invalid_event'})
        if not allow_event(token):return result('429 Too Many Requests',{'error':'visitor_rate_limit','retry_after':60})
        _,sid=state.identity('merly_hermes_pilot='+token)
        insights.record_event(sid,data['event'])
        return result('200 OK',{'ok':True})
    try:
        if env.get('CONTENT_TYPE','').split(';')[0]!='application/json':raise ValueError()
        size=int(env.get('CONTENT_LENGTH','0'))
        if not 0<size<=8192:raise ValueError()
        data=json.loads(env['wsgi.input'].read(size))
        # {'advise':true} asks for the AI advice that follows size-chip cards;
        # {'nudge':true,'product_ids':[...]} the timed offer note after cards.
        nudge=isinstance(data,dict) and set(data)=={'nudge','product_ids'} and data['nudge'] is True
        if nudge:
            ids=data['product_ids']
            if not isinstance(ids,list) or not 1<=len(ids)<=12 or any(type(i) is not int or not 1<=i<=10**16 for i in ids):raise ValueError()
        elif data!={'advise':True}:
            if not isinstance(data,dict) or 'message' not in data or set(data)-{'message','consent','fast'}:raise ValueError()
            # Older open tabs can still send their genuinely checked legacy field.
            # New UI sends message only; never manufacture a consent claim.
            if 'consent' in data and data['consent'] is not True:raise ValueError()
            if 'fast' in data and data['fast'] is not True:raise ValueError()
            if not isinstance(data['message'],str) or not data['message'].strip() or len(data['message'])>1000:raise ValueError()
    except (ValueError,TypeError,KeyError):return result('400 Bad Request',{'error':'invalid_message'})
    if not allow_turn(token):return result('429 Too Many Requests',{'error':'visitor_rate_limit','retry_after':60})
    try:rate=state.resource('PUBLIC')
    except sqlite3.Error:return result('503 Service Unavailable',{'error':'unavailable','retry_automatically':False})
    if not rate['available']:return result('429 Too Many Requests',{'error':'public_rate_limit','retry_after':rate['retry_after']})
    raw=json.dumps({'nudge':True,'product_ids':data['product_ids']} if nudge else {'advise':True} if data=={'advise':True} else {'message':data['message'],**({'fast':True} if data.get('fast') is True else {})}).encode()
    internal=dict(env,PATH_INFO='/api/chat',HTTP_AUTHORIZATION='Bearer '+os.environ['PILOT_ACCESS_KEY'],HTTP_COOKIE='merly_hermes_pilot='+token,CONTENT_LENGTH=str(len(raw)))
    internal['wsgi.input']=io.BytesIO(raw)
    captured={}
    def capture(status,headers):captured.update(status=status,headers=headers)
    body=b''.join(forward(internal,capture))
    if not captured['status'].startswith('200'):
        try:details=json.loads(body)
        except Exception:details={}
        if not isinstance(details,dict):details={}
        trace=details.get('diagnostic_id')
        allowed={'turn_in_progress','daily_budget_limit','ai_minute_limit','stock_rate_limit','ai_capacity','stock_capacity','ai_queued'}
        code=details.get('error')
        if code=='ai_queued' and type(details.get('position')) is int and 1<=details['position']<=20:
            # Waiting in line is not a new question: give the re-ask back to the
            # visitor's and the site's per-minute counters.
            refund_turn(token)
            try:state.refund('PUBLIC')
            except sqlite3.Error:pass
            return result(captured['status'],{'error':'ai_queued','position':details['position'],'retry_after':details['retry_after'] if type(details.get('retry_after')) is int and 1<=details['retry_after']<=10 else 4,'retry_automatically':True})
        error={'error':code if isinstance(code,str) and code in allowed-{'ai_queued'} else 'request_limited' if captured['status'].startswith('429') else 'unavailable','retry_automatically':False,'error_category':error_category(details)}
        retry=details.get('retry_after')
        if type(retry) is int and 1<=retry<=86400:error['retry_after']=retry
        if isinstance(trace,str) and re.fullmatch(r'[0-9a-f]{16}',trace):error['diagnostic_id']=trace
        return result(captured['status'],error)
    headers=[(k,v.replace('merly_hermes_pilot=',COOKIE+'=',1) if k.lower()=='set-cookie' else v) for k,v in captured['headers']]
    start(captured['status'],headers);return [body]

# Ephemeral visitor throttle; forwarded gateway keeps persistent global caps.
import threading,time
from collections import OrderedDict,deque
_LOCK=threading.Lock();_RATE=OrderedDict()
def allow_turn(token):
    key=hashlib.sha256(token.encode()).digest();now=time.monotonic()
    with _LOCK:
        bucket=_RATE.setdefault(key,deque());_RATE.move_to_end(key)
        while bucket and now-bucket[0]>=60:bucket.popleft()
        if len(bucket)>=limit('VISITOR_PER_MINUTE'):return False
        bucket.append(now)
        while len(_RATE)>256:_RATE.popitem(last=False)
        return True

def refund_turn(token):
    key=hashlib.sha256(token.encode()).digest()
    with _LOCK:
        bucket=_RATE.get(key)
        if bucket:bucket.pop()

_EVENTS=OrderedDict()
def allow_event(token):
    key=hashlib.sha256(token.encode()).digest();now=time.monotonic()
    with _LOCK:
        bucket=_EVENTS.setdefault(key,deque());_EVENTS.move_to_end(key)
        while bucket and now-bucket[0]>=60:bucket.popleft()
        if len(bucket)>=20:return False
        bucket.append(now)
        while len(_EVENTS)>512:_EVENTS.popitem(last=False)
        return True
