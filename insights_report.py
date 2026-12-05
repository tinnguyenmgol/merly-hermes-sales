"""Owner report from the insights store. Read-only; run inside the gateway container:
    python insights_report.py                 # last 7 days
    python insights_report.py --days 30
    python insights_report.py --chats 10      # show more conversations to review
    python insights_report.py --session <id>  # one full conversation
    python insights_report.py --json          # machine-readable
"""
import argparse,json,os,sqlite3,statistics,sys,time
from collections import Counter
import insights

OUTCOME={'available':'còn hàng','partial_available':'còn hàng (tra chưa hết kho)','verified_zero':'hết hàng','no_variant':'không có size/màu này',
         'no_match':'không có mẫu khớp','partial_no_match':'chưa tìm ra (tra chưa hết)','metadata_missing':'thiếu dữ liệu sản phẩm',
         'source_error':'lỗi tra kho','partial':'lỗi tra kho','catalog_loading':'danh mục đang cập nhật','unverified':'lỗi tra kho',
         'failed':'lỗi tra kho','discovery':'tra chưa xong','all_options':'tra chưa xong','groups':'tra nhiều mẫu'}
TOPIC={'shipping':'Giao hàng','size_exchange':'Đổi size','warranty':'Bảo hành','store_hours':'Giờ mở cửa','store_address':'Địa chỉ cửa hàng',
       'sale_returns':'Đổi trả hàng sale','new_customer':'Ưu đãi khách mới','loyalty':'Thành viên','business_orders':'Đơn số lượng lớn',
       'tiktok_exchange':'Đổi hàng TikTok','product_links':'Link sản phẩm','customer_support':'Chăm sóc khách hàng'}
REASON={'turn_not_completed':'nhà cung cấp AI từ chối/lỗi','hermes_timeout':'AI trả lời quá lâu','hermes_unavailable':'không kết nối được AI',
        'pilot_unavailable':'lỗi hệ thống','daily_budget_limit':'hết lượt AI trong ngày','ai_minute_limit':'quá nhiều lượt AI/phút',
        'ai_capacity':'AI đang bận','turn_in_progress':'khách gửi khi câu trước chưa xong','stock_rate_limit':'quá nhiều lượt tra kho',
        'stock_capacity':'kho đang bận','stock_probe_unavailable':'không tra được kho'}

def load(days):
    db=insights.connect(readonly=True)
    try:
        since=time.time()-days*86400
        db.row_factory=sqlite3.Row
        turns=[dict(r) for r in db.execute('SELECT * FROM turns WHERE ts>=? ORDER BY ts',(since,))]
        found=[dict(r) for r in db.execute('SELECT s.*,t.session FROM searches s JOIN turns t ON t.id=s.turn_id WHERE s.ts>=? ORDER BY s.ts',(since,))]
        try:events=[dict(r) for r in db.execute('SELECT * FROM events WHERE ts>=?',(since,))]
        except sqlite3.OperationalError:events=[]
        return turns,found,events
    finally:db.close()

FUNNEL=(('open_teaser','Bấm lời chào'),('open_button','Bấm nút trợ lý'),('size_chip','Chọn size nhanh'),('quick_reply','Bấm nút trả lời nhanh'),('filter','Bấm lọc kiểu dáng'),('add_to_cart','Thêm vào giỏ từ chat'),('add_to_cart_failed','Thêm giỏ lỗi'),('checkout','Bấm thanh toán từ chat'))

def funnel(events):
    out=[]
    for name,label in FUNNEL:
        rows=[e for e in events if e['name']==name]
        out.append({'name':name,'label':label,'count':len(rows),'visitors':len({e['session'] for e in rows})})
    return out

ISSUE={'catalog_stale':'danh mục quá 5 phút chưa làm mới','inventory':'Haravan chưa trả đủ tồn kho','haravan_unavailable':'không kết nối được Haravan','variant_lookup_budget_exceeded':'tra biến thể quá thời gian','variant_size_metadata_unverified':'dữ liệu size của biến thể chưa rõ','product':'lỗi đọc sản phẩm','collection':'lỗi đọc nhóm sản phẩm',
       'products_unchecked':'hết 15 giây trước khi xem hết sản phẩm','products_omitted':'quá nhiều mẫu khớp, chỉ xem một phần',
       'variants_omitted':'quá nhiều biến thể, chỉ xem một phần','unknown_spec_products':'sản phẩm thiếu thông số (gót, loại…)','unknown_spec':'sản phẩm thiếu thông số (gót, loại…)',
       'variants_unclassified':'biến thể thiếu size/màu rõ ràng','inventory_incomplete':'chưa đủ tồn kho từng cửa hàng',
       'no_candidates':'không tìm thấy mẫu trong danh mục','catalog_loading':'danh mục đang tải','incomplete_unspecified':'chưa rõ (lượt cũ, trước bản ghi lý do)',
       'invalid_inventory_response':'Haravan trả tồn kho sai định dạng','variant_count_changed_or_incomplete':'số biến thể thay đổi khi đang tra',
       'variant_color_metadata_unverified':'dữ liệu màu của biến thể chưa rõ','missing_access_token':'thiếu khoá Haravan',
       'scan_enough_positive':'đã đủ mẫu còn hàng để gợi ý, dừng sớm (bình thường)','scan_time_limit':'hết thời gian tra',
       'scan_variant_limit':'chạm giới hạn số biến thể mỗi lượt','scan_product_limit':'chạm giới hạn số mẫu mỗi lượt','scan_source_blocked':'Haravan tạm chặn (quá nhiều lượt)'}

def incomplete(found):
    counter=Counter()
    for s in found:
        if s.get('complete'):continue
        codes=json.loads(s.get('issues') or '[]') if s.get('issues') else []
        if s.get('catalog_age') is not None and s['catalog_age']>300 and 'catalog_stale' not in codes:codes=codes+['catalog_stale']
        for code in codes or ['incomplete_unspecified']:counter[ISSUE.get(code,code)]+=1
    return counter.most_common(10)

def compare_models():
    """'Label:input:output' entries (USD / 1M tokens) to price the same tokens
    on other models; default GPT-6 Sol list price 12/2026."""
    out=[]
    for part in (os.getenv('MERLY_AI_COMPARE','GPT-6 Sol:2:10') or '').split(','):
        bits=part.strip().rsplit(':',2)
        if len(bits)!=3 or not bits[0].strip():continue
        try:pin,pout=float(bits[1]),float(bits[2])
        except ValueError:continue
        if 0<=pin<=1000 and 0<=pout<=1000:out.append((bits[0].strip()[:40],pin,pout))
    return out[:3]

def ai_cost(turns,events=()):
    """USD spent on the AI, from tokens counted per turn (advice and failed
    turns included: they are billed too)."""
    paid=[t for t in turns if t.get('cost_usd') is not None]
    total=sum(t['cost_usd'] for t in paid);tin=sum(t.get('input_tokens') or 0 for t in paid);tout=sum(t.get('output_tokens') or 0 for t in paid)
    by_day=Counter()
    for t in paid:by_day[t['day']]+=t['cost_usd']
    sessions={t['session'] for t in paid}
    carts={e['session'] for e in events if e.get('name')=='add_to_cart'}&sessions
    ai_ok=[t for t in paid if t['status']=='ok' and t.get('channel')!='advise' and t.get('elapsed_ms') is not None]
    days_seen=len(by_day)
    top=sorted(paid,key=lambda t:t['cost_usd'],reverse=True)[:5]
    price=insights.price()
    return {
        'total_usd':round(total,4),'input_tokens':tin,'output_tokens':tout,'ai_turns':len(paid),
        'per_turn_usd':round(total/len(paid),5) if paid else None,
        'per_visitor_usd':round(total/len(sessions),5) if sessions else None,
        'cart_visitors':len(carts),'per_cart_visitor_usd':round(total/len(carts),4) if carts else None,
        'month_estimate_usd':round(total/days_seen*30,2) if days_seen else None,
        'per_day':[[d,round(v,4)] for d,v in sorted(by_day.items())],
        'ai_median_seconds':round(statistics.median(t['elapsed_ms'] for t in ai_ok)/1000,1) if ai_ok else None,
        'model':price['model'],'price_per_m':{'input':price['input'],'output':price['output']},
        'compare':[{'model':m,'total_usd':round((tin*pin+tout*pout)/1e6,4),'month_estimate_usd':round((tin*pin+tout*pout)/1e6/days_seen*30,2) if days_seen else None} for m,pin,pout in compare_models()],
        'top_turns':[{'day':t['day'],'session':t['session'],'message':(t.get('message') or '')[:160],'usd':round(t['cost_usd'],5),'input_tokens':t.get('input_tokens'),'output_tokens':t.get('output_tokens')} for t in top],
        'untracked_turns':sum(1 for t in turns if t.get('engine')=='hermes' and t.get('cost_usd') is None),
    }

def summarize(turns,found,chats=5,events=()):
    cost=ai_cost(turns,events)
    for s in found:
        if s['positive_skus']>0 and s['outcome'] in ('partial','source_error','unverified','catalog_loading'):s['outcome']='partial_available'
    # Advice turns follow a size-chip card result automatically; they are not
    # customer questions, so they stay out of turn/speed counts.
    advice=[t for t in turns if t.get('channel')=='advise'];nudges=[t for t in turns if t.get('channel')=='nudge'];turns=[t for t in turns if t.get('channel') not in ('advise','nudge')]
    ok=[t for t in turns if t['status']=='ok'];failed=[t for t in turns if t['status']=='failed'];limited=[t for t in turns if t['status']=='limited']
    topics=Counter(TOPIC.get(x,x) for t in ok+[a for a in advice if a['status']=='ok'] for x in json.loads(t['policy_topics'] or '[]'))
    search_turns={s['turn_id'] for s in found}
    def top(key,fmt=str,n=10):
        return [[fmt(v),c] for v,c in Counter(s[key] for s in found if s[key] not in (None,'')).most_common(n)]
    unmet=Counter();unmet_outcomes={}
    for s in found:
        if s['positive_skus']>0:continue
        key=tuple((k,s[k]) for k in ('category','model_code','size','color','heel_cm','occasion','query') if s[k] not in (None,''))
        if not key:continue
        unmet[key]+=1;unmet_outcomes.setdefault(key,Counter())[OUTCOME.get(s['outcome'],s['outcome'])]+=1
    review=[]
    for t in reversed(turns):
        if t['session'] in review:continue
        if t['status']!='ok' or json.loads(t['guard_reasons'] or '[]') or t['lookup_incomplete']:review.append(t['session'])
        if len(review)>=chats:break
    return {
        'turns':len(turns),'visitors':len({t['session'] for t in turns}),
        'per_day':sorted(Counter(t['day'] for t in turns).items()),
        'answered':len(ok),'failed':len(failed),'limited':len(limited),
        'failure_reasons':[[REASON.get(r,r),c] for r,c in Counter(t['reason'] for t in failed+limited).most_common()],
        'quick_stock':sum(1 for t in ok if t['engine']=='haravan-readonly'),'ai':sum(1 for t in ok if t['engine']=='hermes'),
        'median_seconds':round(statistics.median(t['elapsed_ms'] for t in ok if t['elapsed_ms'] is not None)/1000,1) if any(t['elapsed_ms'] is not None for t in ok) else None,
        'advice_turns':sum(1 for a in advice if a['status']=='ok'),'nudge_turns':len(nudges),'advice_failed':sum(1 for a in advice if a['status']!='ok'),
        'product_search_turns':len(search_turns),'clarification_turns':sum(t['needs_clarification'] for t in ok),
        'policy_topics':topics.most_common(),
        'sizes':top('size'),'colors':top('color'),'categories':top('category'),'heels':top('heel_cm',lambda v:f'{v:g}cm'),
        'models':top('model_code'),'occasions':top('occasion'),'queries':top('query'),
        'outcomes':[[OUTCOME.get(k,k),c] for k,c in Counter(s['outcome'] for s in found).most_common()],
        'unmet_demand':[{'criteria':dict(k),'count':c,'outcomes':dict(unmet_outcomes[k])} for k,c in unmet.most_common(15)],
        'review_sessions':review,
        'funnel':funnel(list(events)),
        'incomplete_reasons':incomplete(found),
        'ai_cost':cost,
    }

def dashboard(days=7,chats=10):
    """Data for the /admin page: summary plus the transcripts worth reviewing."""
    if not insights.path().exists():
        return {'days':days,'no_data':True,**summarize([],[],0),'reasons':REASON,'conversations':{}}
    turns,found,events=load(days);s=summarize(turns,found,chats,events)
    recent=[]
    for t in reversed(turns):
        if t['session'] not in recent:recent.append(t['session'])
        if len(recent)>=chats:break
    sessions=list(dict.fromkeys(s['review_sessions']+recent))[:chats*2]
    return {'days':days,'no_data':False,**s,'recent_sessions':recent,'conversations':{k:conversation(k,8) for k in sessions},'reasons':REASON,'retention_days':insights.retention_days()}

def conversation(session,limit=12):
    db=insights.connect(readonly=True)
    try:
        db.row_factory=sqlite3.Row
        return [dict(r) for r in db.execute('SELECT day,turn,status,reason,engine,message,reply,shown FROM turns WHERE session=? ORDER BY turn DESC LIMIT ?',(session,limit))][::-1]
    finally:db.close()

def describe(criteria):
    labels={'category':'','model_code':'mã ','size':'size ','color':'màu ','heel_cm':'gót ','occasion':'dịp ','query':'"'}
    out=[]
    for k,v in criteria.items():
        v=f'{v:g}cm' if k=='heel_cm' else v
        out.append(labels[k]+str(v)+('"' if k=='query' else ''))
    return ' · '.join(out)

def print_chat(session,rows,width=300):
    print(f'  ── Phiên {session} ({rows[0]["day"] if rows else ""})')
    for r in rows:
        print('   Khách:',(r['message'] or '')[:width])
        if r['status']!='ok':print('   [Không trả lời được:',REASON.get(r['reason'],r['reason']),']')
        else:print('   Bot:  ',(r['reply'] or '')[:width].replace('\n',' '),f'[{r["shown"]} thẻ]' if r['shown'] else '')

def render(days,s,chats):
    pct=lambda a,b:f'{round(100*a/b)}%' if b else '0%'
    print(f'BÁO CÁO TRỢ LÝ MERLY · {days} ngày gần nhất')
    print('='*60)
    print(f'Tổng lượt khách nhắn: {s["turns"]} · Số khách (phiên chat): {s["visitors"]}')
    print(f'Trả lời được: {s["answered"]} ({pct(s["answered"],s["turns"])}) · Lỗi: {s["failed"]} · Bị giới hạn lượt: {s["limited"]}')
    print(f'Tra tồn nhanh theo mã: {s["quick_stock"]} · Tư vấn AI: {s["ai"]} · Thời gian trả lời (trung vị): {s["median_seconds"]}s')
    if s['per_day']:print('Theo ngày:',', '.join(f'{d}: {c}' for d,c in s['per_day']))
    if s['failure_reasons']:print('Lý do không trả lời được:',', '.join(f'{r} ({c})' for r,c in s['failure_reasons']))
    c=s['ai_cost']
    if c['ai_turns']:
        print(f'\nCHI PHÍ AI ({c["model"]}, ước tính theo token)')
        print(f'- Tổng: ${c["total_usd"]:.4f} · {c["ai_turns"]} lượt gọi AI · trung bình ${c["per_turn_usd"]:.5f}/lượt · ${c["per_visitor_usd"]:.5f}/khách')
        if c['per_cart_visitor_usd'] is not None:print(f'- Mỗi khách có thêm vào giỏ: ${c["per_cart_visitor_usd"]:.4f} ({c["cart_visitors"]} khách)')
        if c['month_estimate_usd'] is not None:print(f'- Ước tính 30 ngày: ${c["month_estimate_usd"]:.2f}')
        for m in c['compare']:print(f'- Nếu dùng {m["model"]}: ${m["total_usd"]:.4f} (30 ngày ≈ ${m["month_estimate_usd"]})')
    if any(f['count'] for f in s['funnel']):
        print('\nPHỄU CHỐT ĐƠN (khách)')
        for f in s['funnel']:
            if f['count']:print(f'- {f["label"]}: {f["visitors"]} khách ({f["count"]} lần)')
    print('\nKHÁCH HỎI GÌ')
    print(f'- Tìm/tra hàng: {s["product_search_turns"]} lượt · Bot phải hỏi lại khách: {s["clarification_turns"]} lượt')
    if s['policy_topics']:print('- Chính sách:',', '.join(f'{t} ({c})' for t,c in s['policy_topics']))
    print('\nKHÁCH TÌM GÌ')
    for label,key in (('Size','sizes'),('Màu','colors'),('Kiểu','categories'),('Chiều cao gót','heels'),('Mã mẫu','models'),('Dịp','occasions'),('Từ khoá','queries')):
        if s[key]:print(f'- {label}:',', '.join(f'{v} ({c})' for v,c in s[key]))
    if s['outcomes']:print('- Kết quả tra:',', '.join(f'{v} ({c})' for v,c in s['outcomes']))
    print('\nNHU CẦU CHƯA ĐÁP ỨNG (khách tìm nhưng không có hàng để giới thiệu)')
    if not s['unmet_demand']:print('- Chưa có')
    for row in s['unmet_demand']:
        print(f'- {describe(row["criteria"])}: {row["count"]} lượt →',', '.join(f'{k} {v}' for k,v in row['outcomes'].items()))
    if chats and s['review_sessions']:
        print(f'\nĐOẠN CHAT NÊN XEM LẠI (lỗi hoặc bot chưa trả lời trọn) · tối đa {chats}')
        for session in s['review_sessions']:print_chat(session,conversation(session,8))
    print('\nĐã che số điện thoại, email và dãy số dài. Xem một phiên: python insights_report.py --session <mã phiên>')

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--days',type=int,default=7);p.add_argument('--chats',type=int,default=5)
    p.add_argument('--session');p.add_argument('--json',action='store_true')
    a=p.parse_args(argv)
    if not 1<=a.days<=365 or not 0<=a.chats<=50:p.error('days 1-365, chats 0-50')
    if not insights.path().exists():print('Chưa có dữ liệu (chưa có lượt chat nào được ghi).');return 0
    if a.session:
        rows=conversation(a.session,50)
        if a.json:print(json.dumps(rows,ensure_ascii=False,indent=2))
        elif rows:print_chat(a.session,rows,2000)
        else:print('Không tìm thấy phiên này (có thể đã quá hạn lưu).')
        return 0
    turns,found,events=load(a.days);s=summarize(turns,found,a.chats,events)
    if a.json:print(json.dumps(s,ensure_ascii=False,indent=2))
    else:render(a.days,s,a.chats)
    return 0

if __name__=='__main__':sys.exit(main())
