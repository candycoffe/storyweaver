"""Permanent regression tests for independently observed online user workflows."""
import pytest

from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.providers import FakeProvider
from test_remediation_selection import chain


@pytest.mark.parametrize("text", [
    "屋里的灯亮了。\n" + "接着出现<｜place▁holder▁no▁523｜>与�。 ",
    "窗边的钟还停着。\n" + "яhouse عربية+go 影щó/привет code{foo} مرحبا 呼สα но9",
])
def test_bad_generated_text_never_persists(client, db_session, monkeypatch, text):
    project, path = chain(db_session, [], "开始正文")
    node = path[-1]
    old = "作者已保存的有效正文。"
    node.content = old
    db_session.commit()
    monkeypatch.setattr(FakeProvider, "generate_text", lambda self, **kw: LLMResult(text=text, model=self.model))
    response = client.post(f"/api/v1/nodes/{node.id}/content:generate", json={"preview": False})
    assert response.status_code in (409, 422, 502), response.text
    db_session.expire_all()
    assert db_session.get(type(node), node.id).content == old


@pytest.mark.parametrize("strategy", ["legacy", "shadow", "candidate"])
def test_explicit_current_chapter_quote_available_for_rewrite(client, db_session, monkeypatch, strategy):
    project, path = chain(db_session, [], "改写本章")
    node = path[-1]
    node.content = "风停以前，值班员沿着青石走廊。白鹤飞过屋顶。"
    db_session.commit()
    monkeypatch.setattr(get_settings(), "continuation_strategy", strategy)
    calls = []
    def generate(self, **kw):
        calls.append(kw)
        return LLMResult(text="值班员沿着青石走廊。", model=self.model)
    monkeypatch.setattr(FakeProvider, "generate_text", generate)
    request = {"preview": True, "instruction": "必须逐字引用本章原句「值班员沿着青石走廊。」"}
    response = client.post(f"/api/v1/nodes/{node.id}/content:generate", json=request)
    assert response.status_code == 200, response.text
    assert calls
    required = next(b for b in response.json()["context_manifest"] if b["id"] == "required_originals")
    assert not required["dropped"]
    refs = required["source_refs"]
    assert any(ref["node_id"] == node.id and "值班员沿着青石走廊。" in node.content[ref["start"]:ref["end"]] for ref in refs)
    calls.clear()
    request["author_excludes"] = [node.id]
    rejected = client.post(f"/api/v1/nodes/{node.id}/content:generate", json=request)
    assert rejected.status_code == 422 and not calls, rejected.text


def test_valid_multilingual_prose_is_not_corruption(client, db_session, monkeypatch):
    p, path = chain(db_session, [], "对话")
    text = "她问：Hello! 他答：Привет! 来客说：مرحبا。\n次日，彼此用真诚的微笑告别。"
    monkeypatch.setattr(FakeProvider, "generate_text", lambda self, **kw: LLMResult(text=text, model=self.model))
    result = client.post(f"/api/v1/nodes/{path[-1].id}/content:generate", json={"preview": True})
    assert result.status_code == 200, result.text
    assert result.json()["content"] == text


@pytest.mark.parametrize("kind", ["setting-items", "shots"])
def test_old_editor_revision_cannot_overwrite_another_fields(client, db_session, kind):
    p, path = chain(db_session, [], "制作")
    items = (
        {"type":"character", "name":"青禾", "description":"旧描述", "outfit":"旧衣"}
        if kind == "setting-items" else
        {"node_id":path[-1].id, "narration":"旧旁白", "visual_description":"旧画面"}
    )
    created = client.post(f"/api/v1/projects/{p.id}/{kind}", json=items)
    assert created.status_code == 201, created.text
    row = created.json()
    assert len(row["revision"]) == 64
    old = row["revision"]
    url = f"/api/v1/{kind}/{row['id']}?expected_revision={old}"
    left, right = ("description", "outfit") if kind == "setting-items" else ("narration", "visual_description")
    changed = client.patch(url,json={left:"作者新修改"})
    assert changed.status_code == 200, changed.text
    stale = client.patch(url,json={left:items[left], right:"另一标签的修改"})
    assert stale.status_code == 409, stale.text
    current = client.get(f"/api/v1/projects/{p.id}/{kind}").json()["items"][0]
    assert current[left] == "作者新修改" and current[right] == items[right]


def test_only_valid_shot_beat_is_accepted(client, db_session):
    p,path = chain(db_session, [], "拍摄")
    result = client.post(f"/api/v1/projects/{p.id}/shots", json={"node_id":path[-1].id, "beat":"land"})
    assert result.status_code == 422, result.text
    assert client.get(f"/api/v1/projects/{p.id}/shots").json()["total"] == 0


def test_export_excludes_other_branch_shots_and_explains_missing_coverage(client, db_session):
    from app.models import Node
    p,path = chain(db_session, ["共用根正文"], "离开")
    root, left = path
    left.title = "左枝"
    left.content = "左枝专属正文蓝羽。"
    right = Node(project_id=p.id, parent_id=root.id,title="右枝",summary="开启",content="右枝专属正文赤钥。")
    db_session.add(right); db_session.flush()
    right_id, left_id, root_id, p_id = right.id, left.id, root.id, p.id
    db_session.commit()
    for node_id, text in [(root_id,"共用根镜"),(left_id,"左枝专属分镜蓝羽")]:
        assert client.post(f"/api/v1/projects/{p_id}/shots",json={"node_id":node_id,"narration":text,"positive_prompt":text}).status_code==201
    assert client.post(f"/api/v1/nodes/{right_id}/select").status_code==200
    prefix=f"/api/v1/projects/{p_id}/export"
    preview=client.get(prefix+"/preview")
    assert "右枝专属正文赤钥" in preview.text
    assert "左枝专属分镜蓝羽" not in preview.text
    check=client.get(prefix+"/check").json()
    assert check["shot_count"]==1 and "E01_COVERAGE" in check["blocking_codes"]
    assert client.get(prefix,params={"format":"md"}).status_code==422


def test_replacement_destination_is_not_a_mandatory_old_source():
    from app.llm.continuation_required import parse_required_sources, RequiredSource, CURRENT_CHAPTER
    result = parse_required_sources('必须逐字引用本章蓝票第三段的原句“值班员闻声转过走廊”改为“值班员沿着走廊走来”。其他文字不动，找不到就停止。')
    assert result == (RequiredSource(CURRENT_CHAPTER,"值班员闻声转过走廊"),)
    result = parse_required_sources('必须逐字引用本章原句“甲乙丙”，同时必须逐字引用本章原句“丁戊己”。')
    assert result == (RequiredSource(CURRENT_CHAPTER,"甲乙丙"),RequiredSource(CURRENT_CHAPTER,"丁戊己"))


def test_confirmed_inscription_requires_literal_evidence():
    from app.errors import AppError
    from app.llm.ledger_extraction import validate_confirmed_evidence
    text = "潮汐表印着春潮木签，由桑榆持有。"
    fact = {"subject_type":"prop","subject_name":"潮汐表","predicate":"status",
            "value":"印着青铜鱼，由桑榆持有","evidence":"潮汐表印着春潮木签，由桑榆持有"}
    with pytest.raises(AppError) as error:
        validate_confirmed_evidence(fact,text)
    assert error.value.code == "LEDGER_EVIDENCE_INVALID"
    fact["value"]="印着春潮木签，由桑榆持有"
    assert validate_confirmed_evidence(fact,text)["evidence_start"]==0


def test_failed_gate_exposes_explicit_background_and_does_not_confirm_invalid_fact(client, db_session, monkeypatch):
    from test_ledger_sync import make_project, make_node, ScriptedProvider, install_provider, save_node
    from app.models import Node,NarrativeFact
    from sqlalchemy import select
    pid=make_project(client)
    node=make_node(client,pid,content="原正文。")
    text="潮汐表印着春潮木签，由桑榆持有。"
    bad={"facts":[{"subject_type":"prop","subject_name":"潮汐表","predicate":"status",
          "value":"印着青铜鱼，由桑榆持有","evidence":"潮汐表印着春潮木签，由桑榆持有","confidence":"fact"}],"relations":[],"events":[]}
    install_provider(monkeypatch,ScriptedProvider(bad))
    gate=save_node(client,node["id"],text,ledger_sync="gate")
    assert gate.status_code==502,gate.text
    assert gate.json()["error"]["code"]=="LEDGER_SYNC_FAILED"
    assert gate.json()["error"]["last_error_code"]=="LEDGER_EVIDENCE_INVALID"
    assert gate.json()["error"]["can_save_background"] is True
    db_session.expire_all()
    assert db_session.get(Node,node["id"]).content=="原正文。"
    explicit=save_node(client,node["id"],text,ledger_sync="background")
    assert explicit.status_code==200,explicit.text
    db_session.expire_all()
    assert db_session.get(Node,node["id"]).content==text
    assert not any("青铜鱼" in fact.value for fact in db_session.scalars(select(NarrativeFact).where(NarrativeFact.project_id==pid)))
    assert explicit.json()["ledger_sync"]["status"] != "succeeded"


@pytest.mark.parametrize("strategy",["legacy","candidate"])
def test_explicit_lifetime_and_fixed_rule_denials_are_reported(client,db_session,monkeypatch,strategy):
    monkeypatch.setattr(get_settings(),"continuation_strategy",strategy)
    monkeypatch.setattr(get_settings(),"continuation_checks",strategy=="candidate")
    p,path=chain(db_session,["桑榆来到青屿港。桑榆站在白塔门前。许舟提着绿灯。许舟拿着旧册。"],"下一章")
    from app.schemas import dump_json
    p.story_bible_json=dump_json({"rules":"白塔每天在三点二十报时。"})
    db_session.commit()
    text="桑榆一生从未去过青屿港，更未见过白塔。许舟一生从未持有绿灯，也从未持有旧册。白塔只在正午报时，从不在三点二十报时。"
    result=client.post(f"/api/v1/nodes/{path[-1].id}/content:audit",json={"content":text})
    assert result.status_code==200,result.text
    ids=[c["rule_id"] for c in result.json()["conflicts"]]
    assert "history.absolute_denial" in ids and "world.fixed_rule_denial" in ids,result.text
    # Current change does not deny earlier history.
    good=client.post(f"/api/v1/nodes/{path[-1].id}/content:audit",json={"content":"桑榆已经离开白塔。许舟归还绿灯。"})
    assert good.status_code==200,good.text
    assert not any(c["rule_id"] in {"history.absolute_denial","world.fixed_rule_denial"} for c in good.json()["conflicts"])


def test_prompt_direct_and_dependency_changes_block_export_until_full_reassembly(client,db_session):
    p,path=chain(db_session,[],"镜头")
    path[-1].content="青禾走进房间。"
    db_session.commit()
    pid=p.id
    card=client.post(f"/api/v1/projects/{pid}/setting-items",json={"type":"character","name":"青禾","appearance":"绿衣长发"}).json()
    shot=client.post(f"/api/v1/projects/{pid}/shots",json={"node_id":path[-1].id,"character_ids":[card["id"]],"visual_description":"房间旧画面","narration":"旧旁白","beat":"action"}).json()
    sid=shot["id"]; url=f"/api/v1/shots/{sid}"
    assembled=client.post(url+"/prompt:assemble")
    assert assembled.status_code==200,assembled.text
    old=assembled.json()["positive_prompt"]
    edited=client.patch(url,json={"visual_description":"新画面","narration":"新旁白"})
    assert edited.status_code==200 and edited.json()["prompt_stale"],edited.text
    check=client.get(f"/api/v1/projects/{pid}/export/check").json()
    assert "E07_STALE_PROMPT" in check["blocking_codes"]
    partial=client.post(url+"/prompt:assemble",params={"block":"environment"})
    assert partial.status_code==200 and partial.json()["prompt_stale"],partial.text
    ready=client.post(url+"/prompt:assemble")
    assert ready.status_code==200 and not ready.json()["prompt_stale"],ready.text
    revised=client.patch(f"/api/v1/setting-items/{card['id']}",json={"appearance":"蓝衣短发"})
    assert revised.status_code==200,revised.text
    listed=client.get(f"/api/v1/projects/{pid}/shots").json()["items"][0]
    assert listed["prompt_stale"],listed
    assert "E07_STALE_PROMPT" in client.get(f"/api/v1/projects/{pid}/export/check").json()["blocking_codes"]
    ready=client.post(url+"/prompt:assemble")
    assert ready.status_code==200 and not ready.json()["prompt_stale"],ready.text
    assert "蓝衣短发" in ready.json()["positive_prompt"]
    changed_style=client.patch(f"/api/v1/projects/{pid}",json={"visual_style":{"medium":"watercolor"}})
    assert changed_style.status_code==200,changed_style.text
    assert client.get(f"/api/v1/projects/{pid}/shots").json()["items"][0]["prompt_stale"]


@pytest.mark.parametrize("tail,finish,code",[
    ("",None,"LLM_STREAM_INCOMPLETE"),
    ("data: {bad}\n\n",None,"LLM_STREAM_INVALID"),
    ("data: [DONE]\n\n","content_filter","LLM_STREAM_INCOMPLETE"),
    ("data: [DONE]\n\n","length","LLM_TRUNCATED"),
    ("data: [DONE]\n\n","stop",None),
])
def test_stream_requires_valid_completion(monkeypatch,tail,finish,code):
    import httpx,json
    from app.config import Settings
    from app.errors import AppError
    from app.llm import build_provider
    data={"choices":[{"delta":{"content":"白鹭🌙"},"finish_reason":finish}]}
    wire="data: "+json.dumps(data,ensure_ascii=False)+"\n\n"+tail
    transport=httpx.MockTransport(lambda _:httpx.Response(200,content=wire.encode("utf-8")))
    client=httpx.Client(transport=transport)
    monkeypatch.setattr(httpx,"Client",lambda **_:client)
    settings=Settings(_env_file=None,llm_provider="minimax",llm_model="DeepSeek-Flash",minimax_api_key="offline-stub")
    provider=build_provider(settings)
    try:
        args=dict(system="本地模拟",user="写一段",max_tokens=90,thinking=False,on_delta=lambda _:None)
        if code:
            with pytest.raises(AppError) as error:provider.generate_text_stream(**args)
            assert error.value.code==code
        else:
            assert provider.generate_text_stream(**args).text=="白鹭🌙"
    finally:provider.close()


def test_sse_strict_multibyte_chunks_and_invalid_byte(monkeypatch):
    from app.llm.providers import _strict_sse_lines
    from app.errors import AppError
    class Response:
        def __init__(self, chunks): self.chunks=chunks
        def iter_bytes(self): return iter(self.chunks)
    text = "data: 白鹭🌙\r\n\r\ndata: [DONE]\n\n"
    wire=text.encode("utf-8")
    assert list(_strict_sse_lines(Response([bytes([b]) for b in wire])))==["data: 白鹭🌙","","data: [DONE]",""]
    with pytest.raises(AppError) as error:
        list(_strict_sse_lines(Response([b"data: x",bytes([255]),b"\\n"])))
    assert error.value.code=="LLM_STREAM_INVALID"


def test_preexisting_corrupt_agent_proposal_cannot_pollute_formal_content(db_session):
    from app.services.agent_save import apply_content_proposal, ProposalApplication,content_hash
    from app.errors import AppError
    p,path=chain(db_session,[],"测试遗留异常提案")
    node=path[-1];node.content="作者可信原稿";db_session.commit()
    with pytest.raises(AppError) as error:
        apply_content_proposal(db_session,ProposalApplication(project_id=p.id,node_id=node.id,
            content="坏正文\ufffd",base_content_hash=content_hash(node.content),idempotency_key="synthetic-agent"))
    assert error.value.code=="LLM_CORRUPTED_OUTPUT"
    db_session.refresh(node)
    assert node.content=="作者可信原稿"


@pytest.mark.parametrize("kind", ["setting-items", "shots"])
def test_write_restore_does_not_resurrect_old_revision(client,db_session,kind):
    p,path=chain(db_session,[],"并发ABA")
    initial=({"name":"青禾","type":"character","appearance":"原设定"} if kind=="setting-items"
             else {"node_id":path[-1].id,"narration":"原旁白"})
    original=client.post(f"/api/v1/projects/{p.id}/{kind}",json=initial).json()
    url=f"/api/v1/{kind}/{original['id']}"
    field="appearance" if kind=="setting-items" else "narration"
    first=client.patch(url,params={"expected_revision":original["revision"]},json={field:"改变"}).json()
    second=client.patch(url,params={"expected_revision":first["revision"]},json={field:initial[field]}).json()
    assert second[field]==original[field] and len({original["revision"],first["revision"],second["revision"]})==3
    bad=client.patch(url,params={"expected_revision":original["revision"]},json={field:"旧页覆盖"})
    assert bad.status_code==409,bad.text


def test_setting_ai_preview_apply_and_undo_invalidate_dependent_shot(client,db_session):
    p,path=chain(db_session,[],"视觉")
    card=client.post(f"/api/v1/projects/{p.id}/setting-items",json={"name":"青禾","type":"character","appearance":"原衣服"}).json()
    sid=client.post(f"/api/v1/projects/{p.id}/shots",json={"node_id":path[-1].id,"character_ids":[card["id"]],"visual_description":"测试画面","beat":"action"}).json()["id"]
    url=f"/api/v1/shots/{sid}"
    assert client.post(url+"/prompt:assemble").status_code==200
    card_url=f"/api/v1/setting-items/{card['id']}"
    generated=client.post(card_url+"/generate",json={"preview":True}).json()
    applied=client.post(card_url+"/apply-preview",json={"base_fingerprint":generated["base_fingerprint"],"fields":{"appearance":"新衣服"}})
    assert applied.status_code==200,applied.text
    assert client.get(f"/api/v1/projects/{p.id}/shots").json()["items"][0]["prompt_stale"]
    assert client.post(url+"/prompt:assemble").status_code==200
    undo=client.post(card_url+"/apply-preview",json={"base_fingerprint":applied.json()["fingerprint"],"fields":{"appearance":"原衣服"},"undo":True})
    assert undo.status_code==200,undo.text
    assert client.get(f"/api/v1/projects/{p.id}/shots").json()["items"][0]["prompt_stale"]
