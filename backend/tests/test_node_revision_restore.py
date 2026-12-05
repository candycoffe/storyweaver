"""S1：正文版本历史与恢复。

恢复语义是「再写一次」而不是「回滚」：旧版本保持不变，当前正文作为新
版本入栈，所以恢复本身也可以被撤回到恢复前的状态。
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Node, NodeRevision
from app.revisions import MAX_REVISIONS
from app.services.ledger_sync import content_hash

PROJECTS_URL = "/api/v1/projects"
NODES_URL = "/api/v1/nodes"


def _project_and_node(client: TestClient, content: str) -> tuple[str, str]:
    project = client.post(PROJECTS_URL, json={"title": "版本恢复"})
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


def _save(client: TestClient, node_id: str, content: str) -> dict[str, Any]:
    response = client.patch(f"{NODES_URL}/{node_id}", json={"content": content})
    assert response.status_code == 200, response.text
    return response.json()


def _revisions(client: TestClient, node_id: str) -> list[dict[str, Any]]:
    response = client.get(f"{NODES_URL}/{node_id}/revisions")
    assert response.status_code == 200, response.text
    return response.json()["revisions"]


def test_restore_writes_new_revision_instead_of_rolling_back(
    client: TestClient, db_session: Session
) -> None:
    _, node_id = _project_and_node(client, "第一稿正文。")
    _save(client, node_id, "第二稿正文。")
    _save(client, node_id, "第三稿正文。")

    revisions = _revisions(client, node_id)
    assert [item["content"] for item in revisions] == [
        "第二稿正文。",
        "第一稿正文。",
    ]
    target = next(
        item for item in revisions if item["content"] == "第一稿正文。"
    )

    restored = client.post(
        f"{NODES_URL}/{node_id}/revisions/{target['id']}:restore",
        json={"idempotency_key": "restore-1"},
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["content"] == "第一稿正文。"
    assert restored.json()["content_hash"] == content_hash("第一稿正文。")

    db_session.expire_all()
    node = db_session.get(Node, node_id)
    assert node is not None and node.content == "第一稿正文。"
    # 恢复不删除被恢复的旧版本：它仍是历史的一部分。
    kept = db_session.get(NodeRevision, target["id"])
    assert kept is not None and kept.content == "第一稿正文。"

    # 恢复前的正文（第三稿）成为新的历史版本，因此恢复动作本身可再撤销。
    contents = [item["content"] for item in _revisions(client, node_id)]
    assert contents[0] == "第三稿正文。"
    assert "第一稿正文。" in contents


def test_restore_only_touches_content_not_structure(
    client: TestClient, db_session: Session
) -> None:
    """只回退正文，标题/摘要/核心保持当前值，避免结构字段被连带回退。"""
    _, node_id = _project_and_node(client, "旧正文。")
    _save(client, node_id, "新正文。")
    revision_id = _revisions(client, node_id)[0]["id"]

    patched = client.patch(
        f"{NODES_URL}/{node_id}",
        json={"title": "改过的标题", "summary": "改过的摘要", "core": "改过的核心"},
    )
    assert patched.status_code == 200, patched.text

    restored = client.post(
        f"{NODES_URL}/{node_id}/revisions/{revision_id}:restore",
        json={"idempotency_key": "restore-structure"},
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["content"] == "旧正文。"
    assert body["title"] == "改过的标题"
    assert body["summary"] == "改过的摘要"
    assert body["core"] == "改过的核心"


def test_restore_rejects_cross_node_and_missing_revision(
    client: TestClient,
) -> None:
    project_id, first = _project_and_node(client, "甲正文。")
    _save(client, first, "甲第二稿。")
    revision_id = _revisions(client, first)[0]["id"]

    other = client.post(
        f"{PROJECTS_URL}/{project_id}/nodes",
        json={
            "title": "02 另一章",
            "summary": "另一件事",
            "content": "乙正文。",
            "parent_id": first,
        },
    )
    assert other.status_code == 201, other.text
    other_id = other.json()["id"]

    # 用甲节点的版本去恢复乙节点，必须拒绝。
    cross = client.post(
        f"{NODES_URL}/{other_id}/revisions/{revision_id}:restore",
        json={},
    )
    assert cross.status_code == 404
    assert cross.json()["error"]["code"] == "NODE_REVISION_NOT_FOUND"

    missing = client.post(
        f"{NODES_URL}/{first}/revisions/not-exist:restore", json={}
    )
    assert missing.status_code == 404


def test_restore_without_idempotency_key_still_works(
    client: TestClient,
) -> None:
    _, node_id = _project_and_node(client, "甲稿。")
    _save(client, node_id, "乙稿。")
    revision_id = _revisions(client, node_id)[0]["id"]

    restored = client.post(
        f"{NODES_URL}/{node_id}/revisions/{revision_id}:restore", json={}
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["content"] == "甲稿。"


def test_revision_order_is_deterministic_within_same_second(
    client: TestClient, session_factory
) -> None:
    """同一秒内的多次保存必须按写入顺序返回，不能靠随机 id 排序。

    `created_at` 只精确到秒，连续保存会落在同一秒；如果没有写入序号，
    「新的在前」就会在快照/连续保存时错乱。
    """
    from app.models import Node as NodeModel
    from app.models import NodeRevision as RevisionModel
    from app.revisions import MAX_REVISIONS, list_revisions

    _, node_id = _project_and_node(client, "第 0 稿。")
    with session_factory() as session:
        node = session.get(NodeModel, node_id)
        assert node is not None
        # 直接连续写 6 个版本，全部压在同一秒内；seq 按写入顺序显式递增。
        for index in range(1, 7):
            node.content = f"第 {index} 稿。"
            session.add(
                RevisionModel(
                    node_id=node.id,
                    title=node.title,
                    summary=node.summary,
                    core=node.core,
                    content=node.content,
                    seq=index,
                )
            )
        session.commit()

    with session_factory() as session:
        rows = list_revisions(session, node_id, limit=MAX_REVISIONS)
        # 后写入的必须排在前面，且顺序完全确定。
        assert [item.content for item in rows] == [
            f"第 {index} 稿。" for index in range(6, 0, -1)
        ]

    listed = _revisions(client, node_id)
    assert [item["content"] for item in listed] == [
        f"第 {index} 稿。" for index in range(6, 0, -1)
    ]
    assert [item["seq"] for item in listed] == [6, 5, 4, 3, 2, 1]


def test_revision_list_is_capped_and_restore_does_not_grow_past_cap(
    client: TestClient, db_session: Session
) -> None:
    """恢复也会走同样的裁剪规则，不会让版本数突破上限。"""
    _, node_id = _project_and_node(client, "第 0 稿。")
    for index in range(1, MAX_REVISIONS + 4):
        _save(client, node_id, f"第 {index} 稿。")

    db_session.expire_all()
    total = (
        db_session.query(NodeRevision).filter_by(node_id=node_id).count()
    )
    assert total == MAX_REVISIONS

    latest = _revisions(client, node_id)
    assert len(latest) == MAX_REVISIONS
    restored = client.post(
        f"{NODES_URL}/{node_id}/revisions/{latest[-1]['id']}:restore",
        json={"idempotency_key": "restore-cap"},
    )
    assert restored.status_code == 200, restored.text

    db_session.expire_all()
    assert (
        db_session.query(NodeRevision).filter_by(node_id=node_id).count()
        == MAX_REVISIONS
    )