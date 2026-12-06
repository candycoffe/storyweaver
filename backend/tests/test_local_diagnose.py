"""§3.9 诊断模式：只给意见，不改稿。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.errors import AppError
from app.models import Node, NodeRevision
from app.services import local_edit


def _project(client: TestClient, title: str = "诊断") -> str:
    response = client.post("/api/v1/projects", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(client: TestClient, project_id: str, content: str) -> str:
    response = client.post(
        f"/api/v1/projects/{project_id}/nodes",
        json={
            "title": "第一章",
            "summary": "摘要",
            "core": "核心",
            "content": content,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


CONTENT = "雨从钟楼落下。他站在门口很久。风把灯吹灭了，他还在门口站着。"


def test_diagnose_returns_issues_that_point_at_source(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, CONTENT)
    response = client.post(
        f"/api/v1/nodes/{node_id}/content:diagnose",
        json={"selection_start": 0, "selection_end": len(CONTENT)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]
    assert len(body["issues"]) >= 2
    assert body["meta"]["model"]
    for item in body["issues"]:
        assert item["kind"]
        assert item["comment"]
        if item["quote_matched"]:
            assert item["quote"] in CONTENT
    # fake provider 从提示词里抠选中片段的首句当 quote，必然指得回原文；
    # 如果这里为 False，说明 quote 与 selected 不是同一份文本。
    assert any(item["quote_matched"] for item in body["issues"]), body["issues"]


def test_diagnose_never_writes_content_or_revision(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, CONTENT)
    with session_factory() as session:
        before = session.get(Node, node_id)
        assert before is not None
        before_revisions = (
            session.query(NodeRevision).filter_by(node_id=node_id).count()
        )
    response = client.post(
        f"/api/v1/nodes/{node_id}/content:diagnose",
        json={"selection_start": 0, "selection_end": len(CONTENT)},
    )
    assert response.status_code == 200, response.text
    with session_factory() as session:
        after = session.get(Node, node_id)
        assert after is not None
        assert after.content == CONTENT
        after_revisions = (
            session.query(NodeRevision).filter_by(node_id=node_id).count()
        )
        assert after_revisions == before_revisions


def test_diagnose_rejects_bad_range_and_empty_selection(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, CONTENT)
    out_of_range = client.post(
        f"/api/v1/nodes/{node_id}/content:diagnose",
        json={"selection_start": 0, "selection_end": len(CONTENT) + 10},
    )
    assert out_of_range.status_code == 422
    assert out_of_range.json()["error"]["code"] == "LOCAL_EDIT_RANGE_INVALID"

    # 只选空格：没有可诊断的内容，不能拿模型给它编意见。
    space_at = CONTENT.find(" ")
    if space_at >= 0:
        blank = client.post(
            f"/api/v1/nodes/{node_id}/content:diagnose",
            json={"selection_start": space_at, "selection_end": space_at + 1},
        )
        assert blank.status_code == 422
        assert blank.json()["error"]["code"] == "LOCAL_EDIT_SELECTION_EMPTY"


def test_diagnose_requires_content(client: TestClient) -> None:
    project_id = _project(client)
    node_id = _node(client, project_id, "")
    response = client.post(
        f"/api/v1/nodes/{node_id}/content:diagnose",
        json={"selection_start": 0, "selection_end": 3},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CONTENT_REQUIRED"


# --- 归一化：不信任条数、不信任引用、不许空手而归 -------------------------


def test_normalize_keeps_unmatched_quote_but_flags_it() -> None:
    parsed = {
        "summary": "总评",
        "issues": [
            {"kind": "节奏", "quote": "他站在门口很久。", "comment": "太长", "fix": "拆开"},
            {"kind": "用词", "quote": "原文里没有这句", "comment": "重复", "fix": "换掉"},
        ],
    }
    summary, issues, dropped = local_edit.normalize_diagnoses(parsed, CONTENT)
    assert summary == "总评"
    assert [item.quote_matched for item in issues] == [True, False]
    # 指不回原文的意见保留（作者自己判断），但要标出来。
    assert issues[1].quote == "原文里没有这句"
    assert dropped == 0


def test_normalize_matches_quote_across_line_breaks() -> None:
    selection = "第一行。\n第二行。"
    parsed = {
        "summary": "",
        "issues": [
            {"kind": "视角", "quote": "第一行。 第二行。", "comment": "换行被吃掉了"},
        ],
    }
    _summary, issues, _dropped = local_edit.normalize_diagnoses(parsed, selection)
    assert issues[0].quote_matched is True


def test_normalize_raises_when_nothing_matches() -> None:
    parsed = {
        "summary": "看起来不错",
        "issues": [
            {"kind": "节奏", "quote": "原文里没有这句", "comment": "说点什么"},
        ],
    }
    with pytest.raises(AppError) as excinfo:
        local_edit.normalize_diagnoses(parsed, CONTENT)
    assert excinfo.value.code == "LOCAL_DIAGNOSE_EMPTY"


def test_normalize_caps_and_dedupes_issues() -> None:
    quote = "他站在门口很久。"
    parsed = {
        "summary": "",
        "issues": [
            {"kind": "节奏", "quote": quote, "comment": "同一个说法"}
            for _ in range(9)
        ]
        + [
            {"kind": "用词", "quote": "风把灯吹灭了", "comment": "换个动词"}
        ],
    }
    _summary, issues, _dropped = local_edit.normalize_diagnoses(parsed, CONTENT)
    assert len(issues) == 2  # 8 条重复合并成 1 条 + 1 条不同
    assert issues[0].quote_matched is True


def test_normalize_drops_items_without_quote_or_comment() -> None:
    parsed = {
        "summary": "",
        "issues": [
            {"kind": "节奏", "quote": "", "comment": "没有引用"},
            {"kind": "节奏", "quote": "雨从钟楼落下。", "comment": ""},
            {"kind": "节奏", "quote": "雨从钟楼落下。", "comment": "可以拆开"},
        ],
    }
    _summary, issues, dropped = local_edit.normalize_diagnoses(parsed, CONTENT)
    assert len(issues) == 1
    assert dropped == 2
