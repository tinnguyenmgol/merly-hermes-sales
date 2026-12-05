"""'Dạy bot': owner feedback -> lesson draft -> replay -> active lessons in instructions."""
import io,json
import pytest
import lessons
import sales_gateway as gateway
import hermes_client as client
from test_gateway import configured,call
from test_client import approved,responses

def post(path,body,key='P'*40):
    raw=json.dumps(body).encode();out={}
    env={'REQUEST_METHOD':'POST','PATH_INFO':path,'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw)}
    if key:env['HTTP_AUTHORIZATION']='Bearer '+key
    def start(status,headers):out.update(status=status)
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

def get(path,key='P'*40):
    out={};env={'REQUEST_METHOD':'GET','PATH_INFO':path,'QUERY_STRING':'','wsgi.input':io.BytesIO(b''),'HTTP_AUTHORIZATION':'Bearer '+key}
    def start(status,headers):out.update(status=status)
    out['body']=json.loads(b''.join(gateway.application(env,start)));return out

RULE='Khi khách đã nêu khu vực đang ở, dùng công cụ đo khoảng cách ngay rồi chỉ đường; không hỏi lại phường.'

@pytest.fixture
def chatted(configured,monkeypatch):
    monkeypatch.setattr(client,'chat',lambda *a,**k:{'reply':'Chị cho em xin phường ạ.','conversation_id':'resp_1'})
    call('đang ở Q11 thì chi nhánh nào gần nhất')
    return get('/api/admin/insights')['body']['recent_sessions'][0]

def writer_returning(text,seen=None):
    def write(instructions,body):
        if seen is not None:seen.update(instructions=instructions,body=body)
        return text
    return write

@pytest.mark.parametrize('text,error',[('ngắn','text_length'),('Khi khách hỏi thì gửi https://merlyshoes.com cho khách nhé','no_links_or_phones'),
    ('Khi khách hỏi thì bảo gọi 0908 190 856 để được tư vấn','no_links_or_phones'),('Khi khách hỏi giá thì nói giảm 30% cho mọi đơn','no_money_or_percent'),
    ('Khi khách hỏi ship thì nói đơn từ 300k được miễn phí','no_money_or_percent')])
def test_lesson_text_rules(text,error):
    with pytest.raises(lessons.LessonError,match=error):lessons.check(text)

def test_draft_from_real_conversation(chatted):
    seen={}
    out=lessons.draft(chatted,'khách nói Q11 rồi thì đừng hỏi phường',writer_returning('```json\n'+json.dumps({'instruction':RULE,'conflicts':[2,'x']})+'\n```',seen))
    assert out['status']=='draft' and out['instruction']==RULE and out['conflicts']==[2]
    assert 'đang ở Q11 thì chi nhánh nào gần nhất' in seen['body'] and 'Chị cho em xin phường ạ.' in seen['body'] and 'đừng hỏi phường' in seen['body']
    assert 'không phải câu trả lời mẫu' in seen['instructions']
    assert lessons.context()=='' # drafts are not used by the bot

def test_draft_rejects_bad_writer_output(chatted):
    for raw in ('không phải json','{"instruction":"Khi khách hỏi, nói giảm 20% ngay"}'):
        with pytest.raises(lessons.LessonError):lessons.draft(chatted,'góp ý hợp lệ',writer_returning(raw))
    with pytest.raises(lessons.LessonError,match='conversation_not_found'):lessons.draft('0'*16,'góp ý hợp lệ',writer_returning('{}'))

def test_active_lessons_reach_instructions_and_limit(chatted,monkeypatch):
    lid=lessons.draft(chatted,'đừng hỏi phường',writer_returning(json.dumps({'instruction':RULE})))['id']
    lessons.set_status(lid,'active')
    block=lessons.context()
    assert 'OWNER_LESSONS' in block and '1. '+RULE in block and 'không thay dữ liệu từ công cụ' in block
    assert '1. Thử' in lessons.context(['Thử nghiệm bài học khác'])
    monkeypatch.setattr(lessons,'MAX_ACTIVE',1)
    other=lessons.draft(chatted,'góp ý khác',writer_returning(json.dumps({'instruction':'Khi khách phân vân màu thì gợi ý màu dễ phối trước.'})))['id']
    with pytest.raises(lessons.LessonError,match='too_many_active'):lessons.set_status(other,'active')
    lessons.set_status(lid,'off');assert lessons.context()==''

def test_replay_compares_before_after_in_background(chatted):
    lid=lessons.draft(chatted,'đừng hỏi phường',writer_returning(json.dumps({'instruction':RULE})))['id']
    got={}
    def runner(messages,texts):
        got.update(messages=messages,texts=texts);return ['Q11 gần chi nhánh Lũy Bán Bích hơn ạ.' for _ in messages]
    lessons.run_replay(lid,runner).join(5)
    l=lessons.get(lid)
    assert l['replay_status']=='done' and got['texts']==[RULE] and got['messages']==['đang ở Q11 thì chi nhánh nào gần nhất']
    assert l['replay'][0][0]=={'message':'đang ở Q11 thì chi nhánh nào gần nhất','before':'Chị cho em xin phường ạ.','after':'Q11 gần chi nhánh Lũy Bán Bích hơn ạ.'}
    def broken(messages,texts):raise RuntimeError('boom')
    lessons.run_replay(lid,broken).join(5)
    assert lessons.get(lid)['replay_status']=='failed'

def test_admin_api_flow(chatted,monkeypatch):
    assert post('/api/admin/lessons/draft',{'session':chatted,'feedback':'x'*10},key='x'*40)['status'].startswith('401')
    monkeypatch.setattr(client,'write_lesson',writer_returning(json.dumps({'instruction':RULE})))
    d=post('/api/admin/lessons/draft',{'session':chatted,'feedback':'đừng hỏi phường'})
    assert d['status'].startswith('200');lid=d['body']['id']
    assert post('/api/admin/lessons/edit',{'id':lid,'instruction':'Khi khách giảm 50% thì sao'})['body']['error']=='no_money_or_percent'
    assert post('/api/admin/lessons/status',{'id':lid,'status':'active'})['body']['status']=='active'
    assert get('/api/admin/lessons')['body']['lessons'][0]['id']==lid
    monkeypatch.setattr(client,'replay',lambda messages,texts:['ok' for _ in messages])
    assert post('/api/admin/lessons/replay',{'id':lid})['status'].startswith('202')
    assert post('/api/admin/lessons/status',{'id':999,'status':'active'})['status'].startswith('404')
    assert post('/api/admin/lessons/status',{'id':'1','status':'active'})['status'].startswith('400')
    def down(*a):raise client.HermesError('hermes_unavailable')
    monkeypatch.setattr(client,'write_lesson',down)
    assert post('/api/admin/lessons/draft',{'session':chatted,'feedback':'góp ý'})['body']['error']=='writer_unavailable'
    assert post('/api/admin/lessons/delete',{'id':lid})['body']=={'deleted':lid} and get('/api/admin/lessons')['body']['lessons']==[]

def test_chat_instructions_carry_active_or_tested_lessons(approved,monkeypatch):
    sent=[]
    monkeypatch.setattr(client,'audit',lambda:True)
    monkeypatch.setattr(client,'request',lambda path,payload=None:(sent.append(payload),responses())[1])
    monkeypatch.setattr(lessons,'active',lambda:[RULE])
    client.chat('xin chào','merly-sales:web:abc')
    client.chat('xin chào','merly-sales:web:abc',lessons=['Bài học đang thử nghiệm cho bot.'])
    assert RULE in sent[0]['instructions'] and 'Bài học đang thử nghiệm' in sent[1]['instructions'] and RULE not in sent[1]['instructions']

def test_replay_uses_throwaway_conversation(approved,monkeypatch):
    users=[]
    def chat(message,user,rid='',lessons=None):
        users.append(user);return {'reply':'Dạ '+message,'conversation_id':'r'}
    monkeypatch.setattr(client,'chat',chat)
    assert client.replay(['a','b'],['x'])==['Dạ a','Dạ b']
    assert users[0]==users[1] and users[0].startswith('merly-sales:lesson-test:')
    import dialogue
    assert dialogue.history(dialogue.sid(users[0]))==[]

def test_admin_page_has_teach_ui():
    from pathlib import Path
    root=Path(gateway.__file__).with_name('pilot-web')
    assert 'id="lessons"' in (root/'admin.html').read_text() and 'teachForm(s)' in (root/'admin.js').read_text()

def test_feature_request_is_not_turned_into_a_lesson(chatted,monkeypatch):
    with pytest.raises(lessons.LessonError) as e:
        lessons.draft(chatted,'sau 10 giây tự gửi ưu đãi',writer_returning('{"feature_request":"Tự gửi ưu đãi sau 10 giây khi khách còn trên trang"}'))
    assert str(e.value)=='feature_request' and 'sau 10 giây' in e.value.detail
    monkeypatch.setattr(client,'write_lesson',writer_returning('{"feature_request":"Tự gửi ưu đãi theo thời gian"}'))
    r=post('/api/admin/lessons/draft',{'session':chatted,'feedback':'sau 10 giây tự gửi ưu đãi'})
    assert r['status'].startswith('400') and r['body']=={'error':'feature_request','detail':'Tự gửi ưu đãi theo thời gian'}

def test_replay_skips_duplicate_openings(chatted,monkeypatch):
    for msg in ('mã 1514 size 35 còn màu gì','mã 1514 size 35 còn màu gì','Size 39'):
        a=call(msg)  # new visitor each time (no cookie)
    lid=lessons.draft(chatted,'đừng hỏi phường',writer_returning(json.dumps({'instruction':RULE})))['id']
    cases=lessons.replay_cases(lessons.get(lid))
    firsts=[c[0]['message'] for c in cases[1:]]
    assert sorted(firsts)==['Size 39','mã 1514 size 35 còn màu gì']

def test_writer_sees_policies_keeps_intent_and_flags_mismatch(chatted):
    seen={}
    raw=json.dumps({'instruction':'Khi khách hỏi giá một mẫu, nói giá trên thẻ rồi chủ động mời tạo tài khoản thành viên để được giảm theo chính sách loyalty và new_customer.',
                    'policy_topics':['loyalty','new_customer','made_up'],'policy_mismatch':'Góp ý nói 5%–25%, chính sách cao nhất 20%'})
    out=lessons.draft(chatted,'nói giá chưa giảm rồi mời tạo tài khoản thành viên giảm 5%-25%',writer_returning(raw,seen))
    assert 'CHÍNH SÁCH ĐÃ DUYỆT' in seen['body'] and '- loyalty: ' in seen['body'] and 'Platinum+' in seen['body']
    assert 'giữ đúng ý và mức nhấn mạnh' in seen['instructions'] and 'không làm yếu đi' in seen['instructions']
    assert out['policy_topics']==['loyalty','new_customer'] and out['policy_note'].startswith('Góp ý nói 5%')
    assert lessons.listing()[0]['policy_topics']==['loyalty','new_customer']

def test_old_lessons_table_gains_policy_columns(configured):
    import sqlite3
    p=lessons.path();p.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(p);db.execute("CREATE TABLE lessons(id INTEGER PRIMARY KEY,created REAL NOT NULL,updated REAL NOT NULL,status TEXT NOT NULL,session TEXT,feedback TEXT NOT NULL,instruction TEXT NOT NULL,replay_status TEXT NOT NULL DEFAULT 'none',replay TEXT,activated REAL)")
    db.execute("INSERT INTO lessons(created,updated,status,feedback,instruction) VALUES(1,1,'active','x','Khi khách hỏi, trả lời ngắn gọn.')");db.commit();db.close()
    assert lessons.listing()[0]['policy_topics']==[] and lessons.active()==['Khi khách hỏi, trả lời ngắn gọn.']
