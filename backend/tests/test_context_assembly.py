"""C1/C2：装配尊重策略、早期章节摘要进入上下文。

C1 消灭的是「清单说排除、prompt 里还在」这类漂移，所以这里的断言都落在
两处：块状态（manifest）和最终 user/system。
"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.llm.context_manifest import (
    REASON_AUTHOR_EXCLUDE,
    REASON_BUDGET,
    ContextPolicy,
)
from app.llm.context_pack import build_content_context, fit_context_user
from app.models import Node, NodeSummary, Project
from app.services import ledger
from app.services.ledger_sync import content_hash

WRITING_STYLE = {
    "presets": ["白描"],
    "custom_presets": [],
    "style": {
        "primary": "白描",
        "narrative_voice": "第三人称限知",
        "syntax": "短句，事件链推进",
        "diction": "日常物件",
        "dialogue": "少量",
        "paragraph": "一段一件事",
        "prohibitions": "形容词堆叠",
        "granularity": "summary",
    },
    "sample": None,
}

# 章节正文要足够长，预算测试才有意义（太短时什么都装得下）。
CHAPTER_BODY = "第{index}章正文标记。" * 20


def _project(session: Session) -> Project:
    project = Project(
        title="装配策略",
        writing_style_json=json.dumps(WRITING_STYLE, ensure_ascii=False),
    )
    session.add(project)
    session.commit()
    return project


def _chapter(
    session: Session,
    project: Project,
    title: str,
    parent: Node | None,
    content: str,
) -> Node:
    node = Node(
        project_id=project.id,
        parent_id=parent.id if parent else None,
        title=title,
        summary=f"{title} 一句话",
        content=content,
    )
    session.add(node)
    session.commit()
    return node


def _chain(session: Session, project: Project, count: int = 5) -> list[Node]:
    nodes: list[Node] = []
    parent: Node | None = None
    for index in range(count):
        parent = _chapter(
            session,
            project,
            f"0{index + 1} 章",
            parent,
            CHAPTER_BODY.format(index=index + 1),
        )
        nodes.append(parent)
    return nodes


def _summary(
    session: Session,
    project: Project,
    node: Node,
    text: str,
    *,
    status: str = "active",
) -> NodeSummary:
    row = NodeSummary(
        project_id=project.id,
        node_id=node.id,
        source_hash=content_hash(node.content),
        summary=text,
        status=status,
    )
    session.add(row)
    session.commit()
    return row


def _policy(project: Project, current: Node, path: list[Node], **kwargs) -> ContextPolicy:
    return ContextPolicy(
        project_id=project.id,
        target_node_id=current.id,
        path_ids=[item.id for item in path],
        **kwargs,
    )


def _context(
    session: Session,
    project: Project,
    current: Node,
    path: list[Node],
    **kwargs,
):
    return build_content_context(
        session=session,
        project=project,
        node=current,
        active_path=path,
        mode="generate",
        **kwargs,
    )


def test_default_policy_keeps_assembly_identical(db_session: Session) -> None:
    """默认策略（不排除、不固定、不限制来源）必须与「不传策略」逐字节一致。"""
    project = _project(db_session)
    nodes = _chain(db_session, project)
    current = nodes[-1]
    plain = _context(db_session, project, current, nodes)
    with_policy = _context(
        db_session, project, current, nodes, policy=_policy(project, current, nodes)
    )
    assert plain.user == with_policy.user
    assert [block.dropped for block in plain.blocks] == [
        block.dropped for block in with_policy.blocks
    ]


def test_excluded_chapters_are_absent_from_prompt(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project)
    current = nodes[-1]
    policy = _policy(
        project, current, nodes, author_excludes=["adjacent_chapters"]
    )
    context = _context(db_session, project, current, nodes, policy=policy)

    block = context.block("adjacent_chapters")
    assert block is not None
    assert block.dropped is True
    assert block.reason == REASON_AUTHOR_EXCLUDE
    assert "第4章正文标记" not in context.user

    # 重写轮次会再算一次预算：排除标记不能被翻回「已注入」。
    user = fit_context_user(context, instruction="再收紧一点")
    assert context.block("adjacent_chapters").dropped is True
    assert "第4章正文标记" not in user


def test_excluded_events_and_style_are_absent(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project)
    current = nodes[-1]
    ledger.write_event(
        db_session,
        project,
        nodes[1],
        {
            "kind": "foreshadow",
            "description": "断剑的来历",
            "keywords": ["断剑"],
            "state": "planned",
            "planned_reveal_node": current.id,
        },
        source="author",
    )
    db_session.commit()

    baseline = _context(db_session, project, current, nodes)
    assert "断剑" in baseline.user
    assert "文风合同" in baseline.system

    policy = _policy(
        project,
        current,
        nodes,
        author_excludes=["open_events", "style_contract"],
    )
    context = _context(db_session, project, current, nodes, policy=policy)
    assert "断剑" not in context.user
    assert "文风合同" not in context.system
    assert context.block("open_events").dropped is True
    assert context.block("style_contract").dropped is True


def test_source_filter_removes_chapters_but_keeps_canon(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project)
    current = nodes[-1]
    ledger.write_fact(
        db_session,
        project,
        nodes[1],
        {
            "subject_type": "character",
            "subject_name": "林默",
            "predicate": "status",
            "value": "右手受伤",
        },
        source="author",
    )
    db_session.commit()

    policy = _policy(project, current, nodes, included_sources=["canon"])
    context = _context(db_session, project, current, nodes, policy=policy)
    assert "第4章正文标记" not in context.user
    assert "右手受伤" in context.user
    assert context.block("adjacent_chapters").dropped is True
    assert context.block("ledger_facts").dropped is False


def test_included_blocks_really_appear_in_prompt(db_session: Session) -> None:
    """不变量：清单说「已注入」的块，内容必须出现在最终 prompt 里。"""
    project = _project(db_session)
    nodes = _chain(db_session, project)
    current = nodes[-1]
    _summary(db_session, project, nodes[0], "第一章摘要甲")
    context = _context(db_session, project, current, nodes)

    checked = 0
    for block in context.blocks:
        if block.dropped or not (block.text or "").strip():
            continue
        if block.id in {
            "generation_settings",
            "style_contract",
            "current_node",
            "intent",
        }:
            # 设置块会被 apply_generation_settings 重新排版；合同在 system；
            # 目标与意图由 build_content_prompt 用另一套格式渲染（P0 任务块，
            # 本来就不受策略控制）。
            continue
        assert block.text in context.user, block.id
        checked += 1
    assert checked >= 4


def test_pin_keeps_content_over_budget(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project)
    current = nodes[-1]
    policy = _policy(project, current, nodes, author_pins=["adjacent_chapters"])
    context = _context(
        db_session, project, current, nodes, policy=policy, budget_chars=1
    )
    block = context.block("adjacent_chapters")
    assert block is not None
    assert block.dropped is False
    assert block.text.strip()
    assert "第4章正文标记" in context.user
    # 预算被顶穿要如实标成降级，而不是假装正常。
    assert context.degraded is True


def test_older_chapter_summaries_enter_context(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=6)
    current = nodes[-1]
    _summary(db_session, project, nodes[0], "第一章摘要甲")
    _summary(db_session, project, nodes[1], "第二章摘要乙")

    context = _context(db_session, project, current, nodes)
    block = context.block("chapter_summaries")
    assert block is not None
    assert block.dropped is False
    assert block.kind == "summary"
    assert "【前情摘要｜早期章节】" in context.user
    assert "第一章摘要甲" in context.user
    assert "第二章摘要乙" in context.user
    # 最近三章仍给全文；摘要只覆盖更早的章节。
    assert "第5章正文标记" in context.user


def test_no_summaries_no_block(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=6)
    current = nodes[-1]
    context = _context(db_session, project, current, nodes)
    assert context.block("chapter_summaries") is None


def test_stale_summary_is_not_injected(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=6)
    current = nodes[-1]
    _summary(db_session, project, nodes[0], "过期摘要丙", status="stale")
    context = _context(db_session, project, current, nodes)
    assert "过期摘要丙" not in context.user


def test_hash_mismatch_summary_is_not_injected(db_session: Session) -> None:
    """状态是 active 但 hash 对不上（并发保存的窗口）：宁可不用。"""
    project = _project(db_session)
    nodes = _chain(db_session, project, count=6)
    current = nodes[-1]
    row = _summary(db_session, project, nodes[0], "对不上的摘要丁")
    row.source_hash = content_hash("另一份正文")
    db_session.commit()
    context = _context(db_session, project, current, nodes)
    assert "对不上的摘要丁" not in context.user


def test_summary_survives_when_full_chapters_are_dropped(
    db_session: Session,
) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=5)
    current = nodes[-1]
    _summary(db_session, project, nodes[0], "第一章摘要甲")

    probe = _context(db_session, project, current, nodes)
    budget = len(probe.chapter_summaries_text) + 5
    context = _context(db_session, project, current, nodes, budget_chars=budget)

    assert context.block("adjacent_chapters").dropped is True
    assert context.block("chapter_summaries").dropped is False
    assert "第一章摘要甲" in context.user
    assert "第4章正文标记" not in context.user


def test_summary_dropped_last_when_nothing_fits(db_session: Session) -> None:
    project = _project(db_session)
    nodes = _chain(db_session, project, count=5)
    current = nodes[-1]
    _summary(db_session, project, nodes[0], "第一章摘要甲")

    context = _context(db_session, project, current, nodes, budget_chars=1)
    block = context.block("chapter_summaries")
    assert block is not None
    assert block.dropped is True
    assert block.reason == REASON_BUDGET
    assert "第一章摘要甲" not in context.user
    assert context.degraded is True


def test_long_story_budget_keeps_recent_text_and_relevant_history(db_session):
    project = _project(db_session)
    nodes = _chain(db_session, project, count=100)
    for i, node in enumerate(nodes[:-1]):
        node.content = f"章节{i}结束" + "雨" * 2990
    db_session.commit()
    for i, node in enumerate(nodes[:-4]):
        _summary(db_session, project, node, ("铜怀表" if i == 0 else "雾") + "摘" * 220)
    context = _context(db_session, project, nodes[-1], nodes, instruction="找回铜怀表",
                       budget_chars=20000)
    for instruction in ("", "再写" * 1000, ""):
        user = fit_context_user(context, instruction)
        chapters = context.block("adjacent_chapters")
        summaries = context.block("chapter_summaries")
        assert chapters.included and nodes[-2].content in user
        assert summaries.included and summaries.truncated
        assert summaries.text in user and "铜怀表" in summaries.text
        assert 3 < len(summaries.source_refs) < 96
        assert len(summaries.source_refs) == summaries.text.count("「")
        assert summaries.source_refs[-1]["node_id"] == nodes[-5].id
        assert chapters.chars + summaries.chars + len(instruction) <= 20000


def test_oversized_previous_chapter_only_includes_ending(db_session):
    project = _project(db_session)
    nodes = _chain(db_session, project)
    nodes[-2].content = "不要带入开头" + "风" * 1000 + "她收起怀表"
    context = _context(db_session, project, nodes[-1], nodes, budget_chars=300)
    block = context.block("adjacent_chapters")
    assert block.truncated and block.included and block.chars <= 300
    assert "她收起怀表" in context.user and "不要带入开头" not in context.user
    assert [ref["node_id"] for ref in block.source_refs] == [nodes[-2].id]
