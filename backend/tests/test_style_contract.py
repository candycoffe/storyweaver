"""文风合同与正文 prompt 的回归测试（合成数据，不读生产库）。"""

from __future__ import annotations

import json

from app.llm.context import build_content_prompt
from app.llm.generation_settings import apply_generation_settings
from app.llm.style_contract import (
    audit_style_card,
    audit_text,
    compile_style_contract,
    detect_direction_conflicts,
    relax_contract,
    relaxed_rule_labels,
    render_contract,
    render_final_reminder,
    static_directions,
    style_hash,
)
from app.models import Node, Project
from app.schemas import GenerationSettings


def _writing_style(sample: str | None = None) -> dict:
    return {
        "presets": ["冷幽默讽刺", "白描"],
        "custom_presets": [],
        "style": {
            "narrative_voice": "第三人称限知",
            "syntax": "短句，事件链推进",
            "diction": "日常物件",
            "dialogue": "少量",
            "paragraph": "一段一件事",
            "prohibitions": "形容词堆叠；连续比喻；成段内心戏",
            "granularity": "summary",
        },
        "sample": sample
        if sample is not None
        else (
            "他在步入社会的那一年，身体开始长出不属于自己的东西："
            "牙齿、硬块，还有一件像旧毛衣一样黏在锁骨下的活物。"
            "它随“我”的呼吸起伏，像一根没剪干净的线头。"
            "怪物化像慢性病一样在城市里扩散；被请出人群之后，"
            "他才第一次在自己身体里和那个东西谈判。"
        ),
    }


def _project(sample: str | None = None) -> Project:
    bible = {
        "logline": (
            "他步入社会那一年，身体开始长出不属于自己的东西："
            "牙齿、硬块、像旧毛衣一样的活物；怪物化像慢性病一样扩散；"
            "被请出人群之后，他才第一次和那个东西谈判。"
        ),
        "characters": "他：刚步入社会。叙述紧贴他的动作与随身物件，不进入他的内心解释。",
        "world": "当代中国城市。视觉沿用画风卡：暗调写实。",
        "tone": "冷幽默，白描为主，句子中长、逗号密。",
        "rules": "1. 怪物化从身体开始。2. 情绪不直接命名，必须落在具体物件上。3. 每句话都要有作用，留下物证。",
        "ending_direction": "",
    }
    return Project(
        id="project-1",
        title="怪物",
        writing_style_json=json.dumps(_writing_style(sample), ensure_ascii=False),
        story_bible_json=json.dumps(bible, ensure_ascii=False),
    )


def _nodes() -> tuple[Node, Node]:
    root = Node(
        id="node-root",
        project_id="project-1",
        title="01 开场",
        summary="他起床，发现长牙。",
        core="建立异常。",
    )
    current = Node(
        id="node-current",
        project_id="project-1",
        title="02 獠牙",
        summary="他睡醒发现我长出了吸血鬼一样的牙齿，还觉得挺好看。",
        core="引起兴趣。",
        content="手机靠在镜面上，取景框卡住下半张脸。",
    )
    return root, current


def test_compile_contract_maps_three_bans_and_keeps_detail_first() -> None:
    project = _project()
    contract = compile_style_contract(project)
    checks = {rule.check for rule in contract.rules}
    assert contract.granularity == "summary"
    assert {"adjective_density", "simile_density", "mental_density"} <= checks
    detail = next(rule for rule in contract.rules if rule.check == "detail_density")
    assert "2–5 句" in detail.positive
    assert contract.primary == "冷幽默讽刺"
    assert contract.accent == "白描"
    assert style_hash(project) == style_hash(project)


def test_contract_flags_sample_conflicts() -> None:
    project = _project()
    contract = compile_style_contract(project)
    warnings = "\n".join(contract.warnings)
    assert "相似度" in warnings
    assert "第三人称" in warnings
    assert "比喻" in warnings
    assert "写法指令" in warnings


def test_empty_style_does_not_add_default_bans() -> None:
    project = Project(
        id="old-project",
        title="旧项目",
        writing_style_json=None,
        story_bible_json=None,
    )
    contract = compile_style_contract(project)
    assert contract.rules == ()
    root, current = _nodes()
    system, user = build_content_prompt(
        project=project,
        node=current,
        active_path=[root, current],
        mode="generate",
    )
    assert "【文风合同｜硬约束】" not in system
    assert "长度由内容需要决定" in user


def test_long_sample_never_drops_rules() -> None:
    project = _project(sample="样" * 2400)
    contract = compile_style_contract(project)
    assert len(contract.rules) >= 3
    assert all(rule.positive for rule in contract.rules)


def test_content_prompt_uses_contract_and_excludes_old_draft() -> None:
    project = _project()
    root, current = _nodes()
    system, user = build_content_prompt(
        project=project,
        node=current,
        active_path=[root, current],
        mode="generate",
    )
    assert "【文风合同｜硬约束】" in system
    assert "R1." in system
    assert "按事件链推进" in user
    assert "【最后提醒｜输出前自检】" in user
    assert "手机靠在镜面上" not in user
    assert "画风卡" not in user
    assert "视觉沿用画风卡" not in user
    assert "白描为主" not in user
    assert "必须落在具体物件上" not in user
    assert current.summary in user
    assert "摘要人称混用" in user


def test_polish_includes_text_once_and_labels_it() -> None:
    project = _project()
    root, current = _nodes()
    _, user = build_content_prompt(
        project=project,
        node=current,
        active_path=[root, current],
        mode="polish",
    )
    assert user.count("手机靠在镜面上") == 1
    assert "【待润色正文｜只改语言，不是风格样例】" in user
    assert "改善语言、节奏与画面感" not in user


def test_audit_style_card_returns_rules_and_warnings() -> None:
    audit = audit_style_card(
        _writing_style(),
        {"logline": _writing_style()["sample"]},
    )
    assert len(audit["rules"]) >= 3
    assert audit["sample_stats"]["paragraphs"] == 1
    assert any("相似度" in warning for warning in audit["warnings"])


def test_direction_conflicts_and_relaxed_rules() -> None:
    project = _project()
    contract = compile_style_contract(project)
    conflicts = detect_direction_conflicts(contract, "更细腻的心理描写")
    assert conflicts
    assert any(item["label"] == "不成段内心戏" for item in conflicts)
    assert detect_direction_conflicts(contract, "心理只留一句") == []
    relaxed = relax_contract(contract, [conflicts[0]["rule_id"]])
    assert all(rule.id != conflicts[0]["rule_id"] for rule in relaxed.rules)
    assert relaxed_rule_labels(contract, [conflicts[0]["rule_id"]])


def test_content_prompt_includes_direction_and_exception() -> None:
    project = _project()
    root, current = _nodes()
    mental = next(
        rule
        for rule in compile_style_contract(project).rules
        if rule.check == "mental_density"
    )
    _, user = build_content_prompt(
        project=project,
        node=current,
        active_path=[root, current],
        mode="generate",
        direction="更细腻的心理描写",
        relaxed_rule_ids=[mental.id],
    )
    assert "【本次写作方向】" in user
    assert "更细腻的心理描写" in user
    assert "【本次例外】" in user
    assert f"{mental.id} {mental.label}" in user
    assert mental.positive not in user


def test_content_prompt_direction_without_relax_keeps_contract() -> None:
    project = _project()
    root, current = _nodes()
    system, user = build_content_prompt(
        project=project,
        node=current,
        active_path=[root, current],
        mode="generate",
        direction="更细腻的心理描写",
    )
    assert "【本次写作方向】" in user
    assert "更细腻的心理描写" in user
    assert "【本次例外】" not in user
    assert "每个节点最多 1 句简短心理判断" in system


def test_static_directions_follow_contract() -> None:
    contract = compile_style_contract(_project())
    texts = [item["text"] for item in static_directions(contract)]
    assert 3 <= len(texts) <= 5
    assert any("事件链" in text for text in texts)


def test_generation_settings_are_inserted_before_final_reminder() -> None:
    project = _project()
    user = "正文\n\n【最后提醒｜输出前自检】\n1. 旧提醒"
    result = apply_generation_settings(
        user,
        None,  # type: ignore[arg-type] - 只有规则，不查库
        project,
        GenerationSettings(rules="不新增主要人物"),
    )
    assert result.index("本次内容边界") < result.index("【最后提醒")


def test_audit_text_flags_meta_binary_and_first_person() -> None:
    contract = compile_style_contract(_project())
    text = (
        "他站在门口，没有立刻进去。"
        "不是他不想走，而是他不能走。"
        "我跟着他进了走廊。"
        "总之，事情就是这样。"
    )
    audit = audit_text(text, contract)
    ids = {issue["rule_id"] for issue in audit["issues"]}
    assert "ai.binary_contrast" in ids
    assert "ai.first_person_leak" in ids
    assert "ai.meta_discourse" in ids
    assert audit["stats"]["sentences"] >= 4
    assert audit["stats"]["sentence_cv"] >= 0


def test_audit_text_clean_text_has_no_errors() -> None:
    contract = compile_style_contract(_project())
    audit = audit_text("他把钥匙放在桌上，出门。风从门缝里进来。", contract)
    assert not any(issue["severity"] == "error" for issue in audit["issues"])


def _v2_project(profile: dict[str, str] | None = None) -> Project:
    values = {
        "genre_tone": "悬疑",
        "pov": "第三人称限知",
        "voice": "克制",
        "syntax": "短句推进",
        "diction": "日常白描",
        "dialogue": "少而潜台词",
        "paragraph": "一段一件事",
    }
    values.update(profile or {})
    return Project(
        title="文风 v2",
        inspiration="一个测试故事",
        writing_style_json=json.dumps(
            {
                "version": 2,
                "profile": values,
                "prohibitions": ["二元对照句式", "段末升华"],
                "sample": "他站在门口，没有进去。",
                "reference": "他站在门口，雨从屋檐落下来。" * 20,
            },
            ensure_ascii=False,
        ),
    )


def test_v2_contract_splits_hard_and_soft() -> None:
    contract = compile_style_contract(_v2_project())
    assert contract.version == 2
    assert contract.narrative_voice == "第三人称限知"
    assert contract.granularity == "summary"
    checks = {rule.check for rule in contract.rules}
    assert {"pov", "paragraph_mode", "detail_density"} <= checks
    assert any("类型/基调" in line for line in contract.soft_lines)
    rendered = render_contract(contract)
    assert "【文风合同｜硬约束】" in rendered
    assert "【文风坐标｜软倾向】" in rendered
    assert "硬约束优先" in rendered
    assert "视角：第三人称限知" in rendered
    assert "叙述粒度｜按事件链推进" in rendered
    reminder = render_final_reminder(contract)
    assert "第三人称限知" in reminder


def test_v2_conflict_detected() -> None:
    contract = compile_style_contract(
        _v2_project({"dialogue": "无对白", "paragraph": "对白驱动"})
    )
    assert contract.warnings
    assert "无对白" in contract.warnings[0]