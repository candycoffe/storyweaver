"""C1/C2：装配尊重策略、早期章节摘要进入上下文。

C1 消灭的是「清单说排除、prompt 里还在」这类漂移，所以这里的断言都落在
两处：块状态（manifest）和最终 user/system。
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy.orm import Session

from app.config import get_settings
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


@pytest.fixture
def legacy_selection(monkeypatch):
    """仅为依赖旧版固定章数、材料分配或标题格式的断言启用回退策略。"""
    monkeypatch.setattr(get_settings(), "continuation_strategy", "legacy")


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


def test_rewrite_keeps_author_boundary_but_excludes_future_and_other_branches(db_session):
    from app.schemas import GenerationSettings

    project = _project(db_session)
    nodes = _chain(db_session, project)
    target = nodes[2]
    branch = _chapter(db_session, project, "支线", nodes[1], "支线的秘密")
    settings = GenerationSettings(
        constraints="绝不揭开帘子", reference_text="可选参考" * 400,
        reference_node_ids=[branch.id, nodes[4].id],
    )
    ctx = _context(db_session, project, target, nodes, settings=settings, budget_chars=100)
    assert "绝不揭开帘子" in fit_context_user(ctx, "改对话")
    assert "可选参考" not in ctx.user
    ctx = _context(db_session, project, target, nodes, settings=settings)
    assert "支线的秘密" not in ctx.user and "05 章" not in ctx.user
    project.story_bible_json = json.dumps({"world": "不应注入的世界"})
    ctx = _context(db_session, project, target, nodes, settings=settings, policy=_policy(
        project, target, nodes, excluded_sources=["canon", "settings"],
    ))
    assert "不应注入的世界" not in ctx.user and "01 章 一句话" not in ctx.user
    assert "绝不揭开帘子" not in ctx.user
    assert target.summary in ctx.user


@pytest.mark.usefixtures("legacy_selection")
def test_writing_does_not_reveal_future_or_sibling_ledger(db_session):
    project = _project(db_session)
    path = _chain(db_session, project)
    branch = _chapter(db_session, project, "另一条路", path[0], "岔路")
    for origin, value in [(path[0], "第一章物证"), (branch, "支线物证"), (path[-1], "结局物证")]:
        ledger.write_fact(db_session, project, origin, {
            "subject_type": "prop", "subject_name": value, "predicate": "status", "value": value,
        }, source="author")
        ledger.write_event(db_session, project, origin, {
            "description": value + "的下落", "kind": "foreshadow", "state": "planted",
        })
    db_session.commit()
    context = _context(db_session, project, path[2], path)
    assert "第一章物证的下落" in context.user
    assert "支线物证" not in context.user
    assert "结局物证" not in context.user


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


def test_default_selection_checks_relevant_ledger_scope_and_sources(db_session: Session) -> None:
    """让三条分支的材料同样相关，避免低相关性过滤掩盖越界读取。"""
    project = _project(db_session)
    path = _chain(db_session, project)
    target = path[2]
    target.summary = "林默查看铜匣。"
    sibling = _chapter(db_session, project, "支线", path[0], "支线正文")
    for origin, label in [(path[0], "前情"), (sibling, "支线"), (path[-1], "后文")]:
        ledger.write_fact(db_session, project, origin, {
            "subject_type": "character", "subject_name": "林默", "predicate": "status",
            "value": label + "右手受伤",
        }, source="author")
        ledger.write_event(db_session, project, origin, {
            "description": label + "铜匣的下落", "keywords": ["铜匣"],
            "kind": "foreshadow", "state": "planted",
        }, source="author")
    db_session.commit()

    ctx = _context(db_session, project, target, path)
    for rewrite in ("", "补写开匣动作"):
        user = fit_context_user(ctx, rewrite)
        for key in ("ledger_facts", "open_events", "adjacent_chapters"):
            block = ctx.block(key)
            assert block.included and block.text and block.text in user
        for term in ("右手受伤", "铜匣的下落"):
            assert "前情" + term in user
            assert "支线" + term not in user and "后文" + term not in user

    policy = _policy(project, target, path, included_sources=["canon"])
    canon = _context(db_session, project, target, path, policy=policy)
    assert canon.block("adjacent_chapters").dropped
    assert "第2章正文标记" not in canon.user
    assert canon.block("ledger_facts").included and "前情右手受伤" in canon.user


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


@pytest.mark.usefixtures("legacy_selection")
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


@pytest.mark.usefixtures("legacy_selection")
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


@pytest.mark.usefixtures("legacy_selection")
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


@pytest.mark.usefixtures("legacy_selection")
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


@pytest.mark.usefixtures("legacy_selection")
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


@pytest.mark.usefixtures("legacy_selection")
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


def test_context_tasks_use_different_material_and_scope(db_session):
    from app.models import BeatCard
    project = _project(db_session)
    nodes = _chain(db_session, project, 7)
    target = nodes[-2]
    target.summary = "她寻找「红帆船」"
    nodes[0].content = "很早以前她亲手拼出红帆船，帆由积木拼成。"
    nodes[-1].content = "红帆船未来剧透不能出现"
    db_session.add(BeatCard(project_id=project.id, node_id=target.id, title="找到钥匙", status="planned"))
    db_session.add(BeatCard(project_id=project.id, node_id=target.id, title="已完成节拍", status="done"))
    db_session.commit()
    draft = build_content_context(session=db_session, project=project, node=target, active_path=nodes, mode="generate")
    polish = build_content_context(session=db_session, project=project, node=target, active_path=nodes, mode="polish")
    assert "帆由积木拼成" in draft.user
    assert "找到钥匙" in draft.user and "已完成节拍" not in draft.user
    assert "未来剧透不能出现" not in draft.user
    assert "帆由积木拼成" not in polish.user and "找到钥匙" not in polish.user
    assert target.content in polish.user
    assert draft.block("related_memory").source_refs[0]["node_id"] == nodes[0].id


def test_context_total_input_budget_measures_full_prompt(db_session):
    from app.config import get_settings
    from app.llm.context_manifest import estimate_tokens
    from app.schemas import GenerationSettings
    project = _project(db_session)
    nodes = _chain(db_session, project, 10)
    for node in nodes[:-1]:
        node.content = "正文" * 4000
    db_session.commit()
    draft = _context(db_session, project, nodes[-1], nodes, settings=GenerationSettings(constraints="保持原有叙述人称"))
    assert draft.total_chars <= get_settings().context_total_budget_chars
    assert draft.total_estimated_tokens == estimate_tokens(draft.system) + estimate_tokens(draft.user)
    assert "保持原有叙述人称" in draft.user and draft.block("adjacent_chapters").truncated


def test_excluding_optional_reference_keeps_explicit_author_boundary(db_session):
    from app.schemas import GenerationSettings
    project = _project(db_session)
    nodes = _chain(db_session, project)
    ctx = _context(db_session, project, nodes[-1], nodes, settings=GenerationSettings(
        constraints="禁止直接解释感情", reference_text="可选文段样本",
    ), excluded_block_ids=["generation_settings"])
    assert "禁止直接解释感情" in ctx.user
    assert "可选文段样本" not in ctx.user
    assert ctx.block("generation_settings").dropped
    assert ctx.block("author_constraints").included
