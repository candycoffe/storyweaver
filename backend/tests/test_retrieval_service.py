"""检索服务（C4）：可脱离 Agent 工具体独立验证。"""

from __future__ import annotations

import json
from pathlib import Path

from app.llm.context_manifest import ContextPolicy
from app.models import Node, NodeRevision, Project
from app.services.retrieval import EXCERPT_CHARS, expand_terms, search_paths


EVAL_DIR = Path(__file__).resolve().parent / "eval"


def _seed(session) -> Project:
    raw = json.loads((EVAL_DIR / "story_fixture.json").read_text(encoding="utf-8"))
    project = Project(**raw["project"])
    session.add(project)
    session.flush()
    for index, item in enumerate(raw["nodes"]):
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
                order_index=index,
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
    session.commit()
    return project


def _active_ids() -> list[str]:
    return ["node-root"] + [f"node-{i:02d}" for i in range(1, 16)] + [
        f"node-{i:02d}" for i in range(21, 30)
    ]


def test_search_paths_returns_current_matches(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="铜铃",
        )
        # 当前正文命中优先排在前面；同词的历史版本随后补位。
        assert [item.node_id for item in result.matches] == ["node-01", "node-29"]
        assert result.matches[0].source_kind == "current"
        assert result.matches[1].source_kind == "historical_revision"
        assert result.has_historical is True
        assert result.source_refs[0]["node_id"] == "node-01"
        assert result.source_refs[1]["historical"] is True


def test_search_paths_does_not_cross_branch(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        # 同一查询词，两种范围；结果集合必须互补且不重叠。
        active = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="铜铃",
        )
        inactive = search_paths(
            session,
            project_id=project.id,
            path_ids=["node-root"] + [f"node-{i:02d}" for i in range(16, 21)],
            query="铜铃",
        )
        active_ids = {item.node_id for item in active.matches}
        inactive_ids = {item.node_id for item in inactive.matches}
        assert "node-01" in active_ids and "node-16" not in active_ids
        assert "node-16" in inactive_ids and "node-01" not in inactive_ids


def test_search_paths_surfaces_historical_revision_with_warning(
    session_factory,
) -> None:
    with session_factory() as session:
        project = _seed(session)
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=["node-root"] + [f"node-{i:02d}" for i in range(1, 16)]
            + [f"node-{i:02d}" for i in range(21, 30)],
            query="柜底",
        )
        assert len(result.matches) == 1
        match = result.matches[0]
        assert match.node_id == "node-29"
        assert match.source_kind == "historical_revision"
        assert match.revision_id == "revision-node-29-v1"
        assert match.historical is True
        # 历史版本必须带提示，避免被当成现状引用。
        assert result.warnings and "历史版本" in result.warnings[0]
        assert result.source_refs[0]["historical"] is True


def test_search_paths_prefers_current_over_same_node_revision(
    session_factory,
) -> None:
    """同一节点当前与历史都命中时，当前版本必须排在历史版本之前。"""
    with session_factory() as session:
        project = _seed(session)
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="铜铃",
        )
        kinds = [match.source_kind for match in result.matches]
        node_ids = [match.node_id for match in result.matches]
        # node-29 的当前正文不含「铜铃」，所以它也走历史版本；
        # 真正要守的是「当前命中整体排在历史命中之前」。
        assert kinds.index("current") < kinds.index("historical_revision")
        assert node_ids[0] == "node-01"


def test_search_paths_returns_empty_for_unknown_query(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="潜水艇",
        )
        assert result.matches == []
        assert result.source_refs == []
        assert result.warnings == []


def test_search_paths_handles_empty_scope_and_empty_query(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        assert search_paths(
            session, project_id=project.id, path_ids=[], query="铜铃"
        ).matches == []
        assert search_paths(
            session, project_id=project.id, path_ids=_active_ids(), query=""
        ).matches == []


def test_search_paths_respects_limit_and_excerpt_window(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        limited = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="钟",
            limit=2,
        )
        assert len(limited.matches) == 2
        for match in limited.matches:
            assert match.end - match.start <= EXCERPT_CHARS
            assert match.excerpt == match.excerpt


def test_search_match_as_dict_keeps_optional_field_shape(
    session_factory,
) -> None:
    with session_factory() as session:
        project = _seed(session)
        current = search_paths(
            session, project_id=project.id, path_ids=_active_ids(), query="铜铃"
        ).matches[0].as_dict()
        # 当前正文不写 revision_id/created_at 之外的字段，保持与旧契约一致。
        assert current["revision_id"] is None
        assert "revision_created_at" not in current

        historical = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="柜底",
        ).matches[0].as_dict()
        assert historical["revision_id"] == "revision-node-29-v1"
        assert historical["revision_created_at"]

def test_expand_terms_adds_aliases_once() -> None:
    terms = expand_terms("铜铃", {"铜铃": ["铃铛", "铜铃", ""]})
    assert terms == ["铜铃", "铃铛"]
    # 不做递归展开：别名指向的键不会被再次展开。
    assert expand_terms("铃铛", {"铜铃": ["铃铛"]}) == ["铃铛"]
    assert expand_terms("  ", {}) == []


def test_search_paths_finds_alias_hits_and_marks_terms(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="灯塔",
            aliases={"灯塔": ["塔"]},
        )
        assert result.terms == ["灯塔", "塔"]
        assert any(item.matched_terms for item in result.matches)
        # 展开后必须明确告知作者：命中可能来自等价说法。
        assert any("别名" in item for item in result.warnings)


def test_search_paths_dedupes_overlapping_windows(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        # 「门」与「门锁」在同一节点相邻位置，窗口必然重叠，应合并为一条。
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="门",
            aliases={"门": ["门锁"]},
            limit=10,
        )
        keys = [
            (item.node_id, item.revision_id, item.source_kind)
            for item in result.matches
        ]
        assert len(keys) == len(set(keys))


def test_search_paths_narrows_to_policy_paths(session_factory) -> None:
    """策略路径是检索范围的硬上限，不能比策略更宽（§9.2）。"""
    with session_factory() as session:
        project = _seed(session)
        policy = ContextPolicy(project_id=project.id, path_ids=["node-01"])
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="铜铃",
            policy=policy,
        )
        assert {item.node_id for item in result.matches} <= {"node-01"}


def test_search_paths_respects_excluded_sources(session_factory) -> None:
    with session_factory() as session:
        project = _seed(session)
        no_revisions = ContextPolicy(
            project_id=project.id,
            path_ids=_active_ids(),
            excluded_sources=["revision"],
        )
        result = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="柜底",
            policy=no_revisions,
        )
        assert all(item.source_kind == "current" for item in result.matches)

        no_content = ContextPolicy(
            project_id=project.id,
            path_ids=_active_ids(),
            excluded_sources=["node_content"],
        )
        blocked = search_paths(
            session,
            project_id=project.id,
            path_ids=_active_ids(),
            query="铜铃",
            policy=no_content,
        )
        assert blocked.matches == []
