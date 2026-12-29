"""8 块装配：确定性、长度上限、锁定词必现、截断顺序。"""

from __future__ import annotations

from types import SimpleNamespace

from app.llm.prompt_assembler import (
    BLOCK_ORDER,
    PROMPT_MAX_CHARS,
    assemble_prompt_blocks,
    baseline_negative,
)


def _project(**visual: object) -> SimpleNamespace:
    return SimpleNamespace(
        aspect_ratio="9:16",
        visual_style_json={"presets": ["胶片"], "style": dict(visual)},
    )


def _shot(**overrides: object) -> SimpleNamespace:
    base = {
        "shot_type": "中近景",
        "angle": "平视",
        "focal_length": "50mm",
        "composition": "三分",
        "camera_motion": "固定",
        "mood": "下颌收紧",
        "visual_description": "林默站在柜台后",
        "negative_prompt": None,
        "lock_ids": [],
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _character(name: str = "林默", item_id: str = "c1") -> SimpleNamespace:
    return SimpleNamespace(
        id=item_id, name=name, description=None, traits_json=None
    )


def _scene(item_id: str = "s1", **traits: object) -> SimpleNamespace:
    return SimpleNamespace(
        id=item_id,
        name="旧书店",
        description="木质书架到顶，柜台在右侧",
        traits_json=dict(traits) if traits else None,
    )


LOCKS = [
    {"id": "LOCK-COAT", "words": "navy wool overcoat", "owner_id": "c1"},
    {"id": "LOCK-SCAR", "words": "左手腕旧疤", "owner_id": "c1"},
    {"id": "LOCK-WINDOW", "words": "磨砂玻璃门", "owner_id": "s1"},
]


# ---------- 确定性 ----------


def test_assemble_is_deterministic() -> None:
    """同一镜头装配 5 次必须逐字相同——这是整条链路可复现的前提。"""
    kwargs = dict(
        project=_project(medium="35mm 胶片摄影", palette="低饱和青灰"),
        shot=_shot(lock_ids=["LOCK-COAT"]),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    runs = [assemble_prompt_blocks(**kwargs) for _ in range(5)]
    assert len({run["positive"] for run in runs}) == 1
    assert len({run["negative"] for run in runs}) == 1


def test_character_appearance_and_outfit_survive_without_a_scene_card():
    character = _character()
    character.appearance = "银色短发"
    character.outfit = "藏青大衣"
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-COAT"]),
        characters=[character],
        locks_pool=LOCKS,
    )
    assert "银色短发" in result["positive"] and "藏青大衣" in result["positive"]
    assert "navy wool overcoat" not in result["blocks"]["environment"]
    assert result["positive"].count("林默站在柜台后") == 1


# ---------- 8 块齐全 ----------


def test_all_eight_blocks_present() -> None:
    result = assemble_prompt_blocks(
        project=_project(medium="水彩"),
        shot=_shot(lock_ids=["LOCK-COAT"]),
        characters=[_character()],
        scenes=[_scene(lighting="暖黄台灯")],
        locks_pool=LOCKS,
    )
    blocks = result["blocks"]
    assert set(blocks) == set(BLOCK_ORDER)
    for key in BLOCK_ORDER:
        assert blocks[key], f"{key} 块为空"
    assert isinstance(blocks["exclusions"], list)
    assert "文字" in blocks["exclusions"]


def test_positive_follows_block_order() -> None:
    result = assemble_prompt_blocks(
        project=_project(medium="胶片"),
        shot=_shot(),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    positive = result["positive"]
    assert positive.index("9:16") == 0  # 画幅在最前
    assert positive.index("中近景") < positive.index("林默")  # 取景先于主体


# ---------- 锁定词 ----------


def test_lock_words_appear_verbatim_in_subject() -> None:
    """锁定词必须原样进主体块，不是 id、不是改写。"""
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-COAT", "LOCK-SCAR"]),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    subject = result["blocks"]["subject"]
    assert "navy wool overcoat" in subject
    assert "左手腕旧疤" in subject
    assert "LOCK-COAT" not in subject


def test_lock_words_lead_the_subject_block() -> None:
    """锁定词置顶：生图工具对前半段权重更高。"""
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-COAT"]),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    subject = result["blocks"]["subject"]
    assert subject.startswith("navy wool overcoat")


def test_undefined_lock_is_reported_not_injected() -> None:
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-GHOST"]),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    assert result["lock_missing"] == ["LOCK-GHOST"]
    assert "LOCK-GHOST" not in result["blocks"]["subject"]


def test_lock_words_survive_long_content() -> None:
    """主体块自身超预算时，锁定词也不能被截掉。"""
    result = assemble_prompt_blocks(
        project=_project(medium="很" * 200, palette="长" * 200),
        shot=_shot(
            lock_ids=["LOCK-COAT"],
            visual_description="填充" * 300,
        ),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    assert "navy wool overcoat" in result["blocks"]["subject"]


def test_scene_lock_goes_to_environment_not_subject() -> None:
    """场景锁进环境块，人物锁进主体块。分派错了「藏青大衣」会跑进环境里。"""
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-COAT", "LOCK-WINDOW"]),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    subject = result["blocks"]["subject"]
    environment = result["blocks"]["environment"]
    assert "navy wool overcoat" in subject
    assert "navy wool overcoat" not in environment
    assert "磨砂玻璃门" in environment
    assert "磨砂玻璃门" not in subject


def test_lock_without_owner_defaults_to_subject() -> None:
    """老数据的锁没有 owner_id，也要出现——宁可放主体，不能丢。"""
    legacy_locks = [
        {"id": "LOCK-OLD", "words": "灰色围巾"},
        {"id": "LOCK-COAT", "words": "navy wool overcoat", "owner_id": "c1"},
    ]
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-OLD", "LOCK-COAT"]),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=legacy_locks,
    )
    assert "灰色围巾" in result["blocks"]["subject"]
    assert "navy wool overcoat" in result["blocks"]["subject"]


# ---------- 长度 ----------


def test_typical_shot_is_well_under_limit() -> None:
    result = assemble_prompt_blocks(
        project=_project(medium="35mm 胶片摄影", palette="低饱和青灰"),
        shot=_shot(lock_ids=["LOCK-COAT"]),
        characters=[_character()],
        scenes=[_scene(lighting="暖黄台灯")],
        locks_pool=LOCKS,
    )
    assert result["length"] <= PROMPT_MAX_CHARS
    assert result["truncated"] is False


def test_block_budget_has_no_off_by_one() -> None:
    """预算含分隔符。早期实现在锁定词与尾巴之间漏算一个「，」，
    满载时主体块正好 161 字，超预算 1 字——门禁按 >160 判定，
    装配出来的干净数据自己触发 E06。"""
    heavy = "林默和周砚在柜台两侧对视，" * 20
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-COAT"], visual_description=heavy),
        characters=[_character(), _character("周砚")],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    assert len(result["blocks"]["subject"]) <= 160

    # 环境块同理
    long_scene = SimpleNamespace(
        id="s1",
        name="旧书店",
        description="木质书架从地板排到天花板，" * 20,
        traits_json={"lighting": "暖黄台灯"},
    )
    env = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(lock_ids=["LOCK-WINDOW"]),
        characters=[_character()],
        scenes=[long_scene],
        locks_pool=LOCKS,
    )
    assert len(env["blocks"]["environment"]) <= 140


def test_block_budgets_are_enforced_even_under_total_limit() -> None:
    """块预算不是「总长超了才压」，是硬上限。

    早期实现只在总长超 600 时才裁块，结果单块可以到 325 字：
    装配出来的干净数据立刻被门禁 E06 判错，等于自己给自己造脏数据。
    """
    long_scene = SimpleNamespace(
        name="旧书店",
        description="木质书架从地板排到天花板，" * 8,
        traits_json={"lighting": "暖黄台灯从右上打下来"},
    )
    result = assemble_prompt_blocks(
        project=_project(medium="很长的媒介描述" * 12, palette="很长的色调" * 12),
        shot=_shot(visual_description="画面" * 150),
        characters=[_character(), _character("周砚")],
        scenes=[long_scene],
        locks_pool=LOCKS,
    )
    blocks = result["blocks"]
    assert len(blocks["style"]) <= 60
    assert len(blocks["framing"]) <= 60
    assert len(blocks["subject"]) <= 160
    assert len(blocks["expression"]) <= 60
    assert len(blocks["environment"]) <= 140
    assert len(blocks["light"]) <= 60
    assert result["length"] <= PROMPT_MAX_CHARS


def test_truncation_sacrifices_style_before_subject() -> None:
    """截断顺序 2→6→4：风格先被砍，主体后砍。"""
    result = assemble_prompt_blocks(
        project=_project(medium="媒介" * 100, palette="色调" * 100),
        shot=_shot(
            lock_ids=["LOCK-COAT"],
            visual_description="画面细节" * 40,
        ),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    style = result["blocks"]["style"]
    subject = result["blocks"]["subject"]
    # 风格块被压到预算内，主体保留的比风格多
    assert len(style) <= 60
    assert len(subject) >= len(style)


# ---------- 心理学词与动作词 ----------


def test_psychology_words_are_stripped() -> None:
    """神态只写可见表情。「若有所思」这类词生图读不懂。"""
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(mood="内心忐忑，若有所思地看着窗外"),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    expression = result["blocks"]["expression"]
    assert "内心" not in expression
    assert "若有所思" not in expression
    assert "窗外" in expression


def test_action_process_words_are_stripped() -> None:
    """静态生图只写起点定格，「正在缓缓地」会出糊影。"""
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(visual_description="林默正在缓缓地转过身来"),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    subject = result["blocks"]["subject"]
    assert "正在" not in subject
    assert "缓缓地" not in subject
    assert "林默" in subject


# ---------- 负向词 ----------


def test_negative_is_union_of_baseline_and_prohibitions() -> None:
    result = assemble_prompt_blocks(
        project=_project(visual_prohibitions="高饱和，塑料感"),
        shot=_shot(negative_prompt="额外镜头词"),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    negative = result["blocks"]["exclusions"]
    baseline = baseline_negative()
    # 基线全在
    for token in baseline[:5]:
        assert token in negative
    # 画风卡禁止项进来了
    assert "高饱和" in negative
    assert "塑料感" in negative
    # 镜头级补充也进来了
    assert "额外镜头词" in negative


def test_negative_medium_adds_exclusions() -> None:
    """写实媒介要禁 anime；日漫要禁 photorealistic。"""
    realistic = assemble_prompt_blocks(
        project=_project(medium="写实摄影"),
        shot=_shot(),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    assert "anime" in realistic["blocks"]["exclusions"]

    manga = assemble_prompt_blocks(
        project=_project(medium="日式漫画"),
        shot=_shot(),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    assert "photorealistic" in manga["blocks"]["exclusions"]


def test_negative_has_no_duplicates() -> None:
    result = assemble_prompt_blocks(
        project=_project(visual_prohibitions="文字，水印"),
        shot=_shot(negative_prompt="文字, 水印"),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    exclusions = result["blocks"]["exclusions"]
    assert len(exclusions) == len(set(exclusions))


# ---------- 空镜与兜底 ----------


def test_empty_shot_falls_back_to_visual_description() -> None:
    """没挂场景卡时环境块不能是空的，否则 E05 报缺块。"""
    result = assemble_prompt_blocks(
        project=_project(),
        shot=_shot(visual_description="空荡的走廊，尽头一扇窗"),
        characters=[],
        scenes=[],
        locks_pool=LOCKS,
    )
    assert result["blocks"]["environment"]
    assert "空荡的走廊" in result["blocks"]["environment"]


def test_aspect_ratio_defaults_to_vertical() -> None:
    project = SimpleNamespace(aspect_ratio=None, visual_style_json={})
    result = assemble_prompt_blocks(
        project=project,
        shot=_shot(),
        characters=[_character()],
        scenes=[_scene()],
        locks_pool=LOCKS,
    )
    assert result["blocks"]["aspect"] == "9:16"
