"""节拍卡的 AI 生成：预览 → 勾选 → 应用（方案 §3.3）。

三条不变式：

1. **生成只预览**，一条都不写库；
2. **应用只落作者勾选的条目**，来源由服务端写死 `ai`——客户端不能自己
   把手写卡标成 AI 生成的，也不能把 AI 生成的标成手写；
3. **不合格的模型输出要留下痕迹**（warnings），不能静默吞掉。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services.beats import normalize_generated

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "节拍生成") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(client: TestClient, project_id: str, title: str = "第一章") -> str:
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={"title": title, "summary": "摘要", "core": "核心", "content": "正文"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_generate_returns_preview_without_writing(client: TestClient) -> None:
    """生成只返回预览：库里一张卡都没有。"""
    project_id = _project(client)
    node_id = _node(client, project_id)

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:generate",
        json={},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 4, body
    assert body["items"][0]["kind"] in {
        "scene",
        "beat",
        "info",
        "turn",
        "conflict",
        "hook",
    }
    assert body["meta"]["model"]

    listing = client.get(PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats")
    assert listing.json()["total"] == 0


def test_apply_creates_ai_cards(client: TestClient) -> None:
    """应用后卡落库，来源是 ai，状态是计划。"""
    project_id = _project(client)
    node_id = _node(client, project_id)

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:apply",
        json={"items": [{"kind": "scene", "title": "钟楼下的对质", "detail": "隔雨对望"}]},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == "钟楼下的对质"
    assert items[0]["detail"] == "隔雨对望"
    assert items[0]["source"] == "ai"
    assert items[0]["status"] == "planned"


def test_apply_rejects_empty_list(client: TestClient) -> None:
    """一条都不选就不该落库：请求直接被拒。"""
    project_id = _project(client)
    node_id = _node(client, project_id)

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:apply",
        json={"items": []},
    )
    assert response.status_code == 422, response.text


def test_apply_appends_after_hand_written_cards(client: TestClient) -> None:
    """AI 的卡排在手写卡后面；两种来源分得清。"""
    project_id = _project(client)
    node_id = _node(client, project_id)

    hand = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats",
        json={"title": "手写的一张"},
    )
    assert hand.status_code == 201, hand.text

    applied = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:apply",
        json={"items": [{"kind": "turn", "title": "AI 的一张"}]},
    )
    assert applied.status_code == 200, applied.text
    items = applied.json()["items"]
    assert [item["title"] for item in items] == ["手写的一张", "AI 的一张"]
    assert [item["source"] for item in items] == ["human", "ai"]


def test_generate_for_other_project_node_is_not_found(client: TestClient) -> None:
    """跨项目生成 → 404，不替别的项目干活。"""
    first = _project(client, "甲")
    second = _project(client, "乙")
    node_id = _node(client, first)

    response = client.post(
        PROJECTS_URL + "/" + second + "/nodes/" + node_id + "/beats:generate",
        json={},
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "NODE_NOT_FOUND"


def test_normalize_generated_keeps_warnings() -> None:
    """不合格的条目要跳过并留下痕迹，不能静默吞掉。"""
    data = {
        "items": [
            {"kind": "scene", "title": "好的"},
            {"kind": "unknown", "title": "怪类型"},
            {"kind": "beat", "title": "   "},
            {"kind": "beat", "title": "长" * 80},
            "不是对象",
        ]
    }
    items, warnings = normalize_generated(data)
    assert len(items) == 3, items
    assert items[0]["kind"] == "scene"
    # 不认识的类型按「节拍」处理，但要说一声
    assert items[1]["kind"] == "beat"
    assert len(warnings) == 4, warnings


def test_normalize_generated_without_items_is_reported() -> None:
    items, warnings = normalize_generated({"nothing": True})
    assert items == []
    assert warnings == ["模型没有返回节拍列表"]
