"""Runtime-configurable rates; paid AI budget unchanged by default."""
import os,threading
from contextlib import contextmanager
DEFAULTS={'AI_PER_MINUTE':6,'AI_PER_DAY':100,'PUBLIC_PER_MINUTE':120,'VISITOR_PER_MINUTE':12,'STOCK_PER_MINUTE':30,'AI_CONCURRENT':2,'STOCK_CONCURRENT':1}
def limit(name):
    raw=os.getenv('MERLY_'+name,str(DEFAULTS[name]))
    if not raw.isascii() or not raw.isdecimal() or not 1<=int(raw)<=10000:raise ValueError('invalid_rate_configuration')
    value=int(raw)
    if name.endswith('_CONCURRENT') and value>2:raise ValueError('concurrency_requires_capacity_review')
    return value
_GUARD=threading.Lock();_ACTIVE={};_SESSIONS={}
@contextmanager
def slot(kind):
    maximum=limit(kind+'_CONCURRENT')
    if limit('AI_CONCURRENT')+limit('STOCK_CONCURRENT')>3:raise ValueError('fast_worker_reservation_required')
    with _GUARD:
        ok=_ACTIVE.get(kind,0)<maximum
        if ok:_ACTIVE[kind]=_ACTIVE.get(kind,0)+1
    try:yield ok
    finally:
        if ok:
            with _GUARD:_ACTIVE[kind]-=1
# Waiting line for AI turns. Nobody holds a server thread while waiting: a
# busy turn answers at once with its place in line and the page asks again a
# few seconds later. First come, first served; a place is lost if the page
# stops asking (closed tab), and nobody waits longer than QUEUE_WAIT.
QUEUE_DEFAULTS={'AI_QUEUE_MAX':6,'AI_QUEUE_WAIT':40}
QUEUE_BOUNDS={'AI_QUEUE_MAX':(0,20),'AI_QUEUE_WAIT':(5,60)}
STALE_AFTER=12  # seconds without a re-ask before a place is given up
_WAITING={}     # kind -> {ticket: [joined, last_seen]} (insertion order = line order)
def queue_limit(name):
    raw=os.getenv('MERLY_'+name,str(QUEUE_DEFAULTS[name]))
    low,high=QUEUE_BOUNDS[name]
    if not raw.isascii() or not raw.isdecimal() or not low<=int(raw)<=high:raise ValueError('invalid_rate_configuration')
    return int(raw)
def retry_after(position):
    """Seconds until the page asks again: sooner near the front of the line."""
    return min(6,1+position)
@contextmanager
def queued_slot(kind,ticket,clock=None,join=True):
    """Yield {'ok':True} when this turn may run now, {'ok':False,'position':n,
    'retry_after':s} while it waits in line, or {'ok':False} when the line is
    full or the wait ran out (the old "busy, try later" answer).
    join=False: a turn with its own fallback (literal stock question) takes a
    free slot if there is one but never takes a place in line."""
    import time
    now=(clock or time.monotonic)()
    maximum=limit(kind+'_CONCURRENT')
    if limit('AI_CONCURRENT')+limit('STOCK_CONCURRENT')>3:raise ValueError('fast_worker_reservation_required')
    size,wait=queue_limit(kind+'_QUEUE_MAX'),queue_limit(kind+'_QUEUE_WAIT')
    with _GUARD:
        line=_WAITING.setdefault(kind,{})
        for t in [t for t,(_,seen) in line.items() if now-seen>STALE_AFTER]:line.pop(t)
        free=maximum-_ACTIVE.get(kind,0)
        tickets=list(line)
        outcome={'ok':False}
        if ticket in line:
            index=tickets.index(ticket)
            if index<free:outcome={'ok':True,'waited':now-line.pop(ticket)[0]}
            elif now-line[ticket][0]>wait:line.pop(ticket);outcome={'ok':False,'expired':True}
            else:
                line[ticket][1]=now
                outcome={'ok':False,'position':index+1,'retry_after':retry_after(index+1)}
        elif len(line)<free:outcome={'ok':True,'waited':0}
        elif join and len(line)<size:
            line[ticket]=[now,now]
            outcome={'ok':False,'position':len(line),'retry_after':retry_after(len(line))}
        if outcome['ok']:_ACTIVE[kind]=_ACTIVE.get(kind,0)+1
    try:yield outcome
    finally:
        if outcome['ok']:
            with _GUARD:_ACTIVE[kind]-=1
@contextmanager
def session(sid):
    with _GUARD:
        ok=sid not in _SESSIONS
        if ok:_SESSIONS[sid]=True
    try:yield ok
    finally:
        if ok:
            with _GUARD:_SESSIONS.pop(sid,None)
