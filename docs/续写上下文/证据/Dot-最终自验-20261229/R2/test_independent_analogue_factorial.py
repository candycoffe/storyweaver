"""Anonymous independent factorial, never the original sealed R03 source."""
import pytest
from app.models import Project, Node, NodeSummary
from app.config import get_settings
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
from app.services import ledger, summaries as ss
from app.llm.context_manifest import content_hash
@pytest.mark.parametrize('with_summaries',[False,True])
@pytest.mark.parametrize('with_ledger',[False,True])
@pytest.mark.parametrize('with_core',[False,True])
def test_independent_analogue_sources_are_real_and_future_stays_future(with_summaries,with_ledger,with_core,client,db_session,monkeypatch):
    db=db_session
    p=Project(title="匿名帆与钟声实验");db.add(p);db.flush()
    anchors={2:"蓝纹风帆终于补好了，她想亲自织一张小帆给兄长。",
             6:"绳结被她打好时，她第一次觉得自己有力量照顾家人。",
             11:"她说待第三次离岸钟声响起，自己也许会离港。"}
    nodes=[]
    for i in range(15):
        text=("船仓地板还带着潮气。"*90+anchors.get(i,"")+"微风从窄窗吹入。"*75) if i<14 else ""
        n=Node(project_id=p.id,parent_id=nodes[-1].id if nodes else None,
               title=f"场景{i+1}",summary="回想蓝纹风帆、绳结和离岸钟声的早先经历。" if i==14 else "旅途的一天",
               content=text,status="selected",writing_mode="human",source="human")
        db.add(n);db.flush()
        if nodes:nodes[-1].selected_child_id=n.id
        nodes.append(n)
        if i in anchors and with_summaries:ss.store(db,p,n,summary=anchors[i],revision_id=None)
    if with_core:nodes[-1].core="回想蓝纹风帆、绳结和离岸钟声，不确定未来是否发生。"
    if with_ledger:ledger.write_fact(db,p,nodes[2],dict(subject_type="character",subject_name="小秋",predicate="愿望",value="织一张帆给兄长"),source="author")
    db.commit()
    monkeypatch.setattr(get_settings(),"continuation_strategy","candidate")
    calls=[]
    def send(self,*,system,user,**kw):
        calls.append(system+user)
        return LLMResult(text="她把纸折好，走过餐桌。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",send)
    response=client.post(f"/api/v1/nodes/{nodes[-1].id}/content:generate",json={
      "instruction":"承接蓝纹风帆、绳结和离岸钟声的前情及对应人物选择。","preview":True})
    assert response.status_code==200,response.text
    assert calls
    refs=[r for b in response.json()["context_manifest"] if not b["dropped"] for r in b["source_refs"] if "start" in r and "end" in r]
    for i,anchor in anchors.items():
        n=nodes[i]
        assert anchor in calls[0]
        match=[]
        for r in refs:
            if r.get("node_id")!=n.id:continue
            source=n.content if r.get("source_kind")=="node" else db.get(NodeSummary,r["summary_id"]).summary
            frag=source[r["start"]:r["end"]]
            if anchor in frag and frag in calls[0]:
                assert r["content_hash"]==content_hash(source if r.get("source_kind")=="node" else n.content)
                match.append(r)
        assert match,(i,anchor,refs)
    assert "也许会离港" in calls[0] and "她已经离港" not in calls[0]

