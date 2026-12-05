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

def test_build_content_context_excludes_block_by_id(
    client, session_factory
) -> None:
    """前端排除用的是块 id（如 adjacent_chapters），必须真的生效。

    这条覆盖「UI 传 id → 策略 → 装配」的整条链路；只测 apply_policy 会
    漏掉 id 与 source_id 不匹配的问题。
    """
    from app.llm.context_pack import build_content_context
    from app.models import Node, NodeRevision, Project
    from app.path_service import compute_path_to_node

    with session_factory() as session:
        project = Project(title="装配排除")
        session.add(project)
        session.flush()
        root = Node(
            project_id=project.id,
            title="序章",
            summary="开端",
            core="目标",
            content="序章正文。",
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
            policy=ContextPolicy(
                project_id=project.id,
                path_ids=[item.id for item in path],
                author_excludes=["adjacent_chapters"],
            ),
        )
        excluded = context.block("adjacent_chapters")
        assert excluded is not None
        assert excluded.dropped
        assert excluded.reason == REASON_AUTHOR_EXCLUDE
        # 排除后正文不再进入 prompt，但块仍留在清单里供审计。
        assert "第一章正文" not in context.user or excluded.text == ""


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
