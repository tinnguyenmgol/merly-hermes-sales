"""What the AI reads from a stock report, and where the full report waits.

A live stock report carries everything the product cards need: image and page
links per variant, every store's count, every offer. The model needs far less
to talk with the customer, and every character it reads costs time and money
(the 20 longest reports averaged ~30,000 characters, mostly links and repeats).

So the tool server saves the full report in the container (stock-reports/,
kept 15 minutes) and hands the model a compact view naming the report. The
gateway fetches the full report back by that name before checking evidence and
drawing cards, so cards, links and validation see exactly what they saw before.
"""
import json,os,re,time
from pathlib import Path

REF=re.compile(r'[0-9a-f]{32}')
KEEP_SECONDS=900
MAX_FILES=300

def folder():
    explicit=os.getenv('MERLY_STOCK_REPORT_DIR')
    if explicit:return Path(explicit)
    cache=os.getenv('CATALOG_CACHE_PATH')
    return Path(cache).with_name('stock-reports') if cache else None

def ref_of(report):
    """The report's own random id (discovery: operation_id, stock: stock_request_id)."""
    for key in ('operation_id','stock_request_id'):
        value=report.get(key)
        if isinstance(value,str) and REF.fullmatch(value):return value
    return None

def save(report):
    """Keep the full report for the gateway; returns its name or None."""
    where=folder();ref=ref_of(report)
    if where is None or ref is None:return None
    where.mkdir(parents=True,exist_ok=True)
    now=time.time()
    try:
        old=sorted(where.glob('*.json'),key=lambda p:p.stat().st_mtime)
        for i,p in enumerate(old):
            if now-p.stat().st_mtime>KEEP_SECONDS or i<len(old)-MAX_FILES:p.unlink(missing_ok=True)
    except OSError:pass
    target=where/(ref+'.json');tmp=where/('.'+ref+'.tmp')
    tmp.write_text(json.dumps(report,ensure_ascii=False));os.replace(tmp,target)
    return ref

def load(ref):
    where=folder()
    if where is None or not isinstance(ref,str) or not REF.fullmatch(ref):return None
    target=where/(ref+'.json')
    try:
        if time.time()-target.stat().st_mtime>KEEP_SECONDS:return None
        report=json.loads(target.read_text())
    except (OSError,ValueError):return None
    return report if isinstance(report,dict) and ref_of(report)==ref else None

# Product rows: the AI needs what the model is, whether it matched and why not.
# Images are for cards only; the page link only matters for a matched model.
PRODUCT_DROP={'image_url','image_scope'}
def product_view(row):
    out={k:v for k,v in row.items() if k not in PRODUCT_DROP}
    if row.get('status')!='matched':out.pop('product_url',None)
    if row.get('status')=='unchecked':
        # Never examined (scan stopped first): the id and status are the fact.
        out={k:out[k] for k in ('product_id','status') if k in out}
    return out

def variant_view(row,offers):
    out={k:v for k,v in row.items() if k not in ('image_url','image_scope','product_url','locations','offers')}
    stores={}
    for place in row.get('locations') or []:
        if isinstance(place,dict) and isinstance(place.get('name'),str) and place.get('available')!=0:
            stores[place['name']]=place.get('available')
    out['stores']=stores   # stores not listed have 0; null = not read
    labels=[]
    for offer in row.get('offers') or []:
        if isinstance(offer,dict) and isinstance(offer.get('label'),str):
            offers.setdefault(offer['label'],{k:v for k,v in offer.items() if k!='label'})
            labels.append(offer['label'])
    if labels:out['offers']=labels
    return out

def compact(report,ref):
    """The model's view of a stock report (same facts, no card-only data)."""
    offers={}
    view={k:v for k,v in report.items() if k not in ('products','variants')}
    view['products']=[product_view(p) for p in report.get('products') or [] if isinstance(p,dict)]
    view['variants']=[variant_view(v,offers) for v in report.get('variants') or [] if isinstance(v,dict)]
    if offers:view['offer_details']=offers
    view['full_report_ref']=ref
    view['view_note']='Compact view for the assistant. Product cards show images, links and full store detail to the customer; stores lists only stores with stock (others have 0).'
    return view

def for_model(result):
    """MCP side: swap a full stock report for its compact view when it can be kept."""
    report=result.get('stock_report') if isinstance(result,dict) else None
    if not isinstance(report,dict):return result
    try:ref=save(report)
    except (OSError,TypeError,ValueError):ref=None
    if ref is None:return result   # nowhere to keep it: the model reads it all, as before
    return {**result,'stock_report':compact(report,ref)}
