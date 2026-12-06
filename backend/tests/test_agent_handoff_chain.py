"""C3：新 Run 显式引用交接单。

交接在创建 Run 时固定进 write_scope_json，再由草稿工具带进装配；这里验
的就是「它真的进了 prompt 清单」，以及来源失效时如实标注。
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AgentDraft, AgentRun

URL = "/api/v1/projects"


def _project(client: TestClient) -> str:
    response = client.post(URL, json={"title": "交接链"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(client: TestClient, project_id: str, content: str = "雨从钟楼落下。" * 40) -> str:
    response = client.post(
        f"{URL}/{project_id}/nodes",
        json={
            "title": "第一章",
            "summary": "开端",
            "core": "推进",
            "content": content,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _conversation(client: TestClient, project_id: str) -> str:
    response = client.post(
        f"{URL}/{project_id}/agent/conversations", json={"title": "交接对话"}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _turn(client: TestClient, project_id: str, conversation_id: str, **extra):
    body = {"goal": "续写第一章", **extra}
    return client.post(
        f"{URL}/{project_id}/agent/conversations/{conversation_id}/turns",
        json=body,
    )


def _save_handoff(client: TestClient, project_id: str, run_id: str) -> None:
    draft = client.post(
        f"{URL}/{project_id}/agent/runs/{run_id}:handoff",
        json={"use_model": False},
    )
    assert draft.status_code == 200, draft.text
    payload = draft.json()
    saved = client.put(
        f"{URL}/{project_id}/agent/runs/{run_id}/handoff",
        json={
            "goal": "上一轮目标：把第一章改成倒叙",
            "confirmed": ["读过第一章", "生成过一版草稿"],
            "open": ["倒叙开头要不要保留铜铃"],
            "rejected": ["推翻整章重写"],
            "next_steps": ["先确认开头方式"],
            "notes": payload["notes"],
            "generator": payload["generator"],
            "fallback_reason": payload["fallback_reason"],
            "created_at": payload["created_at"],
        },
    )
    assert saved.status_code == 200, saved.text


def _draft_manifest(session_factory, run_id: str) -> dict:
    with session_factory() as session:
        draft = session.scalars(
            select(AgentDraft).where(AgentDraft.run_id == run_id)
        ).first()
        assert draft is not None
        return json.loads(draft.manifest_json)


def test_turn_injects_handoff_block(client: TestClient, session_factory) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    first_conversation = _conversation(client, project_id)
    first = _turn(client, project_id, first_conversation, node_id=node_id)
    assert first.status_code == 202, first.text
    first_run = first.json()["run_id"]
    _save_handoff(client, project_id, first_run)

    second = _turn(
        client,
        project_id,
        _conversation(client, project_id),
        node_id=node_id,
        handoff_run_id=first_run,
    )
    assert second.status_code == 202, second.text
    manifest = _draft_manifest(session_factory, second.json()["run_id"])

    blocks = {block["id"]: block for block in manifest["blocks"]}
    assert "conversation_handoff" in blocks
    handoff = blocks["conversation_handoff"]
    assert handoff["included"] is True
    assert handoff["kind"] == "handoff"
    # 清单只存 hash 与字数，不存正文（方案 §4.6 的摘录上限）；
    # 内容本身在 write_scope 里固定着，下面一起核。
    assert handoff["chars"] > 0
    assert handoff["content_hash"]
    # 交接不占可删预算（P1），预算裁剪不会把它丢掉。
    assert handoff["priority"] == 1

    with session_factory() as session:
        run = session.get(AgentRun, second.json()["run_id"])
        assert run is not None
        scope = json.loads(run.write_scope_json or "{}")
        assert scope["handoff"]["run_id"] == first_run
        assert "上一轮目标：把第一章改成倒叙" in scope["handoff"]["text"]


def test_stale_handoff_is_annotated(client: TestClient, session_factory) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    first = _turn(client, project_id, _conversation(client, project_id), node_id=node_id)
    first_run = first.json()["run_id"]
    _save_handoff(client, project_id, first_run)

    patched = client.patch(
        f"/api/v1/nodes/{node_id}", json={"content": "作者改过的正文。" * 40}
    )
    assert patched.status_code == 200, patched.text

    second = _turn(
        client,
        project_id,
        _conversation(client, project_id),
        node_id=node_id,
        handoff_run_id=first_run,
    )
    assert second.status_code == 202, second.text
    with session_factory() as session:
        run = session.get(AgentRun, second.json()["run_id"])
        assert run is not None
        scope = json.loads(run.write_scope_json or "{}")
        assert "可能对不上" in scope["handoff"]["text"]
        assert scope["handoff"]["stale"] is True


def test_handoff_can_be_excluded_by_policy(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    first = _turn(client, project_id, _conversation(client, project_id), node_id=node_id)
    first_run = first.json()["run_id"]
    _save_handoff(client, project_id, first_run)

    second = _turn(
        client,
        project_id,
        _conversation(client, project_id),
        node_id=node_id,
        handoff_run_id=first_run,
        author_excludes=["conversation_handoff"],
    )
    assert second.status_code == 202, second.text
    manifest = _draft_manifest(session_factory, second.json()["run_id"])
    blocks = {block["id"]: block for block in manifest["blocks"]}
    assert blocks["conversation_handoff"]["included"] is False
    assert blocks["conversation_handoff"]["chars"] == 0
    assert blocks["conversation_handoff"]["reason"] == "excluded_by_author"


def test_turn_rejects_bad_handoff(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    conversation_id = _conversation(client, project_id)

    missing = _turn(
        client,
        project_id,
        conversation_id,
        node_id=node_id,
        handoff_run_id="not-exist",
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "AGENT_HANDOFF_NOT_FOUND"

    # 没有任何交接被保存过的 Run 不能当交接用。
    first = _turn(client, project_id, conversation_id, node_id=node_id)
    unsaved = _turn(
        client,
        project_id,
        _conversation(client, project_id),
        node_id=node_id,
        handoff_run_id=first.json()["run_id"],
    )
    assert unsaved.status_code == 422
    assert unsaved.json()["error"]["code"] == "AGENT_HANDOFF_EMPTY"


def test_handoffs_endpoint_lists_saved(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    first = _turn(client, project_id, _conversation(client, project_id), node_id=node_id)
    first_run = first.json()["run_id"]

    empty = client.get(f"{URL}/{project_id}/agent/handoffs")
    assert empty.status_code == 200
    assert empty.json()["items"] == []

    _save_handoff(client, project_id, first_run)
    listed = client.get(f"{URL}/{project_id}/agent/handoffs")
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["run_id"] == first_run
    assert items[0]["saved_at"]
    assert items[0]["goal"] == "上一轮目标：把第一章改成倒叙"
    assert items[0]["stale"] is False
