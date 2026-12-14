"""第 3 轮：故事树 API——树读取、节点 CRUD、路径切换、标记结尾。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _create_project(client: TestClient, title: str = "雨夜书店") -> str:
    response = client.post(
        PROJECTS_URL,
        json={"title": title, "inspiration": "一家只在雨夜开门的旧书店"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _create_node(
    client: TestClient, project_id: str, **payload: Any
) -> Any:
    return client.post(f"{PROJECTS_URL}/{project_id}/nodes", json=payload)


def _root(
    client: TestClient,
    project_id: str,
    title: str = "根节点",
    summary: str = "开场：旧书店的灯还亮着",
) -> dict[str, Any]:
    response = _create_node(
        client, project_id, title=title, summary=summary
    )
    assert response.status_code == 201, response.text
    return response.json()


def _child(
    client: TestClient,
    project_id: str,
    parent_id: str,
    title: str,
    summary: str = "推进剧情",
) -> dict[str, Any]:
    response = _create_node(
        client,
        project_id,
        parent_id=parent_id,
        title=title,
        summary=summary,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _tree(client: TestClient, project_id: str) -> dict[str, Any]:
    response = client.get(f"{PROJECTS_URL}/{project_id}/tree")
    assert response.status_code == 200, response.text
    return response.json()


def _select(client: TestClient, node_id: str) -> dict[str, Any]:
    response = client.post(f"{NODES_URL}/{node_id}/select")
    assert response.status_code == 200, response.text
    return response.json()


def _by_id(tree: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(node for node in tree["nodes"] if node["id"] == node_id)


def test_tree_empty_project_returns_empty_path(client: TestClient) -> None:
    project_id = _create_project(client)

    body = _tree(client, project_id)

    assert body == {
        "nodes": [],
        "active_node_id": None,
        "active_path": [],
        "node_count": 0,
        "opening_placeholder_id": None,
        "opening_candidates": [],
    }


def test_tree_unknown_project_returns_unified_404(client: TestClient) -> None:
    response = client.get(f"{PROJECTS_URL}/does-not-exist/tree")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_create_root_enters_active_path(client: TestClient) -> None:
    project_id = _create_project(client)

    root = _root(client, project_id, title="  第一章  ")

    assert root["title"] == "第一章"
    assert root["status"] == "selected"
    assert root["parent_id"] is None
    assert root["selected_child_id"] is None
    assert root["writing_mode"] == "ai"
    assert root["is_ending"] is False
    assert root["order_index"] == 0
    assert root["created_at"].endswith("Z")

    tree = _tree(client, project_id)
    assert tree["node_count"] == 1
    assert tree["active_node_id"] == root["id"]
    assert tree["active_path"] == [root["id"]]

    project = client.get(f"{PROJECTS_URL}/{project_id}").json()
    assert project["active_node_id"] == root["id"]


def test_second_root_is_rejected_but_other_projects_can_have_roots(
    client: TestClient,
) -> None:
    first_project = _create_project(client, title="项目 A")
    second_project = _create_project(client, title="项目 B")
    _root(client, first_project)

    response = _create_node(
        client, first_project, title="第二个根", summary="不应成功"
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ROOT_EXISTS"
    assert _tree(client, first_project)["node_count"] == 1

    other_root = _root(client, second_project)
    assert other_root["status"] == "selected"


def test_create_child_is_candidate_and_orders_siblings(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)

    first = _child(client, project_id, root["id"], "分支 A")
    second = _child(client, project_id, root["id"], "分支 B")

    assert first["status"] == "candidate"
    assert first["parent_id"] == root["id"]
    assert first["order_index"] == 0
    assert second["order_index"] == 1

    tree = _tree(client, project_id)
    assert tree["active_path"] == [root["id"]]  # 子节点未被选中前不进当前路径
    assert _by_id(tree, first["id"])["status"] == "candidate"


def test_create_node_validates_payload_and_parent(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    other_project = _create_project(client, title="别的项目")

    missing_title = _create_node(
        client, project_id, summary="缺标题", parent_id=root["id"]
    )
    assert missing_title.status_code == 422
    assert missing_title.json()["error"]["code"] == "VALIDATION_ERROR"

    blank_title = _create_node(
        client, project_id, title="   ", summary="空白标题", parent_id=root["id"]
    )
    assert blank_title.status_code == 422

    missing_summary = _create_node(
        client, project_id, title="缺事件", parent_id=root["id"]
    )
    assert missing_summary.status_code == 422

    bad_mode = _create_node(
        client,
        project_id,
        title="坏模式",
        summary="推进",
        parent_id=root["id"],
        writing_mode="robot",
    )
    assert bad_mode.status_code == 422

    unknown_parent = _create_node(
        client, project_id, title="孤儿", summary="推进", parent_id="no-such-node"
    )
    assert unknown_parent.status_code == 404
    assert unknown_parent.json()["error"]["code"] == "NODE_NOT_FOUND"

    foreign_parent = _create_node(
        client,
        other_project,
        title="跨项目",
        summary="推进",
        parent_id=root["id"],
    )
    assert foreign_parent.status_code == 422
    assert foreign_parent.json()["error"]["code"] == "VALIDATION_ERROR"


def test_select_switches_path_and_marks_old_path_branch(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    node_a1 = _child(client, project_id, node_a["id"], "分支 A1")
    node_b = _child(client, project_id, root["id"], "分支 B")

    first = _select(client, node_a["id"])
    assert first == {
        "active_node_id": node_a["id"],
        "active_path": [root["id"], node_a["id"]],
        "switched_from": [root["id"]],
        "removed_candidates": 0,
    }

    second = _select(client, node_a1["id"])
    assert second["active_path"] == [root["id"], node_a["id"], node_a1["id"]]

    third = _select(client, node_b["id"])
    assert third["active_path"] == [root["id"], node_b["id"]]
    assert third["switched_from"] == [root["id"], node_a["id"], node_a1["id"]]

    tree = _tree(client, project_id)
    assert tree["active_path"] == [root["id"], node_b["id"]]
    assert _by_id(tree, root["id"])["status"] == "selected"
    assert _by_id(tree, node_b["id"])["status"] == "selected"
    assert _by_id(tree, node_a["id"])["status"] == "branch"
    assert _by_id(tree, node_a1["id"])["status"] == "branch"
    assert _by_id(tree, root["id"])["selected_child_id"] == node_b["id"]

    project = client.get(f"{PROJECTS_URL}/{project_id}").json()
    assert project["active_node_id"] == node_b["id"]

    again = _select(client, node_a1["id"])
    assert again["active_path"] == [root["id"], node_a["id"], node_a1["id"]]
    assert again["switched_from"] == [root["id"], node_b["id"]]

    tree = _tree(client, project_id)
    assert _by_id(tree, node_a["id"])["status"] == "selected"
    assert _by_id(tree, node_a1["id"])["status"] == "selected"
    assert _by_id(tree, node_b["id"])["status"] == "branch"


def test_select_deep_node_relinks_whole_ancestor_chain(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    _select(client, node_a["id"])

    node_c = _child(client, project_id, root["id"], "分支 C")
    node_d = _child(client, project_id, node_c["id"], "分支 D")
    assert node_d["status"] == "candidate"

    result = _select(client, node_d["id"])

    assert result["active_path"] == [root["id"], node_c["id"], node_d["id"]]
    assert result["switched_from"] == [root["id"], node_a["id"]]

    tree = _tree(client, project_id)
    assert _by_id(tree, root["id"])["selected_child_id"] == node_c["id"]
    assert _by_id(tree, node_c["id"])["selected_child_id"] == node_d["id"]
    assert _by_id(tree, node_c["id"])["status"] == "selected"
    assert _by_id(tree, node_d["id"])["status"] == "selected"
    assert _by_id(tree, node_a["id"])["status"] == "branch"


def test_select_root_truncates_path_to_root(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    _select(client, node_a["id"])

    result = _select(client, root["id"])

    assert result == {
        "active_node_id": root["id"],
        "active_path": [root["id"]],
        "switched_from": [root["id"], node_a["id"]],
        "removed_candidates": 0,
    }

    tree = _tree(client, project_id)
    assert tree["active_path"] == [root["id"]]
    assert _by_id(tree, root["id"])["selected_child_id"] is None
    assert _by_id(tree, node_a["id"])["status"] == "branch"


def test_select_unknown_node_returns_unified_404(client: TestClient) -> None:
    response = client.post(f"{NODES_URL}/does-not-exist/select")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NODE_NOT_FOUND"


def test_ending_can_be_marked_and_unmarked_with_children(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    _child(client, project_id, node_a["id"], "分支 A1")

    marked = client.post(
        f"{NODES_URL}/{node_a['id']}/ending", json={"is_ending": True}
    )
    assert marked.status_code == 200, marked.text
    assert marked.json()["is_ending"] is True
    assert _by_id(_tree(client, project_id), node_a["id"])["is_ending"] is True

    unmarked = client.post(
        f"{NODES_URL}/{node_a['id']}/ending", json={"is_ending": False}
    )
    assert unmarked.status_code == 200
    assert unmarked.json()["is_ending"] is False


def test_patch_node_updates_fields_and_persists(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)

    response = client.patch(
        f"{NODES_URL}/{root['id']}",
        json={
            "title": "  改名后的根  ",
            "summary": "新的开场",
            "core": "用雨夜建立封闭感",
            "content": "十一点的雨敲在玻璃门上。",
            "writing_mode": "human",
            "order_index": 2,
            "position_x": 120.5,
            "position_y": -40.0,
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "改名后的根"
    assert body["summary"] == "新的开场"
    assert body["core"] == "用雨夜建立封闭感"
    assert body["content"] == "十一点的雨敲在玻璃门上。"
    assert body["writing_mode"] == "human"
    assert body["order_index"] == 2
    assert body["position_x"] == 120.5
    assert body["position_y"] == -40.0

    tree = _tree(client, project_id)
    assert _by_id(tree, root["id"])["content"] == "十一点的雨敲在玻璃门上。"

    cleared = client.patch(
        f"{NODES_URL}/{root['id']}",
        json={"core": None, "content": None, "position_x": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["core"] is None
    assert cleared.json()["content"] is None
    assert cleared.json()["position_x"] is None
    assert cleared.json()["summary"] == "新的开场"  # 未提交的字段保持不变


def test_patch_node_rejects_invalid_values(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    url = f"{NODES_URL}/{root['id']}"

    blank_title = client.patch(url, json={"title": "   "})
    assert blank_title.status_code == 422
    assert blank_title.json()["error"]["code"] == "VALIDATION_ERROR"

    for payload in (
        {"title": None},
        {"summary": None},
        {"writing_mode": None},
        {"order_index": None},
        {"writing_mode": "robot"},
        {"order_index": -1},
    ):
        response = client.patch(url, json=payload)
        assert response.status_code == 422, payload

    missing = client.patch(f"{NODES_URL}/does-not-exist", json={"title": "新标题"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NODE_NOT_FOUND"


def test_delete_leaf_returns_204_and_moves_cursor_to_parent(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    node_a1 = _child(client, project_id, node_a["id"], "分支 A1")
    _select(client, node_a["id"])
    _select(client, node_a1["id"])

    response = client.delete(f"{NODES_URL}/{node_a1['id']}")

    assert response.status_code == 204
    tree = _tree(client, project_id)
    ids = {node["id"] for node in tree["nodes"]}
    assert ids == {root["id"], node_a["id"]}
    assert tree["active_path"] == [root["id"], node_a["id"]]
    assert tree["active_node_id"] == node_a["id"]
    assert _by_id(tree, node_a["id"])["selected_child_id"] is None
    assert _by_id(tree, node_a["id"])["status"] == "selected"


def test_delete_branch_cascades_without_touching_current_path(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    _select(client, node_a["id"])
    node_b = _child(client, project_id, root["id"], "分支 B")
    node_b1 = _child(client, project_id, node_b["id"], "分支 B1")

    response = client.delete(f"{NODES_URL}/{node_b['id']}")

    assert response.status_code == 204
    tree = _tree(client, project_id)
    ids = {node["id"] for node in tree["nodes"]}
    assert node_b1["id"] not in ids
    assert ids == {root["id"], node_a["id"]}
    assert tree["active_path"] == [root["id"], node_a["id"]]
    assert tree["active_node_id"] == node_a["id"]


def test_delete_active_subtree_resets_path(client: TestClient) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    node_a1 = _child(client, project_id, node_a["id"], "分支 A1")
    _select(client, node_a["id"])
    _select(client, node_a1["id"])

    response = client.delete(f"{NODES_URL}/{node_a['id']}")

    assert response.status_code == 204
    tree = _tree(client, project_id)
    assert [node["id"] for node in tree["nodes"]] == [root["id"]]
    assert tree["active_path"] == [root["id"]]
    assert tree["active_node_id"] == root["id"]
    assert _by_id(tree, root["id"])["selected_child_id"] is None
    assert _by_id(tree, root["id"])["status"] == "selected"


def test_delete_root_clears_tree_and_allows_new_root(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    node_a = _child(client, project_id, root["id"], "分支 A")
    _select(client, node_a["id"])

    response = client.delete(f"{NODES_URL}/{root['id']}")

    assert response.status_code == 204
    assert _tree(client, project_id) == {
        "nodes": [],
        "active_node_id": None,
        "active_path": [],
        "node_count": 0,
        "opening_placeholder_id": None,
        "opening_candidates": [],
    }

    new_root = _root(client, project_id, title="新的根")
    assert new_root["status"] == "selected"
    tree = _tree(client, project_id)
    assert tree["active_path"] == [new_root["id"]]


def test_delete_unknown_node_returns_unified_404(client: TestClient) -> None:
    response = client.delete(f"{NODES_URL}/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NODE_NOT_FOUND"


def test_project_list_counts_nodes_created_through_tree_api(
    client: TestClient,
) -> None:
    project_id = _create_project(client)
    root = _root(client, project_id)
    _child(client, project_id, root["id"], "分支 A")
    _child(client, project_id, root["id"], "分支 B")

    item = client.get(PROJECTS_URL).json()["items"][0]

    assert item["id"] == project_id
    assert item["node_count"] == 3
    assert item["shot_count"] == 0

def test_compact_tree_query_count_and_detail(client, session_factory):
    from sqlalchemy import event
    from app.models import Node

    project_id = _create_project(client)
    root = _root(client, project_id)
    with session_factory() as session:
        engine = session.get_bind()
        parent = session.get(Node, root["id"])
        for i in range(100):
            child = Node(project_id=project_id, parent_id=parent.id, title=str(i),
                         summary="事件", content="正文" * 1500)
            session.add(child)
            session.flush()
            parent.selected_child_id = child.id
            parent = child
        session.commit()

    selects = []
    def count(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        compact = client.get(f"{PROJECTS_URL}/{project_id}/tree?include_content=false")
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(selects) <= 3
    tree = compact.json()
    assert len(tree["active_path"]) == 101
    assert all(row["content"] is None for row in tree["nodes"])
    item = _by_id(tree, tree["active_path"][-1])
    detail = client.get(f"{NODES_URL}/{item['id']}").json()
    assert detail["content"] == "正文" * 1500
    assert item["content_hash"] == detail["content_hash"]
