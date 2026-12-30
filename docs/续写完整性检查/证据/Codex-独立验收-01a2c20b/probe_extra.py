"""Independent public reproductions. Only copied synthetic test checkout; no holdout cases."""
import json,pytest,hashlib,os
from pathlib import Path
from app.config import get_settings
from app.models import Node,SettingItem
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.errors import AppError
from test_direction_patch_api import _seed
from test_remediation_selection import chain
assert os.environ.get('SW_TEST_NETWORK_GUARD')=='1' and 'completeness-20261229' in Path.cwd().parts
def record(label,**data):
    with (Path(os.environ['QA_RESULTS'])/(label+'.json')).open('x',encoding='utf8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
def instrument(mp,draft,answer=None):
    c=get_settings()
    assert c.llm_provider=='fake'
    calls=[]
    def write(self,*,system,user,**kw):
        calls.append(['W',system,user])
        return LLMResult(draft,self.model,12,4,'stop')
    def review(self,*,system,user,task,**kw):
        assert task=='semantic_audit'
        calls.append(['V',system,user])
        return LLMResult(json.dumps({'findings':[answer] if answer else []},ensure_ascii=False),self.model,12,4,'stop')
    mp.setattr(FakeProvider,'generate_text',write)
    mp.setattr(FakeProvider,'generate_json',review)
    return calls
@pytest.mark.parametrize('sync',['gate','background'])
def test_adopt(client,session_factory,monkeypatch,sync):
    with session_factory() as db:
        _,_,n,_,_=_seed(db)
        nid=n.id; initial=n.content;gen=n.content_generation
    draft='老周推门进来，站在柜台后面。'
    calls=[]
    def writer(self,**kw):
        calls.append(['W',kw['system'],kw['user']])
        if len(calls)>1:raise AppError(502,'LLM_TIMEOUT','模拟超时',True)
        return LLMResult(draft,self.model,10,3,'stop')
    monkeypatch.setattr(FakeProvider,'generate_text',writer)
    url='/api/v1/nodes/'+nid
    r=client.post(url+'/content:generate',json={'preview':True})
    assert r.status_code==200 and any(x['severity']=='error' for x in r.json()['conflicts'])
    assert r.json()['quality']['blocked']
    p=client.patch(url,json={'content':r.json()['content'],'ledger_sync':sync,'base_content_hash':hashlib.sha256(initial.encode()).hexdigest(),'idempotency_key':'qa-confirm-'+sync})
    with session_factory() as db:
        n=db.get(Node,nid)
        print(sync,p.status_code,initial,n.content,gen,n.content_generation)
        record('confirm-'+sync,preview=r.json(),calls=calls,adoption=p.json(),status=p.status_code,old=initial,now=n.content,generations=[gen,n.content_generation])
        assert p.status_code==409 and n.content==initial and n.content_generation==gen
@pytest.mark.parametrize('label,history,draft,want_note,want_ev,cards',[
 ('owner-new',['许星把白玉梳交给陈珂保管。'],'许星河拿出自己的白玉梳。',False,False,[]),
 ('owner-known',['许星把白玉梳交给陈珂保管。'],'许星河拿出自己的白玉梳。',False,False,['许星','许星河','陈珂']),
 ('not-returned',['许星把白玉梳交给陈珂保管。'],'许星还没有拿回白玉梳。许星从袖中掏出白玉梳。',True,True,['许星','陈珂']),
 ('quote-return',['许星把白玉梳交给陈珂保管。'],'陈珂喊道：“许星快拿回白玉梳！”许星拿出白玉梳。',True,True,['许星','陈珂']),
 ('condition',['如果下雨，许星把白玉梳交给陈珂保管。天一直晴着，这个安排并未实行。'],'许星拿出白玉梳。',False,False,['许星','陈珂']),
 ('plan',['许星本来打算，明早把白玉梳交给陈珂保管。后来他取消了这个计划。'],'许星拿出白玉梳。',False,False,['许星','陈珂']),
 ('no-transfer',['许星拒绝把白玉梳交给陈珂保管。'],'许星拿出白玉梳。',False,False,['许星','陈珂']),
 ('mixed',['陈珂把青铜镜交给姑妈，许星把白玉梳交给叔叔。'],'许星拿出白玉梳。',True,True,['许星','陈珂']),
 ('different-gate',['江裕终于升起了南闸，鱼群却被困住了。'],'江裕想知道升起北闸的结果。',False,False,[]),
 ('effect',['关林拉开铁链，吊车却没有停下。'],'关林反复追问拉开铁链的结果。',False,True,[]),
 ('reason',['因为海水倒灌，车队撤离了渔村。'],'队长解释车队为何撤离渔村。',False,True,[]),
 ('news',['程榕只知道邮袋丢了，不知道里面有存折。'],'程榕打算告诉同伴邮袋里有存折的消息。',False,True,[]),
 ('reunion',['齐荣与鲁东因串通考官而反目。','齐荣与鲁东已经和解。'],'齐荣与鲁东终于重逢。',False,True,[]),
 ('quoted-order',['陈珂写道：“许星，把白玉梳交给姑妈。”许星没去。'],'许星拿出白玉梳。',False,False,['许星','陈珂']),
 ('transfer',['许星把白玉梳交给陈珂保管。'],'许星拿出白玉梳。',True,True,['许星','陈珂'])])
def test_history(client,db_session,monkeypatch,label,history,draft,want_note,want_ev,cards):
    p,path=chain(db_session,history+['瓦上落了一层灰。']*7,'平常的一天。')
    for name in cards:db_session.add(SettingItem(project_id=p.id,type='character',name=name))
    db_session.commit()
    calls=instrument(monkeypatch,draft)
    r=client.post('/api/v1/nodes/'+path[-1].id+'/content:generate',json={'preview':True})
    assert r.status_code==200 and [x[0] for x in calls]==['W','V']
    out=r.json();note=any('取回' in x for x in out['quality']['notes'])
    v=calls[-1][2].replace(draft,'')
    ev=all(x.split('。')[0] in v for x in history)
    record(label,history=history,draft=draft,calls=calls,quality=out['quality'],manifest=out['context_manifest'],expected=[want_note,want_ev],observed=[note,ev])
    print(label,note,ev)
    assert (note,ev)==(want_note,want_ev)
@pytest.mark.parametrize('label,history,draft,want',[
 ('quoted-lie','店员撒谎说：“听着，茶罐的材质是铜。”鉴定员当即指出他说了假话。','茶罐的材质是铁。',False),
 ('denied','传单声称，茶罐的材质是铜。调查组已证实传单内容完全虚假。','茶罐的材质是铁。',False),
 ('conditional','如果传言属实，茶罐的材质是铜。传言并未得到证实。','茶罐的材质是铁。',False),
 ('real','茶罐的材质是铜。','茶罐的材质是铁。',True),
 ('draft-hyp','茶罐的材质是铜。','倘若鉴定有误，茶罐的材质是铁。',False)])
def test_a04(client,db_session,monkeypatch,label,history,draft,want):
    _,path=chain(db_session,[history]+['铜锣街上静悄悄。']*7,'夜市开张。')
    item=dict(rule_id='semantic.fact_loss',severity='FAIL',excerpt='茶罐的材质是铁。',source_quote='茶罐的材质是铜。',reason='材质相反',suggestion='改正材质')
    calls=instrument(monkeypatch,draft,item)
    r=client.post('/api/v1/nodes/'+path[-1].id+'/content:generate',json={'preview':True})
    assert r.status_code==200
    out=r.json();w=sum(c[0]=='W' for c in calls)
    print(label,w,out['quality']['semantic'])
    record(label,history=history,draft=draft,item=item,calls=calls,quality=out['quality'],expected_rewrite=want)
    assert (w>1)==want
