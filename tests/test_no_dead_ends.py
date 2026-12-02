"""Replies never end in a dead end: model sizes, nearby codes, quick replies."""
import copy,time
import pytest
import merly_tools as t,stock_report,quick_replies,customer_listing
from agent_answer import present
from test_stock_options import source,product,TOKEN

def validated(model,size,**extra):
    args={'model_code':model,'size':size,'check_stock':True,'stock_request_id':TOKEN,**extra};start=time.time()
    raw=t.dispatch('search_products',args)['stock_report']
    report=stock_report.classify(stock_report.validate(raw,TOKEN,args,start));return raw,report

def test_model_without_requested_size_lists_its_sizes(source):
    p=product(100,6)
    for i,v in enumerate(p['variants']):v['option2']=str(36+i)  # sizes 36–41
    source['products']=[p]
    raw,report=validated('1514',43)
    assert raw['model_sizes']==[36,37,38,39,40,41] and report['model_sizes']==[36,37,38,39,40,41]
    text=stock_report.summary(report)
    assert 'không sản xuất size 43' in text and '36–41' in text and 'tương tự' in text
    assert quick_replies.for_answer({'reply':text,'stock_options':report})==['Tìm mẫu tương tự size 43']

def test_unknown_code_points_to_models_sharing_its_number(source):
    a=product(100,2);a.update(title='Giày Cao Gót Merly 1597',handle='giay-cao-got-1597')
    for v in a['variants']:v['option2']='43'
    b=product(101,2);b.update(title='Giày Bệt Merly 1597-1p',handle='giay-bet-1597-1p')
    c=product(102,2);c.update(title='Giày Merly 1598',handle='giay-1598')
    source['products']=[a,b,c]
    raw,report=validated('1597-10P',43)
    assert report['operation_status']=='no_match'
    assert [r['model_code'] for r in report['related_models']]==['1597','1597-1p']
    assert report['related_models'][0]['has_requested_size'] and not report['related_models'][1]['has_requested_size']
    text=stock_report.summary(report)
    assert '1597 (có size 43)' in text and '1598' not in text
    assert quick_replies.for_answer({'reply':text,'stock_options':report})==['Mẫu 1597 size 43','Tìm mẫu tương tự size 43']

def test_forged_related_models_dropped(source):
    source['products']=[]
    args={'model_code':'1597-10P','size':43,'check_stock':True,'stock_request_id':TOKEN};start=time.time()
    raw=t.dispatch('search_products',args)['stock_report']
    raw['related_models']=[{'model_code':'<script>','sizes':[43]},{'model_code':'1597','sizes':[99]}]
    report=stock_report.validate(raw,TOKEN,args,start)
    assert report['related_models']==[{'model_code':'1597','sizes':[],'has_requested_size':False}]

def test_ai_choice_line_becomes_buttons():
    text,opts=quick_replies.from_text('Chị thích kiểu nào ạ?\nLựa chọn: Cao gót | Giày bệt | Sandal')
    assert text=='Chị thích kiểu nào ạ?' and opts==['Cao gót','Giày bệt','Sandal']
    text,opts=quick_replies.from_text('Em tìm theo size tham khảo 37.\n**Lựa chọn:** Đổi sang size 36 | Đổi sang size 38')
    assert opts==['Đổi sang size 36','Đổi sang size 38'] and 'Lựa chọn' not in text
    _,opts=quick_replies.from_text('Lựa chọn: https://x.com | '+'a'*60+' | Hỏi nhân viên')
    assert opts==['Hỏi nhân viên']
    assert quick_replies.from_text('Lựa chọn ở giữa\nkhông phải dòng cuối')[1]==[]

def test_asking_size_gets_size_buttons():
    opts=quick_replies.for_answer({'reply':'Dạ, chị muốn mua giày bệt ạ. Chị chọn size nào để em tìm mẫu còn hàng cho mình?'})
    assert opts==['Size '+str(n) for n in range(35,44)]
    assert quick_replies.for_answer({'reply':'Chị bấm Thêm vào giỏ nhé.'})==[]

def test_present_lifts_choice_line():
    data={'output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'Merly chuyên giày nữ size 35–43 ạ.\nLựa chọn: Xem giày bệt | Xem cao gót | Hỏi nhân viên'}]}]}
    body=present(data,'resp_q',0)
    assert body['reply']=='Merly chuyên giày nữ size 35–43 ạ.' and body['suggestions']==['Xem giày bệt','Xem cao gót','Hỏi nhân viên']

from test_gateway import configured,call
import hermes_client as client

def test_gateway_returns_ai_suggestions_or_size_buttons(configured,monkeypatch):
    monkeypatch.setattr(client,'chat',lambda *a:{'reply':'Chị thích kiểu nào ạ?','conversation_id':'resp_g','suggestions':['Cao gót','Giày bệt']})
    assert call('chị muốn mua giày')['body']['suggestions']==['Cao gót','Giày bệt']
    monkeypatch.setattr(client,'chat',lambda *a:{'reply':'Chị mang size mấy ạ?','conversation_id':'resp_h'})
    assert call('mua giày bẹp')['body']['suggestions'][0]=='Size 35'
    monkeypatch.setattr(client,'chat',lambda *a:{'reply':'Dạ vâng ạ.','conversation_id':'resp_i'})
    assert 'suggestions' not in call('cảm ơn em')['body']

def test_gateway_buttons_for_model_without_size(configured,monkeypatch):
    report={'mode':'all_options','model_code':'1597-10P','size':43,'complete':False,'operation_status':'no_match','variants':[],'issues':[],
            'coverage':{'candidate_products':0},'related_models':[{'model_code':'1597','sizes':[42,43],'has_requested_size':True}]}
    monkeypatch.setattr(client,'chat',lambda *a:{'reply':'Em chưa thấy mã 1597-10P ạ.','conversation_id':'resp_j','stock_options':report})
    body=call('mã 1597-10P size 43 còn màu gì')['body']
    assert body['suggestions']==['Mẫu 1597 size 43','Tìm mẫu tương tự size 43']
