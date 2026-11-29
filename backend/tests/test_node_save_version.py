"""3a：节点正文保存的乐观并发保护（base_content_hash）。"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Node
from app.services.ledger_sync import content_hash

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _create_node(client: TestClient, content: str) -> tuple[str, str]:
    project = client.post(PROJECTS_URL, json={"title": "版本测试"})
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    node = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={
            "title": "01 开场",
            "summary": "开场事件",
            "core": "建立世界",
            "parent_id": None,
            "content": content,
        },
    )
    assert node.status_code == 201, node.text
    return project_id, node.json()["id"]


def test_matching_base_hash_saves(client: TestClient) -> None:
    _, node_id = _create_node(client, "初始正文")

    response = client.patch(
        f"{NODES_URL}/{node_id}",
        json={
            "content": "保存后的正文",
            "base_content_hash": content_hash("初始正文"),
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["content"] == "保存后的正文"


def test_stale_base_hash_returns_409(
    client: TestClient, db_session: Session
) -> None:
    _, node_id = _create_node(client, "初始正文")
    old_hash = content_hash("初始正文")

    first = client.patch(
        f"{NODES_URL}/{node_id}",
        json={"content": "第一次保存", "base_content_hash": old_hash},
    )
    assert first.status_code == 200, first.text

    stale = client.patch(
        f"{NODES_URL}/{node_id}",
        json={"content": "基于旧稿的第二次保存", "base_content_hash": old_hash},
    )

    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "NODE_CONTENT_STALE"
    # 拒绝写入，正文保持第一次保存的结果。
    db_session.expire_all()
    assert db_session.get(Node, node_id).content == "第一次保存"


def test_legacy_client_without_base_hash_still_saves(client: TestClient) -> None:
    _, node_id = _create_node(client, "初始正文")

    response = client.patch(
        f"{NODES_URL}/{node_id}",
        json={"content": "旧客户端保存"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["content"] == "旧客户端保存"