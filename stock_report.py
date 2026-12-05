"""Current-turn tool provenance and deterministic stock presentation; no prose parsing."""
import json,re,time,logging
from datetime import datetime
from urllib.parse import urlsplit
class InvalidReport(ValueError):pass

def decode(value):
    from tool_payload import unpack
    data=unpack(value,'mcp__merly__search_products')
    if isinstance(data.get('stock_report'),dict):return data['stock_report']
    raise InvalidReport('not_a_report')

def safe_url(value):
    if value is None:return None
    if not isinstance(value,str):raise InvalidReport('invalid_url')
    u=urlsplit(value)
    if u.scheme!='https' or u.netloc!='merlyshoes.com' or not re.fullmatch(r'/products/[A-Za-z0-9_-]+',u.path) or u.query or u.fragment:raise InvalidReport('invalid_product_link')
    return value

def clean_variant(row,size):
    if not isinstance(row,dict):raise InvalidReport('invalid_variant')
    for k in ('product_id','variant_id'):
        if type(row.get(k)) is not int or not 1<=row[k]<10**16:raise InvalidReport('invalid_identity')
    if row.get('size')!=str(size):raise InvalidReport('wrong_size')
    color=row.get('color');price=row.get('price_vnd');known=row.get('known_available');complete=row.get('inventory_complete');available=row.get('available')
    if color is not None and (not isinstance(color,str) or len(color)>255):raise InvalidReport('invalid_color')
    if price is not None and (type(price) is not int or not 0<=price<=9007199254740991):raise InvalidReport('invalid_price')
    if type(known) is not int or not 0<=known<=9007199254740991 or type(complete) is not bool or (available is not None and type(available) is not bool):raise InvalidReport('invalid_inventory')
    locations=row.get('locations')
    if not isinstance(locations,list) or len(locations)!=3:raise InvalidReport('invalid_locations')
    names=set();quantities=[]
    for loc in locations:
        if not isinstance(loc,dict) or not isinstance(loc.get('name'),str) or len(loc['name'])>120 or loc['name'] in names:raise InvalidReport('invalid_location')
        names.add(loc['name']);qty=loc.get('available')
        if qty is not None and (type(qty) is not int or not 0<=qty<=9007199254740991):raise InvalidReport('invalid_quantity')
        quantities.append(qty)
    if sum(q for q in quantities if q is not None)!=known or complete!=all(q is not None for q in quantities):raise InvalidReport('inconsistent_inventory')
    if available!=(True if known>0 else False if complete else None):raise InvalidReport('inconsistent_available')
    result={k:row.get(k) for k in ('product_id','variant_id','color','size','price_vnd','available','known_available','inventory_complete','locations')}
    result['product_url']=safe_url(row.get('product_url'))
    from media_urls import safe_image
    result['image_url']=safe_image(row.get('image_url'))
    result['image_scope']='variant' if row.get('image_scope')=='variant' else 'product'
    if isinstance(row.get('title'),str) and len(row['title'])<=500:result['title']=row['title']
    offers=clean_offers(row.get('offers'))
    if offers:result['offers']=offers
    return result

BENEFIT=re.compile(r'(?:Giảm [0-9]{1,3}(?:\.[0-9]+)?%|Giảm [0-9.]{1,15}đ|Đồng giá [0-9.]{1,15}đ|Ưu đãi phí vận chuyển|Tặng kèm quà)')
def clean_offers(value):
    """Website programs attached to a row; malformed entries are dropped."""
    out=[]
    for o in value[:3] if isinstance(value,list) else []:
        if not isinstance(o,dict):continue
        label,benefit,ends=o.get('label'),o.get('benefit'),o.get('ends_on')
        if not isinstance(label,str) or not 1<=len(label)<=120 or re.search(r'[<>\x00-\x1f]|https?:',label):continue
        if not isinstance(benefit,str) or not BENEFIT.fullmatch(benefit):continue
        if ends is not None and (not isinstance(ends,str) or not re.fullmatch(r'[0-3][0-9]/[01][0-9]/20[0-9]{2}',ends)):continue
        out.append({'label':label,'benefit':benefit,'ends_on':ends})
    return out

def validate(report,request_id,args,turn_started=None):
    if isinstance(report,dict) and report.get('schema')=='merly-product-discovery-v1':
        import product_discovery
        return product_discovery.validate(report,args,turn_started)
    if not isinstance(report,dict):raise InvalidReport('invalid_shape')
    version=report.get('schema')
    if version=='merly-stock-options-v2' or (version=='merly-stock-options-v1' and turn_started is not None):
        if version=='merly-stock-options-v1' and report.get('stock_request_id')!=args.get('stock_request_id'):raise InvalidReport('wrong_turn')
        operation_id=report.get('stock_request_id')
        if not isinstance(operation_id,str) or not re.fullmatch(r'[0-9a-f]{32}',operation_id):raise InvalidReport('invalid_operation_id')
        if type(turn_started) not in (int,float):raise InvalidReport('missing_turn_boundary')
        try:
            checked=datetime.fromisoformat(report['checked_at'].replace('Z','+00:00'))
            if checked.tzinfo is None:raise ValueError()
            timestamp=checked.timestamp()
        except (KeyError,ValueError,TypeError,AttributeError,OverflowError):raise InvalidReport('invalid_checked_at')
        if not turn_started-3<=timestamp<=time.time()+3:raise InvalidReport('stale_evidence')
    elif report.get('schema')!='merly-stock-options-v1' or report.get('stock_request_id')!=request_id:raise InvalidReport('wrong_turn')
    if report.get('model_code')!=args.get('model_code') or report.get('size')!=args.get('size'):raise InvalidReport('wrong_scope')
    if not isinstance(report.get('model_code'),str) or not 1<=len(report['model_code'])<=32 or type(report.get('size')) is not int or not 35<=report['size']<=43:raise InvalidReport('invalid_scope')
    if report.get('color_filter')!=args.get('color'):raise InvalidReport('wrong_color_scope')
    if report.get('color_filter') is not None and (not isinstance(report['color_filter'],str) or not 1<=len(report['color_filter'])<=40):raise InvalidReport('invalid_color_scope')
    rows=report.get('variants');coverage=report.get('coverage')
    if report.get('mode')!='all_options' or type(report.get('complete')) is not bool or not isinstance(rows,list) or len(rows)>100 or not isinstance(coverage,dict):raise InvalidReport('invalid_shape')
    for k in ['candidate_products','products_checked','variants_found','variants_checked','unverified_products','omitted_variants']:
        if type(coverage.get(k)) is not int or coverage[k]<0:raise InvalidReport('invalid_count')
    if 'unclassified_variants' in coverage and (type(coverage['unclassified_variants']) is not int or not 0<=coverage['unclassified_variants']<=2000):raise InvalidReport('invalid_count')
    if report['complete'] and coverage.get('unclassified_variants',0):raise InvalidReport('false_complete')
    cleaned=[];seen=set();checked=0
    for row in rows:
        item=clean_variant(row,report['size'])
        if item['variant_id'] in seen:raise InvalidReport('duplicate_variant')
        seen.add(item['variant_id']);checked+=int(item['inventory_complete']);cleaned.append(item)
    if coverage['variants_checked']!=checked or coverage['variants_found']!=len(rows)+coverage['omitted_variants'] or coverage['candidate_products']!=coverage['products_checked']+coverage['unverified_products']:raise InvalidReport('inconsistent_coverage')
    age=report.get('catalog_age_seconds')
    if report['complete'] and (not coverage['candidate_products'] or coverage['unverified_products'] or coverage['omitted_variants'] or checked!=len(rows) or type(age) not in (int,float) or not 0<=age<=300):raise InvalidReport('false_complete')
    issues=[]
    for entry in report.get('issues',[])[:30]:
        if isinstance(entry,dict) and entry.get('stage') in ('product_variants','inventory'):
            code=entry.get('code')
            allowed={'missing_access_token','haravan_unavailable','variant_count_changed_or_incomplete','variant_lookup_budget_exceeded','variant_size_metadata_unverified','variant_color_metadata_unverified'}
            if isinstance(code,str) and (code in allowed or re.fullmatch(r'haravan_http_[1-5][0-9]{2}',code)):issues.append({'stage':entry['stage'],'code':code})
            else:issues.append({'stage':entry['stage'],'code':'source_unavailable'})
    result={'mode':'all_options','model_code':report['model_code'],'size':report['size'],'color_filter':report.get('color_filter'),'complete':report['complete'],'coverage':coverage,'variants':cleaned,'checked_at':report.get('checked_at'),'issues':issues,'source_status':'catalog_loading' if report.get('status')=='catalog_loading' else 'ready'}
    sizes=report.get('model_sizes')
    if isinstance(sizes,list) and len(sizes)<=9 and all(type(x) is int and 35<=x<=43 for x in sizes) and sizes==sorted(set(sizes)):result['model_sizes']=list(sizes)
    related=report.get('related_models')
    if isinstance(related,list) and not coverage['candidate_products']:
        clean=[]
        for r in related[:5]:
            if not isinstance(r,dict) or not isinstance(r.get('model_code'),str) or not re.fullmatch(r'[0-9]{3,5}(?:-[0-9a-z]{1,4})?',r['model_code']):continue
            sz=r.get('sizes') if isinstance(r.get('sizes'),list) and all(type(x) is int and 35<=x<=43 for x in r['sizes']) else []
            clean.append({'model_code':r['model_code'],'sizes':sorted(set(sz))[:9],'has_requested_size':report['size'] in sz})
        if clean:result['related_models']=clean
    return result

def unverified(args):
    result={'mode':'unverified','complete':False,'variants':[]}
    if isinstance(args.get('model_code'),str) and 1<=len(args['model_code'])<=32:result['model_code']=args['model_code']
    if type(args.get('size')) is int and 35<=args['size']<=43:result['size']=args['size']
    if isinstance(args.get('color'),str) and len(args['color'])<=40:result['color_filter']=args['color']
    return result

def classify(report):
    if report.get('mode')=='discovery':
        import product_discovery
        return product_discovery.classify(report)
    status='complete' if report['complete'] else 'partial'
    if report.get('source_status')=='catalog_loading':status='catalog_loading'
    elif report.get('issues') and not any(v['available'] is True or v['inventory_complete'] for v in report['variants']):status='source_error'
    elif not report['variants'] and report['coverage']['candidate_products']==0:status='no_match'
    report['operation_status']=status
    for entry in report.get('issues',[]):logging.getLogger('merly.stock').warning('MERLY_SOURCE_ISSUE stage=%s reason=%s',entry['stage'],entry['code'])
    return report

def tool_error_code(value):
    for _ in range(8):
        if isinstance(value,str):
            if len(value)>220000:return None
            try:
                from tool_payload import parse_json
                value=parse_json(value)
            except (ValueError,TypeError):return None
            continue
        if isinstance(value,list) and len(value)==1 and isinstance(value[0],dict):value=value[0].get('text');continue
        if isinstance(value,dict):
            status=value.get('status')
            if status in ('invalid_arguments','source_unavailable','tool_unavailable'):return 'tool_'+status
            for key in ('error','structuredContent','result'):
                if key in value:value=value[key];break
            else:return None
            continue
        return None
    return None

def clarification_request(data,args):
    """Trusted business outcome, not a failed source read or stock evidence."""
    from merly_tools import validate,SEARCH_FIELDS,Invalid
    try:validate(args,SEARCH_FIELDS)
    except (Invalid,TypeError,ValueError):return False
    expected={'status':'needs_clarification','missing_fields':['size'],'next_action':'ask_missing_customer_fields','source_read_attempted':False,'stock_checked':False,'products':[]}
    from tool_payload import missing_size_feedback
    new=missing_size_feedback()
    return (isinstance(data,dict) and (data==expected or data==new and data.get('do_not_infer_no_stock') is True) and data.get('source_read_attempted') is False and data.get('stock_checked') is False and 'size' not in args and args.get('check_stock',True) is True)

def extract(items,request_id,turn_started=None):
    calls={};reports={};failures={};duplicates=set()
    for item in items:
        if not isinstance(item,dict):continue
        cid=item.get('call_id')
        if not isinstance(cid,str) or not cid:continue
        if item.get('type')=='function_call' and item.get('name')=='mcp__merly__search_products':
            try:args=json.loads(item.get('arguments','{}')) if isinstance(item.get('arguments'),str) else item.get('arguments')
            except (ValueError,TypeError):continue
            if isinstance(args,dict) and (args.get('check_stock') is True or 'size' in args and args.get('check_stock',True) is True):
                if cid in calls:duplicates.add(cid)
                calls[cid]=args
        elif item.get('type')=='function_call_output' and cid in calls:
            try:
                if item.get('status') not in (None,'completed'):raise InvalidReport('tool_not_completed')
                from tool_payload import unpack
                if cid not in duplicates and clarification_request(unpack(item.get('output'),'mcp__merly__search_products'),calls[cid]):
                    calls.pop(cid);continue
                report=decode(item.get('output'))
                if report.get('schema')=='merly-stock-options-v1' and turn_started is None and calls[cid].get('stock_request_id')!=request_id:raise InvalidReport('wrong_turn')
                reports[cid]=validate(report,request_id,calls[cid],turn_started)
            except (ValueError,TypeError,KeyError,AttributeError) as exc:
                failures[cid]=tool_error_code(item.get('output')) or (str(exc) if isinstance(exc,InvalidReport) else 'invalid_tool_output')
    if not calls:return None,False
    grouped={}
    for cid,args in calls.items():
        good=reports.get(cid) if cid not in duplicates else None
        failed=unverified(args)
        if good and good.get('mode')=='discovery' or 'model_code' not in args or any(k in args for k in ('query','collection','heel_cm','category','occasion')):
            import product_discovery
            try:key=('discovery',json.dumps(product_discovery.criteria(args),sort_keys=True))
            except ValueError:key=('invalid_discovery',cid);good=None
        else:key=(failed.get('model_code'),failed.get('size'),failed.get('color_filter'))
        if good:
            classify(good)
            grouped[key]=good
        else:
            code=failures.get(cid,'duplicate_call_id' if cid in duplicates else 'missing_tool_output')
            allowed={'tool_invalid_arguments','tool_source_unavailable','tool_tool_unavailable','wrong_turn','stale_evidence','missing_turn_boundary','invalid_operation_id','invalid_checked_at','invalid_tool_output','tool_not_completed','missing_tool_output','duplicate_call_id','not_a_report','inconsistent_coverage','invalid_product_link','wrong_scope','wrong_size','wrong_color_scope','inconsistent_inventory','false_complete'}
            code=code if code in allowed else 'invalid_stock_contract'
            logging.getLogger('merly.stock').warning('MERLY_STOCK_REJECTED reason=%s',code)
            if key in grouped and grouped[key].get('mode') in ('all_options','discovery'):
                grouped[key].update(complete=False,recheck_failed=True,operation_status='partial',reason_code=code)
                if grouped[key]['mode']=='discovery':classify(grouped[key])
            else:
                failed.update(operation_status='failed',reason_code=code);grouped[key]=failed
    values=list(grouped.values())
    return (values[0] if len(values)==1 else {'mode':'groups','groups':values}),True

def lookup_diagnostics(report):
    """Bounded execution metadata only; never user text, SKU, title, URL or tokens."""
    if not isinstance(report,dict):return []
    reports=report.get('groups',[]) if report.get('mode')=='groups' else [report]
    if not isinstance(reports,list):return []
    states={'complete','available','partial_available','verified_zero','partial','metadata_missing','source_error','catalog_loading','no_match','partial_no_match'}
    allowed=('query','collection','model_code','size','color','heel_cm','category','occasion')
    output=[]
    for item in reports[:8]:
        if not isinstance(item,dict):continue
        mode=item.get('mode');state=item.get('operation_status');criteria=item.get('criteria',{})
        criteria=criteria if isinstance(criteria,dict) else {}
        fields=[k for k in allowed if k in criteria or k in ('model_code','size') and k in item or k=='color' and item.get('color_filter')]
        rows=item.get('variants',[]);rows=rows if isinstance(rows,list) else []
        positive=[r for r in rows if isinstance(r,dict) and type(r.get('known_available')) is int and r['known_available']>0 and type(r.get('product_id')) is int and type(r.get('variant_id')) is int]
        coverage=item.get('coverage',{});coverage=coverage if isinstance(coverage,dict) else {}
        missing=item.get('unverified_criteria',[]);missing=missing if isinstance(missing,list) else []
        entry={'mode':mode if isinstance(mode,str) and mode in ('discovery','all_options','unverified') else 'unknown','operation_status':state if isinstance(state,str) and state in states else 'unknown','criteria_fields':fields,'unverified_criteria':[k for k in allowed if k in missing],'verified_positive_products':len({r['product_id'] for r in positive}),'verified_positive_skus':len({r['variant_id'] for r in positive})}
        for name in ('catalog_matches','unknown_spec_products','omitted_products','omitted_variants'):
            value=coverage.get(name)
            if type(value) is int and 0<=value<=100000:entry[name]=value
        scan=item.get('scan',{})
        if isinstance(scan,dict):
            if scan.get('stop_reason') in ('exhausted','source_blocked','time_limit','enough_positive','variant_limit','product_limit'):entry['scan_stop_reason']=scan['stop_reason']
            for name in ('products_examined','variants_selected','positive_variants','positive_products','target'):
                value=scan.get(name)
                if type(value) is int and 0<=value<=100000:entry['scan_'+name]=value
        routing=item.get('routing',{})
        if isinstance(routing,dict):
            if routing.get('strategy') in ('filters','collection_first_filters'):entry['retrieval_strategy']=routing['strategy']
            if routing.get('collection_status') in ('not_attempted','resolved','ambiguous','not_found','source_unavailable','rate_limited'):entry['preferred_collection_status']=routing['collection_status']
            value=routing.get('preferred_products')
            if type(value) is int and 0<=value<=3000:entry['preferred_collection_products']=value
        output.append(entry)
    return output

# Customer-facing copy: consultant voice (em - chị). Keep the evidence meaning:
# "hết hàng" only for a complete, fresh check; never for partial/source errors.
CONTACT='nhắn Zalo OA Merly (https://oa.zalo.me/2969822963244380594) hoặc gọi/Zalo hotline 0908 190 856 để nhân viên kiểm tra giúp chị'
RETRY='Chị thử lại sau ít phút hoặc '+CONTACT+' nhé.'

def _scope(report):
    scope='Mẫu '+str(report.get('model_code') or '')+' size '+str(report.get('size'))
    if report.get('color_filter'):scope+=' màu '+report['color_filter']
    return scope

def summary(report):
    if report.get('mode')=='discovery':
        import product_discovery
        return product_discovery.summary(report)
    if report['mode']=='groups':return 'Em đã kiểm tra '+str(len(report['groups']))+' mẫu/size chị hỏi, kết quả ở các thẻ bên dưới ạ.'
    if report.get('operation_status')=='no_match':
        related=report.get('related_models') or []
        if related:
            names=', '.join(r['model_code']+(' (có size '+str(report['size'])+')' if r['has_requested_size'] else '') for r in related[:3])
            return 'Em chưa thấy mã '+str(report.get('model_code'))+' trong danh mục ạ. Shop có mẫu gần mã này: '+names+'. Chị muốn em kiểm tra mẫu nào, hoặc em tìm mẫu tương tự size '+str(report['size'])+' cho chị nhé?'
        return 'Em chưa tìm thấy mẫu '+str(report.get('model_code') or 'này')+' trong danh mục ạ. Chị gửi giúp em tên hoặc ảnh mẫu, hoặc cho em biết kiểu giày chị thích (cao gót, giày bệt, sandal…) để em tìm mẫu còn size '+str(report.get('size') or '')+' nhé.'
    if report.get('operation_status')=='catalog_loading':return 'Hệ thống đang cập nhật danh mục nên em chưa tra được ngay ạ. '+RETRY
    if report.get('operation_status')=='source_error' or report['mode']=='unverified':return 'Em chưa lấy được số tồn kho lúc này nên chưa trả đủ thông tin cho chị được ạ. '+RETRY
    if report.get('recheck_failed'):return 'Em chưa kiểm tra lại được lúc này ạ. Thông tin bên dưới là kết quả em tra lúc nãy, không phải số tồn mới nhất.'
    positive=sum(r['available'] is True for r in report['variants'])
    scope=_scope(report)
    if report['complete']:
        if positive:
            colors=list(dict.fromkeys(r['color'] for r in report['variants'] if r['available'] is True and isinstance(r.get('color'),str) and r['color']))
            listed=(' màu '+', '.join(colors[:4])) if colors and not report.get('color_filter') else ''
            return scope+' hiện còn hàng'+listed+' ạ. Chị xem ảnh và giá ở thẻ bên dưới, ưng màu nào chị bấm "Thêm vào giỏ" là đặt được luôn ạ.'
        if not report['variants']:
            sizes=report.get('model_sizes') or []
            if sizes and report.get('size') not in sizes:
                span=(str(sizes[0])+'–'+str(sizes[-1])) if len(sizes)>1 and sizes==list(range(sizes[0],sizes[-1]+1)) else ', '.join(map(str,sizes))
                return 'Mẫu '+str(report.get('model_code'))+' không sản xuất size '+str(report['size'])+' ạ (mẫu này có size '+span+'). Chị muốn em tìm mẫu tương tự còn size '+str(report['size'])+' cho chị không ạ?'
            return scope+' hiện không có lựa chọn nào ạ. Chị muốn em tìm mẫu tương tự còn size '+str(report.get('size'))+' cho chị không ạ?'
        return scope+' hiện đã hết hàng ạ. Chị có muốn em xem size, màu khác hoặc mẫu tương tự không?'
    if positive:return scope+': em mới kiểm tra được một phần kho, hiện thấy '+str(positive)+' lựa chọn còn hàng ở thẻ bên dưới; có thể vẫn còn lựa chọn khác ạ.'
    return scope+': em mới kiểm tra được một phần kho nên chưa chắc chắn còn hay hết ạ. '+RETRY
