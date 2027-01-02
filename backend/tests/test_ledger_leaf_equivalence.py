"""等价性回归：台账叶子分支优化后，结果必须与逐叶子完整重放逐条一致。

覆盖：孤儿（无来源节点）项目级事实、路径上后续覆盖导致的截止、
候选叶子上写入、多级岔路深层叶子、事件回收（recovered）、同父兄弟
叶子缓存、未版本化原始行（同深度冲突 / 推断 vs 事实）。
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Node, Project
from app.path_service import compute_active_path
from app.services import ledger, setting_derive
from app.services.storyline import build_storyline

PROJECTS_URL = "/api/v1/projects"


def _project(client: TestClient, title: str = "等价性") -> str:
    response = client.post(PROJECTS_URL, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _node(client: TestClient, project_id: str, title: str, parent_id: str | None = None) -> dict:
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
    response = client.post("/api/v1/nodes/" + node_id + "/select")
    assert response.status_code == 200, response.text


def _naive_storyline_rows(session, project: Project):
    path = compute_active_path(session, project.id)
    indexes = {node.id: index for index, node in enumerate(path)}
    current_id = path[-1].id if path else None
    facts, relations, events = ledger.collect_valid(
        session, project.id, path, current_id
    )
    active_id_sets = (
        {row.id for row in facts},
        {row.id for row in relations},
        {row.id for row in events},
    )
    nodes = list(session.scalars(select(Node).where(Node.project_id == project.id)))
    parents = {row.parent_id for row in nodes}
    leaves = [row for row in nodes if row.id not in parents and row.id not in indexes]
    for leaf in sorted(leaves, key=lambda row: row.id):
        other = ledger.collect_valid(session, project.id, [], leaf.id)
        for selected, candidates in zip((facts, relations, events), other):
            ids = {row.id for row in selected}
            selected.extend(
                row
                for row in candidates
                if row.id not in ids
                and (
                    getattr(row, "valid_from_node", None)
                    or getattr(row, "planted_node", None)
                    or getattr(row, "recovered_node", None)
                    or leaf.id
                )
                not in indexes
            )
    return facts, relations, events, active_id_sets


def _naive_candidate_rows(session, project: Project):
    path = compute_active_path(session, project.id)
    facts, relations, events = ledger.collect_valid(
        session,
        project.id,
        path,
        path[-1].id if path else None,
        include_recovered=True,
    )
    nodes = list(
        session.scalars(
            select(Node)
            .where(Node.project_id == project.id)
            .order_by(Node.order_index, Node.created_at, Node.id)
        )
    )
    parents = {node.parent_id for node in nodes}
    selected_ids = {node.id for node in path}
    for leaf in sorted(
        (node for node in nodes if node.id not in parents and node.id not in selected_ids),
        key=lambda node: node.id,
    ):
        others = ledger.collect_valid(
            session, project.id, [], leaf.id, include_recovered=True
        )
        for selected, candidates in zip((facts, relations, events), others):
            ids = {row.id for row in selected}
            selected.extend(row for row in candidates if row.id not in ids)
    return facts, relations, events


def _optimized_candidate_rows(session, project: Project):
    inputs = ledger.ledger_inputs(session, project.id)
    path = compute_active_path(session, project.id)
    node_rows = session.execute(
        select(Node.id, Node.parent_id, Node.title)
        .where(Node.project_id == project.id)
        .order_by(Node.order_index, Node.created_at, Node.id)
    ).all()
    return setting_derive._collect_ledger_rows(
        session, project, inputs, path, None, node_rows
    )


def _fact_sig(row):
    return (
        row.id, row.subject_type, row.subject_name, row.predicate, row.value,
        row.status, row.confidence, row.valid_from_node, row.valid_to_node, row.source,
    )


def _relation_sig(row):
    return (
        row.id, row.a_name, row.b_name, row.surface, row.true_relation,
        row.facade, row.valid_from_node, row.valid_to_node, row.status,
    )


def _event_sig(row):
    return (
        row.id, row.kind, row.description, row.state, row.planted_node,
        row.planned_reveal_node, row.recovered_node, row.related_json, row.review_count,
    )


def _assert_storyline_equivalent(session, project: Project) -> None:
    body = build_storyline(session, project)
    naive_facts, naive_relations, naive_events, active_sets = _naive_storyline_rows(
        session, project
    )
    fact_ids, relation_ids, event_ids = active_sets
    assert [item.id for item in body.facts] == [row.id for row in naive_facts]
    assert [item.on_path for item in body.facts] == [row.id in fact_ids for row in naive_facts]
    assert [item.id for item in body.relations] == [row.id for row in naive_relations]
    assert [item.on_path for item in body.relations] == [row.id in relation_ids for row in naive_relations]
    assert [item.id for item in body.events] == [row.id for row in naive_events]
    assert [item.on_path for item in body.events] == [row.id in event_ids for row in naive_events]
    assert body.counts.facts == len(naive_facts)
    assert body.counts.relations == len(naive_relations)
    assert body.counts.open_events == len(naive_events)


def _assert_candidates_equivalent(session, project: Project) -> None:
    naive = _naive_candidate_rows(session, project)
    optimized = _optimized_candidate_rows(session, project)
    signers = (_fact_sig, _relation_sig, _event_sig)
    for naive_rows, optimized_rows, signer in zip(naive, optimized, signers):
        assert [signer(row) for row in optimized_rows] == [signer(row) for row in naive_rows]

    expected_keys = set()
    facts, relations, events = naive
    for fact in facts:
        # 只有 world 事实的名字会被「世界规则不建卡」剔除（纯 world 桶跳过）。
        if fact.subject_type == "world":
            continue
        if (fact.subject_name or "").strip():
            expected_keys.add(setting_derive.normalize_name(fact.subject_name))
    for relation in relations:
        for name in (relation.a_name, relation.b_name):
            if (name or "").strip():
                expected_keys.add(setting_derive.normalize_name(name))
    for event in events:
        for name in setting_derive._string_list(event.related_json):
            if name.strip():
                expected_keys.add(setting_derive.normalize_name(name))
    items, stats = setting_derive.derive_candidates(session, project)
    assert {item.key for item in items} == expected_keys
    assert stats.total_entities == len(items)


def test_branch_leaf_equivalence_with_mixed_ledger(
    client: TestClient, session_factory
) -> None:
    project_id = _project(client)
    root = _node(client, project_id, "根")
    first = _node(client, project_id, "第一章", root["id"])
    second = _node(client, project_id, "第二章", first["id"])
    third = _node(client, project_id, "第三章", second["id"])
    _select(client, third["id"])

    # 候选叶子：同父兄弟 x1 / x1b / x1c，路径中段叶子 x2，多级岔路 x2 -> y -> z。
    x1 = _node(client, project_id, "岔路一", first["id"])
    x1b = _node(client, project_id, "岔路一乙", first["id"])
    x1c = _node(client, project_id, "岔路一丙", first["id"])
    x2 = _node(client, project_id, "岔路二", second["id"])
    y = _node(client, project_id, "深层", x2["id"])
    z = _node(client, project_id, "更深", y["id"])
    x3 = _node(client, project_id, "岔路三", third["id"])

    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        nodes = {
            name: session.get(Node, item["id"])
            for name, item in {
                "root": root, "first": first, "second": second, "third": third,
                "x1": x1, "x1b": x1b, "x1c": x1c, "x2": x2, "y": y, "z": z, "x3": x3,
            }.items()
        }
        assert all(node is not None for node in nodes.values())

        # 1) 项目级孤儿事实 + 路径第二章被新值覆盖（旧值在岔路叶子上可见）。
        ledger.write_fact(
            session, project, None,
            {"subject_type": "world", "subject_name": "世界规则", "predicate": "法则", "value": "守恒"},
            source="author",
        )
        ledger.write_fact(
            session, project, nodes["first"],
            {"subject_type": "character", "subject_name": "甲", "predicate": "持有", "value": "旧物"},
            source="author",
        )
        ledger.write_fact(
            session, project, nodes["third"],
            {"subject_type": "character", "subject_name": "甲", "predicate": "持有", "value": "新物"},
            source="author",
        )
        # 2) 路径中段事实与推断。
        ledger.write_fact(
            session, project, nodes["second"],
            {"subject_type": "character", "subject_name": "乙", "predicate": "location", "value": "河岸"},
            source="author",
        )
        ledger.write_fact(
            session, project, nodes["third"],
            {"subject_type": "character", "subject_name": "丙", "predicate": "状态", "value": "可疑", "confidence": "inferred"},
            source="ai",
        )
        # 3) 各分支上写入（含同父兄弟与多级深层）。
        ledger.write_fact(session, project, nodes["x1"], {"subject_type": "character", "subject_name": "岔路甲", "predicate": "持有", "value": "钥匙"}, source="author")
        ledger.write_fact(session, project, nodes["x1"], {"subject_type": "character", "subject_name": "岔路乙", "predicate": "持有", "value": "信"}, source="author")
        ledger.write_fact(session, project, nodes["x2"], {"subject_type": "character", "subject_name": "深处甲", "predicate": "持有", "value": "灯"}, source="author")
        ledger.write_fact(session, project, nodes["y"], {"subject_type": "character", "subject_name": "深层甲", "predicate": "持有", "value": "地图"}, source="author")
        ledger.write_fact(session, project, nodes["z"], {"subject_type": "character", "subject_name": "更深甲", "predicate": "持有", "value": "罗盘"}, source="author")
        ledger.write_fact(session, project, nodes["x3"], {"subject_type": "character", "subject_name": "末章岔路", "predicate": "持有", "value": "伞"}, source="author")
        # 4) 关系。
        ledger.write_relation(session, project, nodes["second"], {"a_name": "甲", "b_name": "乙", "surface": "同伴", "true_relation": "盟友", "known_by": {}, "facade": False}, source="author")
        ledger.write_relation(session, project, nodes["x1b"], {"a_name": "岔路甲", "b_name": "岔路乙", "surface": "主顾", "true_relation": "", "known_by": {}, "facade": False}, source="author")
        ledger.write_relation(session, project, nodes["z"], {"a_name": "深层甲", "b_name": "更深甲", "surface": "旧识", "true_relation": "", "known_by": {}, "facade": False}, source="author")
        # 5) 事件：路径上埋设、在第三章回收；分支埋设、在深层回收。
        planted, _ = ledger.write_event(session, project, nodes["first"], {"kind": "foreshadow", "description": "断剑的来历", "keywords": ["断剑"], "related": ["甲"], "state": "planted"}, source="author")
        ledger.write_event(session, project, nodes["third"], {"id": planted.id, "kind": "foreshadow", "description": "断剑的来历", "keywords": ["断剑"], "related": ["甲"], "state": "recovered"}, source="author")
        branch_event, _ = ledger.write_event(session, project, nodes["x2"], {"kind": "foreshadow", "description": "岔路伏笔", "keywords": ["灯"], "related": ["深处甲"], "state": "planted"}, source="author")
        ledger.write_event(session, project, nodes["y"], {"id": branch_event.id, "kind": "foreshadow", "description": "岔路伏笔", "keywords": ["灯"], "related": ["深层甲"], "state": "recovered"}, source="author")
        session.commit()

    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        _assert_storyline_equivalent(session, project)
        _assert_candidates_equivalent(session, project)


def test_equivalence_with_unversioned_raw_rows(client: TestClient, session_factory) -> None:
    """未版本化原始行（导入 / 旧适配器）：同深度冲突与未回收事件的推断。"""
    project_id = _project(client)
    root = _node(client, project_id, "根")
    first = _node(client, project_id, "第一章", root["id"])
    _select(client, first["id"])
    leaf = _node(client, project_id, "候选", first["id"])

    from app.models import NarrativeFact, NarrativeEvent, utc_now_iso, new_id

    now = utc_now_iso()

    def raw_fact(node_id, name, value, confidence="fact", source="author", status="active", cutoff=None):
        return NarrativeFact(
            id=new_id(), project_id=project_id, subject_type="character",
            subject_name=name, predicate="持有", value=value,
            valid_from_node=node_id, valid_to_node=cutoff, status=status,
            confidence=confidence, source=source, created_at=now, updated_at=now,
        )

    with session_factory() as session:
        # 同章同身份的原始事实：多值冲突 → 应被 "不可知则扣留" 规则拦下。
        session.add_all([
            raw_fact(root["id"], "同深度", "值一", confidence="inferred"),
            raw_fact(root["id"], "同深度", "值二", confidence="inferred"),
            raw_fact(root["id"], "判断", "推断", confidence="inferred", source="model_declared"),
            raw_fact(root["id"], "判断", "事实", confidence="fact", source="author"),
            raw_fact(None, "孤儿", "项目级"),
            raw_fact(first["id"], "截止", "旧", status="superseded", cutoff=first["id"]),
            raw_fact(leaf["id"], "叶子", "只在候选"),
        ])
        session.add(NarrativeEvent(
            id=new_id(), project_id=project_id, kind="foreshadow", description="无来源伏笔",
            keywords_json="[]", related_json="[\"无名氏\"]", state="planted",
            planted_node=None, planned_reveal_node=None, recovered_node=None,
            review_count=0, created_at=now, updated_at=now,
        ))
        session.commit()

    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        _assert_storyline_equivalent(session, project)
        _assert_candidates_equivalent(session, project)


def test_leaf_loops_use_bounded_queries(client: TestClient, session_factory) -> None:
    """多叶子场景只应有一次性快照查询：SQL 次数不随叶子数线性增长。"""
    from sqlalchemy import event

    project_id = _project(client)
    root = _node(client, project_id, "根")
    chain = [root["id"]]
    parent_id = root["id"]
    for index in range(30):
        child = _node(client, project_id, f"第{index}章", parent_id)
        _select(client, child["id"])
        chain.append(child["id"])
        parent_id = child["id"]
    leaf_count = 0
    for index in range(1, len(chain)):
        for slot in range(3):
            _node(client, project_id, f"候选{index}-{slot}", chain[index - 1])
            leaf_count += 1
    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        for index, node_id in enumerate(chain[:10]):
            node = session.get(Node, node_id)
            assert node is not None
            ledger.write_fact(
                session, project, node,
                {"subject_type": "character", "subject_name": f"人物{index}", "predicate": "持有", "value": f"物品{index}"},
                source="author",
            )
        session.commit()
    engine = session_factory.kw["bind"]

    def count_selects(action):
        statements: list[str] = []
        def capture(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)
        event.listen(engine, "before_cursor_execute", capture)
        try:
            with session_factory() as session:
                project = session.get(Project, project_id)
                assert project is not None
                statements.clear()
                action(session, project)
                return len(statements)
        finally:
            event.remove(engine, "before_cursor_execute", capture)

    assert leaf_count == 90
    assert count_selects(lambda s, p: build_storyline(s, p)) < 25
    assert count_selects(lambda s, p: setting_derive.derive_candidates(s, p)) < 25


def test_equivalence_when_only_clean_leaves(client: TestClient, session_factory) -> None:
    """项目级事实在路径后段被覆盖：干净叶子必须按分支点看到旧值。"""
    project_id = _project(client)
    root = _node(client, project_id, "根")
    first = _node(client, project_id, "第一章", root["id"])
    second = _node(client, project_id, "第二章", first["id"])
    _select(client, second["id"])
    _node(client, project_id, "候选甲", first["id"])
    _node(client, project_id, "候选乙", first["id"])
    _node(client, project_id, "候选丙", second["id"])

    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        node_first = session.get(Node, first["id"])
        node_second = session.get(Node, second["id"])
        assert node_first is not None and node_second is not None
        # 项目级关系 + 路径后段同身份竞争：干净叶子必须与逐叶子完整重放一致。
        ledger.write_fact(session, project, None, {"subject_type": "world", "subject_name": "潮汐", "predicate": "规律", "value": "日升夜落"}, source="author")
        ledger.write_fact(session, project, node_first, {"subject_type": "character", "subject_name": "丁", "predicate": "状态", "value": "平静"}, source="author")
        ledger.write_fact(session, project, node_second, {"subject_type": "character", "subject_name": "丁", "predicate": "状态", "value": "受伤"}, source="author")
        ledger.write_relation(session, project, None, {"a_name": "丁", "b_name": "戊", "surface": "朋友", "true_relation": "", "known_by": {}, "facade": False}, source="author")
        ledger.write_event(session, project, None, {"kind": "foreshadow", "description": "无锚点伏笔", "keywords": [], "related": ["戊"], "state": "planted"}, source="author")
        session.commit()

    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        _assert_storyline_equivalent(session, project)
        _assert_candidates_equivalent(session, project)
