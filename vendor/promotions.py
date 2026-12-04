"""GET-only approved summaries, not a checkout eligibility engine."""
import argparse,json,re,threading,time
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

def summary(row,resource,identity,now):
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
    if kind=='percentage':
        if not 0<value<=100:raise ValueError()
        benefit=f'Giảm {value.normalize():f}%'
    elif kind in ('fixed_amount','same_price'):
        if value!=value.to_integral_value():raise ValueError()
        benefit=('Giảm ' if kind=='fixed_amount' else 'Đồng giá ')+f'{int(value):,}'.replace(',','.')+'đ'
    elif kind=='shipping':benefit='Ưu đãi phí vận chuyển'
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
    return {'label':label.strip(),'benefit':benefit,'notes':notes}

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
# Owner rule (2026-12): the bot reads every program that is running now on the
# website channel. Discount CODES are read only when Haravan marks them as
# shown on the website; that flag's field name is set by the operator in
# MERLY_DISCOUNT_WEB_FIELD (unset = no codes), after `--inspect` shows it.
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

def decide(resource,row,now,flag=''):
    """(reads, reason, summary) for one Haravan program/code — the same rule the
    bot uses, so `--inspect` shows the owner exactly what will be said."""
    if resource=='discounts' and not (flag and row.get(flag) is True):return False,'mã giảm giá: không có cờ hiển thị trên website',None
    if row.get('status')!='enabled':return False,'đang tắt',None
    try:item=summary(row,resource,row['id'],now)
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
    import os
    now=now or datetime.now(timezone.utc);offers=[];seen=set()
    flag=os.getenv('MERLY_DISCOUNT_WEB_FIELD','').strip()
    sources=[('promotions',r) for r in _list('promotions')]
    if flag:sources+=[('discounts',r) for r in _list('discounts') if r.get(flag) is True]
    for resource,row in sources:
        reads,_,item=decide(resource,row,now,flag)
        if not reads:continue
        try:covered=scope(row)
        except (ValueError,TypeError,KeyError,h.HaravanError):continue
        label=clean_label(item['label'])
        key=(label.lower(),item['benefit'],None if covered is None else frozenset(covered))
        if key in seen:continue
        seen.add(key)
        end=date(row.get('ends_at'))
        notes=[n for n in item['notes'] if not n.startswith('Mốc kết thúc') and not n.startswith('Giới hạn sản phẩm')]
        offers.append({'label':label[:120],'benefit':item['benefit'],'ends_on':_date_vn(end),'kind':'code' if resource=='discounts' else 'program',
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
    hit=[o for o in offers if o['all_products'] or product_id in o['product_ids']]
    # Product-specific programs first: they are the reason to buy this model now.
    hit.sort(key=lambda o:(o['all_products'],))
    return [{'label':o['label'],'benefit':o['benefit'],'ends_on':o['ends_on']} for o in hit[:limit]]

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
    """Operator view: what the bot will say about each program, and why not.
    Discount codes are only counted (many are personal; codes are not printed)."""
    import os
    now=datetime.now(timezone.utc);flag=os.getenv('MERLY_DISCOUNT_WEB_FIELD','').strip()
    try:rows=_list('promotions')
    except h.HaravanError as e:print(json.dumps({'resource':'promotions','error':str(e)}));rows=[]
    for r in rows:
        reads,reason,item=decide('promotions',r,now,flag)
        line={'id':r.get('id'),'ten':clean_label(str(r.get('name') or '')),'bot_doc':reads,'ly_do':reason,
              'kenh':r.get('entitled_channels') if r.get('channels_selection') not in (None,'all') else 'tất cả',
              'loai':r.get('discount_type'),'pham_vi_sp':r.get('products_selection') or 'all'}
        if item:line['uu_dai']=item['benefit']
        print(json.dumps(line,ensure_ascii=False))
    try:
        codes=_list('discounts')
        shown=[c for c in codes if flag and c.get(flag) is True]
        print(json.dumps({'ma_giam_gia':len(codes),'bot_doc':len(shown),'ghi_chu':'Haravan không có cờ "hiển thị trên website" cho mã; bot không đọc mã nào.' if not flag else 'Cờ: '+flag},ensure_ascii=False))
    except h.HaravanError as e:print(json.dumps({'resource':'discounts','error':str(e)}))

# Known examples from the Haravan admin "Hiển thị" column (2026-12-04), used
# only by --find-display-flag to discover which API field carries that toggle.
SHOWN_EXAMPLES={'promotions':[1088439486,1088439478],'discounts':['MER20NEW','NEWML','MERFSH','DN50SHIP']}
HIDDEN_EXAMPLES={'promotions':[1088310604],'discounts':['SNT12260908686091']}
SKIP_KEYS={'id','code','name','title','created_at','updated_at','starts_at','ends_at','times_used','first_name','last_name','create_user'}

def _detail(resource,ref):
    if resource=='discounts' and isinstance(ref,str):
        rows=h.get('discounts',{'code':ref}).get('discounts') or []
        row=next((r for r in rows if isinstance(r,dict) and str(r.get('code','')).lower()==ref.lower()),None)
        if not row:return None
        ref=row['id']
    body=h.get(resource+'/'+str(ref),{})
    return body.get('promotion' if resource=='promotions' else 'discount')

def _flat(row,prefix=''):
    out={}
    for k,v in (row or {}).items():
        if k in SKIP_KEYS:continue
        if isinstance(v,dict):out.update(_flat(v,prefix+k+'.'))
        elif isinstance(v,list):out[prefix+k]='list[%d]'%len(v)
        else:out[prefix+k]=v if not isinstance(v,str) else v[:40]
    return out

def find_display_flag():
    """Compare rows shown on the website with rows not shown; print the fields
    whose value separates the two groups (the 'Hiển thị' toggle)."""
    for resource in ('promotions','discounts'):
        shown=[_flat(_detail(resource,r)) for r in SHOWN_EXAMPLES[resource]]
        hidden=[_flat(_detail(resource,r)) for r in HIDDEN_EXAMPLES[resource]]
        shown=[r for r in shown if r];hidden=[r for r in hidden if r]
        keys=sorted(set().union(*shown,*hidden)) if shown or hidden else []
        candidates=[]
        for k in keys:
            a={json.dumps(r.get(k,'<thiếu>'),ensure_ascii=False) for r in shown}
            b={json.dumps(r.get(k,'<thiếu>'),ensure_ascii=False) for r in hidden}
            if len(a)==1 and len(b)==1 and a!=b:candidates.append({'truong':k,'khi_hien_thi':a.pop(),'khi_an':b.pop()})
        print(json.dumps({'resource':resource,'doc_duoc':{'hien_thi':len(shown),'an':len(hidden)},'truong_tach_duoc':candidates},ensure_ascii=False))
        print(json.dumps({'resource':resource,'tat_ca_truong':keys},ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Operator-only GET permission probe; no coupon/name/customer fields are printed.')
    parser.add_argument('--probe',action='store_true');parser.add_argument('--inspect',action='store_true');parser.add_argument('--find-display-flag',action='store_true');args=parser.parse_args()
    if args.find_display_flag:find_display_flag();raise SystemExit(0)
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
