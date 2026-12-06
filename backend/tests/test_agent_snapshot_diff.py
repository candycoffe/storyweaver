"""C3：上下文快照对比（方案 §4.7）——块级新增 / 删除 / 变化与配对规则。"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from app.llm.context_manifest import (
    REASON_AUTHOR_EXCLUDE,
    REASON_BUDGET,
    ContextBlock,
    encode_manifest,
)
from app.models import AgentContextSnapshot, AgentRun, Node, Project


def _project(client: TestClient, title: str = "快照对比") -> str:
    response = client.post("/api/v1/projects", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(client: TestClient, project_id: str, title: str = "第一章") -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={
            "title": title,
            "summary": "摘要",
            "core": "核心",
            "content": "正文。",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _run(
    client: TestClient,
    session_factory,
    project_id: str,
    node_id: str | None,
) -> str:
    conversation = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations",
        json={"title": "对比测试"},
    )
    assert conversation.status_code == 201, conversation.text
    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation.json()["id"],
            project_id=project_id,
            user_goal="续写第一章",
            target_node_id=node_id,
            status="completed",
            prompt_version="v2",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.commit()
        return run.id


def _block(
    block_id: str,
    text: str,
    *,
    dropped: bool = False,
    reason: str = "included",
    label: str | None = None,
) -> ContextBlock:
    block = ContextBlock(
        id=block_id,
        priority=1,
        label=label or block_id,
        text=text,
        source="node",
        source_type="node",
        source_id=block_id,
    )
    if dropped:
        block.mark_dropped(reason)
        block.text = ""
    return block


def _snapshot(
    session_factory,
    run_id: str,
    project_id: str,
    blocks: list[ContextBlock],
    *,
    fingerprint: str = "fp-1",
    node_id: str | None = None,
    legacy: bool = False,
    created_at: str | None = None,
    excerpts: dict[str, str] | None = None,
) -> str:
    with session_factory() as session:
        run = session.get(AgentRun, run_id)
        assert run is not None
        if legacy:
            # 真正老清单是纯块数组、没有统一契约的 content_hash；
            # as_dict() 现在会带上，所以这里显式去掉，才叫「旧格式」。
            raw = [block.as_dict() for block in blocks]
            for item in raw:
                item.pop("content_hash", None)
            manifest_json = json.dumps(raw, ensure_ascii=False)
        else:
            manifest_json = encode_manifest(blocks, fingerprint)
        row = AgentContextSnapshot(
            run_id=run_id,
            project_id=project_id,
            node_id=node_id,
            context_fingerprint=fingerprint,
            manifest_json=manifest_json,
            policy_json="{}",
            trigger="test",
        )
        if created_at:
            # 显式写死时间：这条测的就是「同一秒内也分得出先后」。
            row.created_at = created_at
        if excerpts:
            row.excerpt_json = json.dumps(excerpts, ensure_ascii=False)
        session.add(row)
        session.commit()
        return row.id


def _diff(client: TestClient, project_id: str, run_id: str, **params: Any):
    return client.get(
        f"/api/v1/projects/{project_id}/agent/runs/{run_id}/snapshots/diff",
        params=params,
    )


def test_diff_reports_added_removed_changed_unchanged(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)

    _snapshot(
        session_factory,
        run_id,
        project_id,
        [
            _block("current_node", "旧标题｜旧摘要"),
            _block("adjacent_chapters", "第一章正文"),
            _block("outline", "旧大纲", dropped=True, reason=REASON_BUDGET),
        ],
        fingerprint="fp-1",
    )
    _snapshot(
        session_factory,
        run_id,
        project_id,
        [
            _block("current_node", "新标题｜新摘要"),
            _block("outline", "旧大纲", dropped=True, reason=REASON_BUDGET),
            _block("retrieval", "检索命中"),
        ],
        fingerprint="fp-2",
    )

    response = _diff(client, project_id, run_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scope"] == "same_run"
    assert body["fingerprint_changed"] is True
    assert body["base"]["context_fingerprint"] == "fp-1"
    assert body["target"]["context_fingerprint"] == "fp-2"

    blocks = {item["id"]: item for item in body["blocks"]}
    assert blocks["current_node"]["status"] == "changed"
    assert "content" in blocks["current_node"]["changed_fields"]
    assert blocks["adjacent_chapters"]["status"] == "removed"
    assert blocks["retrieval"]["status"] == "added"
    assert blocks["outline"]["status"] == "unchanged"
    assert body["totals"] == {
        "added": 1,
        "removed": 1,
        "changed": 1,
        "unchanged": 1,
        "unknown": 0,
    }
    # 删除的块也要给出它当时的状态，否则作者不知道丢的是哪一版。
    assert blocks["adjacent_chapters"]["base"]["chars"] == len("第一章正文")
    assert blocks["adjacent_chapters"]["target"] is None


def test_diff_reason_only_change_counts_as_changed(
    client: TestClient, session_factory
) -> None:
    """被作者排除和被预算丢弃的文字都是空，hash 完全一样；必须靠 reason 判出来。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)

    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("adjacent_chapters", "", dropped=True, reason=REASON_BUDGET)],
        fingerprint="fp-1",
    )
    _snapshot(
        session_factory,
        run_id,
        project_id,
        [
            _block(
                "adjacent_chapters", "", dropped=True, reason=REASON_AUTHOR_EXCLUDE
            )
        ],
        fingerprint="fp-1",
    )

    body = _diff(client, project_id, run_id).json()
    block = body["blocks"][0]
    assert block["status"] == "changed"
    assert set(block["changed_fields"]) == {"reason"}
    assert block["base"]["content_hash"] == block["target"]["content_hash"]
    assert body["fingerprint_changed"] is False
    assert body["totals"]["changed"] == 1


def test_context_list_orders_same_second_snapshots_by_insertion(
    client: TestClient, session_factory
) -> None:
    """同一秒里的两次快照：列表与对比必须用同一个「先后」。

    created_at 只到秒，按 uuid 主键排会和插入顺序相反；那样上下文检查里
    编号 #2 的快照其实比 #1 更早，而对比区说「上一次 → 这一次」会换边。
    """
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)
    same_second = "2026-12-06T00:00:00Z"
    first = _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "第一次")],
        created_at=same_second,
    )
    second = _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "第二次")],
        created_at=same_second,
    )

    listed = client.get(
        f"/api/v1/projects/{project_id}/agent/runs/{run_id}/context"
    ).json()
    assert [item["id"] for item in listed["items"]] == [second, first]

    diff = _diff(client, project_id, run_id).json()
    assert diff["base"]["id"] == first
    assert diff["target"]["id"] == second


def test_diff_mixed_formats_reports_unknown_not_changed(
    client: TestClient, session_factory
) -> None:
    """旧清单没有 hash、新清单有：同文本也必须判成 unknown。

    早先的实现拿「摘录副本的 hash」去顶替正文 hash，而摘录是被 8 KiB 截过的
    副本——长块的摘录 hash 永远不等于正文 hash，于是同文本被判成「变了」。
    """
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)
    text = "同一段正文。"

    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", text)],
        legacy=True,
        excerpts={"current_node": text[:2]},
    )
    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", text)],
    )

    body = _diff(client, project_id, run_id).json()
    block = body["blocks"][0]
    assert body["legacy"] is True
    assert block["hash_available"] is False
    assert block["status"] == "unknown"
    assert block["changed_fields"] == []


def test_diff_needs_two_snapshots(client: TestClient, session_factory) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)

    empty = _diff(client, project_id, run_id)
    assert empty.status_code == 409
    assert empty.json()["error"]["code"] == "AGENT_SNAPSHOT_DIFF_NEEDS_TWO"

    _snapshot(
        session_factory, run_id, project_id, [_block("current_node", "只有一份")]
    )
    single = _diff(client, project_id, run_id)
    assert single.status_code == 409
    assert single.json()["error"]["code"] == "AGENT_SNAPSHOT_DIFF_NEEDS_TWO"


def test_diff_falls_back_to_previous_run_snapshot(
    client: TestClient, session_factory
) -> None:
    """本轮只有一份时，和上一轮比——这才是作者问「这次和上次差在哪」的意思。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    first_run = _run(client, session_factory, project_id, node_id)
    _snapshot(
        session_factory,
        first_run,
        project_id,
        [_block("current_node", "第一轮的上下文")],
        fingerprint="fp-1",
        node_id=node_id,
    )
    second_run = _run(client, session_factory, project_id, node_id)
    _snapshot(
        session_factory,
        second_run,
        project_id,
        [_block("current_node", "第二轮的上下文")],
        fingerprint="fp-2",
        node_id=node_id,
    )

    body = _diff(client, project_id, second_run).json()
    assert body["scope"] == "cross_run"
    assert body["base"]["run_id"] == first_run
    assert body["target"]["run_id"] == second_run
    assert body["blocks"][0]["status"] == "changed"


def test_diff_against_explicit_snapshot(client: TestClient, session_factory) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)
    first = _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "一")],
        fingerprint="fp-1",
    )
    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "二")],
        fingerprint="fp-2",
    )
    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "三")],
        fingerprint="fp-3",
    )

    body = _diff(client, project_id, run_id, against=first).json()
    assert body["scope"] == "explicit"
    assert body["base"]["id"] == first
    assert body["blocks"][0]["status"] == "changed"


def test_diff_rejects_unknown_and_self_snapshot(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)
    snapshot_id = _snapshot(
        session_factory, run_id, project_id, [_block("current_node", "一")]
    )

    missing = _diff(client, project_id, run_id, against="nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "AGENT_CONTEXT_NOT_FOUND"

    same = _diff(client, project_id, run_id, against=snapshot_id)
    assert same.status_code == 422
    assert same.json()["error"]["code"] == "AGENT_SNAPSHOT_DIFF_SAME"


def test_diff_refuses_snapshot_from_other_project(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)
    _snapshot(session_factory, run_id, project_id, [_block("current_node", "一")])

    other_project = _project(client, "别的项目")
    other_node = _node(client, other_project)
    other_run = _run(client, session_factory, other_project, other_node)
    foreign = _snapshot(
        session_factory,
        other_run,
        other_project,
        [_block("current_node", "别的项目的上下文")],
    )

    response = _diff(client, project_id, run_id, against=foreign)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "AGENT_CONTEXT_NOT_FOUND"


def test_diff_flags_legacy_manifest_without_hash(
    client: TestClient, session_factory
) -> None:
    """旧清单没有 content_hash：字数一样也不能说「没变」。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)

    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "旧正文")],
        legacy=True,
    )
    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "新正文")],
        legacy=True,
    )

    body = _diff(client, project_id, run_id).json()
    assert body["legacy"] is True
    block = body["blocks"][0]
    assert block["hash_available"] is False
    # 字数一样、又没有 hash：判不出来就写 unknown，不能写 unchanged。
    assert block["status"] == "unknown"
    assert body["totals"]["unknown"] == 1
    assert any("旧格式" in note for note in body["notes"])


def test_diff_legacy_manifest_uses_length_as_fallback(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, session_factory, project_id, node_id)

    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "短")],
        legacy=True,
    )
    _snapshot(
        session_factory,
        run_id,
        project_id,
        [_block("current_node", "明显更长的正文")],
        legacy=True,
    )

    block = _diff(client, project_id, run_id).json()["blocks"][0]
    assert block["hash_available"] is False
    assert block["status"] == "changed"
    assert block["changed_fields"] == ["chars"]
