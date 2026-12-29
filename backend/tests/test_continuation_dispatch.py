"""续写上下文：合成材料；核对写作侧实际可见内容与重写完整性。"""
import json
from app.llm.context_pack import build_content_context, fit_context_user
from app.llm.context_manifest import ContextPolicy
from app.models import Node, Project, CharacterRelation, NarrativeEvent
from app.services.quality_gate import build_lint_rewrite_instruction

def chapter(s,p,title,summary,body='',parent=None):
    n=Node(project_id=p.id,parent_id=parent.id if parent else None,title=title,summary=summary,content=body)
    s.add(n);s.flush();return n

def test_rewrite_preserves_end_and_final_correction(db_session):
    s=db_session; p=Project(title='演练');s.add(p);s.flush()
    n=chapter(s,p,'章节','等雨停')
    ctx=build_content_context(session=s,project=p,node=n,active_path=[n],mode='generate',budget_chars=10)
    draft='雨丝落在台阶。'*1400+'她合上了白色本子。'
    why=build_lint_rewrite_instruction(draft,{'issues':[]})+'\n末句改成问句，保留本子。'
    prompt=fit_context_user(ctx,why)
    assert draft in prompt
    assert prompt.endswith('末句改成问句，保留本子。')

def test_embedded_evidence_is_not_a_backdoor_to_excluded_prose(db_session):
    from app.services import ledger
    s=db_session; p=Project(title='演练');s.add(p);s.flush()
    a=chapter(s,p,'入口','角色甲','特殊叶轮连续响了三声')
    b=chapter(s,p,'决策','角色甲看向叶轮',parent=a)
    ledger.write_fact(s,p,a,{'subject_type':'character','subject_name':'角色甲','predicate':'持有','value':'叶轮','evidence':a.content},source='author')
    s.commit()
    pol=ContextPolicy(project_id=p.id,target_node_id=b.id,path_ids=[a.id,b.id],included_sources=['canon','outline','summary','settings'])
    ctx=build_content_context(session=s,project=p,node=b,active_path=[a,b],mode='generate',policy=pol)
    assert '角色甲｜持有：叶轮' in ctx.user
    assert a.content not in ctx.user

def test_secret_forbidden_in_writing_and_rewrite_even_with_related_keyword(db_session):
    s=db_session; p=Project(title='虚构情景');s.add(p);s.flush()
    a=chapter(s,p,'开端','两人合作','甲沉默。')
    b=chapter(s,p,'会面','本章不揭露暗号，继续隐瞒。',parent=a)
    secret='栀酒'
    rel=CharacterRelation(project_id=p.id,a_name='赵帆',b_name='卫玲',surface='同事',true_relation=secret,facade=1,known_by_json='{}',valid_from_node=a.id)
    ev=NarrativeEvent(project_id=p.id,kind='reveal',description='两人的暗号就是'+secret,keywords_json=json.dumps(['暗号']),related_json=json.dumps(['赵帆','卫玲']),state='planted',planted_node=a.id,planned_reveal_node=b.id)
    s.add_all([rel,ev]);s.commit()
    ctx=build_content_context(session=s,project=p,node=b,active_path=[a,b],mode='generate',handoff_text='不慎复述了'+secret)
    assert secret not in ctx.user+ctx.system
    final=fit_context_user(ctx,'审核反馈：这段把'+secret+'写破了，删掉。')
    assert secret not in final
    assert not any(secret in json.dumps(x,ensure_ascii=False) for x in ctx.manifest())
