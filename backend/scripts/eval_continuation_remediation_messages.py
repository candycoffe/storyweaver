import sys, os, re, json
from pathlib import Path
root=Path.cwd()
assert (root/'app/llm/continuation_fit.py').exists() and not (root/'.env').exists()
sys.path.insert(0,str(root))
import os
os.environ.update(STORYWEAVER_DATABASE_URL='sqlite:///:memory:',STORYWEAVER_LLM_PROVIDER='fake',STORYWEAVER_LLM_MODEL='fake-test',STORYWEAVER_DEEPSEEK_API_KEY='',STORYWEAVER_SUMMARY_REFRESH_ENABLED='false',STORYWEAVER_LEDGER_SYNC_INLINE='true',STORYWEAVER_CONTEXT_TOTAL_BUDGET_CHARS='30000',STORYWEAVER_CONTEXT_BUDGET_CHARS='20000')
import json
from pathlib import Path
from sqlalchemy.orm import sessionmaker
from app.db import create_engine_for,init_db
from app.models import Node,Project,NodeSummary
from app.llm.context_pack import build_content_context,fit_context_user
from app.services import summaries
from app.llm.context_manifest import estimate_tokens
from app.schemas import ContentGenerateRequest
from app.routers.tree import _content_policy
from app.config import get_settings
assert get_settings().llm_provider=='fake'
engine=create_engine_for('sqlite:///:memory:')
init_db(engine)
s=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)()

from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.services import ledger,content_generation
from app.schemas import GenerationSettings
cfg=get_settings()
captured=[]
def spy(self,*,system,user,max_tokens,**kwargs):
    captured.append(system+user)
    return LLMResult(text="轻轻一声响，风停了。",model=self.model)
FakeProvider.generate_text=spy
def send(ctx,extra=""):
    n=len(captured)
    content_generation.generate_once(project=pr,session=s,endpoint="content:generate",mode="generate",system=ctx.system,user=fit_context_user(ctx,extra))
    assert len(captured)==n+1 and captured[-1]==ctx.system+ctx.user
    return captured[-1]
def story(texts,target='接着写下一段',tgt_title='续章',tgt_content=''):
    global pr,path,nd
    pr=Project(title='独立验收')
    s.add(pr)
    s.flush()
    path=[]
    for i,txt in enumerate([*texts,tgt_content],1):
        nd=Node(project_id=pr.id,parent_id=path[-1].id if path else None,title=tgt_title if i>len(texts) else '第'+str(i)+'章',summary=target if i>len(texts) else '时光流转',content=txt)
        s.add(nd)
        s.flush()
        if path:path[-1].selected_child_id=nd.id
        path.append(nd)
    s.commit()
def context(mode='candidate',q='续写这一章。',settings=None,cap=None,avoid=(),bans=(),pins=(),extra=''):
    cfg.continuation_strategy=mode
    pl=ContentGenerateRequest(instruction=q,preview=True,settings=settings,author_excludes=list(avoid),excluded_sources=list(bans))
    pol=_content_policy(pr,nd,path,pl)
    pol.author_pins=list(pins)
    ctx=build_content_context(session=s,project=pr,node=nd,active_path=path,mode='generate',instruction=q,settings=settings,policy=pol,budget_chars=cap,use_author_preferences=True)
    return send(ctx,extra),ctx
def rel(a='林默',b='许东',truth='暗号为朱雀',known=None,facade=True):
    r=ledger.write_relation(s,pr,path[0],dict(a_name=a,b_name=b,surface='陌路搭档',true_relation=truth,facade=facade,known_by=known or {b:False,'读者':False}),source='author')[0]
    s.commit()
    return r
def event(desc='两人的暗号尚未公开',names=('林默','许东'),planned=True):
    ev=ledger.write_event(s,pr,path[0],dict(kind='reveal',description=desc,keywords=['暗号'],related=list(names),state='planted',planned_reveal_node=nd.id if planned else None),source='author')
    s.commit()
    return ev
def fact(i=0,who='辛禾',key='limitation',val='左腕骨折，不能提重物',src='author',evidence=None):
    r=ledger.write_fact(s,pr,path[i],dict(subject_type='character',subject_name=who,predicate=key,value=val,evidence=evidence),source=src)[0]
    s.commit()
    return r
modes=('legacy','shadow','candidate')

print('=== probe_materials ===')
D=json.loads(Path('../docs/续写上下文/验收样本.json').read_text(encoding='utf8'))
for key in ['suitcase','window']:
    d=D[key]
    for r in d['cases']:
        texts=[]
        sms=[]
        for i in range(1,d['target']):
            if key=='suitcase':
                n=r['length'][i-1]
                b=d['body_start'].format(mark=d['marks'][i-1])
                form=d['summary_forms'][r['summary']]
                summary=form.format(mark=d['marks'][i-1]) if form else None
            else:
                n=r['length']
                b=d['anchor'] if i==d['anchor_i'] else ''
                summary=(b+d['summary_base'].format(i=i)+d['summary_pad']*220)[:d['summary_length']]
            texts.append((b+d['pad']*((n//len(d['pad']))+1))[:n])
            sms.append(summary)
        story(texts,d['node_summary'])
        pr.title=d['project']
        for i,n in enumerate(path,1):
            n.title=d['title'].format(i=i)
            n.summary=d['node_summary']
            if i<len(path) and sms[i-1]:
                summaries.store(s,pr,n,summary=sms[i-1],revision_id=None)
        s.commit()
        extra=d.get('retry_pad','')*1000 if r.get('retry_chars') else ''
        markers=d.get('marks') or [d['anchor'].strip()]
        result=[]
        for mode in modes:
            t,c=context(mode,q=d['instruction'],extra=extra,cap=r.get('optional_chars'))
            if mode=='legacy': normal=t
            if mode=='shadow': assert t==normal
            if mode=='candidate':
                assert c.strategy=='candidate'
                assert all(mark in t for mark in markers),r
                assert c.attempt_budgets[-1]['optional_chars']<=r.get('optional_chars',20000)
                refs=[z for z in c.blocks if not z.dropped and z.id in ['adjacent_chapters','chapter_summaries','related_memory']]
                assert all(any(mark in z.text for z in refs) for mark in markers)
                for b in refs:
                    for ref in b.source_refs:
                        parent=s.get(Node,ref['node_id'])
                        body=parent.content if ref["source_kind"]=="node" else s.get(NodeSummary,ref['summary_id']).summary
                        fragment=body[ref['start']:ref['end']]
                        assert fragment and fragment in t and fragment in b.text
                if key=='suitcase':
                    assert all(any(ref['node_id']==path[i].id and mark in b.text for b in refs for ref in b.source_refs) for i,mark in enumerate(markers))
                if key=='window':
                    assert any(ref['node_id']==path[99].id and ref['end']==len(path[99].content) for b in refs for ref in b.source_refs)
                    a=c.block('adjacent_chapters')
                    assert path[-2].content[-90:] in a.text
            result.append([len(t),sum(1 for mark in markers if mark in t),sum(len(z.source_refs) for z in c.blocks if not z.dropped and z.id=='chapter_summaries')])
        print(r['id'],result[0],result[2])
# 独立设计的长篇变体与缺失线索
for i,(idx,word) in enumerate(((82,'海蓝表盘'),(34,'石青铜簪'),(98,'半月吊坠'))):
    arr=['远树轻摇。'*640 for _ in range(100)]
    arr[idx-1]=arr[idx-1][:2073]+word+'下留着第十九道划痕。'+arr[idx-1][2073:]
    arr[-1]+='尤绫还在等他把话说完。'
    story(arr,'她看着'+word+'。')
    t,c=context()
    assert '第十九道划痕' in t and '尤绫还在等他把话说完' in t
    print('W-var',idx,True,True,len(t))

