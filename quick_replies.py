"""Quick-reply buttons under a bot message, so a question never ends the chat.

The AI may end its reply with one line "Lựa chọn: A | B | C"; that line is
lifted out of the text and becomes buttons. Without it, simple rules add
buttons: size 35–43 when the bot asks for a size, and "find similar" when a
model lacks the size. A button only sends its label back as the customer's
next message; it grants nothing the customer could not type.
"""
import re
from catalog_query import norm

MAX=4;MAX_LEN=40
MARKER=re.compile(r'^\s*(?:[-*•]\s*)?(?:\*\*)?\s*(?:Lựa chọn(?: nhanh)?|Chọn nhanh)\s*(?:\*\*)?\s*[:：]\s*(?:\*\*)?\s*(.+?)\s*(?:\*\*)?\s*$',re.I)
SIZES=['Size '+str(n) for n in range(35,44)]

def clean(options,limit=MAX):
    out=[]
    for raw in options if isinstance(options,list) else []:
        if not isinstance(raw,str):continue
        text=re.sub(r'\s+',' ',raw).strip().strip('"“”[]()*').strip()
        if not 1<=len(text)<=MAX_LEN or re.search(r'https?:|www\.|[<>{}\\]',text,re.I):continue
        if text.lower() not in (x.lower() for x in out):out.append(text)
        if len(out)>=limit:break
    return out

def from_text(text):
    """(reply without the marker line, options) — only the last line counts."""
    lines=text.rstrip().split('\n')
    if not lines:return text,[]
    found=MARKER.match(lines[-1])
    if not found:return text,[]
    options=clean(found.group(1).split('|'))
    rest='\n'.join(lines[:-1]).rstrip()
    return (rest if rest.strip() else text),options

ASKS_SIZE=re.compile(r'(?:size|co) (?:nao|may|bao nhieu)|(?:xin|cho em biet|cho em xin|gui em|chon|xac nhan) (?:them )?(?:size|co giay)|mang size|di size')

def for_answer(answer):
    """Rule-based buttons when the reply gave none."""
    report=answer.get('stock_options') if isinstance(answer.get('stock_options'),dict) else {}
    shown=any(isinstance(r,dict) and r.get('available') is True for r in report.get('variants') or [])
    reply=answer.get('reply') if isinstance(answer.get('reply'),str) else ''
    if report.get('mode')=='all_options' and not shown and type(report.get('size')) is int and (report.get('complete') is True or report.get('related_models')):
        size=report['size'];opts=[]
        for r in report.get('related_models') or []:
            if r.get('has_requested_size'):opts.append('Mẫu '+r['model_code']+' size '+str(size))
        opts=opts[:2]+['Tìm mẫu tương tự size '+str(size)]
        return clean(opts)
    if not shown and '?' in reply and ASKS_SIZE.search(norm(reply)):return list(SIZES)
    return []
