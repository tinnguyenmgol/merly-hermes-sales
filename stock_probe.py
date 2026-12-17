"""Fixed read-only internal stock probe; no model or arbitrary URL/tool."""
import hmac,json,os,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

def make_server(address=('0.0.0.0',8644)):
    key=os.environ.get('API_SERVER_KEY','')
    if len(key)<32:raise RuntimeError('stock_probe_requires_dedicated_api_key')
    import merly_tools as tools
    restore_lock=threading.Lock();restored=[0.0]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def send(self,code,body):
            raw=json.dumps(body,ensure_ascii=False).encode()
            self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(raw)
        def do_POST(self):
            if self.path not in ('/stock','/catalog-search','/discover','/nudge','/chat-orders','/handbook','/report'):return self.send(404,{'error':'not_found'})
            if not hmac.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+key).encode()):return self.send(401,{'error':'unauthorized'})
            self.connection.settimeout(15)
            try:
                if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError()
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=(262144 if self.path=='/handbook' else 4096):raise ValueError()
                data=json.loads(self.rfile.read(n))
                if self.path=='/report':
                    # Full stock report behind the compact one the AI read (cards need it).
                    import stock_compact
                    if not isinstance(data,dict) or set(data)!={'ref'} or not isinstance(data['ref'],str):raise ValueError()
                    report=stock_compact.load(data['ref'])
                    return self.send(200,{'stock_report':report}) if report else self.send(404,{'error':'report_expired'})
                if self.path=='/handbook':
                    # Owner-approved handbook pushed by the gateway (admin key holder only).
                    import handbook_store
                    if not isinstance(data,dict) or set(data)!={'topics'}:raise ValueError()
                    try:saved=handbook_store.save(data['topics'])
                    except handbook_store.Invalid as exc:return self.send(400,{'error':str(exc)})
                    except OSError:return self.send(503,{'error':'handbook_write_failed'})
                    return self.send(200,{'version':saved,'topics':len(data['topics'])})
                if self.path=='/chat-orders':
                    if not isinstance(data,dict) or set(data)!={'days'} or type(data['days']) is not int or not 1<=data['days']<=30:raise ValueError()
                elif self.path=='/nudge':
                    ids=data.get('product_ids') if isinstance(data,dict) and set(data)=={'product_ids'} else None
                    if not isinstance(ids,list) or not 1<=len(ids)<=12 or any(type(i) is not int or not 1<=i<=10**16 for i in ids):raise ValueError()
                elif self.path=='/discover':
                    if isinstance(data,dict) and type(data.get('heel_cm')) is int:data=dict(data,heel_cm=float(data['heel_cm']))
                    allowed={'query','collection','model_code','size','color','heel_cm','category','occasion','limit'}
                    if not isinstance(data,dict) or set(data)-allowed or 'size' not in data:raise ValueError()
                    tools.validate(data,{'query':(str,1,120),'collection':(str,1,120),'model_code':(str,1,32),'size':(int,35,43),'color':(str,1,40),'heel_cm':(float,0,15),'category':(str,1,60),'occasion':(str,1,60),'limit':(int,1,4)})
                elif self.path=='/catalog-search':
                    if not isinstance(data,dict) or set(data)!={'heel_cm','size','limit'}:raise ValueError()
                    tools.validate(data,{'heel_cm':(float,0,15),'size':(int,35,43),'limit':(int,1,4)})
                elif not isinstance(data,dict) or set(data)-{'model_code','size','color'} or not {'model_code','size'}<=set(data):raise ValueError()
                if self.path=='/stock':tools.validate(data,{'model_code':(str,1,32),'size':(int,35,43),'color':(str,1,40)})
            except (ValueError,TypeError):return self.send(400,{'error':'invalid_scope'})
            if self.path=='/chat-orders':
                try:
                    import chat_orders
                    if not chat_orders.enabled():return self.send(200,{'enabled':False})
                    return self.send(200,{'enabled':True,**chat_orders.recent(data['days'])})
                except Exception:return self.send(503,{'error':'source_unavailable'})
            if self.path=='/nudge':
                try:
                    import promotions
                    return self.send(200,{'offers':promotions.nudge(data['product_ids'],wait=3) if promotions.enabled() else []})
                except Exception:return self.send(503,{'error':'source_unavailable'})
            try:
                if self.path=='/stock':tools.catalog.restore()
                else:
                    with restore_lock:
                        if time.monotonic()-restored[0]>=5:
                            tools.catalog.restore();restored[0]=time.monotonic()
                if self.path=='/discover':
                    import product_discovery
                    self.send(200,product_discovery.lookup(data,tools))
                else:self.send(200,tools.dispatch('search_products',data if self.path=='/catalog-search' else {**data,'check_stock':True}))
            except Exception:self.send(503,{'error':'source_unavailable'})
    return ThreadingHTTPServer(address,Handler)

def start():
    server=make_server()
    # Keep this process's catalog warm too. Without it the first lookup after a
    # quiet period found the snapshot older than 300s and reported "partial".
    import merly_tools;merly_tools.catalog.start()
    threading.Thread(target=server.serve_forever,daemon=True,name='merly-stock-probe').start()
    print(json.dumps({'status':'readonly_stock_probe_ready','port':8644}),flush=True)
    return server
