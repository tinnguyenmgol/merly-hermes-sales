"""Website programs of the month: read from Haravan, matched to products."""
import time
import pytest
import merly_tools as tools,stock_report
import promotions

NOW='2026-12-04T05:00:00Z'
def program(pid,name,value=30,**extra):
    return {'id':pid,'name':name,'status':'enabled','discount_type':'percentage','value':value,
            'starts_at':'2026-12-01T00:00:00Z','ends_at':'2026-12-31T16:59:59Z',**extra}

def web(code,program=True,start=None,**offer):
    return {'code':code,'ispromotion':program,**({'startdate':start} if start else {}),**offer}

@pytest.fixture
def shop(monkeypatch):
    data={'promotions':[
        program(1,'SẮC ĐỎ NOEL 30%',entitled_collection_ids=[900],products_selection='collection_prerequisite',applies_to_resource='collection'),
        program(2,'Bản sao tạo từ SẮC ĐỎ NOEL 20%',20,entitled_product_ids=[101],products_selection='product_prerequisite',applies_to_resource='product'),
        program(3,'Hết hạn',ends_at='2026-11-30T00:00:00Z'),
        program(4,'Tắt',status='disabled'),
        program(5,'Chỉ tại cửa hàng',channels_selection='channel_prerequisite',entitled_channels=['pos']),
        program(6,'Freeship toàn shop',discount_type='shipping',value=0)],
      'discounts':[
        {'id':70,'code':'NOEL10','status':'enabled','discount_type':'percentage','value':10,'starts_at':'2026-12-01T00:00:00Z','ends_at':None,'show_on_web':True},
        {'id':71,'code':'NOIBO50','status':'enabled','discount_type':'percentage','value':50,'starts_at':'2026-12-01T00:00:00Z','ends_at':None,'show_on_web':False}],
      'members':{900:[100,102]},
      # What merlyshoes.com/promotions.json returns: the "Hiển thị" list.
      'website':[web('SẮC ĐỎ NOEL 30%'),web('Bản sao tạo từ SẮC ĐỎ NOEL 20%'),web('Hết hạn'),web('Tắt'),web('Chỉ tại cửa hàng'),
                 web('Freeship toàn shop'),web('NOEL10',False)]}
    calls=[]
    def get(resource,params):
        calls.append(resource)
        if resource=='discounts' and 'code' in params:return {'discounts':[d for d in data['discounts'] if d['code'].lower()==params['code'].lower()]}
        if resource in ('promotions','discounts'):return {resource:data[resource] if params.get('page',1)==1 else []}
        if resource=='products':return {'products':[{'id':i} for i in data['members'][params['collection_id']]] if params['page']==1 else []}
        raise AssertionError(resource)
    monkeypatch.setattr(promotions.h,'get',get)
    def storefront():
        if data.get('website_down'):raise promotions.h.HaravanError('storefront_unavailable')
        shown={'promotions':{},'discounts':{}}
        for r in data['website']:
            item=shown['promotions' if r['ispromotion'] else 'discounts'].setdefault(promotions.key(r['code']),{'name':r['code'],'starts':{r['startdate'][:16]} if r.get('startdate') else set(),'offers':[]})
            if 'savings' in r:item['offers'].append({'start':r.get('startdate','')[:16] or None,**{k:r.get(k) for k in ('savings','take_type','discount_type')}})
        return shown
    monkeypatch.setattr(promotions,'storefront',storefront)
    monkeypatch.setattr(promotions,'datetime',type('D',(),{'now':staticmethod(lambda tz=None:promotions.datetime.fromisoformat(NOW.replace('Z','+00:00'))),'fromisoformat':promotions.datetime.fromisoformat}))
    monkeypatch.setenv('MERLY_PROMOTIONS_ENABLED','1');monkeypatch.setenv('HARAVAN_ACCESS_TOKEN','t'*20)
    promotions.INDEX.update(ts=0,offers=None,building=False)
    data['calls']=calls
    return data

def load():
    offers=promotions.build(promotions.datetime.fromisoformat(NOW.replace('Z','+00:00')))
    promotions.INDEX.update(ts=time.monotonic(),offers=offers,building=False)
    return offers

def test_only_running_web_programs_with_clean_names(shop):
    offers=[o for o in load() if o['kind']=='program']
    assert [o['label'] for o in offers]==['SẮC ĐỎ NOEL 30%','SẮC ĐỎ NOEL 20%','Freeship toàn shop']
    assert offers[0]['product_ids']=={100,102} and offers[1]['product_ids']=={101} and offers[2]['all_products']
    assert offers[0]['ends_on']=='31/12/2026' and offers[0]['benefit']=='Giảm 30%'

def test_only_what_the_website_shows(shop):
    shop['website']=[w for w in shop['website'] if w['code']!='Freeship toàn shop']
    labels=[o['label'] for o in load() if o['kind']=='program']
    assert labels==['SẮC ĐỎ NOEL 30%','SẮC ĐỎ NOEL 20%']

def test_codes_shown_on_website_are_read_personal_ones_never(shop):
    codes=[o for o in load() if o['kind']=='code']
    assert [o['code'] for o in codes]==['NOEL10'] and codes[0]['benefit']=='Giảm 10%'

def test_website_down_keeps_last_good_list(shop):
    load()
    shop['website_down']=True
    promotions.INDEX.update(ts=0)
    promotions._refresh()
    assert promotions.INDEX['error'] is True and len(promotions.INDEX['offers'])==4

def test_same_name_copy_told_apart_by_start(shop):
    shop['promotions'].append(program(11,'SẮC ĐỎ NOEL 30%',50,starts_at='2026-12-02T00:00:00Z'))
    shop['website'][0]=web('SẮC ĐỎ NOEL 30%',start='2026-12-01T00:00:00.000Z')
    assert [o['benefit'] for o in load() if o['label']=='SẮC ĐỎ NOEL 30%']==['Giảm 30%']

def test_name_matching_ignores_case_spacing_and_dash_kind():
    assert promotions.key('Rẻ vì lẻ size – Giảm  50%')==promotions.key('rẻ vì lẻ SIZE - giảm 50%')

def test_programs_attached_to_matching_cards(shop):
    load()
    rows=promotions.attach([{'product_id':100},{'product_id':101},{'product_id':555}])
    assert rows[0]['offers'][0]=={'label':'SẮC ĐỎ NOEL 30%','benefit':'Giảm 30%','ends_on':'31/12/2026'}
    assert rows[1]['offers'][0]['benefit']=='Giảm 20%'
    assert rows[2]['offers']==[{'label':'Freeship toàn shop','benefit':'Ưu đãi phí vận chuyển','ends_on':'31/12/2026'}]

def test_tool_lists_programs_and_filters_by_product(shop):
    load()
    all_=tools.dispatch('get_promotions',{})
    assert all_['status']=='reference_only' and len(all_['offers'])==4 and all_['offers'][0]['applies_to']=='2 sản phẩm'
    assert 'product_ids' not in all_['offers'][0] and all_['stacking_confirmed'] is False
    one=tools.dispatch('get_promotions',{'product_id':101})
    assert [o['label'] for o in one['offers']]==['SẮC ĐỎ NOEL 20%','Freeship toàn shop','NOEL10']

def test_disabled_keeps_old_control(monkeypatch):
    monkeypatch.setenv('MERLY_PROMOTIONS_ENABLED','0')
    assert tools.dispatch('get_promotions',{})['status']=='publication_not_configured'
    assert promotions.attach([{'product_id':1}])==[{'product_id':1}]

def test_card_offers_sanitized():
    good={'label':'SẮC ĐỎ NOEL 30%','benefit':'Giảm 30%','ends_on':'31/12/2026'}
    bad=[{'label':'<b>x</b>','benefit':'Giảm 30%'},{'label':'ok','benefit':'free money'},{'label':'ok','benefit':'Giảm 5%','ends_on':'mai'},'x']
    assert stock_report.clean_offers([good,*bad])==[good]

def test_time_window_and_customer_only_programs_skipped(shop,monkeypatch):
    shop['promotions']+=[program(8,'Middle night Flash Sale',rule_customs=[{'name':'time_range','value':'0-2'}]),
                         program(9,'VIP',customers_selection='customersegment_prerequisite')]
    shop['website']+=[web('Middle night Flash Sale'),web('VIP')]
    assert [o['label'] for o in load() if o['kind']=='program']==['SẮC ĐỎ NOEL 30%','SẮC ĐỎ NOEL 20%','Freeship toàn shop']

def test_inspect_explains_decisions_and_names_only_website_codes(shop,capsys):
    shop['promotions']+=[program(10,'MUA 1 TẶNG 3',discount_type='gift'),program(12,'Đang ẩn')]
    shop['website'].append(web('MUA 1 TẶNG 3'))
    promotions.inspect()
    out=capsys.readouterr().out
    lines=[__import__('json').loads(l) for l in out.splitlines() if l.startswith('{') and '"id"' in l]
    reasons={l['ten']:(l['bot_doc'],l['ly_do']) for l in lines}
    assert reasons['SẮC ĐỎ NOEL 30%']==(True,'đang chạy trên website')
    assert reasons['Hết hạn'][1]=='đã hết hạn' and reasons['Tắt'][1]=='đang tắt'
    assert reasons['Đang ẩn']==(False,'không bật "Hiển thị trên website"')
    assert reasons['MUA 1 TẶNG 3']==(True,'đang chạy trên website') and reasons['Chỉ tại cửa hàng'][0] is False
    assert '"ma": "NOEL10", "bot_doc": true' in out and 'NOIBO50' not in out

def test_storefront_parses_the_website_list(monkeypatch):
    import io,json as j
    body=j.dumps({'promotions':[
        {'code':'Bản sao tạo từ SẮC ĐỎ NOEL 20%','ispromotion':True,'startdate':'2026-12-03T05:44:00.000Z'},
        {'code':'Rẻ vì lẻ size – Giảm 50%','ispromotion':True,'startdate':'2025-08-02T10:37:00.000Z'},
        {'code':'MER20NEW','ispromotion':False},{'code':'','ispromotion':False},{'code':'X'},'junk']}).encode()
    sent={}
    class R(io.BytesIO):
        def __enter__(self):return self
        def __exit__(self,*a):return False
    class O:
        def open(self,req,timeout):sent.update(url=req.full_url,method=req.get_method(),data=j.loads(req.data));return R(body)
    monkeypatch.setattr(promotions.urllib.request,'build_opener',lambda *a:O())
    shown=promotions.storefront()
    assert sent=={'url':'https://merlyshoes.com/promotions.json','method':'POST','data':{'limit':50,'items':[]}}
    assert set(shown['promotions'])=={promotions.key('Bản sao tạo từ SẮC ĐỎ NOEL 20%'),promotions.key('Rẻ vì lẻ size - Giảm 50%')}
    assert shown['promotions'][promotions.key('Bản sao tạo từ SẮC ĐỎ NOEL 20%')]['starts']=={'2026-12-03T05:44'}
    assert list(shown['discounts'])==['mer20new']

def test_storefront_bad_answer_is_an_error(monkeypatch):
    import io
    class R(io.BytesIO):
        def __enter__(self):return self
        def __exit__(self,*a):return False
    class O:
        def open(self,req,timeout):return R(b'<html>')
    monkeypatch.setattr(promotions.urllib.request,'build_opener',lambda *a:O())
    with pytest.raises(promotions.h.HaravanError):promotions.storefront()

def test_product_amount_reads_discount_from_website(shop):
    """Live Haravan names program discounts 'product_amount'; the website row
    carries the value (take_type 2 = %, 1 = đồng)."""
    shop['promotions']+=[program(20,'"RẺ VÌ LẺ SIZE" sale 30%',discount_type='product_amount',value=0,entitled_product_ids=[555],products_selection='product_prerequisite'),
                         program(21,'Mystery',discount_type='product_amount',value=0)]
    shop['discounts'].append({'id':72,'code':'MER20NEW','status':'enabled','discount_type':'product_amount','value':0,'starts_at':'2026-06-13T06:16:00Z','ends_at':None})
    shop['website']+=[web('"RẺ VÌ LẺ SIZE" sale 30%',savings=30,take_type=2,discount_type=6),web('Mystery'),
                      web('MER20NEW',False,savings=20,take_type=2,discount_type=6)]
    offers={o['label']:o for o in load()}
    assert offers['"RẺ VÌ LẺ SIZE" sale 30%']['benefit']=='Giảm 30%' and offers['MER20NEW']['benefit']=='Giảm 20%'
    assert 'Mystery' not in offers
    assert promotions.attach([{'product_id':555}])[0]['offers'][0]['label']=='"RẺ VÌ LẺ SIZE" sale 30%'

def test_web_benefit_rules():
    b=promotions.web_benefit
    assert b({'savings':15000,'take_type':1,'discount_type':6})=='Giảm 15.000đ'
    assert b({'savings':99000,'take_type':1,'discount_type':4})=='Đồng giá 99.000đ'
    assert b({'savings':50,'take_type':2,'discount_type':3})=='Ưu đãi phí vận chuyển'
    for bad in ({'savings':150,'take_type':2},{'savings':10,'take_type':9},{'savings':'x','take_type':1}):
        with pytest.raises(ValueError):b(bad)


def test_gift_programs_read_and_nudge_picks_codes_and_gifts_only(shop):
    shop['promotions']+=[program(30,'MUA 1 TẶNG 3',discount_type='',value=0,entitled_product_ids=[100],products_selection='product_prerequisite'),
                         program(31,'Quà cho mẫu khác',discount_type='gift',value=0,entitled_product_ids=[999],products_selection='product_prerequisite')]
    shop['website']+=[web('MUA 1 TẶNG 3'),web('Quà cho mẫu khác')]
    offers={o['label']:o for o in load()}
    assert offers['MUA 1 TẶNG 3']['kind']=='gift' and offers['MUA 1 TẶNG 3']['benefit']=='Tặng kèm quà'
    picked=promotions.nudge([100])
    kinds=[o['kind'] for o in picked]
    assert kinds[0]=='code' and 'gift' in kinds and 'program' not in kinds
    assert [o['label'] for o in picked if o['kind']=='gift']==['MUA 1 TẶNG 3']
    assert promotions.attach([{'product_id':100}])[0]['offers'][0]['benefit'] in ('Tặng kèm quà','Giảm 20%','Giảm 30%')
