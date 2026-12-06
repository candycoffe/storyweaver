"""可执行的中文检索评测（正向 + 难例 + 负样本）。"""

from __future__ import annotations

import json
from pathlib import Path

from app.agent.tools import SearchArgs, ToolContext, search_story
from app.models import AgentConversation, AgentRun, Node, NodeRevision, Project
from app.path_service import compute_path_to_node


EVAL_DIR = Path(__file__).resolve().parent / "eval"


def _jsonl(name: str) -> list[dict]:
    return [
        json.loads(line)
        for line in (EVAL_DIR / name).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _seed_fixture(session) -> tuple[Project, AgentRun]:
    raw = json.loads(
        (EVAL_DIR / "story_fixture.json").read_text(encoding="utf-8")
    )
    project = Project(**raw["project"])
    session.add(project)
    session.flush()
    for item in raw["nodes"]:
        session.add(
            Node(
                id=item["id"],
                project_id=project.id,
                parent_id=item["parent_id"],
                title=item["title"],
                summary=item["summary"],
                content=item["content"],
                writing_mode="human",
                status="selected" if item["branch"] != "inactive" else "branch",
                source="human",
                order_index=len(session.new),
            )
        )
    session.flush()
    for item in raw["revisions"]:
        session.add(
            NodeRevision(
                id=item["id"],
                node_id=item["node_id"],
                title=item["title"],
                summary=item["summary"],
                content=item["content"],
            )
        )
    conversation = AgentConversation(
        project_id=project.id,
        title="检索评测",
    )
    session.add(conversation)
    session.flush()
    run = AgentRun(
        conversation_id=conversation.id,
        project_id=project.id,
        user_goal="执行检索评测",
        target_node_id=project.active_node_id,
        status="completed",
        prompt_version="v1",
        prompt_hash="0" * 64,
        model="test",
    )
    session.add(run)
    session.commit()
    return project, run


def test_search_recall_at_five_and_critical_miss(session_factory) -> None:
    cases = _jsonl("search_cases.jsonl")
    with session_factory() as session:
        project, run = _seed_fixture(session)
        target = session.get(Node, project.active_node_id)
        assert target is not None
        path = compute_path_to_node(session, project, target)
        positive = negative = 0
        hits = negative_pass = hard_hits = 0
        hard_cases = 0
        critical = 0
        critical_misses: list[str] = []
        failures: list[str] = []
        for case in cases:
            scope = session.get(Node, case["context_node"])
            assert scope is not None
            result = search_story(
                SearchArgs(
                    query=case["query"],
                    limit=10,
                    node_id=scope.id,
                ),
                ToolContext(
                    session=session,
                    project=project,
                    run=run,
                    path=path,
                ),
            )
            matches = result["data"]["matches"]
            if case.get("expected_empty"):
                # 负样本：范围内不该有命中，返回结果即为误报。
                negative += 1
                if not matches:
                    negative_pass += 1
                else:
                    failures.append(f"{case['id']}:expected_empty")
                    if case.get("critical"):
                        critical += 1
                        critical_misses.append(case["id"])
                continue
            positive += 1
            matched = any(
                item["node_id"] == case["expected_node"]
                and item["source_kind"] == case.get(
                    "expected_source_kind", "current"
                )
                for item in matches[:5]
            )
            if matched:
                hits += 1
            if case.get("hard"):
                hard_cases += 1
                if matched:
                    hard_hits += 1
            if not matched:
                failures.append(
                    f"{case['id']}:{case['query']}->{case['expected_node']}"
                )
            if case.get("critical"):
                critical += 1
                if not matched:
                    critical_misses.append(case["id"])

    recall = hits / positive if positive else 0.0
    critical_miss_rate = (
        len(critical_misses) / critical if critical else 0.0
    )
    assert not failures, f"Recall@5 failures: {failures}"
    assert recall >= 0.90
    assert hard_cases >= 6 and hard_hits / hard_cases >= 0.80
    assert negative >= 2 and negative_pass == negative
    assert critical_miss_rate <= 0.10


def test_search_scope_does_not_follow_another_branch(session_factory) -> None:
    with session_factory() as session:
        project, run = _seed_fixture(session)
        active = session.get(Node, project.active_node_id)
        inactive = session.get(Node, "node-30")
        assert active is not None and inactive is not None
        before_selection = {
            node.id: node.selected_child_id
            for node in session.query(Node).filter_by(project_id=project.id)
        }
        before_active = project.active_node_id
        active_path = compute_path_to_node(session, project, active)
        result = search_story(
            SearchArgs(query="铜铃", limit=10, node_id=inactive.id),
            ToolContext(
                session=session,
                project=project,
                run=run,
                path=active_path,
            ),
        )
        node_ids = {item["node_id"] for item in result["data"]["matches"]}
        assert "node-16" in node_ids
        assert "node-01" not in node_ids
        session.refresh(project)
        assert project.active_node_id == before_active == "node-29"
        assert {
            node.id: node.selected_child_id
            for node in session.query(Node).filter_by(project_id=project.id)
        } == before_selection


def test_xiangyang_long_form_retrieval_meets_plan_gate() -> None:
    """长篇（作者真实成稿）检索门槛：方案 §7 要求长篇样本也要有实测数据。

    这里刻意复用评测脚本的 `_retrieval_metrics`，而不是在本文件再写一份
    播种与计分：脚本那份要沿活动分支建立 `selected_child_id`，缺了它长篇
    的路径过滤根本不成立；两处各写一份，门槛与播种迟早漂移。

    方案 §7 / §9.2 的门槛是标准集 ≥90%、难例集 ≥70%、负例全部为空、
    关键漏召回 ≤10%；数量下限（20/25/15）一并钉住，防止靠删难例把门槛
    做成构造性通过。
    """
    from scripts.eval_agent_cases import _retrieval_metrics

    metrics = _retrieval_metrics(
        fixture_path=EVAL_DIR / "story_fixture_xiangyang.json",
        search_cases_path=EVAL_DIR / "search_cases_xiangyang.jsonl",
    )
    assert not metrics["failures"], f"长篇检索失败项：{metrics['failures']}"
    assert metrics["standard_recall_at_5"] >= 0.90
    assert metrics["hard_recall_at_5"] >= 0.70
    assert metrics["negative_pass_rate"] >= 1.0
    assert metrics["critical_miss_rate"] <= 0.10
    assert metrics["standard_cases"] >= 20
    assert metrics["hard_cases"] >= 25
    assert metrics["negative_cases"] >= 15
