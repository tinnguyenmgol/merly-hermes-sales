"""AI waiting line: first come first served, bounded, never holds a server thread."""
import json
import pytest
import fast_limits as limits,hermes_client as c,public_chat as p,state
from test_gateway import configured
from test_public_chat import public,req,session

class Clock:
    def __init__(self):self.now=1000.0
    def __call__(self):return self.now

@pytest.fixture(autouse=True)
def empty_line():
    limits._WAITING.clear();limits._ACTIVE.clear();yield;limits._WAITING.clear();limits._ACTIVE.clear()

def ask(ticket,clock):
    with limits.queued_slot('AI',ticket,clock) as turn:return turn

def test_free_slot_runs_at_once_and_is_released():
    clock=Clock()
    with limits.queued_slot('AI','a',clock) as turn:
        assert turn['ok'] and limits._ACTIVE['AI']==1
    assert limits._ACTIVE['AI']==0

def test_busy_bot_gives_places_in_order_then_serves_first_come_first():
    clock=Clock()
    with limits.slot('AI') as x,limits.slot('AI') as y:
        assert x and y
        a=ask('a',clock);b=ask('b',clock)
        assert (a['position'],b['position'])==(1,2) and not a['ok']
        assert a['retry_after']<b['retry_after']<=6
        clock.now+=3;assert ask('b',clock)['position']==2   # re-asking keeps the place
    # One slot frees up: only the head of the line gets it, even if b asks first.
    with limits.slot('AI') as busy:
        assert busy
        clock.now+=3
        assert not ask('b',clock)['ok']
        with limits.queued_slot('AI','a',clock) as served:
            assert served['ok'] and served['waited']==6
            assert ask('b',clock)['position']==1
            # A newcomer does not jump the line while someone waits.
            assert ask('c',clock)['position']==2

def test_line_is_bounded_and_full_line_means_busy(monkeypatch):
    monkeypatch.setenv('MERLY_AI_QUEUE_MAX','2');clock=Clock()
    with limits.slot('AI'),limits.slot('AI'):
        assert ask('a',clock)['position']==1 and ask('b',clock)['position']==2
        assert ask('c',clock)=={'ok':False}

def test_nobody_waits_past_the_limit(monkeypatch):
    monkeypatch.setenv('MERLY_AI_QUEUE_WAIT','10');clock=Clock()
    with limits.slot('AI'),limits.slot('AI'):
        ask('a',clock)
        for _ in range(3):clock.now+=4;last=ask('a',clock)
        assert last=={'ok':False,'expired':True} and not limits._WAITING['AI']

def test_closed_tab_loses_its_place():
    clock=Clock()
    with limits.slot('AI'),limits.slot('AI'):
        ask('gone',clock);ask('b',clock)
        clock.now+=limits.STALE_AFTER+1
        assert ask('b',clock)['position']==1

def test_queue_can_be_switched_off_and_bad_settings_are_refused(monkeypatch):
    monkeypatch.setenv('MERLY_AI_QUEUE_MAX','0');clock=Clock()
    with limits.slot('AI'),limits.slot('AI'):
        assert ask('a',clock)=={'ok':False}
    for name,value in (('MERLY_AI_QUEUE_MAX','21'),('MERLY_AI_QUEUE_WAIT','2'),('MERLY_AI_QUEUE_WAIT','x')):
        monkeypatch.setenv(name,value)
        with pytest.raises(ValueError):ask('a',clock)
        monkeypatch.delenv(name)

def test_public_page_gets_place_in_line_without_using_rate_or_budget(public,monkeypatch):
    calls=[]
    monkeypatch.setattr(c,'chat',lambda *a,**k:calls.append(a) or {'reply':'Dạ em đây','conversation_id':'conv_'+'a'*24})
    cookie,token=session()
    with limits.slot('AI'),limits.slot('AI'):
        for _ in range(6):   # more re-asks than the visitor's per-minute limit (4 in this fixture)
            r=req('/api/public/chat','POST',cookie,token,data={'message':'tư vấn giày đi tiệc'})
            body=json.loads(r['raw'])
            assert r['status'].startswith('429') and body=={'error':'ai_queued','position':1,'retry_after':body['retry_after'],'retry_automatically':True}
    assert calls==[]
    db=state.database()
    try:assert db.execute("SELECT count(*) FROM rate_calls WHERE bucket='PUBLIC'").fetchone()[0]==0 and db.execute('SELECT count(*) FROM calls').fetchone()[0]==0
    finally:db.close()
    r=req('/api/public/chat','POST',cookie,token,data={'message':'tư vấn giày đi tiệc'})
    assert r['status'].startswith('200') and len(calls)==1

def test_literal_stock_question_skips_the_line(public,monkeypatch):
    monkeypatch.setattr(c,'chat',lambda *a,**k:pytest.fail('AI is busy'))
    monkeypatch.setattr(c,'probe_stock',lambda scope:{'reply':'synthetic stock','stock_options':{},'model_called':False})
    cookie,token=session()
    with limits.slot('AI'),limits.slot('AI'):
        r=req('/api/public/chat','POST',cookie,token,data={'message':'mẫu 1514 size 38 còn màu gì'})
    assert r['status'].startswith('200')
    assert not limits._WAITING.get('AI')   # answered another way: no place taken in line

def test_page_re_asks_by_itself_and_explains_the_wait():
    js=open('public-web/public.js').read()
    assert "d.error!=='ai_queued'" in js and 'không cần gửi lại' in js
    assert "send({advise:true}" in js and "send(fast?{message,fast:true}:{message}" in js
