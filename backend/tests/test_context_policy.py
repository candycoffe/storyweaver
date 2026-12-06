"""ContextPolicy：来源硬过滤、pin/exclude 语义与 Run 级固化（方案 §4.3 / §9.2）。"""

from __future__ import annotations

import json

import pytest

from app.llm.context_manifest import (
    REASON_AUTHOR_EXCLUDE,
    REASON_BUDGET,
    REASON_INCLUDED,
    REASON_OUT_OF_SCOPE,
    SCOPE_PROJECT_SEARCH,
    SCOPE_TARGET_PATH,
    ContextBlock,
    ContextPolicy,
    apply_policy,
    source_class,
)


def _block(
    block_id: str,
    *,
    source_type: str,
    priority: int = 0,
    text: str = "内容",
    dropped: bool = False,
    reason: str = REASON_INCLUDED,
) -> ContextBlock:
    return ContextBlock(
        id=block_id,
        priority=priority,
        label=block_id,
        text=text,
        source=source_type,
        source_type=source_type,
        dropped=dropped,
        reason=reason,
    )


def test_source_class_normalises_entity_types() -> None:
    assert source_class("node") == "node_content"
    assert source_class("node_revision") == "node_content"
    assert source_class("project") == "canon"
    assert source_class("narrative_fact") == "canon"
    assert source_class("outline_item") == "outline"
    assert source_class("generation_settings") == "settings"
    # 未知来源返回 None，策略侧按拒绝处理，不默认放行。
    assert source_class("unknown_thing") is None
    assert source_class(None) is None


def test_policy_rejects_unknown_source() -> None:
    policy = ContextPolicy(project_id="p1", included_sources=["canon"])
    block = _block("x", source_type="unknown_thing")
    apply_policy([block], policy)
    assert block.dropped
    assert block.reason == REASON_OUT_OF_SCOPE
    assert block.text == ""


def test_policy_hard_filters_sources_outside_scope() -> None:
    policy = ContextPolicy(project_id="p1", included_sources=["canon"])
    canon = _block("canon", source_type="project")
    outline = _block("outline", source_type="outline_item")
    apply_policy([canon, outline], policy)
    assert canon.reason == REASON_INCLUDED and not canon.dropped
    assert outline.dropped and outline.reason == REASON_OUT_OF_SCOPE


def test_pin_cannot_bypass_hard_filter() -> None:
    """验收要求：pin 不能让越界来源绕过项目/来源硬过滤。"""
    policy = ContextPolicy(
        project_id="p1",
        included_sources=["canon"],
        author_pins=["outline"],
    )
    outline = _block("outline", source_type="outline_item")
    apply_policy([outline], policy)
    assert outline.dropped
    assert outline.reason == REASON_OUT_OF_SCOPE


def test_pin_restores_budget_dropped_block() -> None:
    policy = ContextPolicy(
        project_id="p1",
        included_sources=["canon"],
        author_pins=["ledger_facts"],
    )
    kept = _block(
        "ledger_facts",
        source_type="narrative_fact",
        dropped=True,
        reason=REASON_BUDGET,
    )
    apply_policy([kept], policy)
    assert not kept.dropped
    assert kept.reason == REASON_INCLUDED


def test_author_exclude_wins_over_pin() -> None:
    """同时固定与排除时结果必须确定：排除优先。"""
    policy = ContextPolicy(
        project_id="p1",
        included_sources=["canon"],
        author_pins=["ledger_facts"],
        author_excludes=["ledger_facts"],
    )
    block = _block("ledger_facts", source_type="narrative_fact")
    apply_policy([block], policy)
    assert block.dropped
    assert block.reason == REASON_AUTHOR_EXCLUDE


def test_policy_requires_authorisation_for_cross_branch_scope() -> None:
    with pytest.raises(ValueError, match="授权"):
        ContextPolicy(
            project_id="p1",
            scope=SCOPE_PROJECT_SEARCH,
        ).validate()


def test_policy_rejects_unknown_scope_and_source() -> None:
    with pytest.raises(ValueError, match="范围"):
        ContextPolicy(project_id="p1", scope="everything").validate()
    with pytest.raises(ValueError, match="来源"):
        ContextPolicy(project_id="p1", included_sources=["bogus"]).validate()
    with pytest.raises(ValueError, match="top_k"):
        ContextPolicy(project_id="p1", top_k=0).validate()


def test_policy_round_trip_keeps_pin_and_exclude() -> None:
    policy = ContextPolicy(
        project_id="p1",
        target_node_id="n2",
        path_ids=["n1", "n2"],
        author_pins=["canon"],
        author_excludes=["outline"],
        scope=SCOPE_PROJECT_SEARCH,
        selected_branches=[["n1", "n9"]],
        scope_authorized_by="author",
    )
    restored = ContextPolicy.from_dict(policy.as_dict())
    assert restored is not None
    assert restored.author_pins == ["canon"]
    assert restored.author_excludes == ["outline"]
    assert restored.scope == SCOPE_PROJECT_SEARCH
    assert restored.all_path_ids() == ["n1", "n2", "n9"]
    assert restored.path_id == policy.path_id


def test_from_dict_ignores_malformed_payload() -> None:
    assert ContextPolicy.from_dict(None) is None
    assert ContextPolicy.from_dict({}) is None
    assert ContextPolicy.from_dict({"project_id": ""}) is None


def test_run_fixes_policy_and_reports_it(client, session_factory) -> None:
    """Run 创建时固定策略；越权 scope 直接拒绝，不留到装配期。"""
    project = client.post("/api/v1/projects", json={"title": "策略"}).json()
    node = client.post(
        f"/api/v1/projects/{project['id']}/nodes",
        json={
            "title": "第一章",
            "summary": "开端",
            "core": "人物进入现场",
            "content": "",
            "writing_mode": "ai",
        },
    ).json()
    conversation = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations",
        json={},
    ).json()

    bad = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations/{conversation['id']}/turns",
        json={"goal": "续写", "node_id": node["id"], "scope": "everything"},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "AGENT_POLICY_INVALID"

    # 跨分支范围是显式授权：接受，但必须把授权来源记进策略。
    cross = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations/{conversation['id']}/turns",
        json={"goal": "跨分支找线索", "node_id": node["id"], "scope": "project_search"},
    )
    assert cross.status_code == 202
    with session_factory() as session:
        from app.models import AgentRun

        cross_run = session.get(AgentRun, cross.json()["run_id"])
        cross_policy = json.loads(cross_run.write_scope_json)["context_policy"]
        assert cross_policy["scope"] == SCOPE_PROJECT_SEARCH
        assert cross_policy["scope_authorized_by"] == "author"

    ok = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations/{conversation['id']}/turns",
        json={
            "goal": "续写",
            "node_id": node["id"],
            "author_excludes": ["outline"],
        },
    )
    assert ok.status_code == 202

    with session_factory() as session:
        from app.models import AgentRun

        run = session.query(AgentRun).filter_by(id=ok.json()["run_id"]).one()
        scope = json.loads(run.write_scope_json or "{}")
        stored = scope["context_policy"]
        assert stored["scope"] == SCOPE_TARGET_PATH
        assert stored["author_excludes"] == ["outline"]
        assert stored["target_node_id"] == node["id"]
        assert stored["path_ids"] == [node["id"]]

def _measure_policy_prompt(
    session_factory,
    *,
    budget_chars: int = 100000,
    **policy_kwargs,
) -> dict:
    """装配一个两章项目下的策略上下文，量「清单」与「实际 prompt」两件事。

    2026-12-06 实测用：装配末尾的 `apply_policy` 只动清单，而真正发给
    模型的 user 是另一条路拼出来的（`build_user_for` → `fit_context_user`）。
    只看清单会得出「策略生效了」的错误结论，所以这里两边都量。

    返回 `{"before": ..., "after": ...}`：before 是装配刚结束的状态，
    after 是 `fit_context_user`（每次发送前必调）之后的状态。
    """
    from app.llm.context_pack import build_content_context, fit_context_user
    from app.models import Node, Project
    from app.path_service import compute_path_to_node

    marker = "序章正文标记"
    with session_factory() as session:
        project = Project(title="策略装配")
        session.add(project)
        session.flush()
        root = Node(
            project_id=project.id,
            title="序章",
            summary="开端",
            core="目标",
            content=f"{marker}。",
            writing_mode="human",
            status="selected",
            source="human",
        )
        session.add(root)
        session.flush()
        child = Node(
            project_id=project.id,
            parent_id=root.id,
            title="第一章",
            summary="承接",
            core="推进",
            content="第一章正文。",
            writing_mode="human",
            status="selected",
            source="human",
        )
        session.add(child)
        session.commit()
        path = compute_path_to_node(session, project, child)

        context = build_content_context(
            session=session,
            project=project,
            node=child,
            active_path=path,
            mode="generate",
            instruction="续写",
            budget_chars=budget_chars,
            policy=ContextPolicy(
                project_id=project.id,
                path_ids=[item.id for item in path],
                **policy_kwargs,
            ),
        )
        block = context.block("adjacent_chapters")
        assert block is not None
        before = {
            "dropped": block.dropped,
            "reason": block.reason,
            "chars": block.chars,
            "chapter_in_user": marker in context.user,
        }
        fitted = fit_context_user(context, "")
        after = {
            "dropped": block.dropped,
            "reason": block.reason,
            "chars": block.chars,
            "chapter_in_user": marker in fitted,
        }
    return {"before": before, "after": after}


def test_build_content_context_marks_excluded_block_in_manifest(
    client, session_factory
) -> None:
    """前端排除用的是块 id（如 adjacent_chapters），清单里必须真的标出来。

    这条覆盖「UI 传 id → 策略 → 装配」的整条链路；只测 apply_policy 会
    漏掉 id 与 source_id 不匹配的问题。

    注意这条只保证**清单**层面：2026-12-06 实测，被排除的章节正文仍会进到
    发给模型的 prompt 里，且发送前的 `fit_context_user` 会把这个块的
    dropped 标记覆盖回「已注入」。prompt 层的期望语义由下面三条 xfail
    测试守住（方案 §4 C1 是否要让 prompt 尊重策略，待用户决策）。
    """
    measured = _measure_policy_prompt(
        session_factory, author_excludes=["adjacent_chapters"]
    )
    assert measured["before"]["dropped"] is True
    assert measured["before"]["reason"] == REASON_AUTHOR_EXCLUDE
    assert measured["before"]["chars"] == 0


@pytest.mark.xfail(
    strict=True,
    reason="方案 §4 C1 待决策：作者排除目前只改清单，不改 prompt（2026-12-06 实测）",
)
def test_excluded_block_is_absent_from_prompt(
    client, session_factory
) -> None:
    """期望语义：被作者排除的章节不应出现在发给模型的 prompt 里。"""
    measured = _measure_policy_prompt(
        session_factory, author_excludes=["adjacent_chapters"]
    )
    # 清单层症状也要守住：排除标记不能被 fit 的预算重算翻回「已注入」。
    assert measured["before"]["dropped"] is True
    assert measured["after"]["dropped"] is True
    # prompt 层：被排除的章节正文不该出现在发给模型的 user 里。
    assert measured["before"]["chapter_in_user"] is False
    assert measured["after"]["chapter_in_user"] is False


@pytest.mark.xfail(
    strict=True,
    reason="方案 §4 C1 待决策：作者固定救不回被预算丢掉的块（2026-12-06 实测）",
)
def test_pinned_block_survives_budget_fit(
    client, session_factory
) -> None:
    """期望语义：作者固定的块，预算裁剪后仍应带着内容进 prompt。"""
    measured = _measure_policy_prompt(
        session_factory, budget_chars=1, author_pins=["adjacent_chapters"]
    )
    assert measured["before"]["dropped"] is False
    assert measured["before"]["chars"] > 0
    assert measured["after"]["dropped"] is False
    assert measured["after"]["chapter_in_user"] is True


@pytest.mark.xfail(
    strict=True,
    reason="方案 §4 C1 待决策：来源硬过滤目前只改清单，不改 prompt（2026-12-06 实测）",
)
def test_source_filter_blocks_are_absent_from_prompt(
    client, session_factory
) -> None:
    """期望语义：被策略排除的来源，正文/大纲/参考材料都不该进 prompt。"""
    measured = _measure_policy_prompt(
        session_factory, included_sources=["canon"]
    )
    assert measured["before"]["chapter_in_user"] is False
    assert measured["after"]["chapter_in_user"] is False


def _off_branch_context(client, session_factory):
    """建「范围内 / 范围外」两条分支，并按范围内节点固定一份 target_path 策略。

    返回 (session, project, run, path, outside_node_id)；调用方负责关 session。
    """
    from app.models import AgentRun, Node, Project
    from app.path_service import compute_path_to_node

    project = client.post("/api/v1/projects", json={"title": "越界读"}).json()

    def _node(title: str, parent_id: str | None, content: str) -> dict:
        response = client.post(
            f"/api/v1/projects/{project['id']}/nodes",
            json={
                "title": title,
                "summary": "摘要",
                "core": "核心",
                "content": content,
                "parent_id": parent_id,
                "writing_mode": "human",
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    root = _node("根", None, "根正文")
    inside = _node("范围内", root["id"], "范围内正文")
    outside = _node("范围外", root["id"], "范围外正文标记")
    conversation = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations", json={}
    ).json()
    turn = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations/{conversation['id']}/turns",
        json={"goal": "续写", "node_id": inside["id"], "scope": "target_path"},
    )
    assert turn.status_code == 202, turn.text
    run_id = turn.json()["run_id"]

    session = session_factory()
    run = session.get(AgentRun, run_id)
    project_row = session.get(Project, project["id"])
    inside_row = session.get(Node, inside["id"])
    assert run is not None and project_row is not None and inside_row is not None
    path = compute_path_to_node(session, project_row, inside_row)
    return session, project_row, run, path, outside["id"], inside["id"]


def test_read_source_warns_when_node_outside_policy_path(
    client, session_factory
) -> None:
    """R8（用户选 A）：越界读允许，但必须在 warnings 里看得见。

    与 `search_story` 同口径：越界是模型的主动行为，硬拦会打断「去别的
    分支找线索」这类合理动作；但审计必须能查出这次读越了界——2026-12-06
    实测时这里返回正文且 warnings 为空，与 search_story 口径不一致。
    """
    from app.agent.tools import ReadArgs, ToolContext, read_source

    session, project_row, run, path, outside_id, _ = _off_branch_context(
        client, session_factory
    )
    try:
        result = read_source(
            ReadArgs(node_id=outside_id),
            ToolContext(session=session, project=project_row, run=run, path=path),
        )
        # 允许读：内容照常返回。
        assert result["status"] == "success"
        assert "范围外正文标记" in result["data"]["content"]
        # 但必须留痕，且结构与 search_story 一致（warnings 里能看到越界）。
        assert result["warnings"], result["warnings"]
        assert "路径之外" in result["warnings"][0]
        assert result["data"]["cross_scope"] is True
    finally:
        session.close()


def test_read_source_silent_inside_policy_path(client, session_factory) -> None:
    """路径内的读不能出现越界告警：否则告警会变成噪音，等于没告警。"""
    from app.agent.tools import ReadArgs, ToolContext, read_source

    session, project_row, run, path, _, inside_id = _off_branch_context(
        client, session_factory
    )
    try:
        result = read_source(
            ReadArgs(node_id=inside_id),
            ToolContext(session=session, project=project_row, run=run, path=path),
        )
        assert result["status"] == "success"
        assert result["warnings"] == []
        assert result["data"]["cross_scope"] is False
    finally:
        session.close()


def test_story_state_and_snapshot_warn_outside_path(
    client, session_factory
) -> None:
    """两个只读工具同口径：越界也要留痕，不能只有 read_source 记。"""
    from app.agent.tools import (
        SnapshotArgs,
        StateArgs,
        ToolContext,
        get_project_snapshot,
        get_story_state,
    )

    session, project_row, run, path, outside_id, _ = _off_branch_context(
        client, session_factory
    )
    try:
        context = ToolContext(
            session=session, project=project_row, run=run, path=path
        )
        state = get_story_state(StateArgs(node_id=outside_id), context)
        assert state["warnings"], state["warnings"]
        assert state["data"]["cross_scope"] is True

        snapshot = get_project_snapshot(SnapshotArgs(node_id=outside_id), context)
        assert snapshot["warnings"], snapshot["warnings"]
    finally:
        session.close()


def test_policy_records_in_snapshot(client, session_factory) -> None:
    """快照的 policy_json 必须能看出作者排除了什么（方案 C1 验收）。"""
    project = client.post("/api/v1/projects", json={"title": "快照策略"}).json()
    node = client.post(
        f"/api/v1/projects/{project['id']}/nodes",
        json={
            "title": "第一章",
            "summary": "开端",
            "core": "目标",
            "content": "已有正文。",
            "writing_mode": "ai",
        },
    ).json()
    conversation = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations", json={}
    ).json()
    turn = client.post(
        f"/api/v1/projects/{project['id']}/agent/conversations/{conversation['id']}/turns",
        json={
            "goal": "续写",
            "node_id": node["id"],
            "author_excludes": ["adjacent_chapters"],
        },
    )
    assert turn.status_code == 202
    run_id = turn.json()["run_id"]
    response = client.get(
        f"/api/v1/projects/{project['id']}/agent/runs/{run_id}/context"
    )
    assert response.status_code == 200
    payload = response.json()
    # 列表端点返回 items；取最新一条。
    assert payload["items"], "应至少落一条上下文快照"
    policy = payload["items"][0]["policy"]
    assert policy["author_excludes"] == ["adjacent_chapters"]
    assert policy["context_policy"]["author_excludes"] == ["adjacent_chapters"]
