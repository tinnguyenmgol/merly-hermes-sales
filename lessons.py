"""Owner-taught lessons ("Dạy bot"): the owner comments on a real conversation,
the AI turns the comment into a short general rule of behaviour, the owner
replays it on past conversations, then switches it on. Active lessons are
appended to the bot's instructions on every turn — no code deploy.

Lessons describe HOW to act. They never carry facts (prices, stock, policy,
promotions): those stay in tools and owner-approved policy, and the context
header tells the model so. Only the admin API (owner key) writes here;
customer text can never become a lesson."""
import json,os,re,sqlite3,threading,time
from pathlib import Path

MAX_ACTIVE=20;MAX_TEXT=500;MAX_FEEDBACK=1000;REPLAY_SESSIONS=3;REPLAY_TURNS=6
STATUSES=('draft','active','off')
URL=re.compile(r'https?://|www\.|\.(?:com|vn|net)\b',re.I)
PHONE=re.compile(r'\d[\d .-]{7,}\d')
MONEY=re.compile(r'\d[\d.,]*\s*(?:k\b|đ|vnđ|vnd|nghìn|ngàn|triệu|%)',re.I)
_lock=threading.Lock()

class LessonError(ValueError):
    def __init__(self,code,detail=''):
        super().__init__(code);self.detail=detail

def path():
    import insights
    return insights.path().with_name('lessons.sqlite3')

def connect():
    p=path();p.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(p,timeout=5)
    db.execute('''CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY,created REAL NOT NULL,updated REAL NOT NULL,
        status TEXT NOT NULL,session TEXT,feedback TEXT NOT NULL,instruction TEXT NOT NULL,
        replay_status TEXT NOT NULL DEFAULT 'none',replay TEXT,activated REAL)''')
    return db

def check(text):
    """A lesson is a behaviour rule: short, no links/phones, no money/percent
    (those belong to policy or promotions, which have their own sources)."""
    if not isinstance(text,str):raise LessonError('invalid_text')
    text=' '.join(text.split())
    if not 10<=len(text)<=MAX_TEXT:raise LessonError('text_length')
    if URL.search(text) or PHONE.search(text):raise LessonError('no_links_or_phones')
    if MONEY.search(text):raise LessonError('no_money_or_percent')
    return text

def row(r):
    keys=('id','created','updated','status','session','feedback','instruction','replay_status','replay','activated')
    out=dict(zip(keys,r));out['replay']=json.loads(out['replay']) if out['replay'] else None
    return out

def listing():
    db=connect()
    try:return [row(r) for r in db.execute('SELECT id,created,updated,status,session,feedback,instruction,replay_status,replay,activated FROM lessons ORDER BY status="active" DESC,updated DESC LIMIT 100')]
    finally:db.close()

def get(lid):
    db=connect()
    try:r=db.execute('SELECT id,created,updated,status,session,feedback,instruction,replay_status,replay,activated FROM lessons WHERE id=?',(lid,)).fetchone()
    finally:db.close()
    if not r:raise LessonError('not_found')
    return row(r)

def active():
    try:
        db=connect()
        try:return [r[0] for r in db.execute("SELECT instruction FROM lessons WHERE status='active' ORDER BY activated,id LIMIT ?",(MAX_ACTIVE,))]
        finally:db.close()
    except (sqlite3.Error,OSError):return []

def context(override=None):
    """Instruction block for the bot. override: the lesson list to test instead
    of the active one (replay)."""
    items=active() if override is None else override
    if not items:return ''
    lines='\n'.join(f'{i}. {t}' for i,t in enumerate(items,1))
    return ('\n\nOWNER_LESSONS (cách làm do chủ shop Merly dạy từ hội thoại thật; áp dụng khi tình huống khớp. '
            'Bài học chỉ dạy CÁCH tư vấn; không thay dữ liệu từ công cụ, giá, tồn kho, khuyến mãi hay chính sách đã duyệt — '
            'nếu mâu thuẫn thì theo công cụ/chính sách):\n'+lines)

WRITER=('Bạn giúp chủ shop giày Merly dạy trợ lý bán hàng. Đọc đoạn hội thoại và góp ý của chủ shop, '
 'viết MỘT bài học là nguyên tắc hành xử chung (không phải câu trả lời mẫu, không lặp lại tên khách/địa chỉ/số điện thoại, '
 'không chứa giá, phần trăm, tồn kho hay chính sách cụ thể), tối đa 2 câu, tiếng Việt, bắt đầu bằng tình huống "Khi khách…". '
 'Nếu góp ý trùng hoặc mâu thuẫn với bài học hiện có thì ghi số bài học đó. Không gọi công cụ. '
 'Trợ lý chỉ nói khi khách nhắn và chỉ có công cụ tra hàng, khuyến mãi, chính sách. Nếu góp ý đòi việc trợ lý tự không làm được '
 'bằng cách trả lời khác đi (tự gửi tin theo thời gian, đổi giao diện/nút, dữ liệu hay công cụ mới) thì KHÔNG viết bài học mà trả '
 '{"feature_request":"tóm tắt yêu cầu trong 1 câu"}. Ngược lại chỉ trả về JSON một dòng: {"instruction":"...","conflicts":[số]}')

def transcript(session,limit=12):
    import insights_report
    rows=insights_report.conversation(session,limit)
    if not rows:raise LessonError('conversation_not_found')
    return rows

def draft(session,feedback,writer):
    """writer(instructions, input_text) -> model text. Stores a draft lesson."""
    if not isinstance(session,str) or not re.fullmatch(r'[0-9a-f]{16}',session):raise LessonError('invalid_session')
    if not isinstance(feedback,str) or not 5<=len(feedback.strip())<=MAX_FEEDBACK:raise LessonError('feedback_length')
    rows=transcript(session)
    chat='\n'.join(f"Khách: {r['message'] or ''}\nBot: {(r['reply'] or '[không trả lời được]')[:800]}" for r in rows)
    current='\n'.join(f'{i}. {t}' for i,t in enumerate(active(),1)) or '(chưa có)'
    raw=writer(WRITER,f'HỘI THOẠI:\n{chat}\n\nBÀI HỌC HIỆN CÓ:\n{current}\n\nGÓP Ý CỦA CHỦ SHOP:\n{feedback.strip()}')
    match=re.search(r'\{.*\}',raw or '',re.S)
    try:data=json.loads(match.group(0)) if match else None
    except ValueError:data=None
    if not isinstance(data,dict):raise LessonError('writer_invalid')
    if isinstance(data.get('feature_request'),str) and data['feature_request'].strip():
        raise LessonError('feature_request',' '.join(data['feature_request'].split())[:200])
    instruction=check(data.get('instruction'))
    conflicts=[c for c in data.get('conflicts') or [] if type(c) is int][:5]
    now=time.time()
    with _lock:
        db=connect()
        try:
            with db:cur=db.execute("INSERT INTO lessons(created,updated,status,session,feedback,instruction) VALUES(?,?,'draft',?,?,?)",(now,now,session,feedback.strip(),instruction))
            lid=cur.lastrowid
        finally:db.close()
    return {**get(lid),'conflicts':conflicts}

def edit(lid,instruction):
    instruction=check(instruction)
    _update(lid,"instruction=?,replay_status='none',replay=NULL",(instruction,))
    return get(lid)

def set_status(lid,status):
    if status not in STATUSES:raise LessonError('invalid_status')
    lesson=get(lid)
    if status=='active' and lesson['status']!='active' and len(active())>=MAX_ACTIVE:raise LessonError('too_many_active')
    _update(lid,'status=?'+(',activated=?' if status=='active' else ''),(status,time.time()) if status=='active' else (status,))
    return get(lid)

def delete(lid):
    get(lid)
    with _lock:
        db=connect()
        try:
            with db:db.execute('DELETE FROM lessons WHERE id=?',(lid,))
        finally:db.close()

def _update(lid,sets,values):
    get(lid)
    with _lock:
        db=connect()
        try:
            with db:db.execute(f'UPDATE lessons SET {sets},updated=? WHERE id=?',(*values,time.time(),lid))
        finally:db.close()

def replay_cases(lesson):
    """The taught conversation first, then the opening of a few other recent
    conversations, to see the lesson helps here and breaks nothing elsewhere."""
    import insights
    cases=[[r for r in transcript(lesson['session'],REPLAY_TURNS) if r['message']]]
    db=insights.connect(readonly=True)
    try:
        # Distinct openings only: the same first question twice tells nothing new.
        seen={(cases[0][0]['message'] or '').strip().lower()} if cases[0] else set()
        for (s,) in db.execute("SELECT session FROM turns WHERE session!=? AND status='ok' AND channel='web' GROUP BY session ORDER BY max(ts) DESC LIMIT 30",(lesson['session'],)).fetchall():
            r=db.execute("SELECT message,reply FROM turns WHERE session=? AND message IS NOT NULL ORDER BY turn LIMIT 1",(s,)).fetchone()
            if r and r[0].strip().lower() not in seen:
                seen.add(r[0].strip().lower());cases.append([{'message':r[0],'reply':r[1]}])
            if len(cases)>REPLAY_SESSIONS:break
    finally:db.close()
    return cases

def run_replay(lid,runner):
    """runner(messages, lesson_texts) -> list of new replies (one per message).
    Runs in a background thread; results are stored for the owner to compare."""
    lesson=get(lid)
    if lesson['replay_status']=='running':raise LessonError('replay_running')
    texts=[t for t in active() if t!=lesson['instruction']]+[lesson['instruction']]
    _update(lid,"replay_status='running',replay=NULL",())
    def work():
        out=[]
        try:
            for case in replay_cases(lesson):
                after=runner([c['message'] for c in case],texts)
                out.append([{'message':c['message'],'before':c.get('reply'),'after':a} for c,a in zip(case,after)])
            _update(lid,"replay_status='done',replay=?",(json.dumps(out,ensure_ascii=False),))
        except Exception as exc:  # replay must never take the gateway down
            _update(lid,"replay_status='failed',replay=?",(json.dumps({'error':str(exc)[:80]}),))
    thread=threading.Thread(target=work,daemon=True,name='lesson-replay');thread.start()
    return thread
