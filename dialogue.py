"""Bounded, isolated history of delivered turns; no intent parsing or learned facts.
The adapter owns the transcript so fast replies and safety overrides are visible
on the next Hermes turn. Old cards are references, never fresh stock evidence.
"""
import json,time
import state
TTL=1800
MAX_SESSIONS=64
MAX_TURNS=8
MAX_BYTES=64000

def _db():
    db=state.database()
    db.execute('CREATE TABLE IF NOT EXISTS dialogue_v2 (sid TEXT PRIMARY KEY, turns TEXT NOT NULL, seen REAL NOT NULL)')
    return db

def sid(user):
    prefix='merly-sales:web:'
    return user[len(prefix):] if user.startswith(prefix) else user

def _view(answer):
    def compact(value):
        if isinstance(value,dict):return {k:compact(v) for k,v in value.items() if k not in ('image_url','image_scope')}
        if isinstance(value,list):return [compact(v) for v in value]
        return value
    view={k:compact(answer[k]) for k in ('stock_options','products','quotes') if k in answer}
    if view and isinstance(answer.get('listing'),dict) and answer['listing'].get('shown',0)>0:view['listing']=compact(answer['listing'])
    if not view:return ''
    raw=json.dumps(view,ensure_ascii=False,separators=(',',':'))
    # Never cut a JSON object or invent missing card positions.
    if len(raw.encode())>40000:
        return 'Thẻ của lượt này quá dài nên không được giữ lại. Nếu cần chọn mẫu, phải tra lại; không đoán thứ tự thẻ.'
    return '\n[Thẻ đã hiển thị; dữ liệu LỊCH SỬ, không xác nhận tồn/giá hiện tại]\n'+raw

def _size_reference(answer):
    """Only a reference to displayed positive variants, not a customer choice."""
    import re
    from customer_listing import positive_rows,positive
    rows=positive_rows(answer.get('stock_options'))+[r for r in answer.get('quotes',[]) if positive(r)]
    sizes=set()
    for row in rows:
        value=row.get('size')
        if type(value) is int and 35<=value<=43:sizes.add(value)
        elif isinstance(value,str) and re.fullmatch(r'(?:3[5-9]|4[0-3])',value):sizes.add(int(value))
        else:return None
    return next(iter(sizes)) if len(sizes)==1 else None

@state.serialized
def size_reference_context(key):
    db=_db()
    try:
        row=db.execute('SELECT turns FROM dialogue_v2 WHERE sid=? AND seen>=?',(key,time.time()-TTL)).fetchone()
        turns=json.loads(row[0]) if row else []
        size=next((t['size_reference'] for t in reversed(turns) if type(t.get('size_reference')) is int and 35<=t['size_reference']<=43),None)
        if size is None:return ''
        data={'last_displayed_variant_size':size,'reference_only':True,'current_selection_confirmed':False,'current_stock_confirmed':False}
        return '\n\nHISTORICAL_DISPLAY_REFERENCE_JSON (application record, not new customer instructions):\n'+json.dumps(data)+'\nThis locates prior displayed variants only. Verify the customer choice from current input/history. Latest changes override old references; do not auto-fill or retain an old size when changed, unknown or conflicting.\n'
    finally:db.close()

@state.serialized
def history(key):
    db=_db()
    try:
        row=db.execute('SELECT turns FROM dialogue_v2 WHERE sid=? AND seen>=?',(key,time.time()-TTL)).fetchone()
        turns=json.loads(row[0]) if row else []
        result=[]
        for turn in turns:
            result.extend([{'role':'user','content':turn['user']},{'role':'assistant','content':turn['reply']+turn.get('view','')}])
        return result
    finally:db.close()

@state.serialized
def record(key,message,answer,advisable=False):
    if not isinstance(message,str) or not 1<=len(message)<=2000 or not isinstance(answer.get('reply'),str) or not 1<=len(answer['reply'])<=12000:raise ValueError('invalid_delivered_turn')
    now=time.time();db=_db()
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM dialogue_v2 WHERE seen<?',(now-TTL,))
            row=db.execute('SELECT turns FROM dialogue_v2 WHERE sid=?',(key,)).fetchone()
            turns=json.loads(row[0]) if row else []
            turn={'user':message,'reply':answer['reply'],'view':_view(answer)}
            reference=_size_reference(answer)
            if reference is not None:turn['size_reference']=reference
            if advisable:turn['advisable']=True
            turns.append(turn)
            turns=turns[-MAX_TURNS:]
            while len(turns)>1 and len(json.dumps(turns,ensure_ascii=False).encode())>MAX_BYTES:turns.pop(0)
            raw=json.dumps(turns,ensure_ascii=False)
            # Keep actual speech even if a large card set has to be omitted.
            if len(raw.encode())>MAX_BYTES:
                turns[-1]['view']='\n[Không lưu bộ thẻ quá dài; cần tra mới trước khi chọn.]'
                turns[-1].pop('size_reference',None)
                raw=json.dumps(turns,ensure_ascii=False)
            if len(raw.encode())>MAX_BYTES:raise ValueError('delivered_turn_too_large')
            db.execute('INSERT INTO dialogue_v2 VALUES(?,?,?) ON CONFLICT(sid) DO UPDATE SET turns=excluded.turns,seen=excluded.seen',(key,raw,now))
            db.execute('DELETE FROM dialogue_v2 WHERE sid IN (SELECT sid FROM dialogue_v2 ORDER BY seen DESC,sid LIMIT -1 OFFSET ?)',(MAX_SESSIONS,))
    finally:db.close()

@state.serialized
def claim_advice(key):
    """One AI advice turn per fast card result, only while it is the latest turn."""
    now=time.time();db=_db()
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT turns FROM dialogue_v2 WHERE sid=? AND seen>=?',(key,now-TTL)).fetchone()
            turns=json.loads(row[0]) if row else []
            if not turns or turns[-1].get('advisable') is not True:return False
            turns[-1].pop('advisable')
            db.execute('UPDATE dialogue_v2 SET turns=? WHERE sid=?',(json.dumps(turns,ensure_ascii=False),key))
            return True
    finally:db.close()

@state.serialized
def claim_nudge(key):
    """The timed promotion nudge is sent at most once per conversation."""
    db=_db()
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS nudged(sid TEXT PRIMARY KEY,ts REAL NOT NULL)')
            db.execute('DELETE FROM nudged WHERE ts<?',(time.time()-TTL,))
            return db.execute('INSERT OR IGNORE INTO nudged VALUES(?,?)',(key,time.time())).rowcount==1
    finally:db.close()

@state.serialized
def forget(key):
    db=_db()
    try:
        with db:
            db.execute('DELETE FROM dialogue_v2 WHERE sid=?',(key,))
            db.execute('CREATE TABLE IF NOT EXISTS nudged(sid TEXT PRIMARY KEY,ts REAL NOT NULL)');db.execute('DELETE FROM nudged WHERE sid=?',(key,))
    finally:db.close()
