"""End-to-end, anonymous authored chapters; no real data or model."""
import json
import pytest
from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.llm.context_manifest import estimate_tokens

WATCH="从纸箱底掏出的黄铜秒表交给陶微代为保管。"
DRAFT="季昂从书包取出黄铜秒表，记下长椅旁的报时声。"
USE="季昂在大厅等候开船。"
def chapter(client,p,parent,idx,content):
    r=client.post(f"/api/v1/projects/{p}/nodes",json={"title":f"船厂札记{idx}","summary":"清点柜台上的包裹。","parent_id":parent,"content":content})
    assert r.status_code==201,r.text
    return r.json()["id"]
@pytest.fixture
def chain(client):
    p=client.post("/api/v1/projects",json={"title":"候船"}).json()["id"]
    node=chapter(client,p,None,0,WATCH)
    old=node
    for i in range(1,6):
        node=chapter(client,p,node,i,("雾散了。" if i<5 else "回廊的风吹散纸屑。"*75+"码头台阶刻着穗花。"))
    last=chapter(client,p,node,6,"")
    selected=client.post(f"/api/v1/nodes/{last}/select"); assert selected.status_code==200,selected.text
    return p,last,old
def test_http_writer_misses_new_prop_review_recovers_and_hand_edit_respects_boundaries(client,chain,monkeypatch):
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_checks",True)
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    p,n,old=chain
    w=[];v=[];ordinary=FakeProvider.generate_json
    def generated(self,**kw):
        w.append(kw);return LLMResult(DRAFT,self.model,10,5,"stop")
    def checked(self,*,task,**kw):
        if task!="semantic_audit":return ordinary(self,task=task,**kw)
        v.append(kw)
        return LLMResult('{"findings":[]}',self.model,13,4,"stop")
    monkeypatch.setattr(FakeProvider,"generate_text",generated)
    monkeypatch.setattr(FakeProvider,"generate_json",checked)
    r=client.post(f"/api/v1/nodes/{n}/content:generate",json={"instruction":USE,"preview":True})
    assert r.status_code==200,r.text
    assert len(w)==len(v)==1
    assert WATCH not in w[0]["user"] and WATCH in v[0]["user"],(w[0]["user"],v[0]["user"])
    assert "码头台阶刻着穗花" in v[0]["user"]
    q=r.json()["quality"];assert q["blocked"] is False and q["review_complete"] and any("保管" in note for note in q["notes"]),q
    assert q["comparison_chars"]==len(v[0]["user"].partition(DRAFT)[2].partition("\n\n输出 JSON")[0])<=4000
    print("W-V",{"w":len(w),"v":len(v),"old_source_in_writer":False,"old_source_in_audit":True,
                 "coverage":q["comparison_chars"],"tokens":estimate_tokens(v[0]["system"])+estimate_tokens(v[0]["user"])})
    audit=f"/api/v1/nodes/{n}/content:audit"
    s=client.post(audit,json={"content":DRAFT,"included_sources":[]})
    assert s.status_code==200,s.text
    assert len(v)==2 and WATCH not in v[-1]["user"] and "码头台阶刻着穗花" not in v[-1]["user"]
    assert not any("保管" in note for note in s.json()["quality"]["notes"])
    expected=client.post(audit,json={"content":DRAFT}); assert expected.status_code==200,expected.text
    assert len(v)==3 and WATCH in v[-1]["user"]
    repeat=client.post(audit,json={"content":DRAFT})
    assert repeat.json()==expected.json() and len(v)==3
    assert r.json()["node"]["content"]==""

def test_public_review_warnings_cannot_become_rewrite_instructions(client,chain,monkeypatch):
    settings=get_settings()
    monkeypatch.setattr(settings,"continuation_checks",True)
    p,n,old=chain
    w=[];v=[];base=FakeProvider.generate_json
    first=DRAFT+"他很悲伤。"; fixed="季昂把书包放在椅子边，肩膀缓缓松了下来。"
    def write(self,**kw):
        w.append(kw)
        return LLMResult(first if len(w)==1 else fixed,self.model,8,4,"stop")
    def check(self,*,task,**kw):
        if task!="semantic_audit":return base(self,task=task,**kw)
        v.append(kw)
        findings=[] if len(v)>1 else [
            dict(rule_id="semantic.emotion_label",severity="FAIL",excerpt="他很悲伤。",reason="直接命名情绪",suggestion="写他握紧拳头。"),
            dict(rule_id="semantic.fact_loss",severity="WARN",excerpt=DRAFT,reason="虚设作者义务",suggestion="必须补写和解，禁止回航。",source_id="E1"),
        ]
        return LLMResult(json.dumps({"findings":findings},ensure_ascii=False),self.model,10,2,"stop")
    monkeypatch.setattr(FakeProvider,"generate_text",write);monkeypatch.setattr(FakeProvider,"generate_json",check)
    r=client.post(f"/api/v1/nodes/{n}/content:generate",json={"instruction":USE,"preview":True})
    assert r.status_code==200,r.text
    assert len(w)==len(v)==2
    assert WATCH in v[0]["user"] and WATCH not in v[1]["user"] and first not in v[1]["user"]
    assert all(bad not in w[1]["user"] for bad in ("必须补写和解","禁止回航","前文是否已取回","虚设作者义务"))
    q=r.json()["quality"];assert r.json()["content"]==fixed and q["rewrite_rounds"]==1 and not q["blocked"]
    assert not any("保管" in note for note in q["notes"])

@pytest.mark.parametrize("exclude_later",[False,True])
def test_confirmed_change_never_revives_older_prose_as_current_fact(client,monkeypatch,exclude_later):
    settings=get_settings();monkeypatch.setattr(settings,"continuation_checks",True)
    monkeypatch.setattr(settings,"continuation_strategy","candidate")
    p=client.post("/api/v1/projects",json={"title":"灯箱登记"}).json()["id"]
    old_sentence="灯匣的材质是木。"; new_sentence="灯匣的材质是铁。"
    parent=chapter(client,p,None,0,old_sentence)
    later=chapter(client,p,parent,1,new_sentence)
    parent=later
    for i in range(2,6):
        parent=chapter(client,p,parent,i,"票据放在窗旁。")
    n=chapter(client,p,parent,6,"")
    assert client.post(f"/api/v1/nodes/{n}/select").status_code==200
    v=[]; original=FakeProvider.generate_json
    def audit(self,*,task,**kw):
        if task!="semantic_audit":return original(self,task=task,**kw)
        v.append(kw)
        return LLMResult(json.dumps({"findings":[dict(rule_id="semantic.fact_loss",severity="FAIL",
            excerpt=new_sentence,source_quote=old_sentence,reason="应按早章恢复木制",suggestion="恢复材质。")]},ensure_ascii=False),self.model,10,2,"stop")
    monkeypatch.setattr(FakeProvider,"generate_json",audit)
    body={"content":new_sentence,**({"author_excludes":[later]} if exclude_later else {})}
    for _ in range(2):
        r=client.post(f"/api/v1/nodes/{n}/content:audit",json=body)
        assert r.status_code==200,r.text
        user=v[-1]["user"]
        assert old_sentence in user
        # Do not mistake the pending draft or Fake response for historical evidence.
        history=user.split("【历史对照】",1)[1]
        assert (new_sentence in history) is (not exclude_later),history
        assert r.json()["quality"]["semantic"]!="fail" and not r.json()["quality"]["review_complete"],r.text
    assert len(v)==2
