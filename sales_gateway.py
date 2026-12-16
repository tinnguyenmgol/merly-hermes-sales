"""Authenticated pilot. Only standalone complete shortcuts skip Hermes; Hermes owns free-form dialogue."""
import hmac,json,os,time,secrets,logging,re,sqlite3
from pathlib import Path
import hermes_client,state
import explicit_stock,fast_limits,dialogue
import public_chat,customer_listing,learning_events,insights,quick_replies,owner_settings
LOGGER=logging.getLogger('merly.gateway')
LOGGER.setLevel(logging.INFO)
if not LOGGER.hasHandlers():LOGGER.addHandler(logging.StreamHandler())
WEB=Path(__file__).resolve().with_name('pilot-web')
SECURITY=[('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),('X-Frame-Options','DENY'),('Permissions-Policy','camera=(), microphone=(), geolocation=()'),('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")]
ASSETS={'/admin':('admin.html','text/html; charset=utf-8'),'/admin.js':('admin.js','application/javascript; charset=utf-8'),'/admin.css':('admin.css','text/css; charset=utf-8'),'/operator':('index.html','text/html; charset=utf-8'),'/':('index.html','text/html; charset=utf-8'),'/pilot.js':('pilot.js','application/javascript; charset=utf-8'),'/pilot.css':('pilot.css','text/css; charset=utf-8'),'/favicon.ico':('../public-web/favicon.ico','image/x-icon')}
ADVISE_MARK='(Khách vừa xem thẻ còn hàng; trợ lý gửi lời tư vấn chọn mẫu và đặt hàng.)'
ADVISE_TASK=(
 '[Ứng dụng chat gửi, không phải lời khách gõ] Khách vừa bấm chọn size và đã thấy các thẻ còn hàng ở lượt trước '
 '(mỗi thẻ có nút "Thêm vào giỏ"). Viết MỘT tin ngắn 2–4 câu, xưng "em", gọi khách là "chị":\n'
 '1) Gợi ý 1–2 lựa chọn trong các thẻ vừa hiển thị và vì sao hợp (màu dễ phối, chiều cao gót, dịp dùng…). '
 'Chỉ dùng thông tin có trong thẻ/lịch sử; không khẳng định thêm điều gì về tồn kho.\n'
 '2) Nếu thẻ có offers (chương trình khuyến mãi đang chạy cho mẫu đó) thì nói chương trình đó: mức giảm và hạn dùng. '
 'Nếu không có, gọi get_policy để lấy đúng MỘT quyền lợi có nguồn và nói ngắn gọn bằng lời của em — ưu tiên new_customer '
 '(tạo tài khoản khi đặt đơn để được giảm giá), nếu không có thì shipping hoặc size_exchange. Không bịa con số.\n'
 '3) Kết bằng lời mời chị bấm "Thêm vào giỏ" trên thẻ rồi "Thanh toán ngay".\n'
 'Không tra kho lại, không liệt kê lại toàn bộ thẻ, không dán link, không hỏi lại size.')

NUDGE_MARK='(Ứng dụng chat tự gửi ưu đãi sau khi khách xem thẻ sản phẩm.)'
def nudge_text(offers):
    lines=['Chị ơi, mẫu chị vừa xem đang có thêm ưu đãi ạ:']
    for o in offers:
        until=' (đến '+o['ends_on']+')' if o.get('ends_on') else ''
        if o['kind']=='code':lines.append('• Mã '+o['code']+': '+o['benefit']+until+', nhập mã ở bước thanh toán.')
        else:lines.append('• '+o['label']+': tặng kèm quà'+until+'.')
    if any(o['kind']=='code' for o in offers):lines.append('Mã có thể kèm điều kiện; hệ thống sẽ kiểm tra khi chị thanh toán.')
    lines.append('Chị ưng mẫu nào thì bấm "Thêm vào giỏ" trên thẻ để giữ size nhé.')
    return '\n'.join(lines)

def nudge_task(offers):
    lines=[]
    for o in offers:
        until=', hạn đến '+o['ends_on'] if o.get('ends_on') else ''
        lines.append('- Mã '+o['code']+': '+o['benefit']+until if o['kind']=='code' else '- Chương trình "'+o['label']+'": tặng kèm quà'+until)
    return ('[Ứng dụng chat gửi, không phải lời khách gõ] Khách đã xem các thẻ sản phẩm còn hàng một lúc mà chưa thêm vào giỏ. '
            'Viết MỘT tin ngắn 2–3 câu, xưng "em", gọi khách là "chị", giới thiệu đúng các ưu đãi dưới đây cho mẫu chị vừa xem. '
            'Giữ nguyên mã, mức giảm và hạn; không thêm ưu đãi nào khác; với mã thì nhắc nhập ở bước thanh toán và có thể kèm điều kiện. '
            'Kết bằng lời mời bấm "Thêm vào giỏ" trên thẻ. Không gọi công cụ, không dán link, không liệt kê lại thẻ.\n'+'\n'.join(lines))

def nudge_faithful(text,offers):
    """Use the AI wording only if every code and every number it was given
    survives verbatim (otherwise the template is sent)."""
    if not isinstance(text,str) or not 20<=len(text)<=700 or re.search(r'https?://|www\.',text):return False
    allowed=set()
    for o in offers:
        if o['kind']=='code' and o['code'].lower() not in text.lower():return False
        for number in re.findall(r'[0-9][0-9.]*',o['benefit']):
            allowed.add(number)
            if not re.search(r'(?<![0-9A-Za-z.])'+re.escape(number)+r'(?![0-9A-Za-z])',text):return False
    # No discount figure the offers did not give (e.g. an invented "giảm 30%").
    for number in re.findall(r'(?<![0-9A-Za-z.])([0-9][0-9.]*)\s*(?:%|đ|k\b|nghìn|ngàn)',text):
        if number not in allowed:return False
    return True

def settings_api(env,result):
    try:
        if env.get('REQUEST_METHOD')=='GET':return result('200 OK',{'settings':owner_settings.get(),'limits':{k:list(v) for k,v in owner_settings.LIMITS.items()}})
        if env.get('REQUEST_METHOD')!='POST' or env.get('CONTENT_TYPE','').split(';')[0]!='application/json':return result('400 Bad Request',{'error':'invalid_request'})
        n=int(env.get('CONTENT_LENGTH','0'))
        if not 0<n<=1024:raise ValueError()
        return result('200 OK',{'settings':owner_settings.update(json.loads(env['wsgi.input'].read(n)))})
    except owner_settings.SettingsError as exc:return result('400 Bad Request',{'error':str(exc)})
    except (ValueError,TypeError):return result('400 Bad Request',{'error':'invalid_request'})
    except (sqlite3.Error,OSError):return result('503 Service Unavailable',{'error':'settings_unavailable'})

def lesson_api(env,result):
    """Owner "Dạy bot" API (behind the admin key): list, draft from a real
    conversation + feedback, edit, replay on past chats, switch on/off, delete."""
    import lessons
    path=env.get('PATH_INFO');method=env.get('REQUEST_METHOD')
    try:
        if path=='/api/admin/lessons' and method=='GET':return result('200 OK',{'lessons':lessons.listing(),'max_active':lessons.MAX_ACTIVE})
        if method!='POST':return result('405 Method Not Allowed',{'error':'post_required'})
        if env.get('CONTENT_TYPE','').split(';')[0]!='application/json':return result('415 Unsupported Media Type',{'error':'json_required'})
        n=int(env.get('CONTENT_LENGTH','0'))
        if not 0<n<=4096:return result('413 Content Too Large',{'error':'body_limit'})
        data=json.loads(env['wsgi.input'].read(n))
        if not isinstance(data,dict):raise ValueError()
        lid=data.get('id')
        if path!='/api/admin/lessons/draft' and (type(lid) is not int or lid<1):raise ValueError()
        if path=='/api/admin/lessons/draft':return result('200 OK',lessons.draft(data.get('session'),data.get('feedback'),hermes_client.write_lesson))
        if path=='/api/admin/lessons/edit':return result('200 OK',lessons.edit(lid,data.get('instruction')))
        if path=='/api/admin/lessons/status':return result('200 OK',lessons.set_status(lid,data.get('status')))
        if path=='/api/admin/lessons/replay':
            lessons.run_replay(lid,hermes_client.replay);return result('202 Accepted',lessons.get(lid))
        if path=='/api/admin/lessons/delete':
            lessons.delete(lid);return result('200 OK',{'deleted':lid})
        return result('404 Not Found',{'error':'not_found'})
    except lessons.LessonError as exc:return result('404 Not Found' if str(exc)=='not_found' else '400 Bad Request',{'error':str(exc),**({'detail':exc.detail} if exc.detail else {})})
    except (ValueError,TypeError,KeyError):return result('400 Bad Request',{'error':'invalid_request'})
    except hermes_client.HermesError as exc:return result('503 Service Unavailable',{'error':'writer_unavailable','reason':str(exc)[:40]})
    except (sqlite3.Error,OSError):
        LOGGER.warning('MERLY_LESSONS_FAILED');return result('503 Service Unavailable',{'error':'lessons_unavailable'})

def handbook_api(env,result):
    """Owner "Sổ tay phối đồ" API (behind the admin key): list (+ resync), AI draft
    from notes, edit, switch on/off, delete. Changes are pushed to hermes-sales."""
    import handbook
    path=env.get('PATH_INFO');method=env.get('REQUEST_METHOD');push=hermes_client.push_handbook
    try:
        if path=='/api/admin/handbook' and method=='GET':
            state=handbook.sync(push)
            return result('200 OK',{'topics':handbook.listing(),'sync':state})
        if method!='POST':return result('405 Method Not Allowed',{'error':'post_required'})
        if env.get('CONTENT_TYPE','').split(';')[0]!='application/json':return result('415 Unsupported Media Type',{'error':'json_required'})
        n=int(env.get('CONTENT_LENGTH','0'))
        if not 0<n<=32768:return result('413 Content Too Large',{'error':'body_limit'})
        data=json.loads(env['wsgi.input'].read(n))
        if not isinstance(data,dict):raise ValueError()
        if path=='/api/admin/handbook/draft':return result('200 OK',handbook.draft(data.get('notes'),hermes_client.write_lesson,data.get('title') or ''))
        tid=data.get('id')
        if type(tid) is not int or tid<1:raise ValueError()
        if path=='/api/admin/handbook/edit':return result('200 OK',{**handbook.edit(tid,data,push),'sync':handbook.status()})
        if path=='/api/admin/handbook/status':return result('200 OK',{**handbook.set_status(tid,data.get('status'),push),'sync':handbook.status()})
        if path=='/api/admin/handbook/delete':
            handbook.delete(tid,push);return result('200 OK',{'deleted':tid,'sync':handbook.status()})
        return result('404 Not Found',{'error':'not_found'})
    except handbook.Invalid as exc:return result('404 Not Found' if str(exc)=='not_found' else '400 Bad Request',{'error':str(exc),**({'detail':exc.detail} if exc.detail else {})})
    except (ValueError,TypeError,KeyError):return result('400 Bad Request',{'error':'invalid_request'})
    except hermes_client.HermesError as exc:return result('503 Service Unavailable',{'error':'writer_unavailable','reason':str(exc)[:40]})
    except (sqlite3.Error,OSError):
        LOGGER.warning('MERLY_HANDBOOK_FAILED');return result('503 Service Unavailable',{'error':'handbook_unavailable'})

def application(env,start):
    def result(code,data,cookie=None):
        body=json.dumps(data,ensure_ascii=False).encode();headers=[('Content-Type','application/json; charset=utf-8'),('Content-Length',str(len(body))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff')]
        if isinstance(data.get('retry_after'),int):headers.append(('Retry-After',str(data['retry_after'])))
        if cookie:headers.append(('Set-Cookie','merly_hermes_pilot='+cookie+'; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=1800'))
        start(code,headers);return [body]
    public=public_chat.handle(env,start,application)
    if public is not None:return public
    asset=ASSETS.get(env.get('PATH_INFO'))
    if asset and env.get('REQUEST_METHOD')=='GET':
        body=(WEB/asset[0]).read_bytes()
        start('200 OK',[('Content-Type',asset[1]),('Content-Length',str(len(body))),('Cache-Control','no-store'),*SECURITY])
        return [body]
    key=os.getenv('PILOT_ACCESS_KEY','')
    if len(key)<32:return result('503 Service Unavailable',{'error':'pilot_key_not_configured'})
    if not hmac.compare_digest(env.get('HTTP_AUTHORIZATION','').encode(),('Bearer '+key).encode()):return result('401 Unauthorized',{'error':'unauthorized'})
    if env.get('PATH_INFO') in ('/api/admin/insights','/api/admin/conversation') and env.get('REQUEST_METHOD')=='GET':
        import insights_report,urllib.parse,re as _re
        query=urllib.parse.parse_qs(env.get('QUERY_STRING',''),max_num_fields=4)
        try:
            if env['PATH_INFO']=='/api/admin/conversation':
                session=(query.get('session') or [''])[0]
                if not _re.fullmatch(r'[0-9a-f]{16}',session):return result('400 Bad Request',{'error':'invalid_session'})
                rows=insights_report.conversation(session,50) if insights.path().exists() else []
                return result('200 OK',{'session':session,'turns':rows})
            days=(query.get('days') or ['7'])[0];chats=(query.get('chats') or ['10'])[0]
            if not (days.isdecimal() and 1<=int(days)<=365 and chats.isdecimal() and int(chats)<=20):return result('400 Bad Request',{'error':'invalid_range'})
            return result('200 OK',insights_report.dashboard(int(days),int(chats)))
        except (sqlite3.Error,OSError,ValueError):
            logging.getLogger('merly.gateway').warning('MERLY_INSIGHTS_DASHBOARD_FAILED')
            return result('503 Service Unavailable',{'error':'insights_unavailable'})
    if env.get('PATH_INFO')=='/api/admin/orders' and env.get('REQUEST_METHOD')=='GET':
        import urllib.parse
        days=(urllib.parse.parse_qs(env.get('QUERY_STRING',''),max_num_fields=2).get('days') or ['7'])[0]
        if not (days.isdecimal() and 1<=int(days)<=30):return result('400 Bad Request',{'error':'invalid_range'})
        try:return result('200 OK',hermes_client.chat_orders(int(days)))
        except hermes_client.HermesError:
            logging.getLogger('merly.gateway').warning('MERLY_CHAT_ORDERS_FAILED')
            return result('503 Service Unavailable',{'error':'orders_unavailable'})
    if env.get('PATH_INFO','').startswith('/api/admin/lessons'):return lesson_api(env,result)
    if env.get('PATH_INFO','').startswith('/api/admin/handbook'):return handbook_api(env,result)
    if env.get('PATH_INFO')=='/api/admin/settings':return settings_api(env,result)
    if env.get('PATH_INFO')=='/health' and env.get('REQUEST_METHOD')=='GET':return result('200 OK',{'hermes_configured':hermes_client.configured(),'pilot_only':True})
    if env.get('PATH_INFO')=='/api/readiness' and env.get('REQUEST_METHOD')=='GET':
        missing=[k for k in ('HERMES_SALES_ISOLATION_APPROVED','HERMES_CUSTOMER_DATA_APPROVED','HERMES_MODEL_COST_APPROVED') if os.getenv(k)!='1']
        if missing:return result('503 Service Unavailable',{'error':'sales_not_approved_or_configured','missing_approvals':missing})
        try:
            hermes_client.audit()
            return result('200 OK',{'ready':True,'model_inference_tested':False,'pilot_only':True})
        except hermes_client.HermesError:
            return result('503 Service Unavailable',{'error':'sales_not_approved_or_configured','ready':False})
        except Exception:return result('503 Service Unavailable',{'error':'pilot_unavailable','ready':False})
    if env.get('PATH_INFO')=='/api/logout' and env.get('REQUEST_METHOD')=='POST':
        try:
            if env.get('HTTP_COOKIE'):
                _,sid=state.identity(env['HTTP_COOKIE']);state.clear(sid);dialogue.forget(sid)
        except Exception:return result('503 Service Unavailable',{'error':'pilot_unavailable'})
        body=json.dumps({'status':'logged_out'}).encode()
        start('200 OK',[('Content-Type','application/json'),('Content-Length',str(len(body))),('Cache-Control','no-store'),('Set-Cookie','merly_hermes_pilot=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0'),*SECURITY])
        return [body]
    if env.get('PATH_INFO') not in ('/api/chat','/api/stock-check'):return result('404 Not Found',{'error':'not_found'})
    if env.get('REQUEST_METHOD')!='POST':return result('405 Method Not Allowed',{'error':'post_required'})
    if env.get('CONTENT_TYPE','').split(';')[0]!='application/json':return result('415 Unsupported Media Type',{'error':'json_required'})
    try:
        n=int(env.get('CONTENT_LENGTH','0'))
        if not 0<n<=8192:return result('413 Content Too Large',{'error':'body_limit'})
        data=json.loads(env['wsgi.input'].read(n))
        probe=env.get('PATH_INFO')=='/api/stock-check'
        if probe:
            if not isinstance(data,dict) or set(data)-{'model_code','size','color'} or not {'model_code','size'}<=set(data):raise ValueError()
            if not isinstance(data['model_code'],str) or not 1<=len(data['model_code'])<=32 or type(data['size']) is not int or not 35<=data['size']<=43:raise ValueError()
            if 'color' in data and (not isinstance(data['color'],str) or not 1<=len(data['color'])<=40):raise ValueError()
        elif isinstance(data,dict) and data=={'advise':True}:pass
        elif isinstance(data,dict) and set(data)=={'nudge','product_ids'} and data['nudge'] is True:
            ids=data['product_ids']
            if not isinstance(ids,list) or not 1<=len(ids)<=12 or any(type(i) is not int or not 1<=i<=10**16 for i in ids):raise ValueError()
        elif not isinstance(data,dict) or 'message' not in data or set(data)-{'message','fast'} or ('fast' in data and data['fast'] is not True) or not isinstance(data['message'],str) or not data['message'].strip() or len(data['message'])>1000:raise ValueError()
    except (ValueError,TypeError):return result('400 Bad Request',{'error':'invalid_message'})
    if not hermes_client.configured():return result('503 Service Unavailable',{'error':'hermes_not_approved_or_configured'})
    turn_started=time.monotonic()
    diagnostic_id=secrets.token_hex(8)
    sid=None
    advise=not probe and data=={'advise':True}
    nudge=not probe and data.get('nudge') is True
    fast=not probe and data.get('fast') is True
    visitor_message=ADVISE_MARK if advise else NUDGE_MARK if nudge else data['message'] if not probe else 'Tra tồn theo lựa chọn: '+json.dumps(data,ensure_ascii=False)
    channel='probe' if probe else 'advise' if advise else 'nudge' if nudge else 'web'
    def elapsed():return round((time.monotonic()-turn_started)*1000)
    try:
        token,sid=state.identity(env.get('HTTP_COOKIE'))
        def limited(error,retry=1):
            insights.record_failure(sid,visitor_message,error,status='limited',channel=channel,elapsed_ms=elapsed())
            return result('429 Too Many Requests',{'error':error,'retry_after':retry,'retry_automatically':False})
        with fast_limits.session(sid) as acquired:
            if not acquired:return limited('turn_in_progress')
            cid=state.touch(sid)
            def deliver(answer,trace=None):
                original=answer
                answer=customer_listing.project(answer)
                message=visitor_message
                # A size-chip result with in-stock cards earns one follow-up AI
                # advice turn (the page asks for it right after showing cards).
                advisable=fast and bool(customer_listing.positive_rows(answer.get('stock_options')))
                dialogue.record(sid,message,answer,advisable=advisable)
                if fast:answer['advice_available']=advisable
                # Cards on screen: tell the page when to ask for the offer note
                # (owner settings on /admin; absent = no nudge).
                if not advise and not nudge and customer_listing.positive_rows(answer.get('stock_options')):
                    conf=owner_settings.get()
                    if conf['nudge_enabled'] and (conf['nudge_codes'] or conf['nudge_gifts']):answer['nudge_after']=conf['nudge_after_seconds']
                # Buttons under the reply: the AI's own choices, else simple rules.
                if not advise:
                    options=quick_replies.clean(answer.get('suggestions'),9) or quick_replies.for_answer({**answer,'stock_options':original.get('stock_options')})
                    if options:answer['suggestions']=options
                    else:answer.pop('suggestions',None)
                insights.record(sid,message,original,answer,trace,channel=channel,elapsed_ms=elapsed())
                answer['diagnostic_id']=diagnostic_id
                learning_events.emit(diagnostic_id,answer,trace)
                logging.getLogger('merly.gateway').info('MERLY_CHAT_COMPLETED %s',json.dumps({'diagnostic_id':diagnostic_id,'engine':answer.get('engine'),'answer_mode':answer.get('answer_mode'),'knowledge_revision':answer.get('knowledge_revision'),'elapsed_ms':round((time.monotonic()-turn_started)*1000),**(trace or {})}))
                return result('200 OK',answer,token)
            # All policy/free-form language reaches Hermes, never phrase lookup.
            # Literal stock requests ("mã 1676 size 38 còn màu gì") also go to the
            # AI first, so it can suggest alternatives and help the customer decide
            # (owner request). The deterministic Haravan shortcut answers them only
            # when the AI is limited or fails, and always for the structured probe.
            if advise and not dialogue.claim_advice(sid):return result('409 Conflict',{'error':'nothing_to_advise'})
            if nudge:
                # Timed note after product cards (owner settings on /admin):
                # website codes / gift programs for the models just shown, once per
                # session. The AI words it; the fixed template is the fallback.
                conf=owner_settings.get()
                kinds={k for k,on in (('code',conf['nudge_codes']),('gift',conf['nudge_gifts'])) if on}
                offers=[o for o in hermes_client.nudge_offers(sorted(set(data['product_ids']))) if o['kind'] in kinds] if conf['nudge_enabled'] and kinds else []
                if not offers:return result('200 OK',{'nudge':False},token)
                if not dialogue.claim_nudge(sid):return result('409 Conflict',{'error':'already_nudged'})
                text,usage=nudge_text(offers),None
                if conf['nudge_ai']:
                    with fast_limits.slot('AI') as available:
                        reservation=state.reserve_checked(sid) if available else {'available':False}
                        if reservation['available']:
                            try:
                                reply=hermes_client.chat(nudge_task(offers),'merly-sales:web:'+sid,cid,advise=True)
                                usage=reply.get('_usage')
                                if nudge_faithful(reply['reply'],offers):text=reply['reply'];state.save(sid,reply['conversation_id'])
                            except hermes_client.HermesError as exc:usage=getattr(exc,'usage',None)
                return deliver({'reply':text,'engine':'promotions-nudge','nudge':True,'answer_mode':'native','needs_clarification':False,'lookup_incomplete':False},{'usage':usage} if usage else None)
            scope=None if advise else data if probe else explicit_stock.parse(data['message'])
            def shortcut():
                with fast_limits.slot('STOCK') as available:
                    if not available:return limited('stock_capacity')
                    rate=state.resource('STOCK')
                    if not rate['available']:return limited('stock_rate_limit',rate['retry_after'])
                    direct=hermes_client.probe_stock(scope)
                    if isinstance(direct.get('stock_options'),dict):direct['stock_options']['resolution_path']='direct_haravan'
                    return deliver(direct)
            if scope is not None and (probe or fast or os.getenv('MERLY_STOCK_VIA_AI','1')!='1'):return shortcut()
            with fast_limits.queued_slot('AI',sid,join=scope is None) as turn:
                if not turn['ok']:
                    if scope is not None:return shortcut()
                    # In line: tell the page its place; it asks again by itself.
                    # Not logged per re-ask, only the final outcome counts.
                    if 'position' in turn:return result('429 Too Many Requests',{'error':'ai_queued','position':turn['position'],'retry_after':turn['retry_after'],'retry_automatically':True})
                    logging.getLogger('merly.gateway').info('MERLY_AI_QUEUE_GAVE_UP %s',json.dumps({'diagnostic_id':diagnostic_id,'reason':'wait_expired' if turn.get('expired') else 'line_full'}))
                    return limited('ai_capacity')
                if turn.get('waited'):logging.getLogger('merly.gateway').info('MERLY_AI_QUEUE_SERVED %s',json.dumps({'diagnostic_id':diagnostic_id,'waited_ms':round(turn['waited']*1000)}))
                reservation=state.reserve_checked(sid)
                if not reservation['available']:return shortcut() if scope is not None else limited(reservation['reason'],reservation['retry_after'])
                try:reply=hermes_client.chat(ADVISE_TASK if advise else data['message'],'merly-sales:web:'+sid,cid,**({'advise':True} if advise else {}))
                except hermes_client.HermesError as exc:
                    if scope is None:raise
                    logging.getLogger('merly.gateway').warning('MERLY_STOCK_AI_FALLBACK %s',json.dumps({'diagnostic_id':diagnostic_id,'reason_code':str(exc) if re.fullmatch(r'[a-z0-9_]{1,40}',str(exc)) else 'unclassified'}))
                    return shortcut()
                state.save(sid,reply['conversation_id'])
                body={'reply':reply['reply'],'engine':'hermes','source_links':reply.get('source_links',[]),'needs_clarification':reply.get('needs_clarification') is True,'lookup_incomplete':reply.get('lookup_incomplete') is True,'answer_mode':reply.get('answer_mode','native')}
                # Advice follows cards already on screen: text only, no repeat cards.
                for key in () if advise else ('stock_options','products','quotes','suggestions'):
                    if key in reply:body[key]=reply[key]
                if advise:body.update(lookup_incomplete=False,needs_clarification=False,advice=True)
                for key in ('knowledge_revision','approved_policy_topics'):
                    if key in reply:body[key]=reply[key]
                return deliver(body,{'tools_used':reply.get('_tools_used',[]),'policy_topics':reply.get('_policy_topics',[]),'guard_reasons':reply.get('_guard_reasons',[]),'deferred_guard_reasons':reply.get('_deferred_guard_reasons',[]),'recovered_reasons':reply.get('_recovered_reasons',[]),'repair_attempts':reply.get('_repair_attempts',0),'repair_skipped_reason':reply.get('_repair_skipped_reason') if reply.get('_repair_skipped_reason') in ('source_evidence_incomplete','repeated_argument_failures') else '','history_messages':reply.get('_history_messages',0),'size_reference_attached':reply.get('_size_reference_attached') is True,'lookup_diagnostics':reply.get('_lookup_diagnostics',[]),'tool_diagnostics':reply.get('_tool_diagnostics',[]),'usage':reply.get('_usage'),'dialogue_contract_version':1})
    except hermes_client.HermesError as exc:
        code=str(exc)
        allowed={'invalid_agent_settings','knowledge_context_invalid','stock_probe_unavailable','hermes_timeout','hermes_unavailable','turn_not_completed','response_limit','invalid_response','invalid_response_id','missing_final_message','invalid_answer','sales_not_approved_or_configured','responses_not_supported','tool_discovery_unavailable','invalid_tool_inventory','unsafe_enabled_toolset','sales_runtime_attestation_required','invalid_sales_endpoint','https_required'}
        if code not in allowed and not re.fullmatch(r'hermes_http_[1-5][0-9]{2}',code):code='unclassified_hermes_error'
        status=getattr(exc,'response_status','not_available')
        if status not in ('failed','cancelled','in_progress','incomplete','queued','unrecognized'):status='not_available'
        provider=getattr(exc,'provider_reason','not_available')
        if provider not in hermes_client.PROVIDER_REASONS:provider='not_available'
        logging.getLogger('merly.gateway').error('MERLY_CHAT_FAILED %s',json.dumps({'diagnostic_id':diagnostic_id,'reason_code':code,'response_status':status,'provider_reason':provider,'elapsed_ms':round((time.monotonic()-turn_started)*1000)}))
        learning_events.emit(diagnostic_id,failure=code)
        if sid:insights.record_failure(sid,visitor_message,code,channel=channel,elapsed_ms=elapsed(),usage=getattr(exc,'usage',None))
        return result('503 Service Unavailable',{'error':'hermes_unavailable','reason_code':code,'provider_reason':provider,'diagnostic_id':diagnostic_id,'retry_automatically':False})
    except Exception:
        logging.getLogger('merly.gateway').error('MERLY_CHAT_FAILED %s',json.dumps({'diagnostic_id':diagnostic_id,'reason_code':'pilot_unavailable','elapsed_ms':round((time.monotonic()-turn_started)*1000)}))
        learning_events.emit(diagnostic_id,failure='pilot_unavailable')
        if sid:insights.record_failure(sid,visitor_message,'pilot_unavailable',channel=channel,elapsed_ms=elapsed())
        return result('503 Service Unavailable',{'error':'pilot_unavailable','diagnostic_id':diagnostic_id,'retry_automatically':False})
