"""Owner's "Sổ tay phối đồ" (style handbook) — the source of truth, on sales-gateway.

The owner writes rough notes on /admin; the AI turns them into one handbook
section (Hermes-skill style: name, title, one-line description, body); the owner
edits and switches it on. Active sections are pushed to hermes-sales, where the
bot opens them on demand with the read-only ``style_guide`` tool. Every turn
only carries the short index (titles + descriptions), so the handbook can grow
without growing the per-turn cost.

Sections teach styling knowledge and how to ask the customer. They never carry
products, prices, stock or promotions. Only the admin API (owner key) writes
here; customer text can never become a section."""
import json,re,sqlite3,threading,time,unicodedata
from handbook_store import Invalid,MAX_TOPICS,clean,slug as check_slug,text,version

STATUSES=('draft','active','off');MAX_NOTES=6000
_lock=threading.Lock()
COLUMNS=('id','created','updated','status','slug','title','description','body','notes')

def path():
    import insights
    return insights.path().with_name('handbook.sqlite3')

def connect():
    p=path();p.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(p,timeout=5)
    db.execute('''CREATE TABLE IF NOT EXISTS topics(id INTEGER PRIMARY KEY,created REAL NOT NULL,updated REAL NOT NULL,
        status TEXT NOT NULL,slug TEXT NOT NULL UNIQUE,title TEXT NOT NULL,description TEXT NOT NULL,body TEXT NOT NULL,notes TEXT NOT NULL)''')
    db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    return db

def _rows(db,where='',args=()):
    return [dict(zip(COLUMNS,r)) for r in db.execute('SELECT '+','.join(COLUMNS)+' FROM topics '+where,args)]

def listing():
    db=connect()
    try:return _rows(db,'ORDER BY status="active" DESC,updated DESC LIMIT 100')
    finally:db.close()

def get(tid):
    db=connect()
    try:rows=_rows(db,'WHERE id=?',(tid,))
    finally:db.close()
    if not rows:raise Invalid('not_found')
    return rows[0]

def active():
    db=connect()
    try:return [{k:r[k] for k in ('slug','title','description','body')} for r in _rows(db,"WHERE status='active' ORDER BY slug")]
    finally:db.close()

def context():
    """Index block for every turn (never raises: the chat must not depend on it)."""
    try:items=active()
    except (sqlite3.Error,OSError,Invalid):return ''
    if not items:return ''
    lines='\n'.join(f"- {t['slug']}: {t['title']} — {t['description']}" for t in items)
    return ('\n\nSTYLE_HANDBOOK (Sổ tay phối đồ do chủ shop Merly duyệt). Khi khách hỏi phối đồ, chọn màu, chọn dáng giày theo dịp hoặc dáng chân, '
            'hay còn phân vân chưa biết chọn gì: gọi style_guide với topic phù hợp dưới đây TRƯỚC khi tư vấn, dựa vào nội dung đó để tư vấn và hỏi thêm khách. '
            'Sổ tay không chứa sản phẩm/giá/tồn kho/khuyến mãi: mẫu cụ thể chỉ lấy từ search_products. Mục lục:\n'+lines)

def _slugify(value):
    value=unicodedata.normalize('NFD',value.replace('đ','d').replace('Đ','D'))
    value=''.join(c for c in value if unicodedata.category(c)!='Mn').lower()
    value=re.sub(r'[^a-z0-9]+','-',value).strip('-')
    return '-'.join(value.split('-')[:8])[:60] or 'muc'

def _unique(db,base,own=None):
    candidate=base;n=2
    while db.execute('SELECT 1 FROM topics WHERE slug=? AND id IS NOT ?',(candidate,own)).fetchone():
        candidate=f'{base[:56]}-{n}';n+=1
    return candidate

WRITER=('Bạn giúp chủ shop giày nữ Merly soạn MỘT mục trong "Sổ tay phối đồ" để trợ lý bán hàng trên web đọc khi tư vấn. '
 'Khách của Merly: nữ, size 35–43, nhiều người chân bè/bàn chân to, hay mua giày công sở, đi tiệc, đi cưới, đi chơi. '
 'Đọc GHI CHÚ CỦA CHỦ SHOP và viết lại thành mục sổ tay rõ ràng, dễ dùng khi chat: gạch đầu dòng ngắn, chia nhóm nếu cần, '
 'cuối mục có phần "Nên hỏi khách:" gồm 2–4 câu hỏi ngắn giúp hiểu khách (dịp, trang phục định phối, màu, độ cao gót quen đi…). '
 'QUAN TRỌNG: giữ đúng ý, gu và mức nhấn mạnh của chủ shop; được bổ sung kiến thức phối đồ phổ thông nhưng không trái ý chủ shop. '
 'KHÔNG ghi tên mẫu, mã mẫu, giá, số tiền, phần trăm, khuyến mãi, link hay số điện thoại (trợ lý lấy sản phẩm/giá từ công cụ riêng). '
 'Không gọi công cụ. Nếu ghi chú không phải kiến thức tư vấn (vd yêu cầu tính năng, thông tin giá/khuyến mãi) thì trả {"not_handbook":"lý do ngắn"}. '
 'Ngược lại chỉ trả về JSON một dòng: {"slug":"ten-chu-de-khong-dau","title":"Tiêu đề ngắn","description":"Dùng khi … (1 câu, tối đa 200 ký tự)","body":"nội dung, tối đa 3500 ký tự, xuống dòng bằng \\n"}')

def draft(notes,writer,title_hint=''):
    """writer(instructions, input_text) -> model text. Stores a draft section."""
    if not isinstance(notes,str) or not 20<=len(notes.strip())<=MAX_NOTES:raise Invalid('notes_length')
    if not isinstance(title_hint,str) or len(title_hint)>80:raise Invalid('invalid_title')
    existing='\n'.join(f"- {t['title']}: {t['description']}" for t in listing()) or '(chưa có)'
    raw=writer(WRITER,f"CÁC MỤC ĐÃ CÓ (tránh trùng):\n{existing}\n\n"+(f"TIÊU ĐỀ CHỦ SHOP GỢI Ý: {title_hint.strip()}\n\n" if title_hint.strip() else '')+f"GHI CHÚ CỦA CHỦ SHOP:\n{notes.strip()}")
    match=re.search(r'\{.*\}',raw or '',re.S)
    try:data=json.loads(match.group(0)) if match else None
    except ValueError:data=None
    if not isinstance(data,dict):raise Invalid('writer_invalid')
    if isinstance(data.get('not_handbook'),str) and data['not_handbook'].strip():raise Invalid('not_handbook',' '.join(data['not_handbook'].split())[:200])
    try:fields={k:text(data.get(k),k) for k in ('title','description','body')}
    except Invalid as exc:raise Invalid('writer_invalid',str(exc)) from None
    base=data.get('slug') if isinstance(data.get('slug'),str) and re.fullmatch(r'[a-z0-9-]{3,60}',data['slug'] or '') else _slugify(fields['title'])
    base=_slugify(base);now=time.time()
    with _lock:
        db=connect()
        try:
            with db:
                cur=db.execute("INSERT INTO topics(created,updated,status,slug,title,description,body,notes) VALUES(?,?,'draft',?,?,?,?,?)",
                               (now,now,_unique(db,base),fields['title'],fields['description'],fields['body'],notes.strip()))
            tid=cur.lastrowid
        finally:db.close()
    return get(tid)

def edit(tid,data,push=None):
    fields={k:text(data.get(k),k) for k in ('title','description','body')}
    with _lock:
        db=connect()
        try:
            with db:
                if not db.execute('SELECT 1 FROM topics WHERE id=?',(tid,)).fetchone():raise Invalid('not_found')
                db.execute('UPDATE topics SET title=?,description=?,body=?,updated=? WHERE id=?',(fields['title'],fields['description'],fields['body'],time.time(),tid))
        finally:db.close()
    sync(push)
    return get(tid)

def set_status(tid,status,push=None):
    if status not in STATUSES:raise Invalid('invalid_status')
    with _lock:
        db=connect()
        try:
            with db:
                row=db.execute('SELECT status FROM topics WHERE id=?',(tid,)).fetchone()
                if not row:raise Invalid('not_found')
                if status=='active' and row[0]!='active' and db.execute("SELECT count(*) FROM topics WHERE status='active'").fetchone()[0]>=MAX_TOPICS:raise Invalid('too_many_active')
                db.execute('UPDATE topics SET status=?,updated=? WHERE id=?',(status,time.time(),tid))
        finally:db.close()
    sync(push)
    return get(tid)

def delete(tid,push=None):
    with _lock:
        db=connect()
        try:
            with db:
                if not db.execute('DELETE FROM topics WHERE id=?',(tid,)).rowcount:raise Invalid('not_found')
        finally:db.close()
    sync(push)

def _meta(db,key,value=None):
    if value is None:
        row=db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone();return row[0] if row else None
    db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,value))

def sync(push,force=False):
    """Push active sections to hermes-sales when they changed (or last push failed).
    Returns the sync state shown on /admin. Never raises for a push failure."""
    if push is None:return status()
    topics=clean(active());want=version(topics)
    db=connect()
    try:
        done=_meta(db,'synced_version')
        if done==want and not force:return status()
        try:
            push(topics)
            with db:_meta(db,'synced_version',want);_meta(db,'synced_at',str(time.time()));_meta(db,'sync_error','')
        except Exception as exc:
            with db:_meta(db,'sync_error',str(exc)[:60] or 'sync_failed')
    finally:db.close()
    return status()

def status():
    topics=clean(active());db=connect()
    try:
        done=_meta(db,'synced_version');at=_meta(db,'synced_at');err=_meta(db,'sync_error') or ''
    finally:db.close()
    return {'active':len(topics),'max_active':MAX_TOPICS,'in_sync':done==version(topics),'synced_at':float(at) if at else None,'error':err}
