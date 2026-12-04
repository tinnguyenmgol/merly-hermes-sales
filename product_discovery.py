"""Generic criteria -> fresh products/variants -> live inventory. No phrases/LLM."""
import math,secrets,time
import catalog_query
from media_urls import picture,safe_image
from datetime import datetime,timezone
KEYS=('query','collection','model_code','size','color','heel_cm','category','occasion')
MAX_PRODUCTS=catalog_query.MAX_SCAN_PRODUCTS;MAX_VARIANTS=80;BATCH=10;SECONDS=15
LIST_TARGET=12;WIDEN_BELOW=3;HEEL_TOLERANCE=1;PARALLEL=2

def criteria(data):
    from product_measurements import search_scope
    data=search_scope(data)
    return {k:data[k] for k in KEYS if k in data}
def matching_specs(product,data,tools,meta):
    specs=catalog_query.specs(product,meta.get(str(product['id']),{}),data,tools.verified_product_specs)
    if 'query' in data and not catalog_query.name_matches(product,data['query']):return specs,'changed'
    for field in ('heel_cm','category','occasion'):
        if field not in data:continue
        value=specs.get(field)
        if value is None:return specs,'metadata_unverified'
        same=value==data[field] if field=='heel_cm' else tools.catalog.norm(value)==tools.catalog.norm(data[field])
        if not same:return specs,'changed'
    if data.get('model_code') and not tools.matches_model(product,data['model_code']):return specs,'changed'
    return specs,None

def lookup(data,tools):
    deadline=time.monotonic()+SECONDS
    with tools.h.request_deadline(deadline):return _lookup(data,tools,deadline)

def _lookup(data,tools,deadline):
    began=time.monotonic()
    from catalog_facets import color_matches,family,style
    query={k:v for k,v in data.items() if k in ('query','collection','collection_hint','model_code','size','color','heel_cm','category','occasion')}
    query['limit']=min(data.get('limit',4),6)
    # Broad requests list every verified in-stock product (up to LIST_TARGET),
    # grouped on the page by style; no early stop after four.
    target=LIST_TARGET
    found=tools.search_products(query,candidate_only=True,candidate_limit=MAX_PRODUCTS);source={'ready':True,'age_seconds':0} if found.get('catalog_fresh') else tools.catalog.status();meta=tools.enrichment()
    report={'schema':'merly-product-discovery-v1','operation_id':secrets.token_hex(16),'mode':'discovery','criteria':criteria(data),'complete':False,'products':[],'variants':[],'issues':[],
      'coverage':{'catalog_matches':found.get('matched_products',0),'unknown_spec_products':found.get('unknown_spec_products',0),'omitted_products':0,'omitted_variants':0},
      'unverified_criteria':list(found.get('unverified_criteria',[])),'catalog_age_seconds':source.get('age_seconds'),'source_status':found['status'],'checked_at':datetime.now(timezone.utc).isoformat()}
    if isinstance(data.get('color'),str):report['color_match']='family' if family(data['color']) else 'exact'
    if found.get('routing'):report['routing']=dict(found['routing'])
    if 'collection' in data:
        report['collection_status']=found.get('collection_status','source_unavailable')
        if found.get('collection_evidence'):report['collection_evidence']=found['collection_evidence']
        report['collection_choices']=found.get('collection_choices',[])
    records=[];pending=[];seen=set();blocked=found.get('routing',{}).get('collection_status')=='rate_limited'
    if blocked:report['issues'].append({'stage':'collection'})
    BLOCKED={'haravan_http_401','haravan_http_403','haravan_http_429'}
    def flush_inventory():
        nonlocal pending,blocked
        for start in range(0,len(pending),BATCH):
            if time.monotonic()>=deadline:break
            group=pending[start:start+BATCH];counts={str(r['variant_id']):{} for r in group}
            try:
                rows=tools.h.inventory(','.join(counts),','.join(map(str,tools.LOCATIONS)))
                for row in rows:
                    vid=str(row.get('variant_id'));loc=row.get('loc_id');qty=row.get('qty_available')
                    if vid not in counts or type(loc) is not int or loc not in tools.LOCATIONS or loc in counts[vid] or type(qty) not in (int,float) or not math.isfinite(qty) or int(qty)!=qty:raise tools.h.HaravanError('invalid_batch_inventory')
                    counts[vid][loc]=max(0,int(qty))
                for r in group:
                    values=counts[str(r['variant_id'])];known=sum(values.values());complete=set(values)==set(tools.LOCATIONS)
                    r.update(known_available=known,inventory_complete=complete,available=True if known>0 else False if complete else None,locations=[{'name':name,'available':values.get(loc)} for loc,name in tools.LOCATIONS.items()])
            except tools.h.HaravanError as exc:
                report['issues'].append({'stage':'inventory'})
                if str(exc) in BLOCKED:blocked=True;break
        pending=[]
    def fetch(pid):
        if time.monotonic()>=deadline:raise tools.h.HaravanError('variant_lookup_budget_exceeded')
        product=tools.h.get('products/'+str(pid),{}).get('product')
        if not isinstance(product,dict) or product.get('id')!=pid or not tools.catalog.eligible(product):raise tools.h.HaravanError('product_identity_changed')
        return product,tools.haravan_variants.all_variants(tools.h,product['id'],deadline)
    def prefetch(pids):
        """Fresh product+variants for a few products at once (same requests as
        one by one, run side by side to keep a full listing inside the budget)."""
        if len(pids)<=1:
            out={}
            for pid in pids:
                try:out[pid]=fetch(pid)
                except tools.h.HaravanError as exc:out[pid]=exc
            return out
        import contextvars
        from concurrent.futures import ThreadPoolExecutor
        def run(pid):
            try:return pid,fetch(pid)
            except tools.h.HaravanError as exc:return pid,exc
        with ThreadPoolExecutor(max_workers=min(PARALLEL,len(pids))) as pool:
            futures=[pool.submit(contextvars.copy_context().run,run,pid) for pid in pids]
            return dict(f.result() for f in futures)
    def positive_products():return len({r['product_id'] for r in records if r['known_available']>0})
    def scan(candidates):
        nonlocal blocked
        examined=0;fetched={};chunk=1
        for index,candidate in enumerate(candidates):
            if time.monotonic()>=deadline or len(records)>=MAX_VARIANTS or blocked or len(report['products'])>=MAX_PRODUCTS:break
            if candidate['product_id'] not in fetched:
                # First product alone (a blocked source stops at one request),
                # then small parallel groups.
                fetched.update(prefetch([c['product_id'] for c in candidates[index:index+chunk]]));chunk=PARALLEL
            examined+=1
            item={'product_id':candidate['product_id'],'title':candidate.get('title','')[:300],'product_url':candidate.get('product_url'),'image_url':candidate.get('image_url'),'image_scope':'product','product_type':candidate.get('product_type'),'verified_specs':candidate.get('verified_specs',{}),'status':'unchecked'}
            report['products'].append(item)
            try:
                source_row=fetched.pop(item['product_id'])
                if isinstance(source_row,Exception):raise source_row
                product,variants=source_row
                item.update(title=product.get('title','')[:300],product_url=tools.product_url(product),image_url=tools.image(product),product_type=product.get('product_type'),style=style(product.get('title','')))
                specs,error=matching_specs(product,dict(data,heel_cm=specs_heel(product,data,tools,meta)) if 'heel_cm' in data else data,tools,meta);item['verified_specs']={k:specs[k] for k in ('heel_cm','category','occasion') if k in specs}
                if error:
                    item['status']=error
                    if error=='metadata_unverified':report['unverified_criteria']=sorted(set(report['unverified_criteria'])|{k for k in ('heel_cm','category','occasion') if k in data and k not in specs})
                    continue
                if 'heel_cm' in data and not heel_allowed(item['verified_specs'].get('heel_cm'),data['heel_cm'],report.get('heel_range')):
                    item['status']='changed';continue
                selected=[];unclassified=False
                for v in variants:
                    size=tools.variant_size(product,v);color=tools.variant_color(product,v)
                    if size is not None and size!=str(data['size']):continue
                    if data.get('color') and color is not None and not color_matches(data['color'],color):continue
                    absent=({'size'} if size is None else set())|({'color'} if data.get('color') and color is None else set())
                    if absent:
                        unclassified=True;report['unverified_criteria']=sorted(set(report['unverified_criteria'])|absent);continue
                    vid=v.get('id')
                    if type(vid) is not int or not 1<=vid<10**16 or vid in seen:raise tools.h.HaravanError('invalid_variant_identity')
                    seen.add(vid)
                    selected.append({'product_id':product['id'],'variant_id':vid,'color':color,'size':size,'price_vnd':tools.variant_price(v),'available':None,'known_available':0,'inventory_complete':False,'locations':[{'name':name,'available':None} for name in tools.LOCATIONS.values()],'product_url':item['product_url'],**picture(product,v)})
                item['status']='metadata_unverified' if unclassified else 'matched' if selected else 'no_matching_variants'
                room=MAX_VARIANTS-len(records);records.extend(selected[:room]);pending.extend(selected[:room]);report['coverage']['omitted_variants']+=max(0,len(selected)-room)
            except tools.h.HaravanError as exc:
                if str(exc) in BLOCKED:blocked=True
                item['status']='source_unavailable';report['issues'].append({'stage':'product','product_id':item['product_id']})
            # Inventory in batches of ten variants, not one call per product.
            # The first product is checked at once (a blocked source stops
            # here); later ones in shared batches of ten.
            if not blocked and (len(pending)>=BATCH or len(report['products'])==1 or positive_products()+len({r['product_id'] for r in pending})>=target):flush_inventory()
            if positive_products()>=target:break
        if not blocked and pending:flush_inventory()
        return examined
    scan(found['products'])
    # Few exact-height results: widen the heel by 1cm each way (owner rule),
    # marked on the report so cards and the AI say it plainly.
    if 'heel_cm' in data and positive_products()<WIDEN_BELOW and not blocked and time.monotonic()<deadline-2 and report['coverage']['omitted_products']==0 and len(report['products'])>=found.get('matched_products',0):
        wide=tools.search_products(query,candidate_only=True,candidate_limit=MAX_PRODUCTS,heel_tolerance=HEEL_TOLERANCE)
        done={p['product_id'] for p in report['products']}
        near=[c for c in wide.get('products',[]) if c['product_id'] not in done]
        if near:
            h=data['heel_cm'];report['heel_range']=[max(0,h-HEEL_TOLERANCE),min(15,h+HEEL_TOLERANCE)]
            report['coverage']['catalog_matches']+=max(len(near),wide.get('matched_products',0)-found.get('matched_products',0))
            scan(near)
    report['coverage']['omitted_products']=max(0,report['coverage']['catalog_matches']-len(report['products']))
    report['coverage']['catalog_matches']=len(report['products'])+report['coverage']['omitted_products']
    if report.get('collection_evidence'):
        report['collection_evidence']={**report['collection_evidence'],'product_ids':[p['product_id'] for p in report['products']]}
    import promotions
    report['variants']=promotions.attach(records)
    if type(report['catalog_age_seconds']) in (int,float) and math.isfinite(report['catalog_age_seconds']):
        report['catalog_age_seconds']+=max(0,time.monotonic()-began)
    positive=sum(r['known_available']>0 for r in records)
    count=positive_products()
    omitted=report['coverage']['omitted_products'] or report['coverage']['omitted_variants']
    stop='source_blocked' if blocked else 'exhausted' if not omitted else 'time_limit' if time.monotonic()>=deadline else 'enough_positive' if count>=target else 'variant_limit' if len(records)>=MAX_VARIANTS else 'product_limit'
    report['scan']={'stop_reason':stop,'products_examined':len(report['products']),'variants_selected':len(records),'positive_variants':positive,'positive_products':count,'target':target,'target_kind':'products'}
    age=report['catalog_age_seconds']
    report['complete']=bool(source.get('ready') and type(age) in (int,float) and 0<=age<=300 and not report['issues'] and not report['coverage']['unknown_spec_products'] and not report['coverage']['omitted_products'] and not report['coverage']['omitted_variants'] and all(p['status'] in ('matched','no_matching_variants','changed') for p in report['products']) and all(r['inventory_complete'] for r in records))
    report['checked_at']=datetime.now(timezone.utc).isoformat()
    return {'stock_report':report}

def specs_heel(product,data,tools,meta):
    """The product's own verified heel when it lies in the allowed window, so
    matching_specs compares like with like; otherwise the requested value."""
    value=catalog_query.specs(product,meta.get(str(product['id']),{}),data,tools.verified_product_specs).get('heel_cm')
    return value if type(value) in (int,float) and abs(value-data['heel_cm'])<=HEEL_TOLERANCE else data['heel_cm']

def heel_allowed(value,requested,window):
    if type(value) not in (int,float):return False
    if value==requested:return True
    return isinstance(window,list) and len(window)==2 and window[0]<=value<=window[1]

def validate(report,args,turn_started):
    import re
    from stock_report import InvalidReport,clean_variant,safe_url
    from merly_tools import catalog,LOCATIONS,enrichment
    from catalog_facets import color_matches,style
    def bad(code):raise InvalidReport(code)
    from product_measurements import search_scope
    try:args=search_scope(args)
    except (ValueError,TypeError):bad('invalid_scope')
    if not isinstance(report,dict) or report.get('schema')!='merly-product-discovery-v1' or report.get('mode')!='discovery':bad('invalid_shape')
    if report.get('criteria')!=criteria(args):bad('wrong_scope')
    for k,v in criteria(args).items():
        if k=='heel_cm':
            if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=15:bad('invalid_scope')
        elif k!='size' and (not isinstance(v,str) or not 1<=len(v)<=(120 if k in ('query','collection') else 32 if k=='model_code' else 40 if k=='color' else 60)):bad('invalid_scope')
    if type(args.get('size')) is not int or not 35<=args['size']<=43:bad('invalid_scope')
    if not isinstance(report.get('operation_id'),str) or not re.fullmatch(r'[0-9a-f]{32}',report['operation_id']):bad('invalid_operation_id')
    try:
        stamp=datetime.fromisoformat(report['checked_at'].replace('Z','+00:00'))
    except (KeyError,ValueError,TypeError,AttributeError):bad('invalid_checked_at')
    if stamp.tzinfo is None:bad('invalid_checked_at')
    if type(turn_started) not in (int,float):bad('missing_turn_boundary')
    if not turn_started-3<=stamp.timestamp()<=time.time()+3:bad('stale_evidence')
    cov=report.get('coverage');products=report.get('products');rows=report.get('variants')
    if type(report.get('complete')) is not bool or not isinstance(cov,dict) or not isinstance(products,list) or len(products)>MAX_PRODUCTS or not isinstance(rows,list) or len(rows)>MAX_VARIANTS:bad('invalid_shape')
    for key in ('catalog_matches','unknown_spec_products','omitted_products','omitted_variants'):
        if type(cov.get(key)) is not int or not 0<=cov[key]<=100000:bad('invalid_count')
    if cov['catalog_matches']!=len(products)+cov['omitted_products']:bad('inconsistent_coverage')
    parents={};clean_products=[]
    states={'unchecked','matched','no_matching_variants','metadata_unverified','changed','source_unavailable'}
    for p in products:
        if not isinstance(p,dict) or type(p.get('product_id')) is not int or not 1<=p['product_id']<10**16 or p['product_id'] in parents:bad('invalid_identity')
        if not isinstance(p.get('title'),str) or len(p['title'])>300 or p.get('status') not in states or not isinstance(p.get('verified_specs'),dict):bad('invalid_product')
        specs=p['verified_specs']
        for k,v in specs.items():
            if k=='heel_cm':
                if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=15:bad('invalid_specs')
            elif k not in ('category','occasion') or not isinstance(v,str) or not 1<=len(v)<=60:bad('invalid_specs')
        parent={'style':style(p['title']),'product_id':p['product_id'],'title':p['title'],'product_url':safe_url(p.get('product_url')),'image_url':safe_image(p.get('image_url')),'image_scope':'product','product_type':p.get('product_type') if isinstance(p.get('product_type'),str) and len(p['product_type'])<=255 else None,'verified_specs':dict(specs),'status':p['status']}
        parents[p['product_id']]=parent;clean_products.append(parent)
    collection_info={}
    if 'collection' in args:
        status=report.get('collection_status')
        if status not in ('resolved','ambiguous','not_found','source_unavailable'):bad('invalid_collection')
        collection_info['collection_status']=status
        choices=report.get('collection_choices',[])
        if not isinstance(choices,list) or len(choices)>8:bad('invalid_collection')
        cleaned_choices=[]
        for choice in choices:
            if not isinstance(choice,dict) or type(choice.get('id')) is not int or not 0<choice['id']<10**16:bad('invalid_collection')
            if any(not isinstance(choice.get(k),str) or not 1<=len(choice[k])<=255 for k in ('title','handle')):bad('invalid_collection')
            cleaned_choices.append({k:choice[k] for k in ('id','title','handle')})
        collection_info['collection_choices']=cleaned_choices
        if status=='resolved':
            proof=report.get('collection_evidence')
            if not isinstance(proof,dict) or type(proof.get('id')) is not int or not 0<proof['id']<10**16:bad('invalid_collection')
            if any(not isinstance(proof.get(k),str) or not 1<=len(proof[k])<=255 for k in ('title','handle')):bad('invalid_collection')
            if catalog_query.norm(args['collection']) not in (catalog_query.norm(proof['title']),catalog_query.norm(proof['handle'])) and not catalog_query.phrase(proof['title'],args['collection']):bad('wrong_scope')
            ids=proof.get('product_ids')
            if not isinstance(ids,list) or any(type(i) is not int for i in ids) or len(set(ids))!=len(ids) or set(ids)!=set(parents):bad('invalid_collection_membership')
            collection_info['collection_evidence']={k:proof[k] for k in ('id','title','handle','product_ids')}
        elif products or rows or report['complete']:bad('false_complete')
    window=report.get('heel_range')
    if window is not None:
        h=args.get('heel_cm')
        if type(h) not in (int,float) or window!=[max(0,h-HEEL_TOLERANCE),min(15,h+HEEL_TOLERANCE)]:bad('invalid_heel_range')
    clean=[];seen=set()
    for row in rows:
        item=clean_variant(row,args['size']);parent=parents.get(item['product_id'])
        if parent is None or item['variant_id'] in seen or parent['status'] not in ('matched','metadata_unverified'):bad('invalid_variant')
        seen.add(item['variant_id'])
        if {loc['name'] for loc in item['locations']}!=set(LOCATIONS.values()):bad('invalid_locations')
        if item['product_url']!=parent['product_url']:bad('invalid_product_link')
        if args.get('color') and not color_matches(args['color'],item.get('color')):bad('wrong_color_scope')
        for k in ('heel_cm','category','occasion'):
            if k not in args:continue
            value=parent['verified_specs'].get(k)
            if value is None or (not heel_allowed(value,args[k],window) if k=='heel_cm' else catalog.norm(value)!=catalog.norm(args[k])):bad('wrong_scope')
        if 'query' in args and not catalog_query.name_matches(parent,args['query']):bad('wrong_scope')
        if 'category' in args and not catalog_query.category_evidence(parent,args['category'],enrichment().get(str(parent['product_id']),{})):bad('wrong_scope')
        item['title']=parent['title'];item['product_type']=parent.get('product_type');item['style']=dict(parent['style'])
        if type(parent['verified_specs'].get('heel_cm')) in (int,float):item['heel_cm']=parent['verified_specs']['heel_cm']
        clean.append(item)
    source=report.get('source_status');age=report.get('catalog_age_seconds')
    if source not in ('ok','partial_metadata','catalog_loading'):bad('invalid_source_status')
    if report['complete'] and (source=='catalog_loading' or type(age) not in (int,float) or not 0<=age<=300 or any(cov[k] for k in ('unknown_spec_products','omitted_products','omitted_variants')) or any(p['status'] not in ('matched','changed','no_matching_variants') for p in clean_products) or not all(r['inventory_complete'] for r in clean) or report.get('issues')):bad('false_complete')
    result={'mode':'discovery','criteria':criteria(args),'complete':report['complete'],'products':clean_products,'variants':clean,'coverage':dict(cov),'checked_at':report['checked_at'],'source_status':source}
    if window is not None:result['heel_range']=list(window)
    if report.get('color_match') in ('family','exact') and args.get('color'):result['color_match']=report['color_match']
    scan=report.get('scan')
    if scan is not None:
        if not isinstance(scan,dict) or scan.get('stop_reason') not in ('exhausted','source_blocked','time_limit','enough_positive','variant_limit','product_limit'):bad('invalid_scan')
        for field,value in (('products_examined',len(products)),('variants_selected',len(rows)),('positive_variants',sum(r['known_available']>0 for r in clean))):
            if type(scan.get(field)) is not int or scan[field]!=value:bad('invalid_scan')
        if type(scan.get('target')) is not int or not 1<=scan['target']<=LIST_TARGET:bad('invalid_scan')
        if report['complete'] and scan['stop_reason']!='exhausted':bad('invalid_scan')
        if scan['stop_reason']=='enough_positive' and scan['positive_variants']<scan['target']:bad('invalid_scan')
        if scan['stop_reason']=='exhausted' and cov['omitted_products']:bad('invalid_scan')
        if 'target_kind' in scan:
            if scan['target_kind']!='products':bad('invalid_scan')
            count=len({r['product_id'] for r in clean if r['known_available']>0})
            if type(scan.get('positive_products')) is not int or scan['positive_products']!=count:bad('invalid_scan')
            if scan['stop_reason']=='enough_positive' and count<scan['target']:bad('invalid_scan')
        result['scan']={k:scan[k] for k in ('stop_reason','products_examined','variants_selected','positive_variants','target')}
        if 'target_kind' in scan:result['scan'].update(target_kind='products',positive_products=scan['positive_products'])
    if 'unverified_criteria' in report:
        missing=report['unverified_criteria']
        if not isinstance(missing,list) or len(missing)>5 or any(not isinstance(k,str) or k not in ('size','color','heel_cm','category','occasion') or k not in args for k in missing) or len(set(missing))!=len(missing):bad('invalid_metadata_diagnostics')
        if missing and not (cov['unknown_spec_products'] or any(p['status']=='metadata_unverified' for p in products)):bad('invalid_metadata_diagnostics')
        result['unverified_criteria']=list(missing)
    routing=report.get('routing')
    if routing is not None:
        if not isinstance(routing,dict) or set(routing)!={'strategy','collection_status','preferred_products'}:bad('invalid_routing')
        if routing['strategy'] not in ('filters','collection_first_filters') or routing['collection_status'] not in ('not_attempted','resolved','ambiguous','not_found','source_unavailable','rate_limited'):bad('invalid_routing')
        if type(routing['preferred_products']) is not int or not 0<=routing['preferred_products']<=3000:bad('invalid_routing')
        if (routing['strategy']=='collection_first_filters')!=(routing['collection_status']=='resolved'):bad('invalid_routing')
        result['routing']=dict(routing)
    result.update(collection_info)
    return classify(result)

def classify(report):
    if report.get('source_status')=='catalog_loading':state='catalog_loading'
    elif any(r.get('available') is True for r in report['variants']):state='available' if report['complete'] else 'partial_available'
    elif report['variants']:state='verified_zero' if report['complete'] else 'partial'
    elif report.get('scan',{}).get('stop_reason')=='source_blocked':state='source_error'
    elif report['coverage']['unknown_spec_products'] or any(p['status']=='metadata_unverified' for p in report['products']):state='metadata_missing'
    elif any(p['status'] in ('source_unavailable','unchecked') for p in report['products']):state='source_error'
    elif not report.get('complete'):state='partial_no_match'
    else:state='no_match'
    report['operation_status']=state
    rows=[r for r in report['variants'] if r.get('known_available',0)>0]
    count=len({r['product_id'] for r in rows})
    report['selection']={'scope':'verified_positive_subset','kind':'multiple_products' if count>1 else 'single_product' if count else 'none_verified','products':count,'skus':len(rows)}
    return report

def summary(report):
    from stock_report import RETRY
    state=report['operation_status']
    if report.get('collection_status')=='ambiguous' and report.get('collection_choices'):
        names='; '.join(c['title'] for c in report['collection_choices'])
        return 'Merly có vài nhóm gần với tên chị hỏi: '+names+'. Chị muốn xem nhóm nào ạ?'
    if state in ('available','partial_available'):
        n=len({r['product_id'] for r in report['variants'] if r['available'] is True})
        notes=[]
        window=report.get('heel_range')
        if isinstance(window,list) and len(window)==2:notes.append('gót đúng '+f"{report['criteria'].get('heel_cm'):g}"+'cm còn ít mẫu nên em gửi thêm các mẫu gót '+f'{window[0]:g}–{window[1]:g}'+'cm')
        if report.get('color_match')=='family' and report['criteria'].get('color'):notes.append('màu '+report['criteria']['color']+' em gửi cả các tông gần')
        extra=(' ('+'; '.join(notes)+')') if notes else ''
        filters=' Chị bấm các nút lọc phía trên thẻ để xem theo kiểu dáng ạ.' if n>4 else ''
        return 'Em tìm được '+str(n)+' mẫu còn hàng đúng yêu cầu của chị'+extra+', chị xem ở thẻ bên dưới nhé.'+filters+(' Em chưa kiểm tra hết kho nên có thể còn mẫu khác ạ.' if not report['complete'] else ' Chị ưng mẫu nào em tư vấn thêm cho chị ạ.')
    if state=='catalog_loading':return 'Hệ thống đang cập nhật danh mục nên em chưa tìm mẫu được ngay ạ. '+RETRY
    if state=='metadata_missing':
        labels={'collection':'nhóm sản phẩm','heel_cm':'chiều cao gót','category':'kiểu giày','occasion':'dịp sử dụng','size':'size','color':'màu'}
        if 'unverified_criteria' in report:missing=set(report['unverified_criteria'])
        else:
            missing={k for p in report['products'] if p['status']=='metadata_unverified' for k in labels if k in report['criteria'] and k not in p['verified_specs']}
            if report['coverage']['unknown_spec_products']:missing.update(k for k in labels if k in report['criteria'])
        if report.get('collection_status')=='resolved':missing.discard('collection')
        elif 'collection' in report.get('criteria',{}):missing.add('collection')
        subject=', '.join(labels[k] for k in labels if k in missing) or 'thông tin sản phẩm'
        return 'Dữ liệu sản phẩm chưa ghi rõ '+subject+' nên em chưa chọn chắc được mẫu đúng ý chị ạ. Chị gửi em mã mẫu hoặc ảnh mẫu chị thích, hoặc '+__import__('stock_report').CONTACT+' nhé.'
    if state=='source_error':return 'Em đã thấy vài mẫu phù hợp nhưng chưa kiểm tra xong tồn kho ạ. '+RETRY
    if state=='partial_no_match':return 'Em chưa kiểm tra hết được các mẫu phù hợp nên chưa tìm ra lựa chọn còn hàng ạ. Chị thử lại sau ít phút, hoặc nới bớt một điều kiện để em tìm rộng hơn nhé.'
    if state=='verified_zero':return 'Những mẫu em tìm được đúng yêu cầu của chị hiện đều hết hàng ạ. Chị có muốn em nới bớt một điều kiện (màu, chiều cao gót…) để tìm thêm không?'
    if state=='partial':return 'Em đã thấy mẫu phù hợp nhưng chưa kiểm tra xong tồn kho ạ. '+RETRY
    return 'Em chưa tìm thấy mẫu nào khớp đủ các điều kiện của chị ạ. Chị có muốn nới bớt một điều kiện để em tìm rộng hơn không?'
