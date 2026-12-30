from test_qa_independent import instrument,record
from test_remediation_selection import chain
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
import json,pytest

@pytest.mark.parametrize("case,source,wanted",[
 ("claim","茶罐的材质是铜。",True),
 ("untrue","店员撒谎说：“听着，茶罐的材质是铜。”鉴定员当即指出他说了假话。",False),
 ("speculation","如果传言属实，茶罐的材质是铜。传言并未得到证实。",False)])
def test_response_tracks_actual_evidence(client,db_session,monkeypatch,case,source,wanted):
    _,nodes=chain(db_session,[source]+['门外落了两片叶子。']*7,'黄昏。')
    first='茶罐的材质是铁。'
    second='茶罐的材质是铜。'
    calls=[]
    def writer(self,*,system,user,**kw):
        out=second if calls else first
        calls.append(['W',system,user,out])
        return LLMResult(out,self.model,20,5,'stop')
    def audit(self,*,system,user,task,**kw):
        assert task=='semantic_audit'
        findings=[]
        if first in user and second in user:
            findings=[{'rule_id':'semantic.fact_loss','severity':'FAIL','excerpt':first,'source_quote':second,'reason':'材质写反','suggestion':'核对材质'}]
        calls.append(['V',system,user,findings])
        return LLMResult(json.dumps(dict(findings=findings),ensure_ascii=False),self.model,20,5,'stop')
    monkeypatch.setattr(FakeProvider,'generate_json',audit)
    monkeypatch.setattr(FakeProvider,'generate_text',writer)
    r=client.post('/api/v1/nodes/'+nodes[-1].id+'/content:generate',json={'preview':True})
    assert r.status_code==200
    out=r.json()
    record(case,calls=calls,history=source,content=out['content'],quality=out['quality'],wanted=wanted)
    print(case,len(calls),out['content'])
    if not wanted:assert len(calls)==2 and out['content']==first
    elif __import__('os').environ['STORYWEAVER_CONTINUATION_CHECKS']=='true':assert len(calls)==4 and out['content']==second
