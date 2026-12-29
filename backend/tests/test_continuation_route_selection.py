"""Real HTTP/Fake continuation retrieval regression (not a model quality eval)."""
import os
from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from app.models import Node, NodeSummary
from app.services.ledger_sync import content_hash

PROJECTS = "/api/v1/projects"
NODES = "/api/v1/nodes"


def seed(client, content, *, title="场景", parent=None, project=None):
    if project is None:
        project = client.post(PROJECTS, json={"title":"合成续写检索"}).json()["id"]
    response = client.post(f"{PROJECTS}/{project}/nodes", json={
        "title": title, "summary": "时间推进。", "parent_id": parent,
        "writing_mode": "ai", "content":content})
    assert response.status_code == 201, response.text
    return project,response.json()["id"]


def setup(monkeypatch):
    settings = get_settings()
    assert settings.llm_provider == "fake"
    monkeypatch.setitem(settings.__dict__, "continuation_strategy", os.environ.get("DOT_SELECTION_TEST_MODE","candidate"))
    monkeypatch.setattr(settings, "context_budget_chars", 4200)
    captured=[]
    def writer(self, *, system, user, max_tokens, **_):
        captured.append((system,user))
        return LLMResult(text="她停在门前，没有出声。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",writer)
    return captured


def generate(client, target, instruction, captured):
    selected=client.post(f"{NODES}/{target}/select")
    assert selected.status_code==200,selected.text
    captured.clear()
    response=client.post(f"{NODES}/{target}/content:generate",json={
      "instruction":instruction,"preview":True})
    assert response.status_code==200,response.text
    assert captured
    print("writer_calls",len(captured),"writer_chars",len(captured[0][0])+len(captured[0][1]))
    return captured[0][0]+"\n"+captured[0][1],response.json()


def refs(result):
    return [r for b in result["context_manifest"] if not b["dropped"]
            for r in b.get("source_refs",[]) if "start" in r and "end" in r]


def test_r04_real_http_scattered_and_continuity(client,monkeypatch):
    captured=setup(monkeypatch)
    old="琥珀胸针的背面有白色弯月。"+"窗外天色渐暗。"*2500+"琥珀胸针交给阿谦，阿谦收进左袋。"
    project,a=seed(client,old,title="旧事")
    _,b=seed(client,"傍晚微风。"*1600,title="路上",parent=a,project=project)
    _,c=seed(client,"天空灰暗。"*2500+"女孩抓住栏杆，尚未翻过围墙。",title="未完动作",parent=b,project=project)
    _,target=seed(client,"",title="继续前行",parent=c,project=project)
    prompt,result=generate(client,target,"核对前文「琥珀胸针」有关情节，再续写。",captured)
    assert "白色弯月" in prompt
    assert "阿谦收进左袋" in prompt
    assert "尚未翻过围墙" in prompt
    relevant=refs(result)
    assert any(r["node_id"]==a and old[r["start"]:r["end"]] in prompt and "白色弯月" in old[r["start"]:r["end"]] for r in relevant)
    assert any(r["node_id"]==a and old[r["start"]:r["end"]] in prompt and "阿谦收进左袋" in old[r["start"]:r["end"]] for r in relevant)


def test_r06_real_http_verified_summary_and_changed_body(client,db_session,monkeypatch):
    captured=setup(monkeypatch)
    old="他把登车票烧掉，守着发高热的兄长。"+"阳光落在地面。"*1300
    project,a=seed(client,old,title="车站")
    _,b=seed(client,"微风吹过。"*1600,title="桥头",parent=a,project=project)
    _,c=seed(client,"雨水落在盆里。"*1600,title="雨景",parent=b,project=project)
    _,d=seed(client,"他站在桥边。"*1600,title="远景",parent=c,project=project)
    _,target=seed(client,"",title="回忆",parent=d,project=project)
    source=db_session.get(Node,a)
    summary="他为了照料生病的兄长选择取消旅程。"
    row=NodeSummary(project_id=project,node_id=a,source_hash=content_hash(old),summary=summary,status="active")
    if hasattr(row,"content_generation"):
        row.content_generation=getattr(source,"content_generation",0)
    db_session.add(row);db_session.commit()
    prompt,result=generate(client,target,"他想起取消旅程的决定。",captured)
    assert summary in prompt
    assert any(r["node_id"]==a and summary[r["start"]:r["end"]] in prompt for r in refs(result))
    replaced=client.patch(f"{NODES}/{a}",json={"content":"他准时登车离开了。"})
    assert replaced.status_code==200,replaced.text
    prompt,_=generate(client,target,"他想起取消旅程的决定。",captured)
    assert "照料生病的兄长" not in prompt and "守着发高热的兄长" not in prompt



