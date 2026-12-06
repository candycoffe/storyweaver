"""章节状态摘要（方案 §4 C2）：派生、可失效、不冒充 Canon。

四条不变量：

1. 同一份正文（hash 相同）重复生成 → 复用，不调模型；
2. 正文一变 → 旧摘要立刻 stale，且不覆盖旧记录（能回看上一版）；
3. 太短的正文不摘要（摘要比正文还长没有意义）；
4. 摘要是派生内容：不写正文、不写版本。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services import summaries

PROJECTS_URL = "/api/v1/projects"
SHORT = "太短"
BODY = "雨从钟楼落下。" * 40


def _project(client: TestClient) -> str:
    response = client.post(PROJECTS_URL, json={"title": "摘要"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(
    client: TestClient, project_id: str, title: str = "第一章", content: str = BODY
) -> dict:
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={"title": title, "summary": "开端", "core": "推进", "content": content},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _generate(client: TestClient, node_id: str):
    return client.post("/api/v1/nodes/" + node_id + "/summary")


def test_target_range_follows_length_tiers() -> None:
    """方案分档：≤1500 / 1501–4000 / 更长各一档。"""
    assert summaries.target_range(900) == (120, 180)
    assert summaries.target_range(1500) == (120, 180)
    assert summaries.target_range(1501) == (180, 300)
    assert summaries.target_range(9000) == (240, 360)


def test_short_content_is_refused(client: TestClient) -> None:
    """正文太短不生成，并说清为什么。"""
    project_id = _project(client)
    node = _node(client, project_id, content=SHORT)
    response = _generate(client, node["id"])
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "SUMMARY_CONTENT_TOO_SHORT"


def test_generate_then_reuse_same_hash(client: TestClient) -> None:
    """同一份正文第二次生成直接复用，不调模型。"""
    project_id = _project(client)
    node = _node(client, project_id)

    first = _generate(client, node["id"])
    assert first.status_code == 200, first.text
    assert first.json()["reused"] is False
    assert first.json()["summary"]["status"] == "active"
    assert first.json()["summary"]["summary"]

    second = _generate(client, node["id"])
    assert second.status_code == 200, second.text
    assert second.json()["reused"] is True
    assert second.json()["summary"]["id"] == first.json()["summary"]["id"]
    # 复用不产生新调用记录之外的副作用：meta 为空。
    assert second.json()["meta"] is None


def test_content_change_marks_summary_stale(client: TestClient) -> None:
    """正文一变，旧摘要立刻 stale，且旧记录仍可读。"""
    project_id = _project(client)
    node = _node(client, project_id)
    created = _generate(client, node["id"])
    assert created.status_code == 200, created.text

    patched = client.patch(
        "/api/v1/nodes/" + node["id"],
        json={"content": BODY + "另有一句新的。"},
    )
    assert patched.status_code == 200, patched.text

    latest = client.get("/api/v1/nodes/" + node["id"] + "/summary")
    assert latest.status_code == 200, latest.text
    assert latest.json()["status"] == "stale"

    # 再生成一次：产生新记录，旧记录留着。
    again = _generate(client, node["id"])
    assert again.status_code == 200, again.text
    assert again.json()["reused"] is False
    assert again.json()["summary"]["status"] == "active"
    assert again.json()["summary"]["id"] != created.json()["summary"]["id"]


def test_summary_does_not_touch_content_or_revisions(client: TestClient) -> None:
    """摘要不写正文、不产生版本：它是派生内容。"""
    project_id = _project(client)
    node = _node(client, project_id)
    _generate(client, node["id"])

    tree = client.get(PROJECTS_URL + "/" + project_id + "/tree").json()
    row = next(item for item in tree["nodes"] if item["id"] == node["id"])
    assert row["content"] == BODY

    revisions = client.get("/api/v1/nodes/" + node["id"] + "/revisions").json()
    assert revisions["revisions"] == []


def test_summary_without_one_returns_null(client: TestClient) -> None:
    """没生成过就返回 null，前端据此显示「未生成」。"""
    project_id = _project(client)
    node = _node(client, project_id)
    response = client.get("/api/v1/nodes/" + node["id"] + "/summary")
    assert response.status_code == 200, response.text
    assert response.json() is None


def test_retrieval_attaches_summary(client: TestClient, session_factory) -> None:
    """检索命中要带摘要与状态；没摘要的节点不带这两个字段。"""
    project_id = _project(client)
    # 根节点本身就是活动路径，不用再 select；也避免多节点撞「每项目唯一根」。
    first = _node(client, project_id, "第一章")
    body = "断剑的来历。" * 40
    client.patch("/api/v1/nodes/" + first["id"], json={"content": body})

    from app.models import Node, Project
    from app.services import summaries

    with session_factory() as session:
        project = session.get(Project, project_id)
        row = session.get(Node, first["id"])
        assert project is not None and row is not None
        summaries.store(
            session, project, row,
            summary="第一章：主角发现了断剑。",
            revision_id=None,
        )
        session.commit()

    from app.services.retrieval import search_paths

    with session_factory() as session:
        result = search_paths(
            session,
            project_id=project_id,
            path_ids=[first["id"]],
            query="断剑",
            limit=5,
        )
    hit = next(item for item in result.matches if item.node_id == first["id"])
    assert hit.summary == "第一章：主角发现了断剑。"
    assert hit.summary_status == "active"
    payload = hit.as_dict()
    assert payload["summary_status"] == "active"


def test_retrieval_without_summary_omits_fields(
    client: TestClient, session_factory
) -> None:
    """没有摘要的命中不带 summary 字段——避免下游当成「空摘要」。"""
    project_id = _project(client)
    first = _node(client, project_id, "第一章")
    client.patch(
        "/api/v1/nodes/" + first["id"],
        json={"content": "铜铃响了一声。" * 40},
    )

    from app.services.retrieval import search_paths

    with session_factory() as session:
        result = search_paths(
            session,
            project_id=project_id,
            path_ids=[first["id"]],
            query="铜铃",
            limit=5,
        )
    hit = result.matches[0]
    assert hit.summary is None
    assert "summary" not in hit.as_dict()

def test_unknown_node_is_404(client: TestClient) -> None:
    response = _generate(client, "nope")
    assert response.status_code == 404, response.text


def test_mark_stale_only_touches_active_rows(
    client: TestClient, session_factory
) -> None:
    """已经 stale 的不会被重复计数/改写。"""
    project_id = _project(client)
    node = _node(client, project_id)
    _generate(client, node["id"])
    client.patch("/api/v1/nodes/" + node["id"], json={"content": BODY + "改一句。"})

    with session_factory() as session:
        assert summaries.mark_stale(session, node["id"]) == 0
        session.rollback()
