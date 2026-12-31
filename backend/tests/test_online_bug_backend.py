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


@pytest.mark.parametrize("rephrase", ["保留指令", "节点章节声明"])
@pytest.mark.parametrize("missing", [False, True])
def test_real_agent_instruction_cannot_invent_author_source_requirements(
    client, session_factory, monkeypatch, rephrase, missing
):
    import json
    from app.agent.runtime import run_agent
    from app.agent.tools import build_registry
    from app.models import AgentRun, AgentDraft, Node
    from test_agent_runtime import _create_project, _create_node, _make_run, _scripted

    original = "阿禾把蓝色玻璃收进了盒子。"
    replacement = "阿禾将蓝玻璃藏进木盒。"
    text = original + "钟停了九日，今日敲过六声又添一响。他没有去北塔，也不认识值钟人。"
    goal_quote = "作者要求但实际不存在的原句。" if missing else original
    goal = f"只做一个局部正文修改提案：必须逐字引用本章的原句“{goal_quote}”改为“{replacement}”。其他文字不动，只出提案，找不到就停止，不要自动保存。"
    p = _create_project(client)
    n = _create_node(client, p, text)
    run = _make_run(client, session_factory, p, n["id"])
    with session_factory() as session:
        r = session.get(AgentRun, run.id)
        r.user_goal = goal
        session.commit()
    if rephrase == "保留指令":
        instruction = f"只做一处局部替换：把本章开头的原句“{goal_quote}”逐字改为“{replacement}”。其余所有文字（包括标点、引号、句序）必须逐字保持不变，不得增删任何其他内容，不得改写、润色或调整风格。"
    else:
        instruction = f"必须引用的原文章节：节点 {n['id']}「{n['title']}」。必须引用的原句：“{goal_quote}”。任务：仅将该原句逐字替换为“{replacement}”，其余文字（含标点、引号、句序）逐字保持不变，不增删、不改写、不润色。"
    provider = _scripted([
         {"kind": "tool", "tool_name": "read_source", "arguments": {"node_id": n["id"]}},
         {"kind": "tool", "tool_name": "generate_content_draft", "arguments": {"instruction": instruction}},
         {"kind": "final", "message": "仅提案，停止"},
    ])
    generated = []
    def generate(self, **kw):
        generated.append(kw)
        return LLMResult(text=text.replace(original, replacement), model=self.model)
    monkeypatch.setattr(FakeProvider, "generate_text", generate)
    with session_factory() as session:
        result = run_agent(session, run.id, provider_override=provider, tool_registry=build_registry())
        source_step = next(s for s in result.steps if s.tool_name == "read_source")
        step = next(s for s in result.steps if s.tool_name == "generate_content_draft")
        assert source_step.error_code is None
        assert session.get(Node, n["id"]).content == text
        drafts = session.query(AgentDraft).filter_by(run_id=run.id).all()
        if missing:
            assert step.error_code in ("CONTEXT_REQUIRED_SOURCE_MISSING", "CONTEXT_REQUIRED_SOURCE_UNRESOLVED"), step.error_code
            assert not generated and not drafts
        else:
            assert step.error_code is None, step.error_code
            # This exact pair is now a deterministic splice, not an LLM call.
            assert len(drafts) == 1 and not generated
            assert drafts[0].content == text.replace(original, replacement)
            assert any(ref.get("node_id") == n["id"] and "start" in ref
                       and original in text[ref["start"]:ref["end"]]
                       for ref in json.loads(drafts[0].source_refs_json))


@pytest.mark.parametrize("outcome", ["recover", "twice_bad", "clean", "foreign", "invalid_sse", "interrupted", "cancelled"])
def test_bounded_prose_recovery_http_stream(client, db_session, monkeypatch, outcome):
    from app.errors import AppError
    from test_content_stream import _read_stream
    p, path = chain(db_session, [], "恢复测试")
    node = path[-1]
    original, good = "作者正式原稿。", "灯照着青石。雨停以后，阿禾合上窗，轻轻地笑了。"
    foreign = "她问：Hello! 他答：Привет! 来客说：مرحبا。"
    node.content = original
    db_session.commit()
    node_id = node.id
    calls = []
    def stream(self, **kwargs):
        calls.append(kwargs)
        is_retry = len(calls) == 2
        emit = kwargs["on_delta"]
        if outcome == "clean" or outcome == "foreign":
            text = foreign if outcome == "foreign" else good
            emit(text)
            return LLMResult(text=text, model=self.model, finish_reason="stop")
        if is_retry and outcome in ("recover", "invalid_sse"):
            emit(good)
            return LLMResult(text=good, model=self.model, finish_reason="stop")
        emit("坏稿的开头。")
        if outcome == "invalid_sse":
            raise AppError(502, "LLM_STREAM_INVALID", "invalid stream", True)
        if outcome == "interrupted":
            raise AppError(502, "LLM_STREAM_INCOMPLETE", "disconnected", True)
        if outcome == "cancelled":
            raise AppError(499, "AI_CANCELLED", "cancelled", False)
        emit("坏稿包含\ufffd。")
        raise AssertionError("invalid delta must already be rejected")
    monkeypatch.setattr(FakeProvider, "generate_text_stream", stream)
    events, _ = _read_stream(client, node_id, {"preview": True, "direction": "正文保持短句。"})
    recovery = [e for e in events if e["type"] == "status" and e.get("reset_draft")]
    if outcome in ("recover", "invalid_sse", "twice_bad"):
        assert len(calls) == 2 and len(recovery) == 1, events
        assert calls[1]["temperature"] == min(calls[0]["temperature"], 0.65)
        assert "正文保持短句" in calls[1]["user"]
        assert "坏稿的开头" not in calls[1]["user"]
        assert not any(e["type"] == "delta" for e in events[events.index(recovery[0])+1:]), events
    else:
        assert len(calls) == 1 and not recovery, events
    if outcome in ("recover", "invalid_sse", "clean", "foreign"):
        assert events[-1]["type"] == "done", events
        assert events[-1]["result"]["content"] == (foreign if outcome == "foreign" else good)
        assert "坏稿" not in events[-1]["result"]["content"]
    else:
        assert events[-1]["type"] == "error", events
        assert not any(e["type"] == "done" for e in events)
    db_session.expire_all()
    assert db_session.get(type(node), node_id).content == original


@pytest.mark.parametrize("endpoint,allow,count", [
    ("nodes:content:generate", True, 2),
    ("nodes:content:generate:rewrite", True, 1),
    ("nodes:content:polish:chunk", True, 1),
    ("agent:generate:content", False, 1),
])
def test_nonstream_recovery_allowance_and_agent_budget(db_session, monkeypatch, endpoint, allow, count):
    from app.errors import AppError
    from app.services.content_generation import generate_once
    p, path = chain(db_session, [], "恢复预算")
    calls = []
    def generate(self, **kwargs):
        calls.append(kwargs)
        return LLMResult(text="坏稿\ufffd" if len(calls) == 1 else "可靠的新正文。", model=self.model)
    monkeypatch.setattr(FakeProvider, "generate_text", generate)
    kwargs=dict(project=p, session=db_session, endpoint=endpoint,
                system="只输出正文",user="保留原事实，写一段",retry_truncated=allow)
    if count == 2:
        result = generate_once(**kwargs)
        assert result.text == "可靠的新正文。" and result.meta.temperature == min(calls[0]["temperature"],0.65)
    else:
        with pytest.raises(AppError) as error:
            generate_once(**kwargs)
        assert error.value.code == "LLM_CORRUPTED_OUTPUT"
    assert len(calls) == count

def test_recovery_cancellation_before_second_provider_call(db_session, monkeypatch):
    from app.errors import AppError
    from app.services.content_generation import generate_once
    p, path = chain(db_session, [], "停止恢复")
    calls, cancelled = [], []
    def stream(self, **kwargs):
        calls.append(kwargs)
        kwargs["on_delta"]("坏稿\ufffd")
        raise AssertionError("invalid delta not rejected")
    monkeypatch.setattr(FakeProvider, "generate_text_stream", stream)
    with pytest.raises(AppError) as error:
        generate_once(project=p,session=db_session,endpoint="nodes:content:generate:stream",
                      system="只输出正文",user="写一段",on_delta=lambda _:None,
                      should_stop=lambda:bool(cancelled),on_recovery=lambda _:cancelled.append(True))
    assert error.value.code=="AI_CANCELLED"
    assert len(calls)==1


@pytest.mark.parametrize("streaming", [False, True])
def test_recovery_rejects_400_without_dropping_temperature_or_third_http_request(db_session, streaming):
    import json
    import httpx
    from app.errors import AppError
    from app.llm.providers import MiniMaxProvider
    from app.services.content_generation import generate_once
    p, _ = chain(db_session, [], "恢复HTTP次数")
    payloads = []
    def response(request):
        body = json.loads(request.content)
        payloads.append(body)
        if len(payloads) > 1:
            return httpx.Response(400, json={"error": "unsupported optional parameter"})
        if streaming:
            chunk = {"choices": [{"delta":{"content":"坏稿\ufffd"},"finish_reason":"stop"}]}
            return httpx.Response(200, content=("data: "+json.dumps(chunk)+"\n\ndata: [DONE]\n\n").encode())
        return httpx.Response(200,json={"choices":[{"message":{"content":"坏稿\ufffd"},"finish_reason":"stop"}]})
    factory=lambda _: MiniMaxProvider(api_key="offline-stub",base_url="https://test.invalid/v1",model="fake",
                                       client=httpx.Client(transport=httpx.MockTransport(response)))
    kwargs=dict(on_delta=lambda _:None,on_recovery=lambda _:None) if streaming else {}
    endpoint="nodes:content:generate:stream" if streaming else "nodes:content:generate"
    with pytest.raises(AppError) as error:
        generate_once(project=p,session=db_session,endpoint=endpoint,system="只输出正文",user="正文",
                      provider_factory=factory,**kwargs)
    assert error.value.code == "LLM_REQUEST_ERROR"
    assert len(payloads) == 2 and payloads[1]["temperature"] == min(payloads[0]["temperature"], 0.65)

def test_recovery_respects_request_deadline_before_second_call(db_session, monkeypatch):
    import time
    from app.errors import AppError
    from app.services.content_generation import generate_once
    p, _ = chain(db_session, [], "恢复总时限")
    calls = []
    clock = time.monotonic()
    def stream(self, **kwargs):
        calls.append(kwargs)
        kwargs["on_delta"]("坏稿\ufffd")
        raise AssertionError("bad delta not rejected")
    def expire(_):
        monkeypatch.setattr(time, "monotonic", lambda: clock+1000)
    monkeypatch.setattr(FakeProvider, "generate_text_stream", stream)
    with pytest.raises(AppError) as error:
        generate_once(project=p,session=db_session,endpoint="nodes:content:generate:stream",
                      system="只输出正文",user="正文",on_delta=lambda _:None,
                      on_recovery=expire,deadline=clock+120,safe_error_detail=True)
    assert error.value.code=="AI_DEADLINE_EXCEEDED" and len(calls)==1


@pytest.mark.parametrize("streaming", [False, True])
def test_recovered_completed_prose_is_the_only_canonical_write(client, db_session, monkeypatch, streaming):
    from app.models import Node, LLMCall
    from test_content_stream import _read_stream
    p, path = chain(db_session, [], "恢复后正式写入")
    node_id, project_id = path[-1].id, p.id
    path[-1].content = "作者原稿。"
    db_session.commit()
    good = "雨声停了。阿禾拉开窗，把手伸到灯下，轻轻地笑了。"
    calls = []
    def generate(self, **kwargs):
        calls.append(kwargs)
        text = good if len(calls) == 2 else "首次异常稿\ufffd"
        if "on_delta" in kwargs:
            kwargs["on_delta"](text)
        return LLMResult(text=text, model=self.model, finish_reason="stop")
    monkeypatch.setattr(FakeProvider, "generate_text_stream" if streaming else "generate_text", generate)
    if streaming:
        events,_ = _read_stream(client, node_id, {"preview": False})
        assert events[-1]["type"]=="done",events
        result = events[-1]["result"]
    else:
        response=client.post(f"/api/v1/nodes/{node_id}/content:generate",json={"preview":False})
        assert response.status_code==200,response.text
        result=response.json()
    assert result["content"]==good and not result["quality"]["degraded"]
    assert len(calls)==2
    db_session.expire_all()
    assert db_session.get(Node,node_id).content==good
    records=db_session.query(LLMCall).filter_by(project_id=project_id).all()
    requests=[r for r in records if r.endpoint.startswith("nodes:content:generate")]
    assert len(requests)==2 and sum(r.endpoint.endswith(":recovery") for r in requests)==1


@pytest.mark.parametrize("instruction,blocked", [
    ("只写局部提案，其余所有文字必须逐字保持不变，不得增删。",False),
    ("必须逐字引用本章原句“阿禾把蓝色玻璃收进了盒子。”，其他部分必须逐字保持不变。",False),
    ("必须逐字引用本章原句“阿禾把蓝色玻璃收进了盒子。”，并且其余原文必须逐字保持不变。",False),
    ("必须逐字引用本章原句“阿禾把蓝色玻璃收进了盒子。”，并且将该原句逐字改为“阿禾将蓝玻璃藏进木盒。”，其余原文必须逐字保持不变。",False),
    ("必须逐字引用本章原句“缺少的句子。”，其他部分必须逐字保持不变。",True),
    ("必须逐字引用第99章原话“银针到了。”",True),
])
def test_model_operational_explicit_sources_keep_existing_hard_gate(
    client, session_factory, monkeypatch, instruction, blocked
):
    from app.agent.runtime import run_agent
    from app.agent.tools import build_registry
    from app.models import AgentRun, AgentDraft
    from test_agent_runtime import _create_project, _create_node, _make_run, _scripted
    p=_create_project(client)
    n=_create_node(client,p,"阿禾把蓝色玻璃收进了盒子。")
    r=_make_run(client,session_factory,p,n["id"])
    with session_factory() as db:
        db.get(AgentRun,r.id).user_goal="仅生成改写草稿，不自动保存。"
        db.commit()
    calls=[]
    def fake(self,**kw):
        calls.append(kw)
        return LLMResult(text="阿禾把蓝色玻璃收进了盒子。",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",fake)
    provider=_scripted([
        {"kind":"tool","tool_name":"generate_content_draft","arguments":{"instruction":instruction}},
        {"kind":"final","message":"停止"},
    ])
    with session_factory() as db:
        result=run_agent(db,r.id,provider_override=provider,tool_registry=build_registry())
        step=next(s for s in result.steps if s.tool_name=="generate_content_draft")
        drafts=db.query(AgentDraft).filter_by(run_id=r.id).count()
        if blocked:
            assert step.error_code=="CONTEXT_REQUIRED_SOURCE_MISSING"
            assert not calls and drafts==0
        else:
            assert step.error_code is None and len(calls)==1 and drafts==1


def test_distinct_agent_required_source_is_still_checked_with_valid_author_quote(client,session_factory,monkeypatch):
    from app.agent.runtime import run_agent
    from app.agent.tools import build_registry
    from app.models import AgentRun, AgentDraft
    from test_agent_runtime import _create_project,_create_node,_make_run,_scripted
    project=_create_project(client)
    n=_create_node(client,project,"阿禾把蓝色玻璃收进了盒子。")
    r=_make_run(client,session_factory,project,n["id"])
    with session_factory() as db:
        db.get(AgentRun,r.id).user_goal="必须逐字引用本章原句“阿禾把蓝色玻璃收进了盒子。”"
        db.commit()
    calls=[]
    def fake(self,**kw):
        calls.append(kw)
        return LLMResult(text="非预期稿",model=self.model)
    monkeypatch.setattr(FakeProvider,"generate_text",fake)
    provider=_scripted([
         {"kind":"tool","tool_name":"generate_content_draft","arguments":{
          "instruction":"必须逐字引用第99章原话“银针到了。”"}},
         {"kind":"final","message":"停止"},
    ])
    with session_factory() as db:
        result=run_agent(db,r.id,provider_override=provider,tool_registry=build_registry())
        step=next(s for s in result.steps if s.tool_name=="generate_content_draft")
        assert step.error_code=="CONTEXT_REQUIRED_SOURCE_MISSING"
        assert not calls and db.query(AgentDraft).filter_by(run_id=r.id).count()==0
