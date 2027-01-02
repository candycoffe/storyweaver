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

    # 与建卡候选的类型聚合口径一致：只有「有可用类型投票，或没有 world 投票」
    # 的桶才会成为候选（纯 world 桶按世界规则跳过；只有事件引用的桶仍保留）。
    from collections import Counter

    facts, relations, events = naive
    votes: dict[str, Counter] = {}
    names: set[str] = set()
    for fact in facts:
        name = (fact.subject_name or "").strip()
        if not name:
            continue
        key = setting_derive.normalize_name(name)
        votes.setdefault(key, Counter())[fact.subject_type] += 1
        names.add(key)
    for relation in relations:
        for name in (relation.a_name, relation.b_name):
            if (name or "").strip():
                key = setting_derive.normalize_name(name)
                votes.setdefault(key, Counter())["character"] += 1
                names.add(key)
    for event in events:
        for name in setting_derive._string_list(event.related_json):
            if name.strip():
                key = setting_derive.normalize_name(name)
                votes.setdefault(key, Counter())
                names.add(key)
    expected_keys = {
        key
        for key in names
        if any(votes[key][kind] for kind in setting_derive.USABLE_TYPES)
        or not votes[key].get("world")
    }
    items, stats = setting_derive.derive_candidates(session, project)
    assert {item.key for item in items} == expected_keys
    assert stats.total_entities == len(items)


def test_clean_leaves_skip_replay_when_path_covers_all_entries(
    client: TestClient, session_factory, monkeypatch
) -> None:
    """当前路径已覆盖全部台账条目 id 时，未引用的候选叶子无需再逐叶重放。"""
    project_id = _project(client)
    root = _node(client, project_id, "根")
    first = _node(client, project_id, "第一章", root["id"])
    second = _node(client, project_id, "第二章", first["id"])
    _select(client, second["id"])
    for index in range(3):
        _node(client, project_id, f"候选{index}", first["id"])
    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        first_node = session.get(Node, first["id"])
        second_node = session.get(Node, second["id"])
        assert first_node is not None and second_node is not None
        ledger.write_fact(
            session, project, first_node,
            {"subject_type": "character", "subject_name": "甲", "predicate": "持有", "value": "钥匙"},
            source="author",
        )
        ledger.write_relation(
            session, project, first_node,
            {"a_name": "甲", "b_name": "乙", "surface": "同伴", "true_relation": "", "known_by": {}, "facade": False},
            source="author",
        )
        ledger.write_event(
            session, project, second_node,
            {"kind": "foreshadow", "description": "旧钥匙", "keywords": ["钥匙"], "related": ["甲"], "state": "planted"},
            source="author",
        )
        session.commit()
    with session_factory() as session:
        project = session.get(Project, project_id)
        assert project is not None
        calls = {"count": 0}
        original = ledger.collect_valid

        def counted(*args, **kwargs):
            calls["count"] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(ledger, "collect_valid", counted)
        setting_derive.derive_candidates(session, project)
        assert calls["count"] == 1
        monkeypatch.setattr(ledger, "collect_valid", original)
        _assert_candidates_equivalent(session, project)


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

def _random_project(session, rng) -> Project:
    """随机小项目：路径 + 候选叶子 + 多级岔路 + 混合台账写入 + 原始未版本化行。"""
    from app.models import (
        CharacterRelation, NarrativeEvent, NarrativeFact, new_id, utc_now_iso,
    )

    project = Project(id=new_id(), title=f"随机差分-{rng.randrange(10**8)}")
    session.add(project)
    session.flush()

    children: dict[str, list[Node]] = {}

    def make_node(title: str, parent: Node | None = None, status: str = "candidate", order: int = 0) -> Node:
        node = Node(
            project_id=project.id,
            parent_id=parent.id if parent else None,
            title=title,
            summary=title + "摘要",
            content="正文内容与线索。" * 8,
            status=status,
            source="human",
            order_index=order,
        )
        session.add(node)
        session.flush()
        return node

    path: list[Node] = []
    parent: Node | None = None
    for index in range(rng.randint(3, 6)):
        node = make_node(f"正{index}", parent, status="selected", order=index)
        if parent is not None:
            parent.selected_child_id = node.id
            children.setdefault(parent.id, []).append(node)
        path.append(node)
        parent = node
    path[-1].selected_child_id = None
    project.active_node_id = path[-1].id

    def attach(parent_node: Node, depth_hint: int) -> Node:
        child = make_node(f"支{depth_hint}-{len(children)}", parent_node, order=len(children))
        children.setdefault(parent_node.id, []).append(child)
        return child

    pool: list[Node] = list(path)
    for _ in range(rng.randint(2, 5)):
        leaf = attach(rng.choice(path), 0)
        pool.append(leaf)
        if rng.random() < 0.5:
            deeper = attach(leaf, 1)
            pool.append(deeper)
            if rng.random() < 0.4:
                pool.append(attach(deeper, 2))

    def descendants(node: Node) -> list[Node]:
        found, frontier = [node], [node]
        while frontier:
            current = frontier.pop()
            for child in children.get(current.id, []):
                found.append(child)
                frontier.append(child)
        return found

    subjects = ["甲", "乙", "丙"]
    predicates = ["持有", "状态", "位置"]
    values = ["旧物", "新物", "北岸", "南岸"]
    event_state: dict[str, tuple[Node | None, str]] = {}
    event_count = 0
    for _ in range(rng.randint(12, 20)):
        op = rng.choice(
            ["fact", "fact", "fact", "relation", "relation", "event", "event", "recover"]
        )
        source = rng.choice(["author", "author", "confirmed_text", "model_declared", "ai"])
        node = rng.choice(pool)
        if op == "recover":
            if not event_state:
                continue
            event_id, (planted, state) = rng.choice(list(event_state.items()))
            if state == "recovered":
                continue
            if planted is not None and rng.random() < 0.7:
                target = rng.choice(descendants(planted))
            else:
                target = planted
            existing = session.get(NarrativeEvent, event_id)
            assert existing is not None
            ledger.write_event(
                session, project, target,
                {"id": event_id, "kind": existing.kind, "description": existing.description,
                 "keywords": ["钥匙"], "related": [rng.choice(subjects)], "state": "recovered"},
                source="author",
            )
            event_state[event_id] = (planted, "recovered")
            continue
        if op == "event":
            event_count += 1
            event, _created = ledger.write_event(
                session, project, node,
                {"kind": rng.choice(["foreshadow", "twist", "reveal", "payoff"]),
                 "description": f"随机事件{event_count}", "keywords": ["钥匙"],
                 "related": [rng.choice(subjects)], "state": rng.choice(["planned", "planted"])},
                source=source,
            )
            event_state[event.id] = (node, event.state)
            continue
        if source == "author" and rng.random() < 0.25:
            node = None
        if op == "fact":
            ledger.write_fact(
                session, project, node,
                {"subject_type": rng.choice(["character", "character", "world", "prop", "scene"]),
                 "subject_name": rng.choice(subjects), "predicate": rng.choice(predicates),
                 "value": rng.choice(values),
                 "confidence": rng.choice(["fact", "fact", "inferred"]),
                 "multi_value": rng.random() < 0.4},
                source=source,
            )
        else:
            first, second = rng.sample(subjects, 2)
            ledger.write_relation(
                session, project, node,
                {"a_name": first, "b_name": second,
                 "surface": rng.choice(["朋友", "敌人", "主顾"]),
                 "true_relation": rng.choice(["", "盟友"]),
                 "known_by": {}, "facade": rng.random() < 0.3},
                source=source,
            )

    now = utc_now_iso()
    # 原始未版本化行（导入 / 旧适配器）：同深度冲突、推断 vs 事实、截止、事件回收。
    for _ in range(rng.randint(2, 4)):
        node = rng.choice(pool + [None])
        cutoff = rng.choice(pool + [None]) if rng.random() < 0.4 else None
        session.add(
            NarrativeFact(
                id=new_id(), project_id=project.id,
                subject_type=rng.choice(["character", "world"]),
                subject_name=rng.choice(subjects), predicate=rng.choice(predicates),
                value=rng.choice(values + ["冲突值"]),
                valid_from_node=node.id if node else None,
                valid_to_node=cutoff.id if cutoff else None,
                status="superseded" if cutoff is not None else rng.choice(["active", "superseded"]),
                confidence=rng.choice(["fact", "inferred"]),
                source=rng.choice(["author", "confirmed_text"]),
                created_at=now, updated_at=now,
            )
        )
        if rng.random() < 0.5:
            first, second = rng.sample(subjects, 2)
            session.add(
                CharacterRelation(
                    id=new_id(), project_id=project.id, a_name=first, b_name=second,
                    surface=rng.choice(["朋友", "同伴"]), true_relation=None,
                    known_by_json=None, facade=int(rng.random() < 0.5), evidence=None,
                    valid_from_node=node.id if node else None,
                    valid_to_node=cutoff.id if cutoff else None,
                    status="active", created_at=now, updated_at=now,
                )
            )
    session.add(
        NarrativeEvent(
            id=new_id(), project_id=project.id, kind="foreshadow",
            description="原始事件", keywords_json="[]", related_json='["甲"]',
            state=rng.choice(["planned", "planted", "recovered"]),
            planted_node=rng.choice(pool).id if rng.random() < 0.8 else None,
            planned_reveal_node=None,
            recovered_node=rng.choice(pool).id if rng.random() < 0.5 else None,
            review_count=0, created_at=now, updated_at=now,
        )
    )
    session.commit()
    return project


def test_randomized_leaf_equivalence(session_factory) -> None:
    """随机种子差分：优化后的故事线 / 建卡候选收集必须与逐叶子完整重放逐条一致。"""
    import random

    for seed in range(24):
        rng = random.Random(20270102 + seed)
        with session_factory() as session:
            project = _random_project(session, rng)
            project_id = project.id
        with session_factory() as session:
            project = session.get(Project, project_id)
            assert project is not None
            try:
                _assert_storyline_equivalent(session, project)
                _assert_candidates_equivalent(session, project)
            except AssertionError as exc:
                raise AssertionError(f"seed={seed} project={project_id}: {exc}") from exc
