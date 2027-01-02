"""长篇读接口的查询次数回归：行数增长时 SQL 次数必须是常数级，不再退化成 N+1。

夹具：36 章正文 + 72 个候选叶子（每章 2 个）+ 路径与分支上的台账条目。
旧实现中搜索 / 导出 / 台账 / 大纲会按路径节点逐条发 SELECT（约 100+ 次），
故事线 / 建卡候选会按叶子数重放（约 700+ 次）；这里用上界锁住现在的常数级。
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import event

from app.models import Node, Project
from app.services import ledger

PROJECTS_URL = "/api/v1/projects"


def _node(client: TestClient, project_id: str, title: str, parent_id: str | None = None) -> dict:
    response = client.post(
        PROJECTS_URL + "/" + project_id + "/nodes",
        json={
            "title": title,
            "summary": title + "的一句话",
            "core": "推进",
            "content": "黎澜沿着河岸走，青瓷瓶在包袱里轻响。" * 8,
            "parent_id": parent_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _select(client: TestClient, node_id: str) -> None:
    response = client.post("/api/v1/nodes/" + node_id + "/select")
    assert response.status_code == 200, response.text


def _build_project(client: TestClient, session_factory) -> tuple[str, str]:
    response = client.post(PROJECTS_URL, json={"title": "查询次数回归"})
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    root = _node(client, project_id, "根")
    chain = [root["id"]]
    parent_id = root["id"]
    for index in range(35):
        child = _node(client, project_id, f"第{index + 1}章", parent_id)
        _select(client, child["id"])
        chain.append(child["id"])
        parent_id = child["id"]
    for index in range(1, len(chain)):
        for slot in range(2):
            _node(client, project_id, f"候选{index}-{slot}", chain[index - 1])
    leaf = _node(client, project_id, "岔路写手", chain[10])
    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        for index in range(0, 30, 3):
            node = session.get(Node, chain[index])
            assert node is not None
            ledger.write_fact(
                session, project, node,
                {"subject_type": "character", "subject_name": f"人物{index}", "predicate": "持有", "value": f"物品{index}"},
                source="author",
            )
        leaf_node = session.get(Node, leaf["id"])
        assert leaf_node is not None
        ledger.write_fact(
            session, project, leaf_node,
            {"subject_type": "character", "subject_name": "岔路写手", "predicate": "持有", "value": "只在此分支"},
            source="author",
        )
        ledger.write_relation(
            session, project, session.get(Node, chain[5]),
            {"a_name": "人物0", "b_name": "人物3", "surface": "同伴", "true_relation": "", "known_by": {}, "facade": False},
            source="author",
        )
        ledger.write_event(
            session, project, session.get(Node, chain[4]),
            {"kind": "foreshadow", "description": "青瓷瓶的来历", "keywords": ["青瓷瓶"], "related": ["人物3"], "state": "planted"},
            source="author",
        )
        session.commit()
    return project_id, chain[-1]


def test_longform_endpoints_keep_bounded_select_counts(client: TestClient, session_factory) -> None:
    project_id, last_id = _build_project(client, session_factory)
    engine = session_factory.kw["bind"]

    def count_selects(method: str, path: str, body: dict | None = None) -> int:
        statements: list[str] = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(engine, "before_cursor_execute", capture)
        try:
            statements.clear()
            if method == "GET":
                response = client.get(path)
            else:
                response = client.post(path, json=body)
            assert response.status_code == 200, (path, response.status_code, response.text[:200])
            return len(statements)
        finally:
            event.remove(engine, "before_cursor_execute", capture)

    bounds = [
        ("GET", "/api/v1/projects", None, 15),
        ("GET", f"{PROJECTS_URL}/{project_id}/tree?include_content=false", None, 8),
        ("GET", f"{PROJECTS_URL}/{project_id}/search?q=青瓷瓶&scope=path", None, 12),
        ("GET", f"{PROJECTS_URL}/{project_id}/search?q=青瓷瓶&scope=history", None, 12),
        ("GET", f"{PROJECTS_URL}/{project_id}/export/check", None, 15),
        ("GET", f"{PROJECTS_URL}/{project_id}/export/preview", None, 15),
        ("GET", f"{PROJECTS_URL}/{project_id}/storyline", None, 30),
        ("GET", f"{PROJECTS_URL}/{project_id}/ledger", None, 25),
        ("GET", f"{PROJECTS_URL}/{project_id}/outline", None, 12),
        ("GET", f"{PROJECTS_URL}/{project_id}/setting-items:derive", None, 30),
        ("POST", f"/api/v1/nodes/{last_id}/content:generate", {"preview": True}, 45),
    ]
    counts: dict[str, int] = {}
    for method, path, body, bound in bounds:
        key = path.split("/api/v1/")[-1]
        count = count_selects(method, path, body)
        counts[key] = count
        assert count < bound, f"{key} 发了 {count} 条 SELECT（上界 {bound}）"
    # 叶子 / 节点很多的场景下这些数字应当明显小于旧实现的 100–700 条。
    assert counts[f"projects/{project_id}/storyline"] < 30
