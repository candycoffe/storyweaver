"""第 2 轮：项目 API——CRUD、列表统计与统一错误结构。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Node, Project, Shot

PROJECTS_URL = "/api/v1/projects"


def _create(client: TestClient, title: str = "雨夜书店") -> dict[str, Any]:
    response = client.post(
        PROJECTS_URL,
        json={
            "title": title,
            "inspiration": "一家只在雨夜开门的旧书店",
            "theme": "记忆与告别",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_list_projects_empty(client: TestClient) -> None:
    response = client.get(PROJECTS_URL)

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "total": 0,
        # 3.10：空库也要给出四个状态的计数骨架，前端筛选条直接渲染。
        "status_counts": {
            "writing": 0,
            "paused": 0,
            "done": 0,
            "archived": 0,
        },
        "tags": [],
    }


def test_create_project_returns_full_project(client: TestClient) -> None:
    body = _create(client, title="  雨夜书店  ")

    assert body["title"] == "雨夜书店"  # 前后空白已清理
    assert body["inspiration"] == "一家只在雨夜开门的旧书店"
    assert body["theme"] == "记忆与告别"
    assert body["writing_style"] is None
    assert body["visual_style"] is None
    assert body["story_bible"] is None
    assert body["active_node_id"] is None
    # 3.10：不显式给状态时默认「写作中」，标签默认空数组（不是 None）。
    assert body["status"] == "writing"
    assert body["tags"] == []
    assert body["created_at"].endswith("Z")
    assert body["updated_at"].endswith("Z")

    detail = client.get(f"{PROJECTS_URL}/{body['id']}")
    assert detail.status_code == 200
    assert detail.json() == body


def test_list_projects_includes_counts(client: TestClient) -> None:
    created = _create(client)

    response = client.get(PROJECTS_URL)

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert len(payload["items"]) == 1
    item = payload["items"][0]
    assert item["id"] == created["id"]
    assert item["node_count"] == 0
    assert item["shot_count"] == 0


def test_create_project_rejects_blank_or_missing_title(client: TestClient) -> None:
    for payload in ({}, {"title": None}, {"title": ""}, {"title": "   "}):
        response = client.post(PROJECTS_URL, json=payload)

        assert response.status_code == 422, payload
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        assert response.json()["error"]["retryable"] is False


def test_get_unknown_project_returns_unified_404(client: TestClient) -> None:
    response = client.get(f"{PROJECTS_URL}/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "PROJECT_NOT_FOUND",
            "message": "项目不存在",
            "retryable": False,
        }
    }


def test_patch_project_updates_selected_fields(client: TestClient) -> None:
    created = _create(client)
    project_id = created["id"]

    response = client.patch(
        f"{PROJECTS_URL}/{project_id}",
        json={
            "title": "  改名后的书店 ",
            "writing_style": {"presets": ["童话"], "description": "克制"},
            "story_bible": {"logline": "一本会自己写故事的书"},
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "改名后的书店"
    assert body["writing_style"] == {"presets": ["童话"], "description": "克制"}
    assert body["story_bible"] == {"logline": "一本会自己写故事的书"}
    assert body["theme"] == "记忆与告别"  # 未提交的字段保持不变

    persisted = client.get(f"{PROJECTS_URL}/{project_id}").json()
    assert persisted["writing_style"] == {
        "presets": ["童话"],
        "description": "克制",
    }
    assert persisted["visual_style"] is None


def test_patch_project_clears_nullable_fields(client: TestClient) -> None:
    created = _create(client)
    project_id = created["id"]

    response = client.patch(
        f"{PROJECTS_URL}/{project_id}",
        json={"inspiration": None, "theme": None, "visual_style": None},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["inspiration"] is None
    assert body["theme"] is None
    assert body["writing_style"] is None


def test_patch_project_rejects_blank_title_and_unknown_id(client: TestClient) -> None:
    created = _create(client)

    blank = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"title": "   "}
    )
    assert blank.status_code == 422
    assert blank.json()["error"]["code"] == "VALIDATION_ERROR"

    null_title = client.patch(
        f"{PROJECTS_URL}/{created['id']}", json={"title": None}
    )
    assert null_title.status_code == 422
    assert null_title.json()["error"]["code"] == "VALIDATION_ERROR"

    missing = client.patch(
        f"{PROJECTS_URL}/does-not-exist", json={"title": "新标题"}
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_list_projects_counts_nodes_and_shots(
    client: TestClient, db_session: Session
) -> None:
    first = _create(client, title="项目 A")
    second = _create(client, title="项目 B")

    root = Node(project_id=first["id"], title="根节点", summary="开场")
    db_session.add(root)
    db_session.commit()
    db_session.add(
        Node(
            project_id=first["id"],
            parent_id=root.id,
            title="子节点",
            summary="推进",
        )
    )
    db_session.add(Shot(project_id=first["id"], node_id=root.id, order_index=1))
    db_session.add(Shot(project_id=first["id"], order_index=2))
    db_session.commit()

    payload = client.get(PROJECTS_URL).json()

    stats = {
        item["id"]: (item["node_count"], item["shot_count"])
        for item in payload["items"]
    }
    assert payload["total"] == 2
    assert stats[first["id"]] == (2, 2)
    assert stats[second["id"]] == (0, 0)


def test_delete_project_cascades_and_returns_204(
    client: TestClient, db_session: Session
) -> None:
    created = _create(client)
    project_id = created["id"]
    root = Node(project_id=project_id, title="根节点", summary="开场")
    db_session.add(root)
    db_session.commit()
    db_session.add(Shot(project_id=project_id, node_id=root.id, order_index=1))
    db_session.commit()
    node_id = root.id

    response = client.delete(f"{PROJECTS_URL}/{project_id}")

    assert response.status_code == 204
    assert client.get(f"{PROJECTS_URL}/{project_id}").status_code == 404

    db_session.expire_all()
    assert db_session.get(Project, project_id) is None
    assert db_session.get(Node, node_id) is None
    assert db_session.scalars(select(Shot)).all() == []


def test_delete_unknown_project_returns_unified_404(client: TestClient) -> None:
    response = client.delete(f"{PROJECTS_URL}/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_collect_progress_sees_unflushed_node_changes(client: TestClient, session_factory) -> None:
    """未提交的路径切换 / 标题 / 正文必须按 identity map 计入项目进度。"""
    from app.models import Node, Project
    from app.routers.projects import _collect_progress

    created = client.post(PROJECTS_URL, json={"title": "未提交进度"})
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    def node(title: str, content: str, parent_id: str | None = None) -> dict:
        response = client.post(
            f"{PROJECTS_URL}/{project_id}/nodes",
            json={
                "title": title,
                "summary": title + "摘要",
                "core": "推进",
                "content": content,
                "parent_id": parent_id,
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    root = node("根", "根正文")
    first = node("甲", "甲正文", root["id"])
    second = node("乙", "旧正文", root["id"])
    selected = client.post(f"/api/v1/nodes/{first['id']}/select")
    assert selected.status_code == 200, selected.text

    with session_factory() as session:
        project = session.get(Project, project_id)
        root_row = session.get(Node, root["id"])
        second_row = session.get(Node, second["id"])
        assert project is not None and root_row is not None and second_row is not None
        root_row.selected_child_id = second_row.id
        second_row.title = "未提交标题"
        second_row.content = "新 正文\n内容"
        stat = _collect_progress(session, [project_id])[project_id]
        assert stat.last_node_id == second["id"]
        assert stat.last_node_title == "未提交标题"
        assert stat.word_count == len("根正文") + len("新") + len("正文") + len("内容")