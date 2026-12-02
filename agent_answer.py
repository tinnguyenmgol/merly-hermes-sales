"""Preserve native language; gate evidence, not intent. No hidden lookup/rewrite."""
from stock_report import extract,summary,lookup_diagnostics
from source_links import collect
import re
from decimal import Decimal,InvalidOperation
FAILURE='Em chưa kiểm tra được tồn kho cho câu này nên chưa trả lời chắc được ạ. Chị không cần gửi lại thông tin, chị thử lại sau ít phút hoặc nhắn Zalo OA Merly (https://oa.zalo.me/2969822963244380594) hoặc gọi/Zalo hotline 0908 190 856 để nhân viên kiểm tra giúp chị nhé.'
UNAVAILABLE='Em chưa lấy được dữ liệu để trả lời chắc chắn câu này ạ. Chị thử lại sau ít phút hoặc nhắn Zalo OA Merly (https://oa.zalo.me/2969822963244380594) hoặc gọi/Zalo hotline 0908 190 856 để nhân viên hỗ trợ chị nhé.'

PRODUCT_LINK=r'https://(?:www\.)?merlyshoes\.com/products/[A-Za-z0-9_-]+/?(?:\?[^\s)\]]*)?'
MD_LINK=re.compile(r'\[([^\]\n]{1,120})\]\('+PRODUCT_LINK+r'\)')
BARE_LINK=re.compile(r'(?:\s*[(\[]\s*)?(?:\b(?:link|xem|tại|ở|đặt hàng|đặt)\b(?:\s+(?:mẫu|sản phẩm|hàng|tại|ở))?\s*[:：]?\s*)?'+PRODUCT_LINK+r'\s*[)\]]?',re.I)

def strip_product_links(text):
    """Cards already carry each product link; a pasted URL is noise in chat."""
    if 'merlyshoes.com/products/' not in text:return text
    lines=[]
    for line in text.split('\n'):
        if 'merlyshoes.com/products/' not in line:lines.append(line);continue
        line=BARE_LINK.sub(' ',MD_LINK.sub(r'\1',line))
        line=re.sub(r'[ \t]{2,}',' ',line).rstrip(' \t:：-–—,;')
        line=re.sub(r'\s+([.,!?])',r'\1',line)
        if line.strip(' \t-*•') :lines.append(line)
    out='\n'.join(lines)
    out=re.sub(r'\n{3,}','\n\n',out).strip()
    return out or text

def verified(report):
    if report.get('mode')=='groups':return all(verified(r) for r in report['groups'])
    return report.get('mode') in ('all_options','discovery') and report.get('complete') is True and not report.get('recheck_failed') and report.get('operation_status') in ('complete','available','verified_zero','no_match')

def risky_stock_wording(text,report):
    # Output evidence guard, never customer-phrase routing. Exhaustive/global
    # claims are intentionally left to the bounded deterministic evidence view.
    from clarification import folded
    import unicodedata
    n=folded(text)
    reports=report.get('groups',[report])
    # Seller wording is allowed only when the evidence proves it (owner: let the
    # AI speak like a seller, never falsely): "hết hàng" needs a complete check
    # with no in-stock row; "chỉ còn màu X" needs a complete check where X is the
    # one colour still in stock. Broad claims stay with the evidence view.
    complete=bool(reports) and all(isinstance(r,dict) and r.get('complete') is True and r.get('mode') in ('all_options','discovery') for r in reports)
    in_stock=[row for r in reports if isinstance(r,dict) for row in r.get('variants',[]) if isinstance(row,dict) and (row.get('available') is True or (type(row.get('known_available')) is int and row['known_available']>0))]
    colors={folded(row['color']) for row in in_stock if isinstance(row.get('color'),str) and row['color'].strip()}
    sold_out_proven=complete and not in_stock
    single_color_proven=complete and len(colors)==1 and len(in_stock)>0 and next(iter(colors)) in n
    if re.search(r'\b(?:toan he thong|toan bo|tat ca)\b',n):return True
    if re.search(r'\b(?:het hang|sold out|out of stock)\b',n) and not sold_out_proven:return True
    if re.search(r'\b(?:only|sole|duy nhat)\b',n) and not single_color_proven:return True
    # Exclusivity "chỉ" is checked before folding: folded "chi" also covers
    # ordinary words (chi nhánh, chi tiết, chi phí). Unaccented "chi" stays
    # risky unless it is one of those compounds.
    raw=unicodedata.normalize('NFC',text.casefold())
    if (re.search(r'\bchỉ\b',raw) or re.search(r'\bchi\b(?!\s+(?:nhánh|nhanh|tiết|tiet|phí|phi|tiêu|tieu|trả|tra)\b)',raw)) and not single_color_proven:return True
    prices={row.get('price_vnd') for r in reports for row in r.get('variants',[]) if type(row.get('price_vnd')) is int}
    for amount,k in re.findall(r'(?<!\w)([0-9]+(?:[.,][0-9]+)*)(k)?\s*(?:đ(?:ồng)?|vnd|₫)(?!\w)',text.casefold()):
        try:
            if k and not re.fullmatch(r'[0-9]+(?:[.,][0-9]{1,2})?',amount):return True
            value=Decimal(amount.replace(',','.'))*1000 if k else Decimal(amount.replace('.','').replace(',',''))
        except InvalidOperation:return True
        if value not in prices:return True
    return False

def unsupported_heel_listing(text,report,quotes):
    """Cross-check assistant claims against fresh source cards, not customer text."""
    from product_measurements import measurement_specs
    from customer_listing import positive_rows,positive
    claim=measurement_specs({'title':text},{}).get('heel_cm')
    if claim is None:return False
    def matches_height(row,specs):
        actual=measurement_specs({'title':row.get('title','')},specs).get('heel_cm')
        return type(actual) in (int,float) and actual==claim
    groups=report.get('groups',[report]) if isinstance(report,dict) else []
    for group in groups:
        parents={p['product_id']:p.get('verified_specs',{}) for p in group.get('products',[])}
        if any(not matches_height(row,parents.get(row['product_id'],{})) for row in positive_rows(group)):return True
    return any(not matches_height(row,row.get('verified_specs',{})) for row in quotes if positive(row))

def present(data,rid,started,strip_links=False):
    from hermes_client import HermesError,EXPECTED
    items=data.get('output')
    if not isinstance(items,list) or len(items)>128:raise HermesError('invalid_response')
    calls={};duplicates=set();outputs={}
    for item in items:
        if not isinstance(item,dict):raise HermesError('invalid_response')
        cid=item.get('call_id')
        if item.get('type')=='function_call':
            if item.get('name') not in EXPECTED:raise HermesError('unsafe_enabled_toolset')
            if not isinstance(cid,str) or not cid:raise HermesError('invalid_response')
            if cid in calls:duplicates.add(cid)
            calls[cid]=item
        elif item.get('type')=='function_call_output':
            if not isinstance(cid,str) or not cid:raise HermesError('invalid_response')
            if cid in outputs:duplicates.add(cid)
            outputs[cid]=item
    final=[i for i in items if i.get('type')=='message' and i.get('role','assistant')=='assistant' and i.get('phase') in (None,'final_answer')]
    if not final:raise HermesError('missing_final_message')
    content=final[-1].get('content')
    if not isinstance(content,list):raise HermesError('invalid_answer')
    text=''.join(p['text'] for p in content if isinstance(p,dict) and p.get('type')=='output_text' and isinstance(p.get('text'),str))
    if not text.strip() or len(text)>12000:raise HermesError('invalid_answer')
    if strip_links:text=strip_product_links(text)
    from tool_evidence import repaired_rejections,usable
    repaired=repaired_rejections(calls,outputs,started)
    execution=[item for item in items if item.get('call_id') not in repaired]
    report,requested=extract(execution,None,turn_started=started)
    invalid=any(not usable(call,outputs.get(cid,{}),started) for cid,call in calls.items() if cid not in repaired)

    body={'reply':text,'conversation_id':rid,'source_links':collect(items),'model_called':True,'answer_mode':'native'}
    from catalog_view import collect as catalog_cards,quotes as quote_cards
    products=catalog_cards(calls,outputs,duplicates)
    if products:body['products']=products
    quotes=quote_cards(calls,outputs,duplicates,started)
    if quotes:body['quotes']=quotes
    body['_lookup_diagnostics']=lookup_diagnostics(report) if requested else []
    body['_tools_used']=list(dict.fromkeys(c['name'] for c in calls.values()))
    from tool_payload import describe
    body['_tool_diagnostics']=[describe(outputs.get(cid,{}).get('output'),call['name'],call.get('arguments')) for cid,call in calls.items()][:32]
    body['_policy_topics']=[]
    import json,policy_knowledge
    for call in calls.values():
        if call['name']!='mcp__merly__get_policy':continue
        try:
            args=json.loads(call.get('arguments','{}')) if isinstance(call.get('arguments'),str) else call.get('arguments',{})
            topic=args.get('topic')
            if topic in policy_knowledge.TOPICS:body['_policy_topics'].append(topic)
        except (ValueError,TypeError,AttributeError):pass
    missing=bool(duplicates or set(outputs)-set(calls) or set(calls)-set(outputs))
    reasons=[]
    if missing:reasons.append('incomplete_tool_trace')
    if invalid:reasons.append('rejected_tool_evidence')
    from customer_listing import positive_rows,positive,scopes,matches
    has_positive=bool(positive_rows(report))
    if requested:
        body['stock_options']=report
        body['lookup_incomplete']=not verified(report)
        if not verified(report) and not has_positive:reasons.append('unverified_inventory')
        if risky_stock_wording(text,report):reasons.append('unsupported_stock_claim')
        if missing or invalid or not (verified(report) or has_positive) or risky_stock_wording(text,report):
            body.update(reply=summary(report) if report.get('mode')!='unverified' else FAILURE,
                        lookup_incomplete=bool(missing or invalid or not verified(report)),answer_mode='evidence_guard')
    elif quotes and not missing and not invalid and risky_stock_wording(text,{'variants':quotes}):
        reasons.append('unsupported_stock_claim')
        body.update(reply='Em gửi chị thông tin mẫu ở thẻ bên dưới ạ.',answer_mode='evidence_guard')
    elif missing or invalid:
        body.update(reply=UNAVAILABLE,lookup_incomplete=True,answer_mode='evidence_guard')
    expected=scopes(report) if requested else []
    if expected and quotes:
        accepted=[r for r in quotes if any(matches(r,s) for s in expected)]
        if len(accepted)!=len(quotes):
            reasons.append('wrong_selection_scope')
            body['quotes']=accepted
            body.update(reply='Em chưa tìm được lựa chọn khớp hết các điều kiện chị đưa ra ạ. Chị có muốn em nới bớt điều kiện nào không?',lookup_incomplete=True,answer_mode='evidence_guard')
        quotes=accepted
    urls={r.get('product_url') for r in positive_rows(report)+[r for r in quotes if positive(r)]}
    mentioned=re.findall(r'https://(?:www\.)?merlyshoes\.com/products/[A-Za-z0-9_-]+',text)
    if len(set(mentioned))>4:
        reasons.append('too_many_product_listings')
        body.update(reply='Em gửi chị các lựa chọn còn hàng ở thẻ bên dưới nhé.',lookup_incomplete=body.get('lookup_incomplete',False),answer_mode='evidence_guard')
    if any(u not in urls for u in mentioned):
        reasons.append('unverified_product_listing')
        body.update(reply='Em chưa kiểm tra xong tồn kho nên chưa gửi mẫu cho chị được ạ. Chị thử lại sau ít phút hoặc nhắn Zalo OA Merly (https://oa.zalo.me/2969822963244380594) hoặc gọi/Zalo hotline 0908 190 856 để nhân viên hỗ trợ nhé.',lookup_incomplete=True,answer_mode='evidence_guard')
    from turn_contract import PROTOCOL
    if PROTOCOL.search(text):
        reasons.append('protocol_text')
        body.update(reply=UNAVAILABLE,answer_mode='protocol_guard',lookup_incomplete=True)
    # Asking a data-free question is not an inventory assertion. Invalid tool
    # calls/source failures remain in diagnostics, but cannot erase the useful
    # native question or force an extra model call. No unverified cards escape.
    from clarification import only_question
    inventory_tools_only=all(c['name']=='mcp__merly__search_products' for c in calls.values())
    if inventory_tools_only and not has_positive and not any(positive(q) for q in quotes) and only_question(text):
        body.update(reply=text,answer_mode='native',needs_clarification=True)
        for key in ('stock_options','products','quotes'):body.pop(key,None)
        body['source_links']=[u for u in body['source_links'] if '/products/' not in u]
        body['_deferred_guard_reasons']=list(dict.fromkeys(reasons))
        reasons=[]
    # A size request is a successful business outcome, not an inventory report.
    # Do not attach an empty stock panel or force a stock-summary fallback.
    from stock_report import clarification_request
    from tool_payload import unpack
    for cid,call in calls.items():
        if call['name']!='mcp__merly__search_products' or cid in duplicates:continue
        try:
            args=json.loads(call.get('arguments','{}')) if isinstance(call.get('arguments'),str) else call.get('arguments')
            if clarification_request(unpack(outputs.get(cid,{}).get('output'),call['name']),args) and not reasons:body['needs_clarification']=True
        except (ValueError,TypeError,KeyError):pass
    if unsupported_heel_listing(text,body.get('stock_options',{}),body.get('quotes',[])):
        reasons.append('unsupported_spec_claim')
        for key in ('stock_options','quotes','products'):body.pop(key,None)
        body['source_links']=[u for u in body['source_links'] if '/products/' not in u]
        body.update(reply='Em chưa đối chiếu chắc được chiều cao gót của các mẫu này nên chưa gửi, tránh tư vấn sai cho chị ạ. Chị có thể nhắn Zalo OA Merly (https://oa.zalo.me/2969822963244380594) hoặc gọi/Zalo hotline 0908 190 856 để nhân viên đo và tư vấn kỹ hơn nhé.',lookup_incomplete=True,answer_mode='evidence_guard')
    # A no-source control can justify a question, never an inventory statement.
    if body.get('needs_clarification') and not has_positive and not any(positive(q) for q in quotes) and not only_question(text):
        reasons.append('unverified_inventory')
        body.update(reply=FAILURE,answer_mode='evidence_guard',lookup_incomplete=True,needs_clarification=False)
    # A last line "Lựa chọn: A | B" becomes buttons instead of text.
    if body.get('answer_mode')=='native':
        import quick_replies
        body['reply'],options=quick_replies.from_text(body['reply'])
        if options:body['suggestions']=options
    else:
        import quick_replies
        body['reply']=quick_replies.from_text(body['reply'])[0]
    # Product links already sit on the cards below the reply.
    if body.get('answer_mode')=='native' and (body.get('stock_options') or body.get('quotes') or body.get('products')):body['reply']=strip_product_links(body['reply'])
    body['_guard_reasons']=list(dict.fromkeys(reasons))
    return body
