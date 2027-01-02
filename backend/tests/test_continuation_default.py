"""正式续写入口及选材回退。供应商请求均拦截在本地。"""
import json

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.errors import AppError
from app.llm import build_provider, continuation_fit
from app.llm.context_pack import build_content_context, fit_context_user
from app.llm.continuation_selection import SourceIntegrityError
from app.llm.providers import MiniMaxProvider
from app.models import Node
from app.path_service import compute_path_to_node
from app.services import ledger
from app.services.review_state import load_review_state
from test_continuation_scope_http import seed


def assemble(db, *, mode="generate"):
    project, first, second, target = seed(db)
    return build_content_context(
        session=db, project=project, node=target, active_path=[first, second, target],
        mode=mode, instruction="写市场里的木碗。",
        excluded_block_ids=[first.id],
    )


@pytest.mark.parametrize("provider", ["fake", "deepseek", "minimax"])
def test_default_is_independent_of_provider(db_session, monkeypatch, provider):
    monkeypatch.delenv("STORYWEAVER_CONTINUATION_STRATEGY", raising=False)
    settings = Settings(_env_file=None, llm_provider=provider)
    assert settings.continuation_strategy == "candidate"
    monkeypatch.setattr(get_settings(), "llm_provider", provider)
    monkeypatch.setattr(get_settings(), "continuation_strategy", settings.continuation_strategy)
    ctx = assemble(db_session)
    assert ctx.strategy == "candidate"
    assert "住进南山" in ctx.user and "豁口" not in ctx.user


def test_polish_keeps_its_own_context(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    assert assemble(db_session, mode="polish").strategy == "legacy"


def test_shared_ledger_inputs_and_path_match_independent_state(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    project, first, second, target = seed(db_session)
    baseline_state = load_review_state(db_session, project, target)
    baseline_ctx = build_content_context(
        session=db_session, project=project, node=target,
        active_path=[first, second, target], mode="generate",
        instruction="写市场里的木碗。", excluded_block_ids=[first.id],
    )
    inputs = ledger.ledger_inputs(db_session, project.id)
    path = compute_path_to_node(db_session, project, target)
    shared_state = load_review_state(
        db_session, project, target, path=path, inputs=inputs,
    )
    shared_ctx = build_content_context(
        session=db_session, project=project, node=target,
        active_path=[first, second, target], mode="generate",
        instruction="写市场里的木碗。", excluded_block_ids=[first.id],
        ledger_inputs=inputs,
    )

    def state_key(state):
        return (
            tuple(n.id for n in state.path),
            tuple((f.id, f.subject_name, f.predicate, f.value, f.confidence, f.source_identity)
                  for f in state.facts),
            tuple(r.id for r in state.relations),
            tuple(e.id for e in state.events),
            state.overlay_hash,
        )

    assert state_key(shared_state) == state_key(baseline_state)
    assert shared_ctx.user == baseline_ctx.user
    assert shared_ctx.system == baseline_ctx.system
    assert [block.as_dict() for block in shared_ctx.blocks] == [
        block.as_dict() for block in baseline_ctx.blocks
    ]
    assert shared_ctx.manifest() == baseline_ctx.manifest()


def test_unflushed_summary_change_is_visible_to_candidate_context(db_session, monkeypatch):
    from app.llm.context_manifest import content_hash
    from app.models import NodeSummary

    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    project, first, second, target = seed(db_session)
    summary = NodeSummary(
        project_id=project.id,
        node_id=first.id,
        summary="陈乔在市场停下，发现一只木碗。",
        source_hash=content_hash(first.content),
        content_generation=first.content_generation,
        status="active",
        source_refs_json="[]",
    )
    db_session.add(summary)
    db_session.flush()
    # 未提交：列查询快路径必须回退 ORM，否则会读到旧摘要。
    summary.summary = "陈乔在市场停下，发现未提交的新摘要。"
    ctx = build_content_context(
        session=db_session, project=project, node=target,
        active_path=[first, second, target], mode="generate",
        instruction="写市场里的木碗。", excluded_block_ids=["adjacent_chapters"],
    )
    assert "未提交的新摘要" in ctx.user


def test_unflushed_summary_status_excludes_stale(db_session, monkeypatch):
    from app.llm.context_manifest import content_hash
    from app.models import NodeSummary

    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    project, first, second, target = seed(db_session)
    summary = NodeSummary(
        project_id=project.id,
        node_id=first.id,
        summary="陈乔在市场停下，发现将过期摘要。",
        source_hash=content_hash(first.content),
        content_generation=first.content_generation,
        status="active",
        source_refs_json="[]",
    )
    db_session.add(summary)
    db_session.flush()
    # 未提交地把 active 改成 stale：SQL 旧值仍是 active，必须在 Python 中按 ORM 状态过滤。
    summary.status = "stale"
    ctx = build_content_context(
        session=db_session, project=project, node=target,
        active_path=[first, second, target], mode="generate",
        instruction="写市场里的木碗。", excluded_block_ids=["adjacent_chapters"],
    )
    assert "将过期摘要" not in ctx.user


def test_unflushed_summary_status_includes_active(db_session, monkeypatch):
    from app.llm.context_manifest import content_hash
    from app.models import NodeSummary

    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    project, first, second, target = seed(db_session)
    summary = NodeSummary(
        project_id=project.id,
        node_id=first.id,
        summary="陈乔在市场停下，发现重新激活摘要。",
        source_hash=content_hash(first.content),
        content_generation=first.content_generation,
        status="stale",
        source_refs_json="[]",
    )
    db_session.add(summary)
    db_session.flush()
    # 未提交地把 stale 改成 active：SQL 旧值仍是 stale，回退查询不能把 status 写进 WHERE。
    summary.status = "active"
    ctx = build_content_context(
        session=db_session, project=project, node=target,
        active_path=[first, second, target], mode="generate",
        instruction="写市场里的木碗。", excluded_block_ids=["adjacent_chapters"],
    )
    assert "重新激活摘要" in ctx.user


def test_keep_restore_snapshot_survives_block_and_ref_mutation(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    ctx = assemble(db_session)
    prompt = fit_context_user(ctx)
    prompt.keep()

    def snapshot():
        return [
            {**vars(block), "source_refs": [dict(ref) for ref in block.source_refs]}
            for block in ctx.blocks
        ]

    saved = snapshot()
    target = next(block for block in ctx.blocks if block.source_refs)
    target.text = "被改写的块"
    target.dropped = True
    target.source_refs[0]["node_id"] = "mutated-node"
    target.source_refs.append({"type": "mutated"})
    ctx.blocks = ctx.blocks[:-1]
    prompt.restore()
    assert snapshot() == saved
    # 快照不能被第一次 restore 消耗或与当前块共享子结构。
    first = ctx.blocks[0]
    first.text = "再次改写"
    if first.source_refs:
        first.source_refs[0]["node_id"] = "again"
    prompt.restore()
    assert snapshot() == saved


def fail_selector(**kwargs):
    raise KeyError("synthetic selector failure")


@pytest.mark.parametrize("stage", ["assembly", "rewrite", "retry", "window"])
def test_fallback_before_delivery_is_scoped(db_session, monkeypatch, stage):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    if stage == "assembly":
        monkeypatch.setattr(continuation_fit, "select_continuation", fail_selector)
    ctx = assemble(db_session)
    prompt = fit_context_user(ctx)
    if stage != "assembly":
        assert ctx.strategy == "candidate"
        prompt.prepare("", None, 50, "test")
        prompt.keep()
        monkeypatch.setattr(continuation_fit, "select_continuation", fail_selector)
    if stage == "rewrite":
        prompt = fit_context_user(ctx, "保留末句。")
    if stage == "window":
        with pytest.raises(AppError) as exc:
            prompt.prepare("", 10, 50, "test")
        assert exc.value.code == "CONTEXT_HARD_WINDOW"
        assert ctx.strategy == "legacy"
        prompt.restore()
        assert ctx.strategy == "candidate" and len(ctx.attempt_budgets) == 1
        return
    note = "重试说明" if stage == "retry" else ""
    sent = prompt.prepare(note, None, 50, "test")
    assert ctx.strategy == "legacy" and ctx.degraded
    assert ctx.attempt_budgets[-1]["candidate_fallback"] == "KeyError"
    assert "豁口" not in sent and "住进南山" in sent
    assert "synthetic" not in str(ctx.manifest())
    if stage == "rewrite":
        assert "保留末句。" in sent
    if stage == "retry":
        assert sent.endswith(note)
        assert [x["strategy"] for x in ctx.attempt_budgets] == ["candidate", "legacy"]


def test_late_source_failure_never_uses_legacy(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    ctx = assemble(db_session)
    def broken_source(**kwargs):
        raise SourceIntegrityError("range")
    monkeypatch.setattr(continuation_fit, "select_continuation", broken_source)
    with pytest.raises(AppError) as exc:
        fit_context_user(ctx, "修改最后一句。")
    assert exc.value.code == "CONTEXT_SOURCE_INTEGRITY" and ctx.strategy == "candidate"


def test_late_fallback_rejects_changed_chapter(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    ctx = assemble(db_session)
    target = db_session.get(Node, ctx.target_node_id)
    target.content_generation += 1
    monkeypatch.setattr(continuation_fit, "select_continuation", fail_selector)
    with pytest.raises(AppError) as exc:
        fit_context_user(ctx, "修改最后一句。")
    assert exc.value.code == "CONTEXT_SOURCE_CHANGED" and ctx.strategy == "candidate"


def test_rewrite_retrieves_only_authorized_new_participants_constraints(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "continuation_strategy", "candidate")
    project, first, second, target = seed(db_session)
    for chapter, name, value in (
        (first, "叶叔", "已失明"), (second, "周叔", "已身亡"), (second, "宋叔", "手臂骨折"),
    ):
        ledger.write_fact(db_session, project, chapter, dict(
            subject_type="character", subject_name=name, predicate="状态", value=value,
        ), source="author")
    db_session.commit()
    ctx = build_content_context(
        session=db_session, project=project, node=target, active_path=[first, second, target],
        mode="generate", instruction="写市场里的木碗。", excluded_block_ids=[first.id],
    )
    assert all(term not in ctx.user for term in ("失明", "身亡", "骨折"))
    for name, wanted, omitted in (("周叔", "身亡", "骨折"), ("宋叔", "骨折", "身亡")):
        # 两条指令长度一致，不能复用只按预算缓存的选材结果。
        sent = str(fit_context_user(ctx, f"上一稿里{name}和叶叔正在推门。"))
        assert wanted in sent and omitted not in sent and "失明" not in sent
        block = ctx.block("ledger_facts")
        assert wanted in block.text and len(block.source_refs) == 1 and not block.dropped


def test_minimax_provider_with_local_transport(monkeypatch):
    calls = []
    def respond(request):
        assert str(request.url) == "https://api.minimax.cn/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer offline-stub"
        body = json.loads(request.content)
        calls.append(body)
        assert body["model"] == "DeepSeek-Flash"
        assert "response_format" not in body
        if body["stream"]:
            assert body["stream_options"]["include_usage"]
            chunk = {"choices": [{"delta": {"content": "海风"}, "finish_reason": "stop"}]}
            return httpx.Response(200, text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                    "message": {"content": '{"ok":true}'}}]})

    settings = Settings(_env_file=None, llm_provider="minimax", llm_model="DeepSeek-Flash",
                        minimax_api_key="offline-stub", deepseek_api_key="unused")
    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, "Client", lambda **_: client)
    provider = build_provider(settings)
    assert isinstance(provider, MiniMaxProvider)
    params = dict(system="本地模拟", user="写一段。", max_tokens=90, thinking=False)
    try:
        assert provider.generate_text(**params).text
        chunks = []
        assert provider.generate_text_stream(**params, on_delta=chunks.append).text == "海风"
        assert chunks == ["海风"]
        assert json.loads(provider.generate_json(**params, task="ledger_extraction").text)["ok"]
        provider.generate_agent_decision(system="输出决策", messages=[{"role":"user","content":"继续"}],
                                         max_tokens=90, thinking=False)
        assert len(calls) == 4
        assert all("JSON" in body["messages"][0]["content"] for body in calls[2:])
        assert all(body["thinking"] == {"type":"disabled"} for body in calls)
    finally:
        provider.close()


def test_minimax_has_independent_credentials(client, monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "llm_provider", "minimax")
    monkeypatch.setattr(cfg, "deepseek_api_key", "unused")
    monkeypatch.setattr(cfg, "minimax_api_key", None)
    assert client.get("/api/v1/config").json()["has_api_key"] is False
    monkeypatch.setattr(cfg, "minimax_api_key", SecretStr("offline-stub"))
    reply = client.get("/api/v1/config")
    assert reply.json()["has_api_key"] is True
    assert "offline-stub" not in reply.text and "unused" not in reply.text


@pytest.mark.parametrize("reject_auth", [False, True])
def test_minimax_draft_dispatch_is_local_and_never_switches_api(
    client, db_session, monkeypatch, reject_auth
):
    _, first, _, target = seed(db_session)
    cfg = get_settings()
    for key, value in {
        "llm_provider": "minimax",
        "llm_model": "DeepSeek-Flash",
        "minimax_base_url": "https://api.minimax.cn/v1",
        "minimax_api_key": SecretStr("offline-stub"),
        "deepseek_api_key": "inactive",
        "content_model_windows": {"DeepSeek-Flash": 1_000_000},
        "continuation_strategy": "candidate",
    }.items():
        monkeypatch.setattr(cfg, key, value)
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append((str(request.url), request.headers["Authorization"], body))
        if reject_auth:
            return httpx.Response(401, text="denied")
        return httpx.Response(200, json={"choices": [{
            "message": {"content": "一滴水从檐角落下。"}, "finish_reason": "stop",
        }]})

    new_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **_: new_client(transport=httpx.MockTransport(respond)))
    response = client.post(
        f"/api/v1/nodes/{target.id}/content:generate",
        json={"preview": True, "author_excludes": [first.id]},
    )
    assert calls
    for url, auth, body in calls:
        assert url == "https://api.minimax.cn/v1/chat/completions"
        assert auth == "Bearer offline-stub" and body["model"] == "DeepSeek-Flash"
    sent = calls[0][2]["messages"][-1]["content"]
    assert "住进南山" in sent and "豁口" not in sent
    if reject_auth:
        assert len(calls) == 1 and response.status_code == 502
        assert response.json()["error"]["code"] == "LLM_AUTH_ERROR"
        return
    assert response.status_code == 200, response.text
    budget = next(
        ref for block in response.json()["context_manifest"] if block["id"] == "current_node"
        for ref in block["source_refs"] if ref["type"] == "input_budget"
    )
    assert budget["strategy"] == "candidate" and budget["window"] == 1_000_000
    assert budget["model"] == "DeepSeek-Flash" and "candidate_fallback" not in budget
