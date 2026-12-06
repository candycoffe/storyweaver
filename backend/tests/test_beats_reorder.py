"""节拍卡顺序（方案 §3.3）：规划清单的顺序本身就是内容。

「整份重排」而不是「上移一位」：前者幂等、可重试，也不怕两端对当前顺序的
理解不一致——后端只认这一份。代价是要校验 id 集合完全一致，这正好也是
「前端拿的是过期列表」的检测点。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "节拍顺序"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(client: TestClient, project_id: str) -> str:
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={"title": "第一章", "summary": "摘要", "core": "核心", "content": "正文"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _beats(client: TestClient, project_id: str, node_id: str, titles: list[str]) -> list[dict]:
    created = []
    for title in titles:
        response = client.post(
            PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats",
            json={"title": title},
        )
        assert response.status_code == 201, response.text
        created.append(response.json())
    return created


def _list(client: TestClient, project_id: str, node_id: str) -> list[dict]:
    response = client.get(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats"
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_reorder_moves_last_to_front(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    created = _beats(client, project_id, node_id, ["甲", "乙", "丙"])

    order = [created[2]["id"], created[0]["id"], created[1]["id"]]
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:reorder",
        json={"ids": order},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["title"] for item in items] == ["丙", "甲", "乙"]
    # order_index 归一化为 0..n-1，不留空洞。
    assert [item["order_index"] for item in items] == [0, 1, 2]
    assert [item["title"] for item in _list(client, project_id, node_id)] == ["丙", "甲", "乙"]


def test_reorder_is_idempotent(client: TestClient) -> None:
    """同一份顺序重复提交，结果不变。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    created = _beats(client, project_id, node_id, ["甲", "乙"])
    order = [created[1]["id"], created[0]["id"]]

    for _ in range(2):
        response = client.post(
            PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:reorder",
            json={"ids": order},
        )
        assert response.status_code == 200, response.text
        assert [item["title"] for item in response.json()["items"]] == ["乙", "甲"]


def test_reorder_rejects_missing_id(client: TestClient) -> None:
    """少传一个 id：不能把漏掉的那张悄悄挪到末尾，直接拒绝。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    created = _beats(client, project_id, node_id, ["甲", "乙"])

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:reorder",
        json={"ids": [created[0]["id"]]},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "BEAT_ORDER_STALE"
    assert [item["title"] for item in _list(client, project_id, node_id)] == ["甲", "乙"]


def test_reorder_rejects_foreign_id(client: TestClient) -> None:
    """多传一个别的节点的 id：说明前端拿的是过期列表，拒绝。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    created = _beats(client, project_id, node_id, ["甲"])

    # 第二个节点要挂在本节点下面：同一项目只有一个根节点。
    other = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={
            "title": "第二章",
            "summary": "摘要",
            "core": "核心",
            "parent_id": node_id,
        },
    ).json()
    stranger = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + other["id"] + "/beats",
        json={"title": "别处的卡"},
    ).json()

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:reorder",
        json={"ids": [created[0]["id"], stranger["id"]]},
    )
    assert response.status_code == 409, response.text


def test_reorder_rejects_duplicate_id(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id)
    created = _beats(client, project_id, node_id, ["甲", "乙"])

    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:reorder",
        json={"ids": [created[0]["id"], created[0]["id"]]},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "BEAT_ORDER_INVALID"


def test_reorder_keeps_export_order(client: TestClient) -> None:
    """导出跟着新顺序走，不是跟着创建顺序。"""
    project_id = _project(client)
    node_id = _node(client, project_id)
    created = _beats(client, project_id, node_id, ["先写的", "后写的"])
    client.post(
        PROJECTS_URL + "/" + project_id + "/nodes/" + node_id + "/beats:reorder",
        json={"ids": [created[1]["id"], created[0]["id"]]},
    )

    exported = client.get(
        PROJECTS_URL + "/" + project_id + "/export", params={"format": "json"}
    ).json()
    assert [item["title"] for item in exported["story"]["beats"]] == ["后写的", "先写的"]
