"""Display facets read from source text: near-color families and title styles.

Color: a bare family word from the customer ("đỏ") also matches near shades
named in Haravan ("Đỏ Đô", "Mận", "Rượu Vang"); a specific name ("đỏ đô")
matches that name only. Style labels come from product titles only; an
unlabeled title stays unlabeled (never guessed).
"""
import re
from catalog_query import norm,words

NEAR={
 'do':{'do','man','ruou','burgundy','red','wine','maroon','son','cherry'},
 'den':{'den','black'},
 'trang':{'trang','white','kem','ivory'},
 'kem':{'kem','be','nude','cream','beige','trang','ivory'},
 'be':{'be','kem','nude','cream','beige'},
 'nude':{'nude','be','kem','beige','cream'},
 'hong':{'hong','pink','phan','ruoc'},
 'xanh':{'xanh','blue','green','navy','mint'},
 'nau':{'nau','brown','socola','chocolate','camel','tan','bo'},
 'vang':{'vang','gold','yellow'},
 'bac':{'bac','silver','metallic'},
 'xam':{'xam','grey','gray','ghi'},
 'tim':{'tim','purple','violet','lavender'},
 'cam':{'cam','orange'},
 'da':{'nude','be','kem','beige','skin'},  # "màu da": skin tone; bare "da" is often leather
}

def family(requested):
    """Family key when the customer named a color only broadly, else None."""
    if not isinstance(requested,str):return None
    tokens=[w for w in words(requested) if w!='mau']
    return tokens[0] if len(tokens)==1 and tokens[0] in NEAR else None

def color_matches(requested,actual):
    if not isinstance(requested,str) or not isinstance(actual,str):return False
    if norm(requested)==norm(actual):return True
    key=family(requested)
    if key is None:return False
    found=set(words(actual))
    if key=='vang' and 'ruou' in found:return False  # rượu vang is a red
    if key=='da' and (found=={'da'} or found=={'mau','da'}):return True
    return bool(found&NEAR[key])

TOE=(('Hở mũi',r'\b(?:ho mui|sandal|sandals|xang dan|peep ?toe|dep)\b'),
     ('Bít mũi',r'\b(?:bit mui|mui nhon|mui tron|mui vuong|pump|pumps|bup be)\b'))
HEEL=(('Gót nhọn',r'\b(?:got nhon|got kim|stiletto)\b'),
      ('Gót vuông, gót thô',r'\b(?:got vuong|got tru|got tho|got to|got ban|block heel)\b'),
      ('Đế xuồng',r'\b(?:de xuong|got xuong|wedge)\b'))

def style(title):
    text=norm(title or '')
    out={}
    for key,table in (('toe',TOE),('heel',HEEL)):
        for label,pattern in table:
            if re.search(pattern,text):out[key]=label;break
    return out
