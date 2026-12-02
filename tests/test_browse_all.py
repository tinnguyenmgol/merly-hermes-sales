"""Broad search: all in-stock products, near colors, heel widening, style labels."""
import time
import pytest
import merly_tools as t,stock_report,customer_listing,product_discovery as d
from catalog_facets import color_matches,family,style
from test_stock_options import source,product

def shoe(pid,title,color='Đỏ',size='41'):
    p=product(pid,1);p.update(title=title,handle='fixture-'+str(pid))
    p['variants'][0].update(option1=color,option2=size);return p

def checked(**args):
    args={'size':41,'color':'đỏ','heel_selection':'5','check_stock':True,**args};start=time.time()
    raw=t.dispatch('search_products',args)['stock_report']
    return stock_report.validate(raw,None,args,start),raw

@pytest.fixture
def shop(source,monkeypatch):
    monkeypatch.setattr(t,'enrichment',lambda:{});return source

def test_broad_red_includes_near_reds_specific_stays_exact():
    assert family('đỏ')=='do' and family('Màu đỏ')=='do' and family('đỏ đô') is None
    assert all(color_matches('đỏ',c) for c in ('Đỏ','Đỏ Đô','Mận','Đỏ Rượu','Red'))
    assert not any(color_matches('đỏ',c) for c in ('Đen','Hồng','Kem'))
    assert color_matches('đỏ đô','Đỏ Đô') and not color_matches('đỏ đô','Đỏ')
    assert not color_matches('vàng','Rượu Vang')

def test_style_only_from_title_never_guessed():
    assert style('Giày Cao Gót Bít Mũi Gót Nhọn 5cm')=={'toe':'Bít mũi','heel':'Gót nhọn'}
    assert style('Sandal Cao Gót Vuông 5cm Quai Mảnh')=={'toe':'Hở mũi','heel':'Gót vuông, gót thô'}
    assert style('Giày Bigsize Merly 1700')=={}

def test_lists_all_matching_styles_with_near_colors(shop):
    shop['products']=[shoe(100,'Giày Cao Gót Bít Mũi Gót Nhọn 5cm'),shoe(101,'Sandal Cao Gót Vuông 5cm',color='Đỏ Đô'),
        shoe(102,'Giày Cao Gót Mũi Nhọn Gót Thô 5cm',color='Mận'),shoe(103,'Giày Cao Gót Hở Mũi 5cm'),shoe(104,'Giày Cao Gót 5cm',color='Đen'),
        shoe(105,'Giày Cao Gót Gót Nhọn 7cm'),shoe(106,'Giày Cao Gót 5cm',size='40')]
    r,_=checked()
    ids=[x['product_id'] for x in customer_listing.positive_rows(r)]
    assert ids==[100,101,102,103] and r['complete'] and r['color_match']=='family' and 'heel_range' not in r
    styles={x['product_id']:x['style'] for x in r['variants']}
    assert styles[100]=={'toe':'Bít mũi','heel':'Gót nhọn'} and styles[101]['toe']=='Hở mũi' and styles[102]['heel']=='Gót vuông, gót thô'
    shown=customer_listing.project({'reply':'x','stock_options':r})
    assert shown['listing']['shown']==4

def test_few_exact_heels_widens_to_one_cm_each_way(shop):
    shop['products']=[shoe(100,'Giày Cao Gót Bít Mũi 5cm'),shoe(101,'Giày Cao Gót Bít Mũi 4cm'),shoe(102,'Sandal Gót Vuông 6cm'),
        shoe(103,'Giày Cao Gót 7cm'),shoe(104,'Giày Cao Gót 4.5cm')]
    r,raw=checked()
    assert raw['heel_range']==[4,6] and r['heel_range']==[4,6]
    rows=customer_listing.positive_rows(r)
    assert rows[0]['product_id']==100 and {x['product_id'] for x in rows}=={100,101,102,104}
    assert {x['product_id']:x['heel_cm'] for x in rows}[102]==6
    assert r['complete']
    assert 'gót 4–6cm' in d.summary(r)

def test_enough_exact_heels_no_widening(shop):
    shop['products']=[shoe(100+i,'Giày Cao Gót 5cm '+str(i)) for i in range(3)]+[shoe(110,'Giày Cao Gót 6cm')]
    r,raw=checked()
    assert 'heel_range' not in raw and {x['product_id'] for x in customer_listing.positive_rows(r)}=={100,101,102}

def test_forged_heel_range_rejected(shop):
    shop['products']=[shoe(100,'Giày Cao Gót 5cm')]
    args={'size':41,'color':'đỏ','heel_selection':'5','check_stock':True};start=time.time()
    raw=t.dispatch('search_products',args)['stock_report'];raw['heel_range']=[2,9]
    with pytest.raises(stock_report.InvalidReport,match='invalid_heel_range'):stock_report.validate(raw,None,args,start)

def test_out_of_window_heel_row_rejected_even_with_range(shop):
    shop['products']=[shoe(100,'Giày Cao Gót 4cm')]
    args={'size':41,'color':'đỏ','heel_selection':'5','check_stock':True};start=time.time()
    raw=t.dispatch('search_products',args)['stock_report']
    assert raw['heel_range']==[4,6]
    raw['products'][0]['verified_specs']['heel_cm']=8
    with pytest.raises(stock_report.InvalidReport,match='wrong_scope'):stock_report.validate(raw,None,args,start)

def test_lists_up_to_twelve_cards(shop):
    shop['products']=[shoe(100+i,'Giày Cao Gót 5cm '+str(i)) for i in range(15)]
    r,_=checked()
    shown=customer_listing.project({'reply':'x','stock_options':r})
    assert shown['listing']['shown']==12 and shown['listing']['verified_positive_products']>=12
