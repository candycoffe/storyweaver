"""长篇故事线（方案 §3.4）：只读、分支不串线、状态可区分。

四条验收各自对应一组断言：

1. **分支过滤无串线**——另一个分支上的事实不进当前路径的视图；
2. **事实可跳转来源**——每条事实带着 valid_from_node 与它在路径上的序号；
3. **计划/推断/已确认状态可区分**——事实看 confidence、伏笔看 state；
4. **大纲覆盖可见**——还没写到的大纲条目 covered=False。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services import ledger
from app.services.storyline import build_storyline

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "故事线") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(
    client: TestClient, project_id: str, title: str, parent_id: str | None = None
) -> dict:
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={
            "title": title,
            "summary": title + "的一句话",
            "core": "推进",
            "content": "正文",
            "parent_id": parent_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _select(client: TestClient, node_id: str) -> None:
    """把节点设为当前路径末端：新建节点不会自动选中，故事线只看当前路径。"""
    response = client.post("/api/v1/nodes/" + node_id + "/select")
    assert response.status_code == 200, response.text


def _storyline(client: TestClient, project_id: str) -> dict:
    response = client.get(PROJECTS_URL + "/" + project_id + "/storyline")
    assert response.status_code == 200, response.text
    return response.json()


def test_storyline_lists_path_in_order(client: TestClient) -> None:
    """路径节点按顺序返回，带「有没有正文」。"""
    project_id = _project(client)
    first = _node(client, project_id, "第一章")
    second = _node(client, project_id, "第二章", first["id"])
    _select(client, second["id"])

    body = _storyline(client, project_id)
    assert [item["title"] for item in body["path"]] == ["第一章", "第二章"]
    assert [item["index"] for item in body["path"]] == [1, 2]
    assert all(item["has_content"] for item in body["path"])
    assert body["counts"]["nodes"] == 2
    assert body["counts"]["nodes_without_content"] == 0
    assert second["id"] == body["path"][1]["id"]


def test_storyline_marks_nodes_without_content(client: TestClient) -> None:
    """没写正文的节点要能被看出来——覆盖面板就是干这个的。"""
    project_id = _project(client)
    first = _node(client, project_id, "第一章")
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={"title": "第二章", "summary": "空的", "parent_id": first["id"]},
    )
    assert response.status_code == 201, response.text
    _select(client, response.json()["id"])

    body = _storyline(client, project_id)
    assert body["counts"]["nodes_without_content"] == 1
    assert body["path"][1]["has_content"] is False


def test_storyline_does_not_leak_other_branch(
    client: TestClient, session_factory
) -> None:
    """分支过滤无串线：另一个分支上的事实不进当前路径。"""
    project_id = _project(client)
    root = _node(client, project_id, "根")
    left = _node(client, project_id, "左分支", root["id"])
    right = _node(client, project_id, "右分支", root["id"])

    # 选中左分支，并在右分支上写一条事实。
    selected = client.post("/api/v1/nodes/" + left["id"] + "/select")
    assert selected.status_code == 200, selected.text

    from app.models import Node, Project

    with session_factory() as session:
        project = session.get(Project, project_id)
        right_node = session.get(Node, right["id"])
        assert project is not None and right_node is not None
        ledger.write_fact(
            session,
            project,
            right_node,
            {
                "subject_type": "character",
                "subject_name": "只在右分支的人",
                "predicate": "status",
                "value": "不该出现在左分支",
            },
            source="author",
        )
        session.commit()

    body = _storyline(client, project_id)
    # 跨分支的旧事实在 ledger 里仍然有效（valid_at_node 的既有设计），
    # 所以这里不删它，只标 on_path=False——视图默认不显示（E2E 断言）。
    leaked = next(
        item for item in body["facts"] if item["subject_name"] == "只在右分支的人"
    )
    assert leaked["on_path"] is False
    assert body["counts"]["off_path_facts"] == 1
    # 当前路径上的事实不受影响
    on_path_subjects = {
        item["subject_name"] for item in body["facts"] if item["on_path"]
    }
    assert "只在右分支的人" not in on_path_subjects
    # 筛选维度也不能串线：岔路上的名字不该出现在角色清单里。
    assert "只在右分支的人" not in body["characters"], body["characters"]
    specific_left=client.get(PROJECTS_URL+"/"+project_id+"/storyline",params={"node_id":left["id"]}).json()
    specific_right=client.get(PROJECTS_URL+"/"+project_id+"/storyline",params={"node_id":right["id"]}).json()
    assert "只在右分支的人" not in {x["subject_name"] for x in specific_left["facts"]}
    assert specific_right["path"][-1]["id"]==right["id"]
    assert "只在右分支的人" in specific_right["characters"]
    assert all(x["on_path"] for x in specific_right["facts"])



def test_storyline_fact_carries_source_node(
    client: TestClient, session_factory
) -> None:
    """事实可跳转来源：带 node_id 与它在路径上的序号。"""
    project_id = _project(client)
    first = _node(client, project_id, "第一章")
    second = _node(client, project_id, "第二章", first["id"])
    _select(client, second["id"])

    from app.models import Node, Project

    with session_factory() as session:
        project = session.get(Project, project_id)
        node = session.get(Node, first["id"])
        assert project is not None and node is not None
        ledger.write_fact(
            session,
            project,
            node,
            {
                "subject_type": "character",
                "subject_name": "林默",
                "predicate": "status",
                "value": "右手受伤",
            },
            source="author",
        )
        session.commit()

    body = _storyline(client, project_id)
    fact = next(item for item in body["facts"] if item["subject_name"] == "林默")
    assert fact["valid_from_node"] == first["id"]
    assert fact["valid_from_index"] == 1
    # 模型/作者的确定性事实取值是 "fact"（另见 models.ck_facts_confidence）。
    assert fact["confidence"] == "fact"
    assert fact["on_path"] is True


def test_storyline_distinguishes_inferred_facts(
    client: TestClient, session_factory
) -> None:
    """推断的事实必须能一眼看出来（区别于已确认）。"""
    project_id = _project(client)
    node = _node(client, project_id, "第一章")

    from app.models import Node, Project

    with session_factory() as session:
        project = session.get(Project, project_id)
        node_row = session.get(Node, node["id"])
        assert project is not None and node_row is not None
        ledger.write_fact(
            session,
            project,
            node_row,
            {
                "subject_type": "character",
                "subject_name": "苏眠",
                "predicate": "location",
                "value": "可能去了旧码头",
                "confidence": "inferred",
            },
            source="ai",
        )
        session.commit()

    body = _storyline(client, project_id)
    fact = next(item for item in body["facts"] if item["subject_name"] == "苏眠")
    assert fact["confidence"] == "inferred"
    assert body["counts"]["inferred_facts"] == 1


def test_storyline_lists_characters_for_filtering(
    client: TestClient, session_factory
) -> None:
    """按角色筛选要有名字清单：来自事实主体与关系两端，去重保序。"""
    project_id = _project(client)
    node = _node(client, project_id, "第一章")

    from app.models import Node, Project

    with session_factory() as session:
        project = session.get(Project, project_id)
        node_row = session.get(Node, node["id"])
        assert project is not None and node_row is not None
        for name in ("林默", "苏眠"):
            ledger.write_fact(
                session,
                project,
                node_row,
                {
                    "subject_type": "character",
                    "subject_name": name,
                    "predicate": "status",
                    "value": "在场",
                },
                source="author",
            )
        ledger.write_relation(
            session,
            project,
            node_row,
            {
                "a_name": "林默",
                "b_name": "守夜人",
                "surface": "主顾",
                "true_relation": "",
                "known_by": {},
                "facade": False,
            },
            source="author",
        )
        session.commit()

    body = _storyline(client, project_id)
    # 排序输出：同一秒创建的事实顺序由随机 uuid 决定，不排序会漂。
    assert body["characters"] == sorted(["林默", "苏眠", "守夜人"]), body["characters"]
    # 去重：林默同时出现在事实与关系里，只能算一个。
    assert len(body["characters"]) == 3


def test_storyline_event_carries_related_names(
    client: TestClient, session_factory
) -> None:
    """伏笔要带关联人物名：关键词不一定写人名，按角色筛不到就漏了。"""
    project_id = _project(client)
    node = _node(client, project_id, "第一章")

    from app.models import Node, Project

    with session_factory() as session:
        project = session.get(Project, project_id)
        node_row = session.get(Node, node["id"])
        assert project is not None and node_row is not None
        ledger.write_event(
            session,
            project,
            node_row,
            {
                "kind": "foreshadow",
                "description": "断剑的来历",
                "keywords": ["断剑"],
                "related": ["林默"],
                "state": "planted",
            },
        )
        session.commit()

    body = _storyline(client, project_id)
    event = next(item for item in body["events"] if item["description"] == "断剑的来历")
    assert event["related"] == ["林默"]
    assert body["characters"] == []


def test_storyline_outline_coverage(client: TestClient) -> None:
    """大纲覆盖：写到的 covered=True，没写到的 False。"""
    project_id = _project(client)
    saved = client.put(
        PROJECTS_URL + "/" + project_id + "/outline",
        json={"items": [{"text": "开端"}, {"text": "结局"}]},
    )
    assert saved.status_code == 200, saved.text
    first_item = saved.json()["items"][0]["id"]
    node = _node(client, project_id, "第一章")
    client.patch(
        "/api/v1/nodes/" + node["id"], json={"outline_item_id": first_item}
    )

    body = _storyline(client, project_id)
    assert [item["covered"] for item in body["outline"]] == [True, False]
    assert body["counts"]["outline_items"] == 2
    assert body["counts"]["uncovered_outline_items"] == 1
    assert body["path"][0]["outline_index"] == 1
    assert body["path"][0]["outline_text"] == "开端"


def test_storyline_event_marks_due(client: TestClient, session_factory) -> None:
    """到计划回收点的伏笔标 due；状态本身照原样返回（planned / planted）。"""
    project_id = _project(client)
    first = _node(client, project_id, "第一章")
    second = _node(client, project_id, "第二章", first["id"])
    _select(client, second["id"])

    from app.models import Node, Project

    with session_factory() as session:
        project = session.get(Project, project_id)
        node = session.get(Node, first["id"])
        target = session.get(Node, second["id"])
        assert project is not None and node is not None and target is not None
        ledger.write_event(
            session,
            project,
            node,
            {
                "kind": "foreshadow",
                "description": "断剑的来历",
                "keywords": ["断剑"],
                "state": "planned",
                "planned_reveal_node": target.id,
            },
        )
        session.commit()

    body = _storyline(client, project_id)
    event = next(item for item in body["events"] if item["description"] == "断剑的来历")
    assert event["state"] == "planned"
    assert event["planned_reveal_index"] == 2
    assert event["due"] is True
    assert event["keywords"] == ["断剑"]
    assert body["counts"]["open_events"] == 1
    assert body["counts"]["due_events"] == 1


def test_storyline_exposes_summary_status(client: TestClient) -> None:
    """故事线要能看出每个节点的摘要状态：未生成 / 可用 / 已过期。"""
    project_id = _project(client)
    node = _node(client, project_id, "第一章")
    _select(client, node["id"])

    body = _storyline(client, project_id)
    assert body["path"][0]["summary_status"] == "none"
    assert body["path"][0]["chapter_summary"] is None

    # 正文太短不生成摘要：这也是「未生成」的一种，不该报错整页。
    short = _storyline(client, project_id)
    assert short["path"][0]["summary_status"] == "none"


def test_storyline_summary_status_turns_stale_after_edit(
    client: TestClient, session_factory
) -> None:
    """正文一变，故事线里的摘要标成 stale。"""
    project_id = _project(client)
    node = _node(client, project_id, "第一章")
    _select(client, node["id"])
    long_body = "雨从钟楼落下。" * 40
    client.patch("/api/v1/nodes/" + node["id"], json={"content": long_body})

    from app.models import Node, Project
    from app.services import summaries

    with session_factory() as session:
        project = session.get(Project, project_id)
        node_row = session.get(Node, node["id"])
        assert project is not None and node_row is not None
        summaries.store(
            session,
            project,
            node_row,
            summary="这一章里主角确认了线索。",
            revision_id=None,
        )
        session.commit()

    fresh = _storyline(client, project_id)
    assert fresh["path"][0]["summary_status"] == "active"
    assert fresh["path"][0]["chapter_summary"] == "这一章里主角确认了线索。"

    client.patch("/api/v1/nodes/" + node["id"], json={"content": long_body + "又一句。"})
    stale = _storyline(client, project_id)
    assert stale["path"][0]["summary_status"] == "stale"

def test_storyline_of_empty_project_is_empty(client: TestClient) -> None:
    """空项目不报错：所有集合为空，计数为零。"""
    project_id = _project(client)
    body = _storyline(client, project_id)
    assert body["path"] == []
    assert body["outline"] == []
    assert body["facts"] == []
    assert body["counts"]["nodes"] == 0


def test_storyline_unknown_project_is_404(client: TestClient) -> None:
    response = client.get(PROJECTS_URL + "/nope/storyline")
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_storyline_sees_unflushed_node_and_summary_changes(
    client: TestClient, session_factory
) -> None:
    """未提交的节点/摘要改动仍按 identity map 可见（列查询快路径必须回退 ORM）。"""
    project_id = _project(client)
    first = _node(client, project_id, "第一章")
    second = _node(client, project_id, "第二章", first["id"])
    _select(client, second["id"])

    from app.models import Node, NodeSummary, Project, new_id, utc_now_iso
    from app.services.ledger_sync import content_hash

    with session_factory() as session:
        project = session.get(Project, project_id)
        first_node = session.get(Node, first["id"])
        second_node = session.get(Node, second["id"])
        assert project is not None and first_node is not None and second_node is not None
        summary = NodeSummary(
            id=new_id(),
            project_id=project_id,
            node_id=second["id"],
            revision_id=None,
            source_hash=content_hash(second_node.content),
            summary="已保存摘要",
            source_refs_json="[]",
            status="active",
            content_generation=second_node.content_generation,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        session.add(summary)
        session.commit()

        first_node.title = "未提交的标题"
        second_node.content = "  \n"
        summary.status = "stale"
        summary.summary = "未提交的摘要"
        body = build_storyline(session, project)
        assert body.path[0].title == "未提交的标题"
        assert body.path[1].has_content is False
        assert body.path[1].summary_status == "stale"
        assert body.path[1].chapter_summary == "未提交的摘要"
