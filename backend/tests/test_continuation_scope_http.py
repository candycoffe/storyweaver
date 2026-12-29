"""Test only synthetic story content through the public HTTP author endpoints."""
import json
import pytest
from app.config import get_settings
from app.llm import context_pack
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import Project,Node
from app.services import ledger

def seed(db,t='演练'):
    p=Project(title=t);db.add(p);db.flush()
    a=Node(project_id=p.id,title='第一场',summary='货箱到了',content='一只豁口的木碗滚到窗边。',status='selected')
    db.add(a);db.flush()
    b=Node(project_id=p.id,parent_id=a.id,title='第二场',summary='安顿',content='来人住进南山。',status='selected')
    db.add(b);db.flush();a.selected_child_id=b.id
    n=Node(project_id=p.id,parent_id=b.id,title='第三场',summary='陈乔在市场停下',content='',status='selected')
    db.add(n);db.flush();b.selected_child_id=n.id;db.commit()
    return p,a,b,n

def capture(monkeypatch):
    calls=[]
    def send(self,*,system,user,max_tokens,**kwargs):
        calls.append([system,user,max_tokens])
        return LLMResult(text='雨水落在市场门口。',model=self.model)
    monkeypatch.setattr(FakeProvider,'generate_text',send)
    return calls

def run(client,n,**body):
    r=client.post(f'/api/v1/nodes/{n.id}/content:generate',json=dict(preview=True,**body))
    assert r.status_code==200,r.text
    return r.json()

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_p01_exclusion_does_not_resurrect_address(client,db_session,monkeypatch,mode):
    db=db_session;p,a,b,n=seed(db);s=get_settings();monkeypatch.setattr(s,"continuation_strategy",mode)
    for chapter,addr in ((a,'旧址北街'),(b,'迁往南山')):
        ledger.write_fact(db,p,chapter,dict(subject_type='character',subject_name='陈乔',predicate='住址',value=addr),source='author')
    db.commit(); calls=capture(monkeypatch)
    run(client,n,instruction="写陈乔现在的住所。",author_excludes=[b.id])
    assert calls and '旧址北街' not in calls[0][1] and '迁往南山' not in calls[0][1]
    run(client,n,instruction="写陈乔现在的住所。")
    assert '迁往南山' in calls[-1][1]

def test_i02_shadow_actual_messages_and_additive_calls(client,db_session,monkeypatch):
    db=db_session;p,a,b,n=seed(db);s=get_settings();calls=capture(monkeypatch)
    from app.models import NodeRevision, NodeSummary, NarrativeFact, NarrativeEvent, CharacterRelation, LedgerSyncJob
    from sqlalchemy import select,func
    models=(Node,NodeRevision,NodeSummary,NarrativeFact,NarrativeEvent,CharacterRelation,LedgerSyncJob)
    def business():return [db.scalar(select(func.count()).select_from(cls)) for cls in models]
    before=business()
    monkeypatch.setattr(s,'continuation_strategy','legacy'); old=run(client,n,instruction='继续市场一段');first=list(calls);calls.clear()
    monkeypatch.setattr(s,'continuation_strategy','shadow');run(client,n,instruction='继续市场一段')
    assert calls==first and len(first)==1 and business()==before
    # Inject at the pure selector boundary, not shared authorization/validation.
    # The same fallback output, calls, quality and business-state assertions apply.
    from app.llm import continuation_fit
    def raise_candidate(**kwargs):
        raise ValueError("synthetic candidate unavailable")
    monkeypatch.setattr(continuation_fit,'select_continuation',raise_candidate);monkeypatch.setattr(s,'continuation_strategy','candidate')
    calls.clear(); got=run(client,n,instruction='继续市场一段')
    assert calls==first and business()==before and db.get(Node,n.id).content==""
    assert '部分非必要' in str(got['quality'])
    assert got['content']==old['content']

@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_p04_bound_reveal_with_shared_actor_does_not_release_sibling(client,db_session,monkeypatch,mode):
    p,a,b,n=seed(db_session); s=get_settings();monkeypatch.setattr(s,'continuation_strategy',mode)
    for partner,sec in [('唐宁','灰羽暗记'),('许松','柏木图样')]:
        ledger.write_relation(db_session,p,a,{'a_name':'陈乔','b_name':partner,'surface':'陌路搭档','true_relation':sec,'facade':True,'known_by':{'读者':True,'陈乔':False,'旁人':'部分'}},source='author')
    ledger.write_event(db_session,p,a,{'kind':'reveal','state':'planned','description':'陈乔和唐宁核对印记','planned_reveal_node':n.id,'related':['陈乔','唐宁']},source='author')
    db_session.commit();calls=capture(monkeypatch)
    run(client,n,instruction='陈乔和唐宁走进市场。')
    prompt=calls[0][1];assert '灰羽暗记' in prompt and '柏木图样' not in prompt
    assert '仅部分知情' in prompt and '读者知情不代表角色可以据此行动' in prompt
    calls.clear();res=run(client,n,instruction='本章不要揭露暗号，陈乔仍在市场。')
    assert all(w not in calls[0][1] for w in ('灰羽暗记','柏木图样'))
    assert '柏木图样' not in json.dumps(res['context_manifest'],ensure_ascii=False)

@pytest.mark.parametrize("mode",["legacy","candidate"])
def test_p05_c02_c04_final_messages_rewrite_end_and_protected_sources(client,db_session,monkeypatch,mode,caplog):
    from app.models import NodeSummary, SettingItem
    from app.routers import tree
    from app.llm.context_manifest import content_hash
    p,a,b,n=seed(db_session)
    restricted="空谷红铅标记"
    a.content="这章有只旧木碗。密文是"+restricted+"。";a.content_generation+=1
    db_session.add(SettingItem(project_id=p.id,type="character",name="陈乔",description="他口袋里的秘密是"+restricted+"。"))
    db_session.add(NodeSummary(project_id=p.id,node_id=a.id,summary="原来的密文是"+restricted+"。",source_hash=content_hash(a.content),content_generation=a.content_generation,status="active"))
    db_session.flush()
    ledger.write_relation(db_session,p,a,{'a_name':'陈乔','b_name':'唐宁','surface':'陌路搭档','true_relation':restricted,'facade':True,'known_by':{'读者':False,'陈乔':False}},source='author')
    ledger.write_fact(db_session,p,a,{'subject_type':'character','subject_name':'陈乔','predicate':'拿着','value':'旧木碗','evidence':a.content},source='author')
    ledger.write_event(db_session,p,a,{'kind':'reveal','state':'planned','description':'暗号是'+restricted,'related':['唐宁','陈乔']},source='author')
    db_session.commit()
    s=get_settings();monkeypatch.setattr(s,"continuation_strategy",mode)
    fake_draft="走廊里吹过一阵风。"*1050+"末句标志是浅碧色的船票。"
    messages=[]
    def write_fake(self,*,system,user,max_tokens,**_):
        messages.append((system,user,max_tokens))
        return LLMResult(text=fake_draft if len(messages)==1 else '她把船票收进了旧口袋。',model=self.model)
    monkeypatch.setattr(FakeProvider,'generate_text',write_fake)
    monkeypatch.setattr(tree,'_semantic_check',lambda **kw:{"status":"fail","findings":[{"severity":"FAIL","label":"收尾","excerpt":"浅碧色的船票","reason":"暗号为"+restricted+"。","suggestion":"把最后一句改成收起船票。"}]} if len(messages)==1 else {"status":"pass","findings":[]})
    result=run(client,n,instruction="陈乔进门，不揭露暗号。",settings={"reference_text":"外部引文含"+restricted+"。"})
    assert len(messages)==2 and fake_draft in messages[1][1] and '最后一句改成收起船票' in messages[1][1]
    assert all(restricted not in x+y for x,y,_ in messages)
    assert restricted not in json.dumps(result['context_manifest'],ensure_ascii=False)
    assert restricted not in caplog.text
    budgets=[v for block in result['context_manifest'] for v in block['source_refs'] if v.get('type')=='input_budget']
    assert [v['input_chars'] for v in budgets]==[len(x)+len(y) for x,y,_ in messages]
    assert all(v['known_window'] is False for v in budgets)
