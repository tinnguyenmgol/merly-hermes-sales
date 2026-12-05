"""Owner-tunable chat behaviour, changed on /admin without a deploy.

Only fixed keys with validated values: the owner can tune timing and what the
offer nudge mentions, never inject text or code. Stored next to the /admin data."""
import sqlite3,threading,time

DEFAULTS={
    'nudge_enabled':True,       # send the offer note after product cards
    'nudge_after_seconds':10,   # owner: web shoppers skim fast
    'nudge_codes':True,         # website discount codes
    'nudge_gifts':True,         # gift programs
    'nudge_ai':True,            # the AI writes the note (template if it fails)
}
LIMITS={'nudge_after_seconds':(5,60)}
_lock=threading.Lock();_cache={'ts':0.0,'values':None}
CACHE_SECONDS=5

class SettingsError(ValueError):pass

def path():
    import insights
    return insights.path().with_name('owner_settings.sqlite3')

def _connect():
    p=path();p.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(p,timeout=5)
    db.execute('CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value INTEGER NOT NULL,updated REAL NOT NULL)')
    return db

def get():
    """Current values (defaults for anything unset or unreadable)."""
    now=time.monotonic()
    if _cache['values'] is not None and now-_cache['ts']<CACHE_SECONDS:return dict(_cache['values'])
    values=dict(DEFAULTS)
    try:
        db=_connect()
        try:
            for key,value in db.execute('SELECT key,value FROM settings'):
                if key in DEFAULTS:values[key]=bool(value) if isinstance(DEFAULTS[key],bool) else int(value)
        finally:db.close()
    except (sqlite3.Error,OSError):pass
    _cache.update(ts=now,values=values)
    return dict(values)

def update(changes):
    if not isinstance(changes,dict) or not changes or set(changes)-set(DEFAULTS):raise SettingsError('unknown_setting')
    rows=[]
    for key,value in changes.items():
        if isinstance(DEFAULTS[key],bool):
            if not isinstance(value,bool):raise SettingsError('invalid_value')
            rows.append((key,int(value)))
        else:
            low,high=LIMITS[key]
            if type(value) is not int or not low<=value<=high:raise SettingsError('invalid_value')
            rows.append((key,value))
    with _lock:
        db=_connect()
        try:
            with db:db.executemany('INSERT INTO settings VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated',[(k,v,time.time()) for k,v in rows])
        finally:db.close()
        _cache.update(values=None)
    return get()
