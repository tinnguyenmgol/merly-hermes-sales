"""Orders that came after a website chat (read-only, Haravan Admin API).

When a visitor chats, the website widget stores the chat's anonymous session
key on the visitor's Haravan cart as the attribute ``merly_chat`` (and
``merly_chat_cart=1`` when an item was added from inside the chat). Haravan
copies cart attributes onto the order as ``note_attributes``. This module reads
recent orders, keeps only order facts needed for the owner dashboard and never
returns customer names, phones, emails or addresses.
"""
import json,os,re,threading,time,urllib.error,urllib.request
from datetime import datetime,timedelta,timezone
from urllib.parse import urlencode

URL='https://apis.haravan.com/com/orders.json'
FIELDS='id,name,created_at,total_price,cancelled_at,financial_status,source_name,note_attributes'
PAGE=50;MAX_PAGES=60;TTL=600
SESSION=re.compile(r'[0-9a-f]{16}')
WEB={'web','website','online_store'}
_cache={};_lock=threading.Lock()

class OrdersError(Exception):pass

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None

def enabled():
    return os.getenv('MERLY_CHAT_ORDERS_ENABLED','1')=='1' and bool(os.getenv('HARAVAN_ACCESS_TOKEN','').strip())

def _fetch(params,timeout=15):
    token=os.getenv('HARAVAN_ACCESS_TOKEN','').strip()
    if not token:raise OrdersError('missing_access_token')
    req=urllib.request.Request(URL+'?'+urlencode(params),headers={'Authorization':'Bearer '+token,'Accept':'application/json'},method='GET')
    for attempt in (0,1):
        try:
            with urllib.request.build_opener(_NoRedirect).open(req,timeout=timeout) as r:raw=r.read(4194305)
            if len(raw)>4194304:raise OrdersError('response_too_large')
            data=json.loads(raw)
            if not isinstance(data,dict) or not isinstance(data.get('orders'),list):raise OrdersError('invalid_response')
            return data['orders']
        except urllib.error.HTTPError as e:
            if e.code==429 and not attempt:time.sleep(2);continue
            raise OrdersError('haravan_http_'+str(e.code)) from None
        except (urllib.error.URLError,TimeoutError,OSError):raise OrdersError('haravan_unavailable') from None
        except (ValueError,TypeError):raise OrdersError('invalid_response') from None
    raise OrdersError('haravan_http_429')

def _attrs(order):
    out={}
    for a in order.get('note_attributes') or []:
        if isinstance(a,dict):
            name=str(a.get('name') or a.get('key') or '').strip().lower()
            if name in ('merly_chat','merly_chat_cart'):out[name]=str(a.get('value') or '').strip().lower()
    return out

def _money(v):
    try:n=float(v)
    except (TypeError,ValueError):return 0
    return int(round(n)) if n==n and 0<=n<1e12 else 0

def summarize(orders,days,truncated=False):
    """Pure: raw Haravan orders -> dashboard facts (no personal data)."""
    total=web=0;rows=[];seen=set()
    for o in orders:
        if not isinstance(o,dict) or o.get('id') in seen:continue
        seen.add(o.get('id'));total+=1
        source=str(o.get('source_name') or '').strip().lower()
        if source in WEB:web+=1
        a=_attrs(o);ref=a.get('merly_chat','')
        if not SESSION.fullmatch(ref):continue
        cancelled=bool(o.get('cancelled_at')) or str(o.get('financial_status') or '').lower() in ('voided','refunded')
        rows.append({'id':o.get('id') if isinstance(o.get('id'),int) else None,'name':str(o.get('name') or '')[:32],'created_at':str(o.get('created_at') or '')[:25],
                     'total':_money(o.get('total_price')),'cancelled':cancelled,'session':ref,'added_in_chat':a.get('merly_chat_cart')=='1'})
    rows.sort(key=lambda r:r['created_at'],reverse=True)
    live=[r for r in rows if not r['cancelled']]
    return {'days':days,'orders_total':total,'web_orders':web,'chat_orders':len(live),'chat_revenue':sum(r['total'] for r in live),
            'added_in_chat':sum(1 for r in live if r['added_in_chat']),'cancelled':len(rows)-len(live),'orders':rows[:100],'truncated':truncated}

def recent(days,now=None,fetch=None,pause=0.3):
    if type(days) is not int or not 1<=days<=30:raise OrdersError('invalid_days')
    now=now or time.time();fetch=fetch or _fetch
    with _lock:
        hit=_cache.get(days)
        if hit and now-hit[0]<TTL:return hit[1]
        since=(datetime.fromtimestamp(now,timezone(timedelta(hours=7)))-timedelta(days=days-1)).replace(hour=0,minute=0,second=0,microsecond=0)
        orders=[];truncated=False
        for page in range(1,MAX_PAGES+1):
            batch=fetch({'created_at_min':since.isoformat(),'status':'any','limit':PAGE,'page':page,'fields':FIELDS})
            orders.extend(batch)
            if len(batch)<PAGE:break
            if page==MAX_PAGES:truncated=True
            if pause:time.sleep(pause)
        result=summarize(orders,days,truncated)
        result['checked_at']=int(now)
        _cache[days]=(now,result)
        return result
