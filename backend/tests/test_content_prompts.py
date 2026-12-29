"""正文方向建议 prompt 的回归测试（矩阵 6a / 6b）。

起草（generate）读事实/路径/完整台账渲染 + 旧稿诊断片段（≤300 字），
不回灌整段旧稿；台账复用 context_pack 的三段渲染，不设条数与字数上限。
润色（polish）只读当前正文全文（不设字数上限）+ 文风合同 + 确定性体检，
不读事实/路径/台账。
"""

from __future__ import annotations

import json

from app.llm.context import (
    DIRECTION_OLD_DRAFT_CHARS,
    build_candidates_prompt,
    build_content_directions_prompt,
    build_content_prompt,
)
from app.llm.context_pack import (
    render_event_block,
    render_fact_block,
    render_relation_block,
)
from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project

CONTENT = "手机靠在镜面上，取景框卡住下半张脸。他咧开嘴，牙尖反着光。"


def _project() -> Project:
    writing_style = {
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
    bible = {
        "logline": "他长出尖牙后试图瞒住所有人。",
        "characters": "他：主角，独自住在出租屋；房东：随时会上门收租",
        "world": "城市照常运转，没人知道异常",
        "rules": "牙齿只在夜里生长。用短句写，禁止成段心理描写",
    }
    return Project(
        id="project-directions",
        title="怪物",
        writing_style_json=json.dumps(writing_style, ensure_ascii=False),
        story_bible_json=json.dumps(bible, ensure_ascii=False),
    )


def _node() -> Node:
    return Node(
        id="node-directions",
        project_id="project-directions",
        title="02 獠牙",
        summary="他睡醒发现长出了尖牙。",
        core="建立异常。",
        content=CONTENT,
    )


def _path() -> list[Node]:
    first = Node(
        id="node-one",
        project_id="project-directions",
        title="01 起床",
        summary="他照常起床，发现镜子裂了一道缝。",
    )
    second = _node()
    return [first, second]


def _facts() -> list[NarrativeFact]:
    return [
        NarrativeFact(
            id="fact-1",
            project_id="project-directions",
            subject_type="character",
            subject_name="他",
            predicate="location",
            value="出租屋",
            confidence="fact",
        ),
        NarrativeFact(
            id="fact-2",
            project_id="project-directions",
            subject_type="world",
            subject_name="牙齿",
            predicate="rule",
            value="只在夜里生长",
            confidence="fact",
        ),
        NarrativeFact(
            id="fact-3",
            project_id="project-directions",
            subject_type="character",
            subject_name="房东",
            predicate="attitude",
            value="早已察觉异常",
            valid_from_node="node-directions",
            confidence="inferred",
            evidence="她数钥匙时停了一下",
        ),
    ]


def _relations() -> list[CharacterRelation]:
    return [
        CharacterRelation(
            id="relation-1",
            project_id="project-directions",
            a_name="他",
            b_name="房东",
            surface="普通租客",
            true_relation="房东知道异常",
            known_by_json=json.dumps(
                {"他": False, "房东": True}, ensure_ascii=False
            ),
            facade=1,
        )
    ]


def _events() -> list[NarrativeEvent]:
    return [
        NarrativeEvent(
            id="event-1",
            project_id="project-directions",
            kind="foreshadow",
            description="镜子的裂缝会在夜里变宽",
            state="planted",
            planted_node="node-one",
            planned_reveal_node="node-directions",
            review_count=1,
            defer_reason="上一稿回收得太急",
        )
    ]


def _ledger_block() -> str:
    """调用方（content_brief）拼装台账的方式：三段完整渲染，不截断。"""
    path = _path()
    node = path[-1]
    events = _events()
    return "\n\n".join(
        part
        for part in (
            render_fact_block(_facts(), path),
            render_relation_block(_relations(), path, events=events, node=node),
            render_event_block(events, path, node=node),
        )
        if part
    )


def test_both_modes_include_current_content() -> None:
    project, node = _project(), _node()
    for mode in ("generate", "polish"):
        _, user = build_content_directions_prompt(
            project=project, node=node, mode=mode
        )
        assert CONTENT in user


def test_direction_prompt_stops_at_the_chapter_being_edited():
    path = _path()
    path.append(Node(id="future", title="后文泄露", summary="不应提前揭露"))
    _, user = build_content_directions_prompt(
        project=_project(), node=path[1], mode="generate", active_path=path,
    )
    assert "01 起床" in user
    assert "后文泄露" not in user


def test_generate_injects_facts_path_and_full_ledger() -> None:
    _, user = build_content_directions_prompt(
        project=_project(),
        node=_node(),
        mode="generate",
        active_path=_path(),
        ledger_block=_ledger_block(),
        settings_block="【本次内容边界（只限制写什么，不限制怎么写）】\n预设：白描",
    )
    assert "【故事事实】" in user
    assert "【当前路径】" in user
    assert "01 起床" in user
    assert "【本次内容边界" in user
    # 故事事实走过滤版：写法句被隔离
    assert "已隔离 1 句写法说明" in user
    # 台账 = context_pack 的完整三段渲染
    assert "【叙事台账·事实｜当前节点有效】" in user
    assert "【叙事台账·关系｜当前节点有效】" in user
    assert "【未回收伏笔与转折｜写前软提醒】" in user
    assert "- 他｜location：出租屋（自此前）" in user
    assert "他 → 房东" in user
    assert "镜子的裂缝会在夜里变宽" in user
    # 推断标记 / 知情分布 / 计划回收与软提醒都保留
    assert "（推断）" in user
    assert "知情：" in user
    assert "计划回收：" in user
    assert "本章可考虑回收" in user
    assert "已评估未回收 1 次" in user
    assert "埋设：节点1" in user
    # 演戏关系按 facade 规则隐藏真实关系
    assert "表面：普通租客" in user
    assert "演戏中：是（真实关系已隐藏；禁止提前暴露）" in user
    assert "真实：房东知道异常" not in user
    assert "（已省略" not in user


def test_generate_ledger_has_no_item_or_char_cap() -> None:
    facts = [
        NarrativeFact(
            id=f"fact-{index}",
            project_id="project-directions",
            subject_type="character",
            subject_name=f"人物{index}",
            predicate="status",
            value="很长的值" * 40,
            confidence="fact",
        )
        for index in range(30)
    ]
    path = _path()
    block = "\n\n".join(
        part
        for part in (
            render_fact_block(facts, path),
            render_relation_block(_relations(), path, events=_events(), node=path[-1]),
            render_event_block(_events(), path, node=path[-1]),
        )
        if part
    )
    _, user = build_content_directions_prompt(
        project=_project(),
        node=_node(),
        mode="generate",
        active_path=path,
        ledger_block=block,
    )
    assert user.count("- 人物") == 30
    assert "（已省略" not in user
    assert len(block) > 1200


def test_generate_ledger_placeholder_when_block_empty() -> None:
    _, user = build_content_directions_prompt(
        project=_project(), node=_node(), mode="generate", active_path=_path()
    )
    assert "【叙事台账】\n（暂无台账）" in user
    # 没有路径时省略整段
    _, orphan = build_content_directions_prompt(
        project=_project(), node=_node(), mode="generate"
    )
    assert "【当前路径】" not in orphan


def test_generate_old_draft_capped_at_300_chars() -> None:
    node = _node()
    node.content = "甲" * 400
    _, user = build_content_directions_prompt(
        project=_project(), node=node, mode="generate", active_path=[node]
    )
    assert "甲" * DIRECTION_OLD_DRAFT_CHARS in user
    assert "甲" * (DIRECTION_OLD_DRAFT_CHARS + 1) not in user
    assert "整段旧稿" not in user


def test_polish_body_injected_in_full_without_cap() -> None:
    node = _node()
    node.content = "正" * 4000
    _, user = build_content_directions_prompt(
        project=_project(), node=node, mode="polish"
    )
    assert "正" * 4000 in user
    assert "全文" in user
    assert "最多 3000 字" not in user


def test_polish_injects_deterministic_audit_only() -> None:
    node = _node()
    node.content = "他仿佛看见命运的答案。" + "总之，一切都结束了。"
    _, user = build_content_directions_prompt(
        project=_project(),
        node=node,
        mode="polish",
        active_path=_path(),
        ledger_block=_ledger_block(),
        settings_block="【本次内容边界（只限制写什么，不限制怎么写）】\n预设：白描",
    )
    assert "【确定性体检】" in user
    assert "统计：" in user
    # 润色不读事实/路径/台账/写作设置，即使调用方传了
    assert "【故事事实】" not in user
    assert "【当前路径】" not in user
    assert "【叙事台账】" not in user
    assert "【本次内容边界" not in user
    assert "出租屋" not in user


def test_polish_directions_are_language_only() -> None:
    _, user = build_content_directions_prompt(
        project=_project(), node=_node(), mode="polish"
    )
    assert "【待润色正文" in user
    assert "只改语言，不改情节" in user
    assert "删冗余" in user
    assert "禁止建议新增事件、人物或信息" in user


def test_generate_directions_are_rewrite_strategy() -> None:
    system, user = build_content_directions_prompt(
        project=_project(), node=_node(), mode="generate", active_path=_path()
    )
    assert "【旧稿" in user
    assert "重新起草" in user
    assert "重写策略" in user
    assert "仅用于判断哪里写偏，不要围绕它给建议" in user
    # 明确禁止逐句润色式建议
    assert "把某句改得更" in user
    assert "结构判断" in system
    assert "禁止逐句润色式建议" in system


def test_directions_prompts_drop_body_output_rule() -> None:
    project = _project()
    project.writing_style_json = json.dumps(
        {"profile": {"pov": "第三人称限知"}, "prohibitions": ["比喻"]},
        ensure_ascii=False,
    )
    for mode in ("generate", "polish"):
        _, user = build_content_directions_prompt(
            project=project, node=_node(), mode=mode
        )
        assert "只输出正文本身" not in user


def test_modes_produce_different_prompts_and_keep_json_shape() -> None:
    project, node = _project(), _node()
    generate_system, generate_user = build_content_directions_prompt(
        project=project, node=node, mode="generate", active_path=_path()
    )
    polish_system, polish_user = build_content_directions_prompt(
        project=project, node=node, mode="polish", active_path=_path()
    )
    assert generate_user != polish_user
    assert generate_system != polish_system
    for user in (generate_user, polish_user):
        assert '{"directions": [{"text": "一句话方向"' in user
        assert "3–5 个" in user


def test_generate_text_retries_truncation_once(db_session, monkeypatch) -> None:
    from app.errors import AppError
    from app.llm.base import LLMResult
    from app.routers import tree as tree_router

    class TruncatingProvider:
        name = "fake"
        model = "fake-test"

        def __init__(self) -> None:
            self.max_tokens: list[int] = []
            self.users: list[str] = []

        def generate_text(self, *, system, user, max_tokens, temperature=None, thinking=None):
            self.max_tokens.append(max_tokens)
            self.users.append(user)
            if len(self.max_tokens) == 1:
                raise AppError(502, "LLM_TRUNCATED", "输出被截断", True)
            return LLMResult(text="完整正文。", model=self.model)

        def close(self) -> None:
            return None

    provider = TruncatingProvider()
    monkeypatch.setattr(tree_router, "build_provider", lambda _settings: provider)
    project = Project(title="截断测试")
    db_session.add(project)
    db_session.commit()

    text, _meta = tree_router._generate_text(
        project=project,
        session=db_session,
        endpoint="test",
        system="system",
        user="user",
    )

    assert text == "完整正文。"
    assert len(provider.max_tokens) == 2
    assert provider.max_tokens[1] > provider.max_tokens[0]
    assert "上次输出被截断" in provider.users[1]


def test_polish_rewrite_omits_duplicate_source() -> None:
    project, node = _project(), _node()
    _, with_source = build_content_prompt(
        project=project,
        node=node,
        active_path=_path(),
        mode="polish",
    )
    assert CONTENT in with_source

    _, without_source = build_content_prompt(
        project=project,
        node=node,
        active_path=_path(),
        mode="polish",
        omit_source=True,
    )
    assert CONTENT not in without_source
    assert "【待润色正文" not in without_source
    assert "【上一稿】" in without_source


def test_generate_text_uses_mode_specific_temperature(db_session, monkeypatch) -> None:
    from app.config import get_settings
    from app.llm.base import LLMResult
    from app.routers import tree as tree_router

    class TempProvider:
        name = "fake"
        model = "fake-test"

        def generate_text(self, *, system, user, max_tokens, temperature=None, thinking=None):
            return LLMResult(text="正文。", model=self.model)

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        tree_router, "build_provider", lambda _settings: TempProvider()
    )
    project = Project(title="温度测试")
    db_session.add(project)
    db_session.commit()

    _, generate_meta = tree_router._generate_text(
        project=project,
        session=db_session,
        endpoint="test",
        system="system",
        user="user",
        mode="generate",
    )
    _, polish_meta = tree_router._generate_text(
        project=project,
        session=db_session,
        endpoint="test",
        system="system",
        user="user",
        mode="polish",
    )
    settings = get_settings()
    assert generate_meta.temperature == settings.content_temperature
    assert polish_meta.temperature == settings.polish_temperature
    assert settings.polish_temperature < settings.content_temperature


def test_generate_text_sanitizes_wrapping_fence(db_session, monkeypatch) -> None:
    from app.llm.base import LLMResult
    from app.routers import tree as tree_router

    class FenceProvider:
        name = "fake"
        model = "fake-test"

        def generate_text(self, *, system, user, max_tokens, temperature=None, thinking=None):
            return LLMResult(
                text="```markdown\n# 标题\n他关掉灯。\n```",
                model=self.model,
            )

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        tree_router, "build_provider", lambda _settings: FenceProvider()
    )
    project = Project(title="净化测试")
    db_session.add(project)
    db_session.commit()

    text, _meta = tree_router._generate_text(
        project=project,
        session=db_session,
        endpoint="test",
        system="system",
        user="user",
    )
    assert text == "他关掉灯。"


def test_granularity_selects_content_prompt() -> None:
    project, node = _project(), _node()
    path = [node]

    scene_system, scene_user = build_content_prompt(
        project=project,
        node=node,
        active_path=path,
        mode="generate",
        granularity="scene",
    )
    assert "1000–1800" in scene_user
    assert "2–5 句" not in scene_user
    assert "叙述粒度：场景式" in scene_system
    assert "概述式" not in scene_system

    mixed_system, mixed_user = build_content_prompt(
        project=project,
        node=node,
        active_path=path,
        mode="generate",
        granularity="mixed",
    )
    assert "800–1400" in mixed_user
    assert "叙述粒度：混合" in mixed_system

    summary_system, summary_user = build_content_prompt(
        project=project,
        node=node,
        active_path=path,
        mode="generate",
        granularity="summary",
    )
    assert "400–700" in summary_user
    assert "2–5 句" in summary_user
    assert "叙述粒度：概述式" in summary_system


def test_generation_settings_defaults_to_scene() -> None:
    from app.schemas import GenerationSettings

    assert GenerationSettings().granularity == "scene"


def test_candidates_prompt_injects_ledger_recent_and_state_change() -> None:
    project = _project()
    parent = _node()
    _, user = build_candidates_prompt(
        project=project,
        parent=parent,
        active_path=[parent],
        sibling_titles=["旧分支标题"],
        count=3,
        batch=2,
        ledger_block="【叙事台账】\n有效事实：\n- 他（人物）｜location：出租屋",
        recent_chapters=[
            ("第一章 雨夜", "第一章的完整正文。" * 20),
            ("第二章 獠牙", "第二章的完整正文。" * 20),
        ],
    )
    assert "【叙事台账】" in user
    assert "【前两章正文（全文）】" in user
    assert "## 第一章 雨夜" in user
    assert "## 第二章 獠牙" in user
    assert "状态变化" in user
    assert "至少 1000 字" not in user
    assert "80–140 字" in user
    assert "彼此差异明显" in user
    assert "正文节选" not in user
    assert "本节点事件链" in user


def test_quick_opening_and_continuation_ask_for_one_compact_plan():
    from app.llm.context import build_opening_candidates_prompt
    project = _project()
    parent = _node()
    opening = build_opening_candidates_prompt(project=project, count=1, batch=1)
    continuation = build_candidates_prompt(
        project=project, parent=parent, active_path=[parent],
        sibling_titles=[], count=1, batch=2,
        recent_chapters=[("前章", "开头标记" + "雨" * 30000 + "结尾标记")],
    )
    for system, user in (opening, continuation):
        assert "彼此差异" not in system + user
        assert "1000 字" not in system + user
        assert "40–90 字" in user
    assert "结尾标记" in continuation[1] and "开头标记" not in continuation[1]
    assert len(continuation[1]) < 12000
