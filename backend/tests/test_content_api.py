"""W2：正文 AI 起草/润色与 node_revisions。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _create_project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "正文测试项目"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_node(client: TestClient, project_id: str, **payload: Any) -> dict[str, Any]:
    body = {
        "title": "01 开场",
        "summary": "开场事件",
        "core": "建立世界",
        "parent_id": None,
        "writing_mode": "ai",
    }
    body.update(payload)
    response = client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _generate(client: TestClient, node_id: str, **payload: Any):
    return client.post(f"{NODES_URL}/{node_id}/content:generate", json=payload)


def _polish(client: TestClient, node_id: str, **payload: Any):
    return client.post(f"{NODES_URL}/{node_id}/content:polish", json=payload)


def test_generate_content_saves_and_records_later_revision(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    response = _generate(client, node["id"], instruction="更克制")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].startswith("【假模型】")
    assert body["node"]["content"] == body["content"]
    assert body["meta"]["model"]

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert revisions == []

    patched = client.patch(
        f"{NODES_URL}/{node['id']}", json={"content": "人工改过的正文"}
    )
    assert patched.status_code == 200, patched.text
    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1
    assert revisions[0]["content"] == body["content"]


def test_generate_preview_returns_text_without_saving(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文：雨还在下。")

    response = _generate(
        client,
        node["id"],
        instruction="更克制",
        writing_mode="polish",
        preview=True,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].startswith("【假模型】")
    assert body["content"] != "旧正文：雨还在下。"
    assert body["node"]["content"] == "旧正文：雨还在下。"
    assert body["node"]["writing_mode"] == "ai"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["content"] == "旧正文：雨还在下。"
    assert saved["writing_mode"] == "ai"

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert revisions == []


def test_polish_preview_does_not_save_or_record_revision(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文：雨还在下。")

    response = _polish(client, node["id"], instruction="更冷", preview=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["content"].startswith("【假模型】")
    assert body["node"]["content"] == "旧正文：雨还在下。"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["content"] == "旧正文：雨还在下。"

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert revisions == []


def test_polish_requires_existing_content(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id)

    response = _polish(client, node["id"])
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CONTENT_REQUIRED"


def test_human_mode_rejects_ai_generation(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, writing_mode="human")

    for response in (
        _generate(client, node["id"]),
        _polish(client, node["id"]),
    ):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "NODE_HUMAN_MODE"


def test_polish_saves_previous_content_as_revision(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文：雨还在下。")

    response = _polish(client, node["id"], instruction="更冷")
    assert response.status_code == 200, response.text
    assert response.json()["content"].startswith("【假模型】")

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 1
    assert revisions[0]["content"] == "旧正文：雨还在下。"


def test_revisions_are_trimmed_to_ten(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="v0")
    for index in range(1, 13):
        response = client.patch(
            f"{NODES_URL}/{node['id']}", json={"content": f"v{index}"}
        )
        assert response.status_code == 200, response.text

    revisions = client.get(f"{NODES_URL}/{node['id']}/revisions").json()["revisions"]
    assert len(revisions) == 10


def test_generation_persists_requested_writing_mode(client: TestClient) -> None:
    project_id = _create_project(client)
    node = _create_node(client, project_id, content="旧正文")

    response = _generate(client, node["id"], writing_mode="polish")
    assert response.status_code == 200, response.text
    assert response.json()["node"]["writing_mode"] == "polish"

    tree = client.get(f"{PROJECTS_URL}/{project_id}/tree").json()
    saved = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert saved["writing_mode"] == "polish"


def test_unknown_node_returns_404(client: TestClient) -> None:
    for response in (
        _generate(client, "missing-node"),
        _polish(client, "missing-node"),
        client.get(f"{NODES_URL}/missing-node/revisions"),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NODE_NOT_FOUND"