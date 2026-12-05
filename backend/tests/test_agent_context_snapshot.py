"""C1：Agent 上下文快照的落库、读取与过期判定。"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from app.agent.context import (
    context_fingerprint,
    decode_manifest,
    encode_manifest,
    fingerprint_from_manifest,
)
from app.agent.runtime import ALLOWED_TOOL_NAMES, run_agent
from app.agent.tools import build_registry
from app.models import (
    AgentContextSnapshot,
    AgentDraft,
    AgentRun,
    Node,
    Project,
)
from app.path_service import compute_path_to_node


def _create_project(client: TestClient) -> str:
    response = client.post("/api/v1/projects", json={"title": "上下文快照"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_node(
    client: TestClient, project_id: str, title: str, content: str = ""
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={
            "title": title,
            "summary": f"{title}摘要",
            "core": f"{title}核心",
            "content": content,
            "writing_mode": "ai",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_conversation(client: TestClient, project_id: str) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations",
        json={"title": "快照测试"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_run(
    client: TestClient, session_factory, project_id: str, node_id: str
) -> str:
    conversation_id = _create_conversation(client, project_id)
    with session_factory() as session:
        run = AgentRun(
            conversation_id=conversation_id,
            project_id=project_id,
            user_goal="续写第一章",
            target_node_id=node_id,
            status="queued",
            authorized_tools_json=json.dumps(list(ALLOWED_TOOL_NAMES)),
            write_scope_json=json.dumps({"draft": True, "proposal": "node_content"}),
            prompt_version="v1",
            prompt_hash="0" * 64,
            model="test",
        )
        session.add(run)
        session.commit()
        return run.id


def _scripted(decisions: list[dict[str, Any]]):
    from app.agent.base import ScriptedAgentProvider

    return ScriptedAgentProvider(decisions)


def _run_generate(client: TestClient, session_factory, project_id: str, node_id: str) -> str:
    """跑一次「只生成草稿」的运行，返回 run_id。"""
    run_id = _make_run(client, session_factory, project_id, node_id)
    provider = _scripted(
        [
            {"kind": "tool", "tool_name": "generate_content_draft", "arguments": {}},
            {"kind": "final", "message": "草稿已生成。"},
        ]
    )
    with session_factory() as session:
        run_agent(
            session,
            run_id,
            provider_override=provider,
            tool_registry=build_registry(),
        )
    return run_id


def test_generate_draft_writes_one_context_snapshot(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "第一章", "旧正文。")
    run_id = _run_generate(client, session_factory, project_id, node["id"])

    with session_factory() as session:
        drafts = session.query(AgentDraft).filter_by(run_id=run_id).all()
        snapshots = session.query(AgentContextSnapshot).filter_by(run_id=run_id).all()
        assert len(drafts) == 1
        assert len(snapshots) == 1
        snapshot = snapshots[0]
        assert snapshot.project_id == project_id
        assert snapshot.node_id == node["id"]
        assert snapshot.trigger == "generate_content_draft"
        # 快照与草稿必须是同一份清单，不能各写一套。
        assert snapshot.manifest_json == drafts[0].manifest_json
        assert snapshot.context_fingerprint == fingerprint_from_manifest(
            drafts[0].manifest_json
        )
        manifest = json.loads(snapshot.manifest_json)
        assert manifest["version"] == "v2"
        assert isinstance(manifest["blocks"], list)
        assert snapshot.policy_json

    listed = client.get(
        f"/api/v1/projects/{project_id}/agent/runs/{run_id}/context"
    )
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["context_fingerprint"] == snapshot.context_fingerprint
    assert item["stale"] is False
    assert item["version"] == "v2"
    assert item["totals"]["blocks"] == len(item["blocks"])

    detail = client.get(f"/api/v1/projects/{project_id}/agent/context/{item['id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["id"] == item["id"]


def test_context_blocks_carry_reason_and_source_fields(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "第一章", "旧正文。")
    run_id = _run_generate(client, session_factory, project_id, node["id"])

    body = client.get(
        f"/api/v1/projects/{project_id}/agent/runs/{run_id}/context"
    ).json()
    blocks = {block["id"]: block for block in body["items"][0]["blocks"]}
    assert "current_node" in blocks

    target = blocks["current_node"]
    assert target["kind"] == "target"
    assert target["source_type"] == "node"
    assert target["source_id"] == node["id"]
    assert target["reason"] == "included"
    assert target["included"] is True
    assert target["path_id"]
    assert target["estimated_tokens"] > 0
    assert len(target["content_hash"]) == 64
    # 当前节点块的内容是「标题｜摘要｜核心」，不是正文。
    assert target["chars"] == len(f"【当前节点】第一章｜第一章摘要｜第一章核心")

    # 空来源必须写明 empty_source，而不是留一个看似正常的空块。
    if "generation_settings" in blocks:
        settings = blocks["generation_settings"]
        if settings["chars"] == 0:
            assert settings["reason"] == "empty_source"


def test_context_snapshot_goes_stale_after_canon_changes(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "第一章", "旧正文。")
    run_id = _run_generate(client, session_factory, project_id, node["id"])
    snapshot_id = client.get(
        f"/api/v1/projects/{project_id}/agent/runs/{run_id}/context"
    ).json()["items"][0]["id"]

    before = client.get(
        f"/api/v1/projects/{project_id}/agent/context/{snapshot_id}"
    ).json()
    assert before["stale"] is False

    patched = client.patch(
        f"/api/v1/nodes/{node['id']}", json={"content": "作者改过的正文。"}
    )
    assert patched.status_code == 200, patched.text

    after = client.get(
        f"/api/v1/projects/{project_id}/agent/context/{snapshot_id}"
    ).json()
    assert after["stale"] is True
    # 快照内容本身不可变：过期的只是判定，不是数据。
    assert after["blocks"] == before["blocks"]


def test_context_snapshot_unknown_id_and_wrong_project(
    client: TestClient, session_factory
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, "第一章", "旧正文。")
    run_id = _run_generate(client, session_factory, project_id, node["id"])

    missing = client.get(f"/api/v1/projects/{project_id}/agent/context/not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "AGENT_CONTEXT_NOT_FOUND"

    other = client.post("/api/v1/projects", json={"title": "另一个项目"}).json()
    cross = client.get(
        f"/api/v1/projects/{other['id']}/agent/runs/{run_id}/context"
    )
    assert cross.status_code == 404
    assert cross.json()["error"]["code"] == "AGENT_RUN_NOT_FOUND"


def test_snapshot_fingerprint_matches_proposal_check(
    client: TestClient, session_factory
) -> None:
    """快照与提案必须用同一个指纹，否则会出现一边过期一边有效。"""
    project_id = _create_project(client)
    node = _create_node(client, project_id, "第一章", "旧正文。")
    run_id = _run_generate(client, session_factory, project_id, node["id"])

    with session_factory() as session:
        snapshot = session.query(AgentContextSnapshot).filter_by(run_id=run_id).one()
        target = session.get(Node, node["id"])
        real_project = session.get(Project, project_id)
        assert target is not None and real_project is not None
        path = compute_path_to_node(session, real_project, target)
        current = context_fingerprint(session, real_project, target, path)
        assert current == snapshot.context_fingerprint


def test_legacy_manifest_still_decodes() -> None:
    """旧草稿只存了块数组或旧对象形态，读取路径不能因此崩掉。"""
    assert fingerprint_from_manifest(None) is None
    assert fingerprint_from_manifest("not json") is None
    assert fingerprint_from_manifest("[]") is None
    # 旧格式：对象 + 块数组，指纹仍可取。
    legacy = json.dumps(
        {"blocks": [{"id": "a"}], "context_fingerprint": "f" * 64},
        ensure_ascii=False,
    )
    assert fingerprint_from_manifest(legacy) == "f" * 64
    # 旧格式：纯块数组，没有指纹。
    assert fingerprint_from_manifest(json.dumps([{"id": "a"}])) is None

    upgraded = decode_manifest(json.dumps([{"id": "a"}]))
    assert upgraded is not None
    assert upgraded["version"] == "legacy"
    assert upgraded["blocks"] == [{"id": "a"}]


def test_new_manifest_round_trip() -> None:
    encoded = encode_manifest(
        [
            {
                "id": "current_node",
                "priority": 0,
                "label": "当前节点",
                "chars": 10,
                "source": "nodes",
                "included": True,
                "dropped": False,
                "estimated_tokens": 15,
            },
            {
                "id": "adjacent_chapters",
                "priority": 2,
                "label": "前 3 章全文",
                "chars": 0,
                "source": "nodes",
                "included": False,
                "dropped": True,
                "estimated_tokens": 0,
            },
        ],
        "a" * 64,
        policy={"mode": "generate", "removable_budget": 20000},
    )
    decoded = decode_manifest(encoded)
    assert decoded is not None
    assert decoded["version"] == "v2"
    assert decoded["context_fingerprint"] == "a" * 64
    assert decoded["policy"]["removable_budget"] == 20000
    assert decoded["totals"] == {
        "blocks": 2,
        "included": 1,
        "dropped": 1,
        "chars": 10,
        "estimated_tokens": 15,
    }
    assert fingerprint_from_manifest(encoded) == "a" * 64