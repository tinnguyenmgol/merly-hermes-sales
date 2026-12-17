"""The AI reads a compact stock report; cards and checks still get the full one."""
import copy,json,os,time
import pytest
import hermes_client as c,stock_compact as sc,stock_probe
from test_stock_options import source,lookup,TOKEN
from test_client import approved,responses
from test_stock_report import envelope
from test_stock_probe import fetch
from test_gateway import configured

@pytest.fixture
def report_dir(tmp_path,monkeypatch):
    monkeypatch.setenv('MERLY_STOCK_REPORT_DIR',str(tmp_path/'stock-reports'));return tmp_path/'stock-reports'

def realistic(n=40):
    """Shape of a real live report (one variant copied from production output)."""
    variant={"product_id":1071563858,"variant_id":0,"color":"Đỏ","size":"41","price_vnd":339000,"available":True,"known_available":8,"inventory_complete":True,
             "locations":[{"name":"876 Trường Sa","available":4},{"name":"561 Lũy Bán Bích","available":4},{"name":"Tổng Kho","available":0}],
             "product_url":"https://merlyshoes.com/products/guoc-suc-nu-do-mui-nhon-3cm-1647",
             "image_url":"https://cdn.hstatic.net/products/1000040357/1647-giay-suc-merly-do__10__2949816519f34a4abc6690561bc8a764.jpg",
             "image_scope":"variant","offers":[{"label":"SẮC ĐỎ NOEL 20%","benefit":"Giảm 20%","ends_on":"31/12/2026"}]}
    product={"product_id":1071563858,"title":"Guốc sục nữ mũi nhọn gót vuông 3cm da mềm đi làm đi chơi Merly 1647","product_url":variant['product_url'],
             "image_url":variant['image_url'],"image_scope":"product","product_type":"Guốc sục","verified_specs":{"heel_cm":3.0},"style":"mũi nhọn","status":"matched"}
    products=[dict(product,product_id=i,status='matched' if i<8 else 'unchecked' if i%2 else 'no_matching_variants') for i in range(1,28)]
    return {'schema':'merly-product-discovery-v1','operation_id':'f'*32,'complete':True,'products':products,
            'variants':[dict(copy.deepcopy(variant),variant_id=1000+i,product_id=1+i%8) for i in range(n)],'issues':[],'scan':{'stop_reason':'exhausted'}}

def test_compact_view_keeps_every_fact_the_ai_uses(report_dir):
    full=realistic();out=sc.for_model({'stock_report':full})['stock_report']
    v=out['variants'][0]
    assert (v['variant_id'],v['product_id'],v['color'],v['size'],v['price_vnd'],v['available'],v['known_available'])==(1000,1,'Đỏ','41',339000,True,8)
    assert v['stores']=={'876 Trường Sa':4,'561 Lũy Bán Bích':4} and v['offers']==['SẮC ĐỎ NOEL 20%']
    assert out['offer_details']=={'SẮC ĐỎ NOEL 20%':{'benefit':'Giảm 20%','ends_on':'31/12/2026'}}
    assert 'image_url' not in json.dumps(out) and out['complete'] is True and out['scan']==full['scan']
    matched=[p for p in out['products'] if p['status']=='matched']
    assert matched[0]['title'].startswith('Guốc sục') and matched[0]['product_url'].startswith('https://merlyshoes.com/')
    assert all(set(p)=={'product_id','status'} for p in out['products'] if p['status']=='unchecked')
    assert all('product_url' not in p for p in out['products'] if p['status']!='matched')
    assert out['full_report_ref']=='f'*32

def test_compact_view_is_much_shorter(report_dir):
    full=realistic()
    small=sc.for_model({'stock_report':full})
    before=len(json.dumps({'stock_report':full},ensure_ascii=False));after=len(json.dumps(small,ensure_ascii=False))
    assert after<before*0.5,(before,after)

def test_unknown_store_count_stays_visible(report_dir):
    full=realistic(1);full['variants'][0]['locations'][2]['available']=None;full['variants'][0]['inventory_complete']=False
    v=sc.for_model({'stock_report':full})['stock_report']['variants'][0]
    assert v['stores']['Tổng Kho'] is None and v['inventory_complete'] is False

def test_full_report_is_kept_and_expires(report_dir,monkeypatch):
    full=realistic();sc.for_model({'stock_report':full})
    assert sc.load('f'*32)==full
    assert sc.load('../etc/passwd') is None and sc.load('a'*32) is None
    old=time.time()-sc.KEEP_SECONDS-5;os.utime(report_dir/('f'*32+'.json'),(old,old))
    assert sc.load('f'*32) is None

def test_without_a_place_to_keep_it_the_ai_reads_it_all(monkeypatch):
    monkeypatch.delenv('MERLY_STOCK_REPORT_DIR',raising=False);monkeypatch.delenv('CATALOG_CACHE_PATH',raising=False)
    full=realistic();assert sc.for_model({'stock_report':full})=={'stock_report':full}

def test_non_stock_results_untouched(report_dir):
    plain={'status':'ok','products':[{'product_id':1,'image_url':'https://cdn.hstatic.net/x.jpg'}]}
    assert sc.for_model(plain)==plain

def test_gateway_gets_full_report_back_and_cards_are_unchanged(source,approved,report_dir,monkeypatch):
    report=lookup()   # real v2 stock reader output, 20 variants
    monkeypatch.setattr(c,'audit',lambda:True);monkeypatch.setattr(c.secrets,'token_hex',lambda n:TOKEN)
    def run(tool_report):
        def request(path,payload):
            data=responses();data['output']=envelope(tool_report,'blocks')+data['output'];return data
        monkeypatch.setattr(c,'request',request)
        return c.chat('fixture stock request','fixture-user')
    before=run(copy.deepcopy(report))   # what the gateway produced before this change
    compact=sc.for_model({'stock_report':copy.deepcopy(report)})['stock_report']
    assert compact['full_report_ref']==TOKEN and 'locations' not in json.dumps(compact)
    monkeypatch.setattr(c,'fetch_report',lambda ref:sc.load(ref))
    after=run(compact)
    assert len(after['stock_options']['variants'])==20
    assert after['stock_options']==before['stock_options'] and after['reply']==before['reply']

def test_missing_full_report_fails_closed(source,approved,report_dir,monkeypatch):
    compact=sc.for_model({'stock_report':lookup()})['stock_report']
    monkeypatch.setattr(c,'fetch_report',lambda ref:None)
    monkeypatch.setattr(c,'audit',lambda:True);monkeypatch.setattr(c.secrets,'token_hex',lambda n:TOKEN)
    def request(path,payload):
        data=responses();data['output']=envelope(compact,'blocks')+data['output'];return data
    monkeypatch.setattr(c,'request',request)
    reply=c.chat('fixture stock request','fixture-user')
    assert not (reply.get('stock_options') or {}).get('variants')   # no cards from an unchecked view

def test_probe_serves_the_full_report_only_by_its_name(source,report_dir,monkeypatch):
    import threading
    monkeypatch.setenv('API_SERVER_KEY','K'*40)
    server=stock_probe.make_server(('127.0.0.1',0));threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        url='http://127.0.0.1:'+str(server.server_port)+'/report'
        full=realistic();sc.for_model({'stock_report':full})
        assert fetch(url,{'ref':'f'*32})==(200,{'stock_report':full})
        assert fetch(url,{'ref':'f'*32},'wrong')[0]==401
        assert fetch(url,{'ref':'a'*32})[0]==404
        assert fetch(url,{'ref':'f'*32,'x':1})[0]==400
    finally:server.shutdown();server.server_close()

def test_mcp_server_hands_the_model_the_compact_view(report_dir,monkeypatch):
    import asyncio,types,mcp_server
    monkeypatch.setattr(mcp_server,'invoke',lambda name,args:({'stock_report':realistic()},False))
    out=asyncio.run(mcp_server.call_tool(None,types.SimpleNamespace(name='search_products',arguments={})))
    text=json.loads(out.content[0].text)['stock_report']
    assert text['full_report_ref']=='f'*32 and 'image_url' not in out.content[0].text
    assert out.structured_content['stock_report']['full_report_ref']=='f'*32
    monkeypatch.setattr(mcp_server,'invoke',lambda name,args:({'stock_report':realistic()},False))
    other=asyncio.run(mcp_server.call_tool(None,types.SimpleNamespace(name='quote_variant',arguments={})))
    assert 'full_report_ref' not in other.content[0].text
