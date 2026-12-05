"""GET-only approved summaries, not a checkout eligibility engine."""
import argparse,json,re,threading,time,unicodedata,urllib.error,urllib.request
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
from pathlib import Path
import catalog,haravan_client as h
LOCK=threading.Lock();CACHE={};TTL=60
CONFIG=Path(__file__).resolve().parent/'promotions-public.json'

def interested(message,state=None):
    if state and state.get('_dialog',{}).get('topic')=='promotions' and any(w in catalog.norm(message) for w in ('cong don','ap dung','het han','dieu kien','ma nao','ma nay','toi thieu')):return True
    return bool(re.search(r'\b(?:khuyen mai|uu dai|giam gia|ma giam|voucher|coupon|sale)\b',catalog.norm(message)))

def config():
    try:
        c=json.loads(CONFIG.read_text())
        if not isinstance(c,dict) or c.get('approved') is not True:return []
        pairs=[]
        for resource in ('promotions','discounts'):
            values=c.get(resource,[])
            if not isinstance(values,list):raise ValueError()
            for value in values:
                if isinstance(value,bool) or not isinstance(value,int) or not 1<=value<=9999999999999999:raise ValueError()
                if (resource,value) not in pairs:pairs.append((resource,value))
        if len(pairs)>3:raise ValueError()
        return pairs
    except (ValueError,OSError,TypeError):return []

def number(v):
    if isinstance(v,bool):raise ValueError()
    try:d=Decimal(str(v))
    except InvalidOperation:raise ValueError() from None
    if not d.is_finite() or d<0 or d>10**12:raise ValueError()
    return d

def date(v):
    if v is None:return None
    if not isinstance(v,str) or not v:raise ValueError()
    d=datetime.fromisoformat(v.replace('Z','+00:00'))
    if d.tzinfo is None:raise ValueError()
    return d.astimezone(timezone.utc)

def summary(row,resource,identity,now,hint=None):
    if not isinstance(row,dict) or type(row.get('id')) is not int or row['id']!=identity:raise ValueError()
    if row.get('status')!='enabled':return None
    start=date(row.get('starts_at'));end=date(row.get('ends_at'))
    if (start and now<start) or (end and now>=end):return None
    if row.get('set_time_active') is True and not start:raise ValueError()
    channels=row.get('entitled_channels')
    if row.get('channels_selection') not in (None,'all') and (not isinstance(channels,list) or 'web' not in channels):return None
    if row.get('channel') not in (None,'web'):return None
    if isinstance(channels,list) and channels and 'web' not in channels:return None
    if resource=='discounts' and row.get('usage_limit') is not None:
        cap=number(row['usage_limit']);used=number(row.get('times_used'))
        if cap>0 and used>=cap:return None
    kind=row.get('discount_type');value=number(row.get('value',0))
    # Gift programs ("Mua 1 tặng 3", "Mua là có quà"): Haravan leaves the type
    # empty or names it gift/buy_x_get_y; the program name says what is given.
    gift=resource=='promotions' and (kind in (None,'') or (isinstance(kind,str) and re.search('gift|buy_x|bxgy',kind,re.I)))
    if gift:benefit='Tặng kèm quà'
    elif kind=='percentage':
        if not 0<value<=100:raise ValueError()
        benefit=f'Giảm {value.normalize():f}%'
    elif kind in ('fixed_amount','same_price'):
        if value!=value.to_integral_value():raise ValueError()
        benefit=('Giảm ' if kind=='fixed_amount' else 'Đồng giá ')+f'{int(value):,}'.replace(',','.')+'đ'
    elif kind=='shipping':benefit='Ưu đãi phí vận chuyển'
    elif hint:benefit=web_benefit(hint)
    else:raise ValueError()
    label=row.get('code' if resource=='discounts' else 'name')
    if not isinstance(label,str) or not label.strip() or len(label)>160 or re.search(r'[<>\x00-\x1f]',label):raise ValueError()
    notes=[]
    for field in ('minimum_order_amount','order_over'):
        if row.get(field) is not None and number(row[field]):
            amount=number(row[field]);notes.append('Ngưỡng giá trị đơn ghi nhận: '+f'{amount:,.0f}'.replace(',','.')+'đ; cần đối chiếu cách tính và điều kiện cụ thể')
    if row.get('applies_to_resource') or row.get('products_selection') not in (None,'all') or any(row.get(k) for k in ('entitled_product_ids','entitled_variant_ids','entitled_collection_ids','variants')):notes.append('Giới hạn sản phẩm/nhóm sản phẩm')
    if row.get('customers_selection') not in (None,'all') or any(row.get(k) for k in ('applies_customer_group_id','entitled_customer_ids','entitled_customer_segment_ids')):notes.append('Có điều kiện khách hàng')
    if row.get('provinces_selection') not in (None,'all') or row.get('entitled_province_ids'):notes.append('Có điều kiện khu vực')
    if row.get('locations_selection') not in (None,'all') or row.get('entitled_location_ids') or row.get('location_ids'):notes.append('Có điều kiện chi nhánh')
    if row.get('rule_customs') or row.get('applies_to_quantity') or row.get('promotion_apply_type'):notes.append('Có điều kiện bổ sung cần kiểm tra')
    if row.get('usage_limit'):notes.append('Có giới hạn lượt dùng; chưa cam kết còn lượt tại thanh toán')
    if end:notes.append('Mốc kết thúc theo Haravan: '+end.isoformat())
    return {'label':label.strip(),'benefit':benefit,'notes':notes,**({'gift':True} if gift else {})}

def load(pairs):
    key=tuple(pairs);now=time.monotonic()
    # Non-blocking single flight: do not queue customer requests behind Haravan.
    if not LOCK.acquire(blocking=False):raise h.HaravanError('promotion_busy')
    try:
        if CACHE.get('key')==key and now-CACHE.get('ts',0)<TTL:
            if CACHE.get('error'):raise h.HaravanError('promotion_unavailable')
            return CACHE['rows']
        CACHE.clear();CACHE.update(key=key,ts=now,error=True)
        rows=[]
        for resource,identity in pairs:
            result=h.get(resource+'/'+str(identity),{})
            row=result.get('promotion' if resource=='promotions' else 'discount')
            if not isinstance(row,dict) or row.get('id')!=identity:raise h.HaravanError('invalid_promotion')
            rows.append((resource,identity,row))
        CACHE.update(ts=now,error=False,rows=rows)
        return rows
    finally:LOCK.release()

def respond(message,state):
    if not interested(message,state):return None
    state['_dialog']={'topic':'promotions'};state.pop('_pending_ai',None)
    pairs=config()
    if not pairs:return 'Em chưa có danh sách ưu đãi được duyệt công khai cho chat. Anh/chị nhắn Zalo OA để nhân viên kiểm tra chương trình phù hợp nhé; em chưa xác nhận shop không có khuyến mãi.'
    try:
        rows=load(pairs);now=datetime.now(timezone.utc);items=[]
        for resource,identity,row in rows:
            item=summary(row,resource,identity,now)
            if item:items.append(item)
    except (h.HaravanError,ValueError,TypeError,KeyError):
        return 'Em tạm chưa xác minh được ưu đãi từ Haravan. Anh/chị nhắn Zalo OA để kiểm tra nhé; em chưa xác nhận chương trình hay mã giảm giá áp dụng được.'
    if not items:return 'Trong danh sách đã được duyệt cho chat, em chưa xác minh được ưu đãi đang hiệu lực và có kênh website. Điều này không có nghĩa shop không có chương trình khác; anh/chị nhắn Zalo OA nhé.'
    lines=['Các ưu đãi đã duyệt công khai, để anh/chị tham khảo (dữ liệu cache tối đa 60 giây):']
    for item in items:
        line=item['label']+': '+item['benefit']+'.'
        if item['notes']:line+=' '+'; '.join(item['notes'])+'.'
        lines.append(line)
    lines.append('Em chưa xác nhận áp dụng cho mẫu/đơn của anh/chị, lượt dùng còn lại, cộng dồn hoặc giá sau ưu đãi. Cần đối chiếu sản phẩm, giỏ hàng và điều kiện tại thanh toán/nhân viên; không tự cộng các ưu đãi trên.')
    return '\n'.join(lines)

# --- Monthly website programs -------------------------------------------
# Owner rule (2026-12): the bot reads exactly the programs and codes the website
# shows (admin "Hiển thị trên website" toggle, read from the storefront list),
# then keeps only those running now on the web channel. No manual lists.
INDEX_TTL=300;INDEX_LOCK=threading.Lock();INDEX={'ts':0,'offers':None,'building':False}
LIST_PAGES=5;MEMBER_PAGES=20;VARIANT_LOOKUPS=40
COPY_PREFIX=re.compile(r'^\s*b[aả]n sao (?:t[aạ]o )?t[uừ]\s+',re.I)

def clean_label(label):
    text=COPY_PREFIX.sub('',label).strip()
    return text[:1].upper()+text[1:] if text else label

def _list(resource):
    rows=[]
    for page in range(1,LIST_PAGES+1):
        body=h.get(resource,{'limit':50,'page':page})
        batch=body.get(resource)
        if not isinstance(batch,list):raise h.HaravanError('invalid_promotion_list')
        rows.extend(r for r in batch if isinstance(r,dict) and type(r.get('id')) is int)
        if len(batch)<50:break
    return rows

def _ids(value):
    return {v for v in value if type(v) is int and 0<v<10**16} if isinstance(value,list) else set()

def scope(row):
    """Product ids the program covers, or None when it covers every product."""
    products=_ids(row.get('entitled_product_ids'));variants=_ids(row.get('entitled_variant_ids'));collections=_ids(row.get('entitled_collection_ids'))
    for v in row.get('variants') or []:
        if isinstance(v,dict) and type(v.get('product_id')) is int:products.add(v['product_id'])
    if row.get('applies_to_resource')=='product' and type(row.get('applies_to_id')) is int:products.add(row['applies_to_id'])
    if row.get('applies_to_resource')=='collection' and type(row.get('applies_to_id')) is int:collections.add(row['applies_to_id'])
    if not (products or variants or collections) and row.get('products_selection') in (None,'all') and row.get('applies_to_resource') in (None,''):return None
    for vid in sorted(variants)[:VARIANT_LOOKUPS]:
        variant=h.get('variants/'+str(vid),{}).get('variant')
        if isinstance(variant,dict) and type(variant.get('product_id')) is int:products.add(variant['product_id'])
    for cid in sorted(collections):
        for page in range(1,MEMBER_PAGES+1):
            batch=h.get('products',{'collection_id':cid,'fields':'id','limit':50,'page':page}).get('products')
            if not isinstance(batch,list):raise h.HaravanError('invalid_collection_page')
            products|={p['id'] for p in batch if isinstance(p,dict) and type(p.get('id')) is int}
            if len(batch)<50:break
    if not products:raise ValueError('empty_scope')
    return products

def _date_vn(d):
    return d.astimezone(timezone.utc).strftime('%d/%m/%Y') if d else None

# The website's own list: the Haravan "Display Promotion" app POSTs here and
# Haravan returns only programs/codes whose "Hiển thị trên website" toggle is on
# (personal codes never appear). The bot follows exactly this list.
STOREFRONT='https://merlyshoes.com/promotions.json';STOREFRONT_LIMIT=50
DASHES=re.compile('[\u2010-\u2015-]+')

def key(text):
    text=unicodedata.normalize('NFC',text if isinstance(text,str) else '').casefold()
    return ' '.join(DASHES.sub('-',text).split())

def _minute(value):
    try:d=date(value)
    except (ValueError,TypeError):return None
    return d.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M') if d else None

def storefront():
    """{'promotions'|'discounts': {name_key: {'name','starts'}}} shown on the website."""
    body=json.dumps({'limit':STOREFRONT_LIMIT,'items':[]}).encode()
    req=urllib.request.Request(STOREFRONT,data=body,method='POST',headers={'Content-Type':'application/json','Accept':'application/json','User-Agent':'MerlyChat/1.0'})
    try:
        with urllib.request.build_opener(h.NoRedirect).open(req,timeout=10) as r:raw=r.read(1048577)
    except urllib.error.HTTPError as e:raise h.HaravanError('storefront_http_'+str(e.code)) from None
    except (urllib.error.URLError,TimeoutError,OSError):raise h.HaravanError('storefront_unavailable') from None
    if len(raw)>1048576:raise h.HaravanError('storefront_too_large')
    try:rows=json.loads(raw).get('promotions')
    except (ValueError,AttributeError):raise h.HaravanError('storefront_invalid') from None
    if not isinstance(rows,list):raise h.HaravanError('storefront_invalid')
    shown={'promotions':{},'discounts':{}}
    for r in rows:
        if not isinstance(r,dict) or not isinstance(r.get('ispromotion'),bool) or not isinstance(r.get('code'),str) or not r['code'].strip():continue
        item=shown['promotions' if r['ispromotion'] else 'discounts'].setdefault(key(r['code']),{'name':r['code'].strip(),'starts':set(),'offers':[]})
        if _minute(r.get('startdate')):item['starts'].add(_minute(r.get('startdate')))
        item['offers'].append({'start':_minute(r.get('startdate')),**{k:r.get(k) for k in ('savings','take_type','discount_type')}})
    return shown

def web_benefit(hint):
    """Benefit text from the website row: take_type 2 = %, 1 = đồng;
    discount_type 3 = shipping, 4 = same price (Display Promotion app rules)."""
    value=number(hint.get('savings'));take=hint.get('take_type');kind=hint.get('discount_type')
    if kind==3:return 'Ưu đãi phí vận chuyển'
    if take==2 and kind!=4:
        if not 0<value<=100:raise ValueError()
        return f'Giảm {value.normalize():f}%'
    if take==1:
        if value<=0 or value!=value.to_integral_value():raise ValueError()
        return ('Đồng giá ' if kind==4 else 'Giảm ')+f'{int(value):,}'.replace(',','.')+'đ'
    raise ValueError()

def _hint(shown,resource,row):
    item=(shown or {}).get(resource,{}).get(key(row.get('name') if resource=='promotions' else row.get('code')))
    if not item or not item.get('offers'):return None
    start=_minute(row.get('starts_at'))
    return next((o for o in item['offers'] if o['start'] and o['start']==start),item['offers'][0])

def _code(name):
    rows=h.get('discounts',{'code':name}).get('discounts') or []
    return next((r for r in rows if isinstance(r,dict) and type(r.get('id')) is int and key(r.get('code'))==key(name)),None)

def visible_rows(shown):
    """Admin rows (full details) for what the website shows. Same-name copies
    are told apart by start time when the website gives one."""
    out=[]
    groups={}
    for r in _list('promotions'):
        if key(r.get('name')) in shown['promotions']:groups.setdefault(key(r.get('name')),[]).append(r)
    for k,rows in groups.items():
        starts=shown['promotions'][k]['starts']
        exact=[r for r in rows if _minute(r.get('starts_at')) in starts]
        out+=[('promotions',r) for r in (exact if len(rows)>1 and exact else rows)]
    for item in shown['discounts'].values():
        row=_code(item['name'])
        if row:out.append(('discounts',row))
    return out

def decide(resource,row,now,shown=None):
    """(reads, reason, summary) for one Haravan program/code — the same rule the
    bot uses, so `--inspect` shows the owner exactly what will be said."""
    name=row.get('name') if resource=='promotions' else row.get('code')
    if shown is None:return False,'chưa đọc được danh sách đang hiển thị trên website',None
    if key(name) not in shown[resource]:return False,'không bật "Hiển thị trên website"',None
    if row.get('status')!='enabled':return False,'đang tắt',None
    try:item=summary(row,resource,row['id'],now,_hint(shown,resource,row))
    except (ValueError,TypeError,KeyError):return False,'loại ưu đãi bot chưa đọc được (quà tặng, combo…)',None
    if not item:
        start=date(row.get('starts_at'));end=date(row.get('ends_at'))
        if end and now>=end:return False,'đã hết hạn',None
        if start and now<start:return False,'chưa bắt đầu',None
        return False,'không áp dụng kênh website hoặc hết lượt',None
    rules={r.get('name') for r in row.get('rule_customs') or [] if isinstance(r,dict)}
    if 'time_range' in rules:return False,'chỉ chạy theo khung giờ',None
    if row.get('customers_selection') not in (None,'all'):return False,'chỉ dành cho nhóm khách riêng',None
    return True,'đang chạy trên website',item

def build(now=None):
    now=now or datetime.now(timezone.utc);offers=[];seen=set()
    shown=storefront()
    for resource,row in visible_rows(shown):
        reads,_,item=decide(resource,row,now,shown)
        if not reads:continue
        try:covered=scope(row)
        except (ValueError,TypeError,KeyError,h.HaravanError):continue
        label=clean_label(item['label'])
        key=(label.lower(),item['benefit'],None if covered is None else frozenset(covered))
        if key in seen:continue
        seen.add(key)
        end=date(row.get('ends_at'))
        notes=[n for n in item['notes'] if not n.startswith('Mốc kết thúc') and not n.startswith('Giới hạn sản phẩm')]
        offers.append({'label':label[:120],'benefit':item['benefit'],'ends_on':_date_vn(end),'kind':'code' if resource=='discounts' else 'gift' if item.get('gift') else 'program',
                       **({'code':row['code']} if resource=='discounts' and isinstance(row.get('code'),str) else {}),
                       'notes':notes,'all_products':covered is None,'product_ids':covered})
    return offers

def _refresh():
    try:
        offers=build()
        with INDEX_LOCK:INDEX.update(ts=time.monotonic(),offers=offers,building=False,error=False)
    except (h.HaravanError,ValueError,TypeError,KeyError):
        with INDEX_LOCK:INDEX.update(ts=time.monotonic(),building=False,error=True)

def current(wait=0):
    """Cached offers (None if never loaded). Stale data triggers one background
    refresh; `wait` seconds lets a tool call wait for the first load."""
    with INDEX_LOCK:
        fresh=time.monotonic()-INDEX['ts']<INDEX_TTL
        start=not fresh and not INDEX['building']
        if start:INDEX['building']=True
    if start:threading.Thread(target=_refresh,daemon=True).start()
    deadline=time.monotonic()+wait
    while wait and INDEX['offers'] is None and INDEX['building'] and time.monotonic()<deadline:time.sleep(0.1)
    return INDEX['offers']

def public(offer):
    """What the AI and the page may see about one offer (no product id dump)."""
    out={k:offer[k] for k in ('label','benefit','ends_on','kind','notes') if k in offer}
    if offer.get('code'):out['code']=offer['code']
    out['applies_to']='mọi sản phẩm' if offer['all_products'] else f"{len(offer['product_ids'])} sản phẩm"
    return out

def for_product(product_id,limit=2):
    offers=current() or []
    # Cards show automatic programs only; a code needs typing at checkout, so
    # the AI names it (get_promotions) instead of a card badge.
    hit=[o for o in offers if o['kind'] in ('program','gift') and (o['all_products'] or product_id in o['product_ids'])]
    # Product-specific programs first: they are the reason to buy this model now.
    hit.sort(key=lambda o:(o['all_products'],))
    return [{'label':o['label'],'benefit':o['benefit'],'ends_on':o['ends_on']} for o in hit[:limit]]

def nudge(product_ids,limit=3,wait=0):
    """Owner rule (12/2026): the timed nudge after product cards names only
    website-shown discount CODES and GIFT programs that cover the models the
    customer just saw — never general price-cut programs (already on cards)."""
    ids=set(product_ids)
    hit=[o for o in current(wait) or [] if o['kind'] in ('code','gift') and (o['all_products'] or ids&set(o['product_ids'] or ()))]
    hit.sort(key=lambda o:(o['kind']!='code',o['all_products']))
    return [public(o) for o in hit[:limit]]

def enabled():
    import os
    return os.getenv('MERLY_PROMOTIONS_ENABLED','1')=='1' and bool(os.getenv('HARAVAN_ACCESS_TOKEN','').strip())

def attach(rows):
    """Add matching programs to stock rows (cached index only, never blocks)."""
    if not enabled() or current() is None:return rows
    for row in rows if isinstance(rows,list) else []:
        if isinstance(row,dict) and type(row.get('product_id')) is int:
            found=for_product(row['product_id'])
            if found:row['offers']=found
    return rows

def inspect():
    """Operator view: what the website shows, and for each Haravan program
    whether the bot reads it and why not. Only codes the website itself shows
    are named (personal codes are only counted)."""
    now=datetime.now(timezone.utc)
    try:
        shown=storefront()
        print(json.dumps({'website_hien_thi':{'chuong_trinh':sorted(v['name'] for v in shown['promotions'].values()),'ma':sorted(v['name'] for v in shown['discounts'].values())}},ensure_ascii=False))
    except h.HaravanError as e:
        shown=None;print(json.dumps({'website_hien_thi':'loi','error':str(e)}))
    try:rows=_list('promotions')
    except h.HaravanError as e:print(json.dumps({'resource':'promotions','error':str(e)}));rows=[]
    for r in rows:
        reads,reason,item=decide('promotions',r,now,shown)
        line={'id':r.get('id'),'ten':clean_label(str(r.get('name') or '')),'bot_doc':reads,'ly_do':reason,
              'kenh':r.get('entitled_channels') if r.get('channels_selection') not in (None,'all') else 'tất cả',
              'loai':r.get('discount_type'),'pham_vi_sp':r.get('products_selection') or 'all'}
        if item:line['uu_dai']=item['benefit']
        print(json.dumps(line,ensure_ascii=False))
    for item in (shown or {}).get('discounts',{}).values():
        try:row=_code(item['name'])
        except h.HaravanError as e:print(json.dumps({'ma':item['name'],'error':str(e)}));continue
        if not row:print(json.dumps({'ma':item['name'],'bot_doc':False,'ly_do':'không tìm thấy mã trong Haravan'},ensure_ascii=False));continue
        reads,reason,found=decide('discounts',row,now,shown)
        print(json.dumps({'ma':item['name'],'bot_doc':reads,'ly_do':reason,**({'uu_dai':found['benefit']} if found else {})},ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Operator-only GET permission probe; no coupon/name/customer fields are printed.')
    parser.add_argument('--probe',action='store_true');parser.add_argument('--inspect',action='store_true');args=parser.parse_args()
    if args.inspect:inspect();raise SystemExit(0)
    if not args.probe:parser.error('Use --probe or --inspect in the app terminal.')
    failed=False
    for resource in ('promotions','discounts'):
        try:
            data=h.get(resource,{'limit':5,'page':1}).get(resource)
            if not isinstance(data,list):raise h.HaravanError('invalid_response')
            print(json.dumps({'resource':resource,'permission_probe':'ok','sampled_rows':len(data),'sample_ids':[r.get('id') for r in data if isinstance(r,dict)],'not_a_total':True}))
        except h.HaravanError as e:
            failed=True;print(json.dumps({'resource':resource,'permission_probe':'failed','error':str(e)}))
    raise SystemExit(1 if failed else 0)
