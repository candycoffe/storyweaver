"""§3.9 收尾：待确认提案能在节点详情里看到（列表 + 过期判定）。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def _project(client: TestClient, title: str = "提案列表") -> str:
    response = client.post("/api/v1/projects", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(
    client: TestClient,
    project_id: str,
    title: str = "第一章",
    parent_id: str | None = None,
) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={
            "title": title,
            "summary": "摘要",
            "core": "核心",
            "content": "雨从钟楼落下。",
            "parent_id": parent_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _run(client: TestClient, project_id: str, node_id: str) -> str:
    conversation = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations",
        json={"title": "提案对话"},
    )
    assert conversation.status_code == 201, conversation.text
    turn = client.post(
        f"/api/v1/projects/{project_id}/agent/conversations/"
        f"{conversation.json()['id']}/turns",
        json={"goal": "续写第一章", "node_id": node_id},
    )
    assert turn.status_code == 202, turn.text
    return turn.json()["run_id"]


def _list(client: TestClient, project_id: str, **params):
    return client.get(f"/api/v1/projects/{project_id}/agent/proposals", params=params)


def test_lists_pending_proposal_for_node(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    run_id = _run(client, project_id, node_id)

    response = _list(client, project_id, node_id=node_id)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    proposal = items[0]
    assert proposal["status"] == "proposed"
    assert proposal["run_id"] == run_id
    assert proposal["target_id"] == node_id
    assert proposal["payload"]["content"]
    # 刚生成、作品没变：依据仍有效。
    assert proposal["stale"] is False


def test_proposal_goes_stale_after_content_change(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    _run(client, project_id, node_id)

    patched = client.patch(
        f"/api/v1/nodes/{node_id}", json={"content": "作者改过的正文。"}
    )
    assert patched.status_code == 200, patched.text

    items = _list(client, project_id, node_id=node_id).json()["items"]
    assert len(items) == 1
    # 列表必须和应用同口径：正文改过之后，这份提案不能再被当成有效。
    assert items[0]["stale"] is True


def test_list_filters_by_node_and_status(client: TestClient) -> None:
    project_id = _project(client)
    first = _node(client, project_id, "第一章")
    second = _node(client, project_id, "第二章", parent_id=first)
    _run(client, project_id, first)

    assert len(_list(client, project_id, node_id=first).json()["items"]) == 1
    assert _list(client, project_id, node_id=second).json()["items"] == []
    assert _list(client, project_id, status="applied").json()["items"] == []
    assert len(_list(client, project_id, status="all").json()["items"]) == 1


def test_list_unknown_project_returns_404(client: TestClient) -> None:
    response = _list(client, "not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"
