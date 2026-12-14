"""3a：节点正文保存的乐观并发保护（base_content_hash）。"""

from __future__ import annotations

import pytest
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

@pytest.mark.parametrize("mode", ["gate", "background"])
def test_replay_after_lost_response_with_original_hash(client, mode):
    _, node_id = _create_node(client, "原稿")
    url = f"{NODES_URL}/{node_id}"
    data = dict(content="修改稿", base_content_hash=content_hash("原稿"),
                ledger_sync=mode, idempotency_key="lost-response")
    saved = client.patch(url, json=data)
    replay = client.patch(url, json=data)
    assert saved.status_code == replay.status_code == 200
    assert replay.json()["ledger_sync"]["id"] == saved.json()["ledger_sync"]["id"]
    assert len(client.get(url + "/revisions").json()["revisions"]) == 1
    changed = client.patch(url, json={**data, "content": "换一份正文"})
    assert changed.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


@pytest.mark.parametrize("same_request", [False, True])
def test_gate_checks_again_after_extraction(client, monkeypatch, same_request):
    from app.services import content_save

    _, node_id = _create_node(client, "原稿")
    url = f"{NODES_URL}/{node_id}"
    data = dict(content="AI 稿", base_content_hash=content_hash("原稿"),
                ledger_sync="gate", idempotency_key="gate-request")
    extract = content_save.run_ledger_extraction

    def interleave(**kw):
        monkeypatch.setattr(content_save, "run_ledger_extraction", extract)
        other = data if same_request else {
            "content": "刚刚手动保存的正文", "base_content_hash": content_hash("原稿")
        }
        assert client.patch(url, json=other).status_code == 200
        return extract(**kw)

    monkeypatch.setattr(content_save, "run_ledger_extraction", interleave)
    response = client.patch(url, json=data)
    if same_request:
        assert response.status_code == 200
        assert client.get(url).json()["content"] == data["content"]
    else:
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "NODE_CONTENT_STALE"
        assert client.get(url).json()["content"] == "刚刚手动保存的正文"
    assert len(client.get(url + "/revisions").json()["revisions"]) == 1


def test_empty_save_replays_without_extraction_and_never_masks_later_edit(client):
    _, node_id = _create_node(client, "原稿")
    url = f"{NODES_URL}/{node_id}"
    data = {"content": None, "base_content_hash": content_hash("原稿"),
            "idempotency_key": "cleared"}
    first = client.patch(url, json=data)
    assert first.status_code == 200
    assert first.json()["ledger_sync"]["attempts"] == 0
    assert client.patch(url, json=data).status_code == 200
    assert client.patch(url, json={"content": "新稿"}).status_code == 200
    assert client.patch(url, json=data).json()["error"]["code"] == "NODE_CONTENT_STALE"
    assert client.get(url).json()["content"] == "新稿"


def test_restore_checks_what_author_saw(client):
    _, node_id = _create_node(client, "原稿")
    url = f"{NODES_URL}/{node_id}"
    client.patch(url, json={"content": "第二版"})
    rev = client.get(url + "/revisions").json()["revisions"][0]["id"]
    client.patch(url, json={"content": "第三版"})
    stale = client.post(f"{url}/revisions/{rev}:restore", json={
        "base_content_hash": content_hash("第二版")
    })
    assert stale.status_code == 409
    assert client.get(url).json()["content"] == "第三版"
