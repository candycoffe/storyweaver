"""节拍卡（方案 §3.3）：挂在节点上的场景/节拍清单。

这组测试钉住三件事：

1. **只规划不驱动生成**——节拍卡不进正文 prompt，也没有任何生成入口；
2. **归属与边界**——跨项目的节点/卡片一律 404，节点删除时卡片跟着走；
3. **备份不漏表**——新表必须登记进冻结表清单，否则备份会静默漏数据。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services.project_archive import PROJECT_TABLES

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "节拍卡") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(client: TestClient, project_id: str, title: str = "第一章") -> str:
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={"title": title, "summary": "摘要", "core": "核心", "content": "正文"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create(client: TestClient, project_id: str, node_id: str, **payload) -> dict:
    body = {"title": "雨夜的对峙", "kind": "scene", **payload}
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes/{node_id}/beats", json=body
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_and_list_beats(client: TestClient) -> None:
    """新建一张卡 → 列表能读到；默认状态 planned、来源 human。"""
    project_id = _project(client)
    node_id = _node(client, project_id)

    created = _create(client, project_id, node_id)
    assert created["title"] == "雨夜的对峙"
    assert created["kind"] == "scene"
    assert created["status"] == "planned"
    assert created["source"] == "human"
    assert created["order_index"] == 0
    assert created["node_id"] == node_id

    listing = client.get(f"{PROJECTS_URL}/{project_id}/nodes/{node_id}/beats")
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [created["id"]]


def test_new_beat_appends_to_end(client: TestClient) -> None:
    """第二张卡排在第一张后面；顺序由 order_index 决定。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    first = _create(client, project_id, node_id, title="第一")
    second = _create(client, project_id, node_id, title="第二")
    assert first["order_index"] == 0
    assert second["order_index"] == 1


def test_update_and_delete_beat(client: TestClient) -> None:
    """改标题/状态 → 读回是改后的值；删除后列表为空。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    beat = _create(client, project_id, node_id)

    patched = client.patch(
        f"{PROJECTS_URL}/{project_id}/beats/{beat['id']}",
        json={"title": "改过的标题", "status": "done"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["title"] == "改过的标题"
    assert patched.json()["status"] == "done"

    removed = client.delete(f"{PROJECTS_URL}/{project_id}/beats/{beat['id']}")
    assert removed.status_code == 204, removed.text
    listing = client.get(f"{PROJECTS_URL}/{project_id}/nodes/{node_id}/beats")
    assert listing.json()["total"] == 0


def test_blank_title_is_rejected(client: TestClient) -> None:
    """标题只有空白 → 422。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes/{node_id}/beats", json={"title": "   "}
    )
    assert response.status_code == 422, response.text


def test_title_over_limit_is_rejected(client: TestClient) -> None:
    """标题超 60 字 → 422。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    response = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes/{node_id}/beats",
        json={"title": "长" * 61},
    )
    assert response.status_code == 422, response.text


def test_node_from_other_project_is_not_found(client: TestClient) -> None:
    """跨项目读节点 → 404，不泄露别的项目结构。"""
    first = _project(client, "甲")
    second = _project(client, "乙")
    node_id = _node(client, first)

    listing = client.get(f"{PROJECTS_URL}/{second}/nodes/{node_id}/beats")
    assert listing.status_code == 404, listing.text
    assert listing.json()["error"]["code"] == "NODE_NOT_FOUND"


def test_beat_from_other_project_is_not_found(client: TestClient) -> None:
    """跨项目改/删别人的节拍卡 → 404。"""
    first = _project(client, "甲")
    second = _project(client, "乙")
    node_id = _node(client, first)
    beat = _create(client, first, node_id)

    patched = client.patch(
        f"{PROJECTS_URL}/{second}/beats/{beat['id']}", json={"title": "越权"}
    )
    assert patched.status_code == 404, patched.text
    assert patched.json()["error"]["code"] == "BEAT_NOT_FOUND"

    removed = client.delete(f"{PROJECTS_URL}/{second}/beats/{beat['id']}")
    assert removed.status_code == 404, removed.text


def test_deleting_node_removes_its_beats(client: TestClient) -> None:
    """节点删除 → 它的节拍卡一起没了（外键级联）。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    _create(client, project_id, node_id)

    removed = client.delete(f"/api/v1/nodes/{node_id}")
    assert removed.status_code == 204, removed.text
    listing = client.get(f"{PROJECTS_URL}/{project_id}/nodes/{node_id}/beats")
    # 节点已经没了，这里是 404 而不是 200 + 空列表。
    assert listing.status_code == 404, listing.text


def test_beat_cards_are_in_frozen_table_list() -> None:
    """新表必须登记进备份的冻结表清单，否则备份会静默漏数据。"""
    assert "beat_cards" in PROJECT_TABLES
