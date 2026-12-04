"""Website programs of the month: read from Haravan, matched to products."""
import time
import pytest
import merly_tools as tools,stock_report
import promotions

NOW='2026-12-04T05:00:00Z'
def program(pid,name,value=30,**extra):
    return {'id':pid,'name':name,'status':'enabled','discount_type':'percentage','value':value,
            'starts_at':'2026-12-01T00:00:00Z','ends_at':'2026-12-31T16:59:59Z',**extra}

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
      'members':{900:[100,102]}}
    calls=[]
    def get(resource,params):
        calls.append(resource)
        if resource in ('promotions','discounts'):return {resource:data[resource] if params.get('page',1)==1 else []}
        if resource=='products':return {'products':[{'id':i} for i in data['members'][params['collection_id']]] if params['page']==1 else []}
        raise AssertionError(resource)
    monkeypatch.setattr(promotions.h,'get',get)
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
    offers=load()
    assert [o['label'] for o in offers]==['SẮC ĐỎ NOEL 30%','SẮC ĐỎ NOEL 20%','Freeship toàn shop']
    assert offers[0]['product_ids']=={100,102} and offers[1]['product_ids']=={101} and offers[2]['all_products']
    assert offers[0]['ends_on']=='31/12/2026' and offers[0]['benefit']=='Giảm 30%'

def test_codes_only_when_marked_shown_on_website(shop,monkeypatch):
    assert not any(o['kind']=='code' for o in load())
    monkeypatch.setenv('MERLY_DISCOUNT_WEB_FIELD','show_on_web')
    codes=[o for o in load() if o['kind']=='code']
    assert [o['code'] for o in codes]==['NOEL10']

def test_programs_attached_to_matching_cards(shop):
    load()
    rows=promotions.attach([{'product_id':100},{'product_id':101},{'product_id':555}])
    assert rows[0]['offers'][0]=={'label':'SẮC ĐỎ NOEL 30%','benefit':'Giảm 30%','ends_on':'31/12/2026'}
    assert rows[1]['offers'][0]['benefit']=='Giảm 20%'
    assert rows[2]['offers']==[{'label':'Freeship toàn shop','benefit':'Ưu đãi phí vận chuyển','ends_on':'31/12/2026'}]

def test_tool_lists_programs_and_filters_by_product(shop):
    load()
    all_=tools.dispatch('get_promotions',{})
    assert all_['status']=='reference_only' and len(all_['offers'])==3 and all_['offers'][0]['applies_to']=='2 sản phẩm'
    assert 'product_ids' not in all_['offers'][0] and all_['stacking_confirmed'] is False
    one=tools.dispatch('get_promotions',{'product_id':101})
    assert [o['label'] for o in one['offers']]==['SẮC ĐỎ NOEL 20%','Freeship toàn shop']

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
    assert [o['label'] for o in load()]==['SẮC ĐỎ NOEL 30%','SẮC ĐỎ NOEL 20%','Freeship toàn shop']

def test_inspect_explains_decisions_and_never_prints_codes(shop,capsys):
    shop['promotions'].append(program(10,'MUA 1 TẶNG 3',discount_type='gift'))
    promotions.inspect()
    out=capsys.readouterr().out
    lines=[__import__('json').loads(l) for l in out.splitlines() if l.startswith('{') and '"id"' in l]
    reasons={l['ten']:(l['bot_doc'],l['ly_do']) for l in lines}
    assert reasons['SẮC ĐỎ NOEL 30%']==(True,'đang chạy trên website')
    assert reasons['Hết hạn'][1]=='đã hết hạn' and reasons['Tắt'][1]=='đang tắt'
    assert reasons['MUA 1 TẶNG 3'][1].startswith('loại ưu đãi') and reasons['Chỉ tại cửa hàng'][0] is False
    assert 'NOEL10' not in out and 'NOIBO50' not in out and '"ma_giam_gia": 2' in out

def test_find_display_flag_reports_the_separating_field(monkeypatch,capsys):
    rows={('promotions',1088439486):{'id':1,'name':'a','is_display':1,'status':'enabled'},
          ('promotions',1088439478):{'id':2,'name':'b','is_display':1,'status':'enabled'},
          ('promotions',1088310604):{'id':3,'name':'c','is_display':0,'status':'disabled'}}
    codes={c:{'id':i,'code':c,'show_web':'1','status':'enabled'} for i,c in enumerate(['MER20NEW','NEWML','MERFSH','DN50SHIP'],10)}
    codes['SNT12260908686091']={'id':99,'code':'SNT12260908686091','show_web':'0','status':'enabled'}
    def get(resource,params):
        if resource=='discounts':return {'discounts':[codes[params['code']]]}
        kind,ident=resource.split('/');ident=int(ident)
        if kind=='promotions':return {'promotion':rows[('promotions',ident)]}
        return {'discount':next(c for c in codes.values() if c['id']==ident)}
    monkeypatch.setattr(promotions.h,'get',get)
    promotions.find_display_flag()
    out=capsys.readouterr().out
    assert '"truong": "is_display"' in out and '"truong": "show_web"' in out and 'MER20NEW' not in out
