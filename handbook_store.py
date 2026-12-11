"""Synced copy of the owner's "Sổ tay phối đồ" (style handbook) for the bot.

Same shape as a Hermes skill: each topic has a short name, a title, a one-line
description (the index the bot sees on every turn) and a body that the bot
opens on demand with the read-only ``style_guide`` tool, so a long handbook
does not cost tokens on every turn.

The owner edits topics on /admin (sales-gateway, source of truth). The gateway
pushes the ACTIVE topics to the hermes-sales probe, which writes this file.
Nothing the bot or a customer says can write here.
"""
import hashlib,json,os,re,tempfile
from pathlib import Path

SLUG=re.compile(r'[a-z0-9]+(?:-[a-z0-9]+){0,7}')
MAX_TOPICS=30;LIMITS={'title':(3,80),'description':(10,200),'body':(40,4000)}
URL=re.compile(r'https?://|www\.|\.(?:com|vn|net)\b',re.I)
PHONE=re.compile(r'\d[\d .-]{7,}\d')
MONEY=re.compile(r'\d[\d.,]*\s*(?:k\b|đ|vnđ|vnd|nghìn|ngàn|triệu|%)',re.I)

class Invalid(ValueError):
    def __init__(self,code,detail=''):
        super().__init__(code);self.detail=detail

def text(value,field):
    """Normalised field text. Body keeps line breaks (bullets); others are one line."""
    if not isinstance(value,str):raise Invalid('invalid_'+field)
    value=value.replace('\r\n','\n').strip()
    value='\n'.join(' '.join(line.split()) for line in value.split('\n')) if field=='body' else ' '.join(value.split())
    value=re.sub(r'\n{3,}','\n\n',value)
    low,high=LIMITS[field]
    if not low<=len(value)<=high:raise Invalid(field+'_length')
    if URL.search(value) or PHONE.search(value):raise Invalid('no_links_or_phones',field)
    if MONEY.search(value):raise Invalid('no_money_or_percent',field)
    return value

def slug(value):
    if not isinstance(value,str) or not SLUG.fullmatch(value) or len(value)>60:raise Invalid('invalid_slug')
    return value

def clean(topics):
    if not isinstance(topics,list) or len(topics)>MAX_TOPICS:raise Invalid('invalid_topics')
    out=[];seen=set()
    for t in topics:
        if not isinstance(t,dict) or set(t)!={'slug','title','description','body'}:raise Invalid('invalid_topic')
        row={'slug':slug(t['slug']),**{k:text(t[k],k) for k in ('title','description','body')}}
        if row['slug'] in seen:raise Invalid('duplicate_slug')
        seen.add(row['slug']);out.append(row)
    return out

def version(topics):
    return hashlib.sha256(json.dumps(topics,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:16]

def path():
    explicit=os.getenv('MERLY_HANDBOOK_PATH','').strip()
    if explicit:return Path(explicit)
    catalog=os.getenv('CATALOG_CACHE_PATH','').strip()
    return Path(catalog).with_name('handbook.json') if catalog else None

def save(topics):
    topics=clean(topics);p=path()
    if p is None:raise Invalid('handbook_path_not_configured')
    p.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps({'version':version(topics),'topics':topics},ensure_ascii=False)
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.handbook-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(data)
        os.replace(tmp,p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True);raise
    return version(topics)

def load():
    p=path()
    if p is None or not p.exists():return []
    try:data=json.loads(p.read_text(encoding='utf-8'))
    except (OSError,ValueError):raise Invalid('handbook_unreadable') from None
    if not isinstance(data,dict):raise Invalid('handbook_unreadable')
    return clean(data.get('topics'))
