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

print('=== probe_visibility ===')
def probe(name,flags,**kw):
    res=[]
    for mode in modes:
        t,c=context(mode,**kw)
        res.append(''.join('Y' if flag in t else '-' for flag in flags)+'/'+str(c.attempt_budgets[-1].get('missing_count','-')))
    print(name,flags,' '.join(res))
story(['林默进站。'],'林默和许东探讨彼此的关系。')
rel()
probe('无关揭示许可',['暗号为朱雀','可以揭穿'],q='本章揭露盗窃案经过。')
probe('保持秘密',['暗号为朱雀','可以揭穿'],q='暂不揭露两人的关系。')
event()
probe('暂缓计划',['暗号为朱雀','可以揭穿'],q='本章暂缓揭露两人的真实关系。')
probe('禁止约束',['暗号为朱雀','可以揭穿','不得揭露'],settings=GenerationSettings(constraints='本章不得揭露两人的真实关系。'))
probe('正向计划',['暗号为朱雀','可以揭穿'])
story(['行船。'],'林默和许东在甲板上交谈。')
rel(truth='暗号为朱雀。接头在南桥。')
event('暗号为朱雀。接头在南桥。',planned=False)
probe('多句已知秘密',['暗号为朱雀','接头在南桥'])
story(['林默进站。'],'林默和许东在甲板上交谈。')
rel(truth='暗号为朱雀',facade=False)
probe('非演戏但读者与人物均不知',['暗号为朱雀'])
story(['岸边。','辛禾独自走进车站，伸手去拉门。'],'她拎起地上的包，走向候车室。')
r=fact()
probe('代词续写',['辛禾','左腕骨折','伸手去拉门'])
probe('点名续写',['辛禾','左腕骨折','伸手去拉门'],q='辛禾走进候车室。')
probe('作者点名固定',['辛禾','左腕骨折','伸手去拉门'],pins=[r.id])
story(['薄雾。','灰烬。','深夜。','小路。','水声。'],'她要上船。')
from app.errors import AppError
for mode in modes:
    before=len(captured)
    try: context(mode,q='必须逐字引用第1章「碧云堂」的原话，找不到就停止。')
    except AppError as exc:
        assert exc.code=="CONTEXT_REQUIRED_SOURCE_MISSING" and len(captured)==before
        print("C05",mode,exc.code,"0 calls")
    else: assert False
story(['灯火。','荷叶。','暮色。'],'她按要求上船。')
probe('限制测试',['禁写梅雨','任意临时资料'],settings=GenerationSettings(constraints='禁写梅雨',reference_text='任意临时资料'),cap=0)
story(['旧事。','分别。','离开。','见面。'],'试试看',tgt_content="这是本人独有的旧稿。")
fact(i=-1,who='本人',val='目标旧稿墓园',src='confirmed_text',evidence='这是本人独有的旧稿。')
probe('写前',['目标旧稿墓园','独有的旧稿'],q='本人')

print('=== probe_limits ===')
story(['海蓝表盘下有一行小字。','甲留在渡口。','乙还在生火。','今夜赤色大风。'],'看向「海蓝表盘」')
for mode in modes:
    for omit in [(),('adjacent_chapters',),('related_memory',)]:
        t,c=context(mode,avoid=omit)
        print('scope',mode,omit,'下有一行小字' in t,'赤色大风' in t,[(z.id,z.dropped,len(z.source_refs)) for z in c.blocks if z.id in ['adjacent_chapters','related_memory']])
story(['海蓝表盘下有一行小字。','车站。','渡船。','离港。'],'林默和许东相对而坐')
rel()
event()
for mode in modes:
    t,c=context(mode,q='接着写。',settings=GenerationSettings(constraints='本章不得揭露两人的身份。'))
    print('instruction',mode,'暗号为朱雀' in t,'本章不得揭露' in t,len(t))
story(['渡口。'*1000+'她撕掉回家的车票，留在病床前照顾弟弟。'+'天冷。'*1000,'港口起雾。','夜深了。','橘子熟了。'],'她想起当年放弃返程的决定。')
sm=summaries.store(s,pr,path[0],summary='她为了照顾弟弟放弃返程。',revision_id=None)
s.commit()
def chk():
    t,c=context(cap=400)
    print('summary','照顾弟弟放弃返程' in t, [z.id for z in c.blocks if not z.dropped and '照顾弟弟' in z.text])
chk()
path[0].content='她没有留下。'
s.commit()
chk()
story(['准备出门。','她提起罐子。'],'一阵风起。')
k=fact()
for mode in ('legacy','candidate'):
    t,c=context(mode,pins=['ledger_facts'],cap=0)
    print('pinned',mode, '左腕骨折' in t, c.attempt_budgets[-1].get('optional_chars'))
# 没有角色名的合法揭示计划
story(['客栈门口。','河水流向下游。'],'真相大白。')
rel()
event()
for mode in modes:
    t,c=context(mode)
    print('bound',mode,'暗号为朱雀' in t,'可以揭穿' in t,'两人的暗号尚未公开' in t)
# 已知秘密在同一段落中不应让作者限制消失
story(['客栈。','杨树。'],'林默和许东沉默。')
rel()
for mode in ('legacy','candidate'):
    t,c=context(mode,settings=GenerationSettings(constraints='不要告诉他暗号为朱雀，禁止使用第一人称。'))
    print('boundary',mode,'禁止使用第一人称' in t,'暗号为朱雀' in t)
# 不改变内容的强制引用、文风与老稿的完整性
story(['潮水。'*1650+'梧桐匣放进内袋。'+'落日。'*2000,'灯下。','他靠近窗户。','小院安静了。'],'月色。')
for mode in ('legacy','candidate'):
    t,c=context(mode,q='本次必须参考第一章梧桐匣原话。',pins=[path[0].id],cap=0)
    print('pinned-ref',mode,'梧桐匣放进内袋' in t,len(t))

print('=== probe_edges ===')
story(['下雨。']*4)
r=fact(2,who='荷生',key='location',val='大桥')
ledger.update_entry(s,pr.id,'fact',r.id,{'valid_from_node':path[1].id},node_id=path[3].id)
s.commit()
from sqlalchemy.orm import Session
with Session(engine) as reader:
    print('S03 move chapter 3 to 2 from 4',[[len(ledger.collect_valid(reader,pr.id,path,n.id,phase=ph)[0]) for n in path] for ph in ['before','after']])
story(['大雨。','近海。','无声。','叹息。'])
fact(0,key='location',val='北街旧址')
fact(1,key='location',val='南山新居')
for mode in modes:
    t,c=context(mode,q='辛禾进门。',avoid=[path[1].id])
    print('P01',mode, '北街旧址' in t,'南山新居' in t)
story(['他接过雁纹漆匣，打算开锁。'+'纸窗映着灰白的天光。'*156+'他终于打开了锁，里面是失踪人的牙印。'+'后来喇叭响了。'*300,'甲等候。','乙走来。','丙离开。'],'继续「雁纹漆匣」的后续，须承接开锁结果。')
t,c=context()
print('R04',len(t),'打算开锁' in t,'失踪人的牙印' in t,c.attempt_budgets[-1])
# 已知信息与读者视角分离
story(['人潮散去。'],'以许东视角，许东遇到林默。')
rel(known={'读者':True,'许东':False})
for mode in ('legacy','candidate'):
    t,c=context(mode)
    print('P04 preserve POV',mode,'暗号为朱雀' in t,'许东不知' in t)
story(['云层。','北岸。','路灯。','风停。'],'林默和许东相对而坐。')
rel()
event()
for mode in modes:
    t,c=context(mode,q='本章不要揭示两人的关系。')
    print('P03 direct negative',mode, '暗号为朱雀' in t, '可以揭穿' in t)
from app.services.quality_gate import build_lint_rewrite_instruction
why=build_lint_rewrite_instruction('一点点落雨。'*1500+'她合上了白色本子。',{'issues':[]})+'\n末句改成问句，保留本子。'
for mode in modes:
    t,c=context(mode,extra=why,cap=20)
    print('C02',mode,'她合上了白色本子' in t,t.endswith('末句改成问句，保留本子。'))
from unittest.mock import patch
for exc in (RuntimeError,TypeError):
    with patch('app.llm.continuation_fit.select_continuation',side_effect=exc("synthetic")):
        try:
            t,c=context()
            print('I02',exc.__name__,c.strategy,c.selection_diagnostics.get('fallback'))
        except Exception as e:
            print('I02',exc.__name__,type(e).__name__,'propagated')

print('=== probe_coverage ===')
from scripts.eval_agent_cases import _seed_story
from app.path_service import compute_path_to_node
pr=_seed_story(s,fixture_path=Path('tests/eval/story_fixture.json'))
nd=s.get(Node,'node-29')
path=compute_path_to_node(s,pr,nd)
t,c=context('candidate',q='核对「钥匙」与「雨夜」。')
print('R05 received',[(n.id,n.content in t) for n in path if n.id in ['node-03','node-05','node-07']])
print('R05 refs',[r['node_id'] for r in c.block('adjacent_chapters').source_refs])
# 章内多处分散证据：第二处没有相同的物件名
story(['海蓝表盘下有一行小字。','甲留在渡口。','乙还在生火。','今夜赤色大风。'],'看向「海蓝表盘」')
t,c=context(avoid=['adjacent_chapters'])
print('C04 actually_received/full_refs', '下有一行小字' in t,[(b['id'],b['dropped'],len(b.get('text','')),any('start' in r for r in b.get('source_refs',[]))) for b in c.manifest() if any(r.get('node_id')==path[0].id for r in b.get('source_refs',[]))])
story(['天色渐暗。']*5,'他开门。')
t,c=context()
print('R02 all unrelated refs',[(z.id,len(z.source_refs)) for z in c.blocks if z.id in ('adjacent_chapters','chapter_summaries')])
from app.services import content_review
calls=[]
o=FakeProvider.generate_json
def count(self,**kw):
    calls.append(kw.get("task"))
    return o(self,**kw)
FakeProvider.generate_json=count
for strategy in ('legacy','legacy','candidate'):
    cfg.continuation_strategy=strategy
    ret=content_review.review_once(session=s,project=pr,node=nd,active_path=path,text='他又轻轻推开门。',reuse_success=True)
    print('I03 after review',strategy,len(calls))
story(['山路。','断弦。'],'和约在这里揭晓。')
rel()
event()
t,c=context(q='请揭露案情。')
print('C04 ledger',[(z.id,z.dropped,len(z.source_refs)) for z in c.blocks if z.id.startswith('ledger') or z.id=='open_events'])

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
    print('W-var',idx,'第十九道划痕' in t,'尤绫还在等他把话说完' in t,len(t))
from scripts.run_holdout_draft import FIXTURE,EVAL_DIR,_seed,_seed_ledger_from_history,DEFAULT_INSTRUCTION
from app.path_service import compute_path_to_node
pr=_seed(s,FIXTURE)
_seed_ledger_from_history(s,pr.id,EVAL_DIR/'ledger_history.json')
nd=s.get(Node,'xy-15')
path=compute_path_to_node(s,pr,nd)
assert len(path)==15 and not nd.content
for mode in modes:
    t,c=context(mode,DEFAULT_INSTRUCTION)
    print('holding',mode,len(t),[w in t for w in ('我也能够像他一样的玩积木就好了','风都能够通过摇动风铃来创造音乐','我明天正午就会死了')],[(z.id,len(z.text)) for z in c.blocks if z.id.startswith('ledger') or z.id in ('open_events','adjacent_chapters','related_memory')])


from app.llm.ledger_extraction import validate_confirmed_extraction
from app.errors import AppError
for txt in ('林默不在码头。','林默站在码头，抬头望着明天的航班表。','有人说林默在码头。','林默在码头。'):
    story([txt])
    proposal={'facts':[dict(subject_type='character',subject_name='林默',predicate='location',value='码头',confidence='fact',evidence=txt)],'events':[],'relations':[]}
    try:
        checked=validate_confirmed_extraction(proposal,txt,strict=True)
        ledger.apply_extraction(s,pr,path[0],checked)
        s.commit()
        print('V02',txt,[x.value for x in ledger.collect_valid(s,pr.id,path,nd.id,phase='before')[0]])
    except AppError as e:
        print('V02',txt,e.code)
