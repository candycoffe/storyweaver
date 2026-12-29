"""文风合同：把自由文本的文风卡编译成可执行、可渲染的写作约束。

这一层不调用模型，也不改数据库；它只回答三件事：
1. 用户写的文风卡到底包含哪几条规则；
2. 这些规则之间、规则与样例/故事圣经之间有没有冲突；
3. 正文生成时应该按什么顺序、什么措辞把它们送进提示词。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, replace
from typing import Any

from app.llm.continuation_visibility import Visibility
from app.llm.style_options import (
    BOARDS,
    DEFAULT_PROHIBITIONS,
    conflict_messages,
    option_for,
    prohibition_for,
)
from app.models import Project
from app.schemas import load_json

MAX_SAMPLE_CHARS = 500
MAX_REFERENCE_CHARS = 3000
MAX_RULES = 8
MAX_PATH_NODES = 12

# 这些词出现在故事圣经里，通常意味着“写法”而不是“事实”。
STYLE_KEYWORDS = (
    "视角",
    "人称",
    "叙述",
    "句法",
    "句长",
    "句子",
    "标点",
    "白描",
    "描写",
    "细节",
    "场景",
    "用词",
    "修辞",
    "节奏",
    "段落",
    "意识流",
    "画面",
    "视觉",
    "镜头",
    "构图",
    "光线",
    "色彩",
    "质感",
    "文笔",
    "文体",
    "写法",
    "笔法",
    "情绪",
    "物证",
    "具体物件",
    "感官",
    "动作",
    "对白比例",
)

GRANULARITY_LABELS = {
    "summary": "概述式（一个节点 2–5 句，按事件链推进）",
    "scene": "场景式（一个节点写一个完整场景）",
    "mixed": "混合（概述与场景按节点标记）",
}


@dataclass(frozen=True)
class StyleRule:
    """一条可渲染的文风规则。`original` 只用于 UI 对照。"""

    id: str
    label: str
    original: str
    positive: str
    check: str
    severity: str = "hard"


@dataclass(frozen=True)
class StyleChoice:
    """v2 的一个板块选择；一个选项就是一个完整风格包。"""

    board_id: str
    board_label: str
    option_label: str
    prompt: str
    kind: str  # "hard" | "soft"


@dataclass(frozen=True)
class StyleContract:
    """一次生成实际使用的文风合同。"""

    primary: str
    accent: str | None
    granularity: str
    rules: tuple[StyleRule, ...]
    sample: str
    narrative_voice: str
    syntax: str
    diction: str
    dialogue: str
    paragraph: str
    warnings: tuple[str, ...]
    # v2：板块选择、软倾向、禁止项、参考片段；legacy 保持空默认。
    version: int = 1
    choices: tuple[StyleChoice, ...] = ()
    soft_lines: tuple[str, ...] = ()
    prohibitions: tuple[str, ...] = ()
    reference: str = ""

    @property
    def rule_count(self) -> int:
        return len(self.rules)


def style_hash(project: Project) -> str:
    """给每次生成留一个可对照的文风卡指纹（不落库）。"""
    raw = project.writing_style_json or ""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if value is None:
        return ""
    return str(value).strip()


def split_prohibitions(text: str) -> list[str]:
    """把一段禁令拆成原子条款，保留用户原话。"""
    raw = _as_text(text)
    if not raw:
        return []
    # 先按分号/句号/换行拆；再在“，禁止”前拆开，兼容“禁止细节描写，禁止细碎场景”。
    parts = re.split(r"[；;。\n]+", raw)
    expanded: list[str] = []
    for part in parts:
        for chunk in re.split(r"[，,](?=禁止)", part):
            cleaned = chunk.strip(" ，,；;。\n")
            if cleaned:
                expanded.append(cleaned)
    # 去重但保持顺序
    seen: set[str] = set()
    result: list[str] = []
    for item in expanded:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def sample_stats(sample: str) -> dict[str, Any]:
    """样例的可观察统计；用于体检和冲突提示。"""
    text = _as_text(sample)
    paragraphs = [line for line in text.split("\n") if line.strip()]
    sentences = [item for item in re.split(r"[。！？!?]", text) if item.strip()]
    chars = len(re.sub(r"\s", "", text))
    return {
        "chars": chars,
        "paragraphs": len(paragraphs),
        "sentences": len(sentences),
        "avg_sentence_chars": round(chars / len(sentences), 1) if sentences else 0,
        "simile_count": len(re.findall(r"像|仿佛|如同|宛如|好似", text)),
        "first_person_count": len(re.findall(r"我(?:们)?", text)),
        "exclamation_count": text.count("！") + text.count("!"),
        "ellipsis_count": text.count("…"),
    }


def _granularity(style: dict[str, Any], sample: str) -> str:
    explicit = _as_text(style.get("granularity")).lower()
    if explicit in {"summary", "scene", "mixed"}:
        return explicit
    # 旧数据没有 granularity 时，从样例推断；默认概述式（更符合“直接推进”）。
    stats = sample_stats(sample)
    if stats["paragraphs"] >= 3 and stats["avg_sentence_chars"] <= 30:
        return "scene"
    if stats["paragraphs"] <= 2 and stats["sentences"] <= 6:
        return "summary"
    return "summary"


def _detail_positive(granularity: str) -> str:
    if granularity == "scene":
        return (
            "一个节点写一个完整场景；只写与事件相关的细节，"
            "不写与事件无关的环境、身体和动作细节。"
        )
    if granularity == "mixed":
        return (
            "概述节点 2–5 句按事件链推进；场景节点只写相关细节。"
            "不把单个动作拆成多个段落。"
        )
    return (
        "按事件链推进：一个节点 2–5 句；不展开单个动作或场景；"
        "细节只保留推动事件、情绪或信息所必需的 1 个。"
    )


def _rule_from_text(text: str, granularity: str, index: int) -> StyleRule:
    """把一条中文禁令映射成正向、可观察的规则。"""
    original = text.strip()
    rid = f"R{index}"

    if any(word in original for word in ("形容词", "修饰语", "堆叠")):
        return StyleRule(
            id=rid,
            label="不堆叠形容词",
            original=original,
            positive=(
                "同一名词前最多 1 个修饰语；不连续堆 2 个以上形容词；"
                "情绪与状态优先用动作、物件或一句短判断呈现。"
            ),
            check="adjective_density",
        )
    if any(word in original for word in ("比喻", "修辞", "华丽")):
        return StyleRule(
            id=rid,
            label="不连续比喻",
            original=original,
            positive=(
                "每个节点最多 1 个明喻，喻体来自日常物件；"
                "不连续使用两个比喻，不写比喻链。"
            ),
            check="simile_density",
        )
    if any(word in original for word in ("心理", "情绪", "内心", "动机")):
        return StyleRule(
            id=rid,
            label="不成段内心戏",
            original=original,
            positive=(
                "每个节点最多 1 句简短心理判断（如“他觉得……”）；"
                "不堆叠情绪形容词，不展开成段内心分析，其余用外部动作与对白。"
            ),
            check="mental_density",
        )
    if any(word in original for word in ("细节", "细碎", "铺陈", "场景描写")):
        return StyleRule(
            id=rid,
            label="不写细碎场景",
            original=original,
            positive=_detail_positive(granularity),
            check="detail_density",
        )
    if any(word in original for word in ("感叹号", "省略号", "标点", "煽情")):
        return StyleRule(
            id=rid,
            label="不用感叹号/省略号",
            original=original,
            positive="全文不使用感叹号和省略号；用句号收束。",
            check="punctuation",
        )
    if any(word in original for word in ("金句", "总结", "升华", "格言")):
        return StyleRule(
            id=rid,
            label="不写金句总结",
            original=original,
            positive="段落收在动作、物件或信息上；不写格言式总结与抒情升华。",
            check="semantic",
        )
    if any(
        word in original
        for word in ("二元对照", "不是…而是", "不是...而是", "不仅…还", "不仅...还")
    ):
        return StyleRule(
            id=rid,
            label="不用二元对照句式",
            original=original,
            positive=(
                "不用“不是X而是Y”“不仅…还…”的对照句；"
                "改成一个具体动作或短判断。"
            ),
            check="binary_contrast",
        )
    if any(word in original for word in ("主题", "道理", "批判", "议论")):
        return StyleRule(
            id=rid,
            label="不直接说主题",
            original=original,
            positive="不写议论句；主题只通过事件、动作与物件呈现。",
            check="semantic",
        )
    if any(word in original for word in ("全知", "他人内心", "跳入")):
        return StyleRule(
            id=rid,
            label="不进入他人内心",
            original=original,
            positive="只写主角可观察到的他人外部行为；不写他人的心理活动。",
            check="pov",
        )
    if any(word in original for word in ("惊悚", "奇观", "恐怖", "诡异")):
        return StyleRule(
            id=rid,
            label="不写成奇观惊悚",
            original=original,
            positive=(
                "异常用日常流程词汇描述；不用恐怖、惊悚、诡异、骇人等评价词。"
            ),
            check="banned_words",
        )
    return StyleRule(
        id=rid,
        label="按用户原话执行",
        original=original,
        positive=(
            f"按这条执行：{original}；"
            "如果无法与情节同时满足，优先简化情节，不追加描写。"
        ),
        check="semantic",
    )


def _dedupe_rules(rules: list[StyleRule]) -> list[StyleRule]:
    """同一 check 只保留一条；合并 original，避免 prompt 里重复。"""
    by_check: dict[str, StyleRule] = {}
    order: list[str] = []
    for rule in rules:
        key = rule.check
        if key not in by_check:
            by_check[key] = rule
            order.append(key)
        else:
            previous = by_check[key]
            originals = list(dict.fromkeys([previous.original, rule.original]))
            by_check[key] = replace(
                previous,
                original="；".join(originals),
                positive=previous.positive,
            )
    return [by_check[key] for key in order]


def _default_rule_texts(style: dict[str, Any]) -> list[str]:
    """只使用用户实际写下的禁令；没有就返回空，不替旧项目新增硬规则。"""
    return split_prohibitions(_as_text(style.get("prohibitions")))


def compile_style_contract(project: Project, *, visibility: Visibility | None = None) -> StyleContract:
    """从项目 JSON 编译文风合同；不修改任何数据。"""
    writing = load_json(project.writing_style_json) or {}
    # Compile from already filtered text: style sample/reference and rule
    # normalization may clip content, so final-prompt filtering alone is late.
    if visibility is not None and visibility.forbidden:
        writing = visibility.safe_value(writing)
    # v2：板块选择是唯一来源；旧项目没有 profile，继续走 legacy。
    if isinstance(writing.get("profile"), dict):
        return _compile_v2(project, writing)
    style = writing.get("style") if isinstance(writing.get("style"), dict) else {}
    style = style or {}

    presets = [
        item for item in writing.get("presets", []) if isinstance(item, str) and item.strip()
    ]
    primary = _as_text(style.get("primary")) or (presets[0] if presets else "未指定")
    accent = _as_text(style.get("accent")) or (
        presets[1] if len(presets) > 1 else None
    )
    sample = _as_text(writing.get("sample"))
    explicit_granularity = _as_text(style.get("granularity")).lower() in {
        "summary",
        "scene",
        "mixed",
    }
    granularity = _granularity(style, sample)

    rules = [
        _rule_from_text(text, granularity, index)
        for index, text in enumerate(_default_rule_texts(style), start=1)
    ]
    rules = _dedupe_rules(rules)[:MAX_RULES]
    # 只有新设置页显式写了粒度，才加「按事件链推进」；
    # 旧项目没有文风卡时不强行套 2–5 句。
    if explicit_granularity and not any(
        rule.check == "detail_density" for rule in rules
    ):
        rules = [
            StyleRule(
                id="R0",
                label="按事件链推进",
                original="叙述粒度",
                positive=_detail_positive(granularity),
                check="detail_density",
            )
        ] + rules
        rules = rules[:MAX_RULES]

    warnings = tuple(detect_conflicts(writing, project, style, sample, granularity, rules))
    return StyleContract(
        primary=primary,
        accent=accent,
        granularity=granularity,
        rules=tuple(rules),
        sample=sample,
        narrative_voice=_as_text(style.get("narrative_voice")),
        syntax=_as_text(style.get("syntax")),
        diction=_as_text(style.get("diction")),
        dialogue=_as_text(style.get("dialogue")),
        paragraph=_as_text(style.get("paragraph")),
        warnings=warnings,
    )


def _compile_v2(project: Project, writing: dict[str, Any]) -> StyleContract:
    """v2：7 个板块选择 → 硬约束 + 软倾向 + 禁止项。

    结构（视角/段落/禁止）是硬规则；文风（类型/语气/句法/用词/对白）是软倾向。
    这是调研里 DOC 反例的直接应用：约束过强会机械重复。
    """
    profile_raw = writing.get("profile")
    profile = {
        key: value.strip()
        for key, value in (profile_raw or {}).items()
        if isinstance(key, str) and isinstance(value, str) and value.strip()
    } if isinstance(profile_raw, dict) else {}

    prohibitions_raw = writing.get("prohibitions")
    if isinstance(prohibitions_raw, list):
        prohibitions = [
            item for item in prohibitions_raw if isinstance(item, str) and item.strip()
        ]
    else:
        prohibitions = list(DEFAULT_PROHIBITIONS)
    sample = _as_text(writing.get("sample"))[:MAX_SAMPLE_CHARS]
    reference = _as_text(writing.get("reference"))[:MAX_REFERENCE_CHARS]

    choices: list[StyleChoice] = []
    for board in BOARDS:
        label = profile.get(board.id)
        if not label:
            continue
        option = option_for(board.id, label)
        prompt = (
            option.prompt
            if option is not None
            else f"自定义方向：{label}；按这个方向写，但不要解释它。"
        )
        choices.append(
            StyleChoice(
                board_id=board.id,
                board_label=board.label,
                option_label=label,
                prompt=prompt,
                kind=board.kind,
            )
        )

    by_board = {choice.board_id: choice for choice in choices}
    paragraph = by_board.get("paragraph")
    paragraph_label = paragraph.option_label if paragraph is not None else ""
    if paragraph_label in ("一段一件事", "概述推进"):
        granularity = "summary"
    elif paragraph_label == "完整场景":
        granularity = "scene"
    else:
        granularity = "mixed"

    rules: list[StyleRule] = []
    pov = by_board.get("pov")
    if pov is not None:
        rules.append(
            StyleRule(
                id="POV",
                label=f"视角：{pov.option_label}",
                original="视角人称",
                positive=f"全文使用{pov.option_label}；不漂移。",
                check="pov",
            )
        )
    if paragraph is not None:
        rules.append(
            StyleRule(
                id="PARA",
                label=f"段落：{paragraph.option_label}",
                original="段落组织",
                positive=paragraph.prompt,
                check="paragraph_mode",
            )
        )
        if paragraph_label in ("一段一件事", "概述推进", "完整场景"):
            rules.append(
                StyleRule(
                    id="PARA_DETAIL",
                    label="叙述粒度",
                    original="叙述粒度",
                    positive=_detail_positive(
                        "scene" if paragraph_label == "完整场景" else "summary"
                    ),
                    check="detail_density",
                )
            )
    for index, label in enumerate(prohibitions, start=1):
        built_in = prohibition_for(label)
        base = _rule_from_text(label, granularity, index)
        rules.append(
            StyleRule(
                id=f"B{index}",
                label=label,
                original=label,
                positive=built_in.prompt if built_in is not None else base.positive,
                check=base.check,
            )
        )

    soft_lines = [
        f"{choice.board_label}：{choice.option_label}｜{choice.prompt}"
        for choice in choices
        if choice.kind == "soft"
    ]
    genre = by_board.get("genre_tone")
    voice = by_board.get("voice")
    syntax = by_board.get("syntax")
    diction = by_board.get("diction")
    dialogue = by_board.get("dialogue")
    return StyleContract(
        primary=genre.option_label if genre is not None else "未指定",
        accent=voice.option_label if voice is not None else None,
        granularity=granularity,
        rules=tuple(rules),
        sample=sample,
        narrative_voice=pov.option_label if pov is not None else "",
        syntax=syntax.prompt if syntax is not None else "",
        diction=diction.prompt if diction is not None else "",
        dialogue=dialogue.prompt if dialogue is not None else "",
        paragraph=paragraph.prompt if paragraph is not None else "",
        warnings=tuple(conflict_messages(profile)),
        version=2,
        choices=tuple(choices),
        soft_lines=tuple(soft_lines),
        prohibitions=tuple(prohibitions),
        reference=reference,
    )


def detect_conflicts(
    writing: dict[str, Any],
    project: Project,
    style: dict[str, Any],
    sample: str,
    granularity: str,
    rules: list[StyleRule],
) -> list[str]:
    """列出会直接影响生成稳定性的冲突；只提示，不自动改数据。"""
    warnings: list[str] = []
    bible = load_json(project.story_bible_json) or {}
    logline = _as_text(bible.get("logline"))
    stats = sample_stats(sample)
    rule_checks = {rule.check for rule in rules}

    if sample and logline:
        similarity = difflib.SequenceMatcher(None, sample, logline).ratio()
        if similarity >= 0.6:
            warnings.append(
                f"样例与故事梗概相似度 {similarity:.0%}，看起来像故事梗概，"
                "不像一段正文；模型可能把它当内容而不是文风。"
            )

    if sample and stats["paragraphs"] <= 1 and stats["sentences"] <= 4:
        warnings.append(
            "样例只有 1 段/4 句以内；请确认它是与目标正文同量级的语感样例，"
            "不是整篇故事梗概。"
        )

    voice = _as_text(style.get("narrative_voice"))
    if "第三" in voice and stats["first_person_count"] > 0:
        warnings.append(
            "叙述声音写第三人称，但样例里出现「我/我们」；"
            "模型可能跟着样例写第一人称。"
        )

    if "punctuation" in rule_checks and (
        stats["exclamation_count"] or stats["ellipsis_count"]
    ):
        warnings.append("样例含感叹号或省略号，与「不用感叹号/省略号」的规则冲突。")

    if "simile_density" in rule_checks and stats["simile_count"] > 1:
        warnings.append(
            f"样例含 {stats['simile_count']} 处比喻，与「不连续比喻」冲突；"
            "建议删到 1 处或放宽该规则。"
        )

    syntax = _as_text(style.get("syntax"))
    avg = stats["avg_sentence_chars"]
    if "中长句" in syntax and 0 < avg < 30:
        warnings.append(
            f"句法写「中长句」，但样例平均 {avg} 字/句；模型会优先学样例。"
        )
    if "短句" in syntax and avg > 40:
        warnings.append(
            f"句法写「短句」，但样例平均 {avg} 字/句；模型会优先学样例。"
        )

    for field_name in ("characters", "world", "rules"):
        leaks = style_sentences(_as_text(bible.get(field_name)))
        if leaks:
            warnings.append(
                f"故事圣经 {field_name} 里有 {len(leaks)} 句写法指令"
                "（如视角/句法/描写方式）；正文生成时会隔离，不进入事实块。"
            )

    if granularity != "scene" and any("细节" in rule.original for rule in rules):
        warnings.append(
            "「禁止细节描写」是绝对禁令；已按叙述粒度改写成"
            "「只保留推进事件所需的 1 个细节」，否则模型无法执行。"
        )

    if len(rules) > 5:
        warnings.append(
            f"硬规则 {len(rules)} 条，建议保留 3–5 条；过多会让模型无法同时满足。"
        )

    presets = [
        item for item in writing.get("presets", []) if isinstance(item, str) and item.strip()
    ]
    if len(presets) > 2:
        warnings.append(
            f"已选 {len(presets)} 个预设；建议只保留 1 个主风格 + 1 个辅风格，"
            "否则正向信号会互相稀释。"
        )
    custom = writing.get("custom_presets")
    if isinstance(custom, list) and set(custom) & set(presets):
        warnings.append("自定义预设库里包含已选预设；渲染时会去重，不会重复加权。")

    return warnings


DIRECTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "detail_density": (
        "细节",
        "场景",
        "描写",
        "展开",
        "铺陈",
        "环境",
        "动作链",
        "慢一点",
        "细腻",
    ),
    "mental_density": ("心理", "内心", "情绪", "感受", "想法", "纠结", "动机"),
    "simile_density": ("比喻", "修辞", "意象", "诗意"),
    "adjective_density": ("形容词", "修饰", "华丽"),
    "punctuation": ("感叹", "省略", "情绪标点"),
    "pov": ("全知", "他人内心", "视角切换", "所有人"),
    "paragraph_mode": ("展开", "细节", "场景", "长段", "铺陈", "多写", "慢一点"),
    "banned_words": ("恐怖", "惊悚", "诡异"),
    "semantic": ("金句", "升华", "总结", "主题", "道理", "议论"),
}

# 这些词表示“收紧”，即使命中同一关键词也不应判为冲突。
COMPATIBLE_DIRECTION_WORDS = (
    "只留",
    "最多",
    "少写",
    "少一点",
    "更少",
    "减少",
    "压缩",
    "不写",
    "去掉",
    "不要",
    "克制",
    "避免",
)


def detect_direction_conflicts(
    contract: StyleContract, direction: str | None
) -> list[dict[str, str]]:
    """检查一个写作方向是否与合同硬规则冲突；只提示，不自动改方向。"""
    text = _as_text(direction)
    if not text:
        return []
    compatible = any(word in text for word in COMPATIBLE_DIRECTION_WORDS)
    conflicts: list[dict[str, str]] = []
    for rule in contract.rules:
        words = DIRECTION_KEYWORDS.get(rule.check, ())
        matched = next((word for word in words if word in text), None)
        if not matched or compatible:
            continue
        conflicts.append(
            {
                "rule_id": rule.id,
                "label": rule.label,
                "positive": rule.positive,
                "reason": f"方向里出现「{matched}」，与「{rule.label}」冲突。",
            }
        )
    return conflicts


def static_directions(contract: StyleContract) -> list[dict[str, str]]:
    """不调用模型也能给出的 5 个常用方向；按合同规则定制。"""
    checks = {rule.check for rule in contract.rules}
    items: list[dict[str, str]] = []
    if "detail_density" in checks:
        items.append(
            {
                "text": "把这一段压成事件链：少写过程，多写结果",
                "reason": "对应合同里的「按事件链推进」",
            }
        )
    if "mental_density" in checks:
        items.append(
            {
                "text": "心理只留一句，其余用动作和物件",
                "reason": "对应「不成段内心戏」",
            }
        )
    if "simile_density" in checks:
        items.append(
            {
                "text": "比喻只留一个，最好来自日常物件",
                "reason": "对应「不连续比喻」",
            }
        )
    if "adjective_density" in checks:
        items.append(
            {
                "text": "少用形容词，把判断落到动作上",
                "reason": "对应「不堆叠形容词」",
            }
        )
    if "punctuation" in checks:
        items.append(
            {
                "text": "全部用句号收束，去掉感叹号和省略号",
                "reason": "对应「不用感叹号/省略号」",
            }
        )
    defaults = [
        {"text": "节奏更紧：把过渡压成一句", "reason": "让事件推进更快"},
        {"text": "结尾停在动作或物件上", "reason": "避免总结和升华"},
        {"text": "对白更少，用动作替代解释", "reason": "让信息从行为里漏出来"},
        {"text": "多留白：不解释人物动机", "reason": "把判断留给读者"},
    ]
    for item in defaults:
        if len(items) >= 5:
            break
        if item["text"] not in {existing["text"] for existing in items}:
            items.append(item)
    return items[:5]


def relax_contract(
    contract: StyleContract, relaxed_rule_ids: list[str] | None
) -> StyleContract:
    """本次生成临时移除用户明确放宽的规则；不改数据库。"""
    ids = {item for item in (relaxed_rule_ids or []) if item}
    if not ids:
        return contract
    rules = tuple(rule for rule in contract.rules if rule.id not in ids)
    return replace(contract, rules=rules)


def relaxed_checks(
    contract: StyleContract, relaxed_rule_ids: list[str] | None
) -> set[str]:
    """被放宽规则对应的检查项，用于让 lint 门禁同步放行。"""
    ids = {item for item in (relaxed_rule_ids or []) if item}
    return {rule.check for rule in contract.rules if rule.id in ids}


def relaxed_rule_labels(
    contract: StyleContract, relaxed_rule_ids: list[str] | None
) -> list[str]:
    ids = {item for item in (relaxed_rule_ids or []) if item}
    return [
        f"{rule.id} {rule.label}" for rule in contract.rules if rule.id in ids
    ]


def style_sentences(text: str) -> list[str]:
    """从故事圣经字段里挑出“写法句”，用于隔离和提示。"""
    if not text:
        return []
    parts = re.split(r"[。；;\n]+", text)
    return [
        part.strip()
        for part in parts
        if part.strip() and any(word in part for word in STYLE_KEYWORDS)
    ]


def filter_style_sentences(text: str) -> tuple[str, int]:
    """返回 (去掉写法句后的文本, 被隔离的句数)。"""
    if not text:
        return "", 0
    parts = re.split(r"[。；;\n]+", text)
    kept: list[str] = []
    removed = 0
    for part in parts:
        cleaned = part.strip()
        if not cleaned:
            continue
        if any(word in cleaned for word in STYLE_KEYWORDS):
            removed += 1
            continue
        kept.append(cleaned)
    return "；".join(kept), removed


def narration_person_rule(contract: StyleContract) -> str:
    """旁白人称规则：跟随文风合同的视角，不写死第一人称。

    旁白是「讲给观众听」的复述，通常比正文更贴身，但人称必须与正文一致：
    第一人称项目用「我」，第三人称项目用「他/她」，客观镜头项目不用人称代词。
    """
    voice = contract.narrative_voice or ""
    if "第一人称" in voice and "第三人称" not in voice:
        person = "用第一人称「我」"
    elif "第二人称" in voice:
        person = "用第二人称「你」"
    elif "客观镜头" in voice:
        person = "只陈述外部可见的动作，不引入人称叙述者"
    else:
        person = "用第三人称，贴着视角人物的见闻"
    return f"{person}；短句、可朗读；不念文学描写；不改情节。"


def _render_v2(contract: StyleContract, *, mode: str = "content") -> str:
    """v2 渲染：硬约束在前，软倾向在后；候选/旁白只取坐标。"""
    if mode == "candidates":
        lines = ["【文风坐标】", f"类型/基调：{contract.primary}"]
        if contract.accent:
            lines.append(f"语气：{contract.accent}")
        if contract.narrative_voice:
            lines.append(f"视角：{contract.narrative_voice}")
        if contract.diction:
            lines.append(f"用词：{contract.diction}")
        lines.append("候选标题与摘要符合这个语气即可，不需要执行标点/段落规则。")
        return "\n".join(lines)

    if mode == "narration":
        lines = [
            "【口语旁白规则】",
            narration_person_rule(contract),
            f"文风坐标：{contract.primary}",
        ]
        if contract.accent:
            lines.append(f"语气：{contract.accent}")
        return "\n".join(lines)

    lines = ["【文风合同｜硬约束】"]
    for rule in contract.rules:
        lines.append(f"{rule.label}｜{rule.positive}")
    if not contract.rules:
        lines.append("（未设置硬约束）")
    lines.append("硬约束优先：软倾向与硬约束冲突时，以硬约束为准。")
    lines.append("【文风坐标｜软倾向】")
    lines.extend(contract.soft_lines or ["（未设置软倾向）"])
    if contract.sample:
        lines.append("【语感样例｜只模仿粒度/句长/语气，不抄内容】")
        lines.append(contract.sample)
    if contract.warnings:
        lines.append("【冲突提示】")
        lines.extend(f"- {warning}" for warning in contract.warnings)
    lines.append("【输出】只输出正文本身，不要标题、解释、Markdown 代码块或 JSON。")
    return "\n".join(lines)


def render_contract(contract: StyleContract, *, mode: str = "content") -> str:
    """按任务类型渲染合同；正文用完整版，候选/旁白用精简版。"""
    if contract.version == 2:
        return _render_v2(contract, mode=mode)
    if mode == "candidates":
        lines = ["【文风坐标】"]
        lines.append(f"主风格：{contract.primary}")
        if contract.accent:
            lines.append(f"辅风格：{contract.accent}")
        if contract.narrative_voice:
            lines.append(f"叙述声音：{contract.narrative_voice}")
        if contract.diction:
            lines.append(f"用词：{contract.diction}")
        lines.append("候选标题与摘要符合这个语气即可，不需要执行标点/段落规则。")
        return "\n".join(lines)

    if mode == "narration":
        lines = ["【口语旁白规则】", narration_person_rule(contract)]
        lines.append(f"文风坐标：{contract.primary}")
        if contract.accent:
            lines.append(f"辅风格：{contract.accent}")
        return "\n".join(lines)

    lines = ["【文风合同｜硬约束】"]
    lines.append(f"主风格：{contract.primary}")
    if contract.accent:
        lines.append(f"辅风格：{contract.accent}")
    lines.append(f"叙述粒度：{GRANULARITY_LABELS.get(contract.granularity, contract.granularity)}")
    for label, value in (
        ("叙述声音", contract.narrative_voice),
        ("句法与节奏", contract.syntax),
        ("用词与意象", contract.diction),
        ("对白", contract.dialogue),
        ("段落", contract.paragraph),
    ):
        if value:
            lines.append(f"{label}：{value}")
    if contract.sample:
        sample = contract.sample[:MAX_SAMPLE_CHARS]
        suffix = "（样例已截断）" if len(contract.sample) > MAX_SAMPLE_CHARS else ""
        lines.append(f"语感样例（只模仿粒度/句长/语气，不抄内容）{suffix}：")
        lines.append(sample)
    lines.append("硬规则（逐条执行）：")
    for rule in contract.rules:
        lines.append(f"{rule.id}. {rule.label}：{rule.positive}")
    lines.append(
        "冲突裁决：故事圣经、旧稿、一般写作习惯与本合同冲突时，以本合同为准。"
    )
    return "\n".join(lines)


def render_final_reminder(contract: StyleContract) -> str:
    """放在 user prompt 最后，利用近因效应复述最关键的 3 条。"""
    priority = (
        "pov",
        "paragraph_mode",
        "detail_density",
        "mental_density",
        "simile_density",
        "adjective_density",
        "punctuation",
    )
    top: list[StyleRule] = []
    for check in priority:
        for rule in contract.rules:
            if rule.check == check and rule not in top:
                top.append(rule)
                break
        if len(top) >= 3:
            break
    if len(top) < 3:
        for rule in contract.rules:
            if rule not in top:
                top.append(rule)
            if len(top) >= 3:
                break
    lines = ["【最后提醒｜输出前自检】"]
    lines.append("逐条核对下面 3 条；若违反，重写后再输出；不要输出自检过程。")
    for index, rule in enumerate(top, start=1):
        lines.append(f"{index}. {rule.positive}")
    return "\n".join(lines)


def render_story_facts(project: Project, *, bible=None) -> str:
    """故事事实：只给事实，不给写法；写法句在渲染层隔离。

    `story_bible_meta_json.planned_fields` 中的字段按「计划」渲染：
    生成时可以参考，但不能当作已经发生的既成事实。
    """
    if bible is None:
        bible = load_json(project.story_bible_json) or {}
    meta = load_json(getattr(project, "story_bible_meta_json", None)) or {}
    planned = {
        str(field)
        for field in meta.get("planned_fields", [])
        if str(field) in {"logline", "characters", "world", "rules", "ending_direction"}
    }
    lines = ["【故事事实】"]
    logline = _as_text(bible.get("logline"))
    if logline:
        marker = "（计划中，尚未发生）" if "logline" in planned else ""
        lines.append(f"Logline{marker}：{logline}")
    for field_name, label in (
        ("characters", "人物"),
        ("world", "世界"),
        ("rules", "世界规则"),
        ("ending_direction", "结局方向"),
    ):
        raw = _as_text(bible.get(field_name))
        if not raw:
            continue
        cleaned, removed = filter_style_sentences(raw)
        if cleaned:
            suffix = f"（已隔离 {removed} 句写法说明）" if removed else ""
            if field_name in planned:
                suffix += "（计划中，尚未发生；按计划写，不当作既成事实）"
            lines.append(f"{label}{suffix}：{cleaned}")
    if len(lines) == 1:
        lines.append("（暂无故事事实）")
    return "\n".join(lines)


def render_path_facts(path: list[Any], current_node_id: str | None = None) -> str:
    """当前路径只给标题+摘要；当前节点正文绝不回灌。"""
    if not path:
        return "【当前路径】\n（当前还没有路径）"
    nodes = path[-MAX_PATH_NODES:]
    omitted = len(path) - len(nodes)
    lines = ["【当前路径】"]
    if omitted > 0:
        lines.append(f"（已省略前面的 {omitted} 个节点）")
    for index, node in enumerate(nodes, start=1):
        detail = _as_text(node.summary) or _as_text(node.core) or "（无摘要）"
        marker = "（当前节点）" if node.id == current_node_id else ""
        lines.append(f"{index}. {node.title}{marker}｜{detail}")
    return "\n".join(lines)


def audit_style_card(
    writing: dict[str, Any] | None,
    story_bible: dict[str, Any] | None,
) -> dict[str, Any]:
    """给设置页的只读体检；不写库。"""
    writing = writing or {}
    bible = story_bible or {}
    style = writing.get("style") if isinstance(writing.get("style"), dict) else {}
    style = style or {}
    sample = _as_text(writing.get("sample"))
    granularity = _granularity(style, sample)

    project = Project(
        title="",
        writing_style_json=json.dumps(writing, ensure_ascii=False),
        story_bible_json=json.dumps(bible, ensure_ascii=False),
    )
    contract = compile_style_contract(project)
    return {
        "primary": contract.primary,
        "accent": contract.accent,
        "granularity": contract.granularity,
        "rules": [
            {
                "id": rule.id,
                "label": rule.label,
                "original": rule.original,
                "positive": rule.positive,
                "check": rule.check,
            }
            for rule in contract.rules
        ],
        "warnings": list(contract.warnings),
        "sample_stats": sample_stats(sample),
    }


# ---------- 生成后确定性体检 ----------

_META_DISCOURSE_RE = re.compile(
    r"以下是|总之|综上所述|值得注意的是|希望对你有帮助|作为(?:一个)?AI|"
    r"首先[^。！？\n]{0,24}其次"
)
_BINARY_CONTRAST_RE = re.compile(
    r"不是[^。！？\n]{0,24}而是|不仅[^。！？\n]{0,24}还|不只是[^。！？\n]{0,24}更是"
)
_ELEVATION_RE = re.compile(
    r"意义|命运|希望|温暖|答案|归宿|终究|仿佛|像是|也许|值得|无声地|悄然"
)
_DIALOGUE_RE = re.compile(r"“[^”]*”|「[^」]*」|\"[^\"]*\"")
_FATIGUE_WORDS = (
    "仿佛",
    "不禁",
    "五味杂陈",
    "百感交集",
    "眼中闪过一丝",
    "嘴角勾起",
    "深吸一口气",
    "映入眼帘",
    "淡淡地说",
    "空气仿佛凝固",
)
_SIMILE_RE = re.compile(r"像|仿佛|如同|宛如|好似")
_EXCLAMATION_RE = re.compile(r"[！!]")
_PUNCTUATION_RE = re.compile(r"——|—|：|；|:|;")

# 新增规则按误报代价分组：
# - 硬错（error）：助手腔/元话语、第一人称外泄；
# - 高置信句式（warning）：二元对照、疲劳词、比喻/标点/感叹号密度、
#   重复短语、段末升华、三重排比、段落均一、段首主题句、同构句式、万能修饰词；
# - 低置信节奏（info）：句长分布偏均匀。
_TRIPLE_PARALLEL_PATTERNS = (
    re.compile(
        r"(?:有的|有人)[^。！？\n]{0,18}(?:有的|有人)[^。！？\n]{0,18}(?:有的|有人)"
    ),
    re.compile(
        r"(?:一会儿|一时)[^。！？\n]{0,18}(?:一会儿|一时)[^。！？\n]{0,18}(?:一会儿|一时)"
    ),
    re.compile(r"首先[^。！？\n]{0,24}其次[^。！？\n]{0,24}(?:最后|再次)"),
    re.compile(r"第一[^。！？\n]{0,18}第二[^。！？\n]{0,18}第三"),
    re.compile(r"是[^。！？\n，]{1,10}，是[^。！？\n，]{1,10}，也是"),
)
_FILLER_ADVERBS = (
    "深深地",
    "静静地",
    "缓缓地",
    "轻轻地",
    "默默地",
    "微微",
    "悄然",
    "无声地",
    "下意识地",
    "不由自主地",
)


@dataclass(frozen=True)
class AuditIssue:
    """体检问题；start/end 是原文坐标，聚合问题用 0/0。"""

    rule_id: str
    label: str
    severity: str
    start: int
    end: int
    excerpt: str
    suggestion: str


def _audit_issue(
    text: str,
    *,
    rule_id: str,
    label: str,
    severity: str,
    start: int,
    end: int,
    suggestion: str,
    excerpt: str | None = None,
) -> AuditIssue:
    raw = excerpt if excerpt is not None else text[start:end]
    cleaned = re.sub(r"\s+", " ", raw).strip()[:80] or "（整体）"
    return AuditIssue(
        rule_id=rule_id,
        label=label,
        severity=severity,
        start=max(0, start),
        end=max(0, end),
        excerpt=cleaned,
        suggestion=suggestion,
    )


def _is_inside(spans: list[tuple[int, int]], index: int) -> bool:
    return any(start <= index < end for start, end in spans)


def audit_text(
    text: str,
    contract: StyleContract,
    *,
    limit: int = 24,
    suppressed_checks: set[str] | None = None,
) -> dict[str, Any]:
    """生成后确定性体检：只找可观察问题，不产生“AI 味总分”。

    检查项刻意保守：宁可少报，也不把正常修辞一律判死。
    语义类问题（情绪直呼、人物声音趋同）留给“深度体检”的模型调用。
    `suppressed_checks` 用于本次放宽的规则（如 pov/punctuation），
    对应检查项不再报错或警告。
    """
    suppressed = {str(item) for item in (suppressed_checks or set())}
    raw = _as_text(text)
    empty_stats = {
        "chars": 0,
        "paragraphs": 0,
        "sentences": 0,
        "avg_sentence_chars": 0,
        "sentence_cv": 0,
        "dialogue_ratio": 0,
        "first_person_count": 0,
        "simile_count": 0,
        "exclamation_count": 0,
        "punctuation_count": 0,
    }
    if not raw:
        return {"issues": [], "stats": empty_stats, "counts": {}}

    paragraphs = [item.strip() for item in re.split(r"\n+", raw) if item.strip()]
    sentences = [
        item.strip() for item in re.split(r"(?<=[。！？!?])", raw) if item.strip()
    ]
    lengths = [len(re.sub(r"\s", "", item)) for item in sentences]
    chars = len(re.sub(r"\s", "", raw))
    mean = sum(lengths) / len(lengths) if lengths else 0
    variance = (
        sum((length - mean) ** 2 for length in lengths) / len(lengths)
        if lengths
        else 0
    )
    cv = (variance**0.5 / mean) if mean else 0

    dialogue_spans = [(m.start(), m.end()) for m in _DIALOGUE_RE.finditer(raw)]
    dialogue_chars = sum(end - start for start, end in dialogue_spans)
    first_person_matches = [
        m
        for m in re.finditer(r"我(?:们)?", raw)
        if not _is_inside(dialogue_spans, m.start())
    ]
    simile_matches = list(_SIMILE_RE.finditer(raw))
    exclamation_matches = list(_EXCLAMATION_RE.finditer(raw))
    punctuation_matches = list(_PUNCTUATION_RE.finditer(raw))

    issues: list[AuditIssue] = []

    # 1) 助手腔/元话语：在小说正文里几乎总是错的，直接判 error。
    for match in _META_DISCOURSE_RE.finditer(raw):
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.meta_discourse",
                label="助手腔/元话语",
                severity="error",
                start=match.start(),
                end=match.end(),
                suggestion="删掉这句元话语，直接进入正文。",
            )
        )

    # 2) 二元对照句式。
    for match in list(_BINARY_CONTRAST_RE.finditer(raw))[:6]:
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.binary_contrast",
                label="二元对照句式",
                severity="warning",
                start=match.start(),
                end=match.end(),
                suggestion="改成一个具体动作或短判断，不要用“不是…而是…”的对照。",
            )
        )

    # 3) 疲劳词：只提示，不硬判；同一个词只记 1 条 warning。
    for word in _FATIGUE_WORDS:
        for match in list(re.finditer(re.escape(word), raw))[:1]:
            issues.append(
                _audit_issue(
                    raw,
                    rule_id="ai.fatigue_word",
                    label=f"疲劳词「{word}」",
                    severity="warning",
                    start=match.start(),
                    end=match.end(),
                    suggestion=(
                        "换成一个具体动作、物件或感官细节；"
                        "同一章同一个词最多 1 次。"
                    ),
                )
            )

    # 4) 视角外泄：合同写明第三人称时，引号外的“我/我们”算 error。
    if "第三" in contract.narrative_voice and "pov" not in suppressed:
        for match in first_person_matches[:3]:
            issues.append(
                _audit_issue(
                    raw,
                    rule_id="ai.first_person_leak",
                    label="第一人称外泄",
                    severity="error",
                    start=match.start(),
                    end=match.end(),
                    suggestion="合同是第三人称；引号外不要出现“我/我们”。",
                )
            )

    # 5) 比喻/标点/感叹号密度：超过阈值才聚合提示一次。
    if len(simile_matches) > max(2, chars // 300):
        first = simile_matches[0]
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.simile_density",
                label=f"比喻密度偏高（{len(simile_matches)} 处）",
                severity="warning",
                start=first.start(),
                end=first.end(),
                suggestion="每个节点最多 1 个明喻；喻体用日常物件，不连续比喻。",
            )
        )
    if (
        "punctuation" not in suppressed
        and len(punctuation_matches) * 1000 / max(chars, 1) > 12
    ):
        first = punctuation_matches[0]
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.punctuation_density",
                label=f"破折号/冒号/分号偏密（{len(punctuation_matches)} 处）",
                severity="warning",
                start=first.start(),
                end=first.end(),
                suggestion="用句号断开，不要靠破折号和冒号制造节奏。",
            )
        )
    if "punctuation" not in suppressed and len(exclamation_matches) > max(
        1, chars // 400
    ):
        first = exclamation_matches[0]
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.exclamation_density",
                label=f"感叹号偏多（{len(exclamation_matches)} 个）",
                severity="warning",
                start=first.start(),
                end=first.end(),
                suggestion="把感叹号换成动作或短句；情绪不靠标点抬。",
            )
        )

    # 6) 句长节奏：连续多句长度接近，读起来像节拍器。
    if len(lengths) >= 6 and cv < 0.30:
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.flat_rhythm",
                label="句长分布偏均匀",
                severity="info",
                start=0,
                end=0,
                excerpt=(
                    f"（整体）{len(lengths)} 句，平均 {mean:.1f} 字，"
                    f"变异系数 {cv:.2f}"
                ),
                suggestion="长句后接一个短句；允许一句只有 3–6 个字。",
            )
        )

    # 7) 连续 5 字重复（复读）。
    compact = re.sub(r"[\s，。！？；：、,.!?;:…—\"“”「」]", "", raw)
    grams = Counter(compact[index : index + 5] for index in range(max(0, len(compact) - 4)))
    for phrase, count in grams.most_common(6):
        if count < 3:
            break
        start = raw.find(phrase)
        if start < 0:
            continue
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.repeated_phrase",
                label=f"连续 5 字重复（{count} 次）",
                severity="warning",
                start=start,
                end=start + len(phrase),
                excerpt=phrase,
                suggestion="换掉重复的措辞，不要在同一段反复用同一个短语。",
            )
        )
        break

    # 8) 段末升华：段末句落回抽象大词/金句，是中文 AI 味的高频信号。
    elevation_count = 0
    for paragraph in paragraphs:
        if elevation_count >= 3:
            break
        last = re.split(r"(?<=[。！？!?])", paragraph)
        last_sentence = next(
            (item.strip() for item in reversed(last) if item.strip()), ""
        )
        if not last_sentence or len(last_sentence) > 50:
            continue
        match = _ELEVATION_RE.search(last_sentence)
        if match is None:
            continue
        start = raw.find(last_sentence)
        if start < 0:
            continue
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.paragraph_elevation",
                label="段末疑似升华",
                severity="warning",
                start=start,
                end=start + len(last_sentence),
                excerpt=last_sentence,
                suggestion="段落收在一个动作、物件或事实判断上；不要每段都升华。",
            )
        )
        elevation_count += 1

    # 9) 三重排比/三段列举：AI 爱把意思凑成整齐的三段。
    triple_count = 0
    for pattern in _TRIPLE_PARALLEL_PATTERNS:
        for match in list(pattern.finditer(raw))[:2]:
            if triple_count >= 3:
                break
            issues.append(
                _audit_issue(
                    raw,
                    rule_id="ai.triple_parallel",
                    label="三重排比/三段列举",
                    severity="warning",
                    start=match.start(),
                    end=match.end(),
                    suggestion="删掉一层，或改成两项对照、一个具体动作。",
                )
            )
            triple_count += 1
        if triple_count >= 3:
            break

    # 10) 段落长度均一：多段像同一个模板切出来。
    if len(paragraphs) >= 4:
        p_lengths = [len(re.sub(r"\s", "", item)) for item in paragraphs]
        p_mean = sum(p_lengths) / len(p_lengths)
        p_variance = (
            sum((length - p_mean) ** 2 for length in p_lengths) / len(p_lengths)
        )
        p_cv = (p_variance**0.5 / p_mean) if p_mean else 0
        if p_cv < 0.22:
            issues.append(
                _audit_issue(
                    raw,
                    rule_id="ai.uniform_paragraphs",
                    label="段落长度偏均一",
                    severity="warning",
                    start=0,
                    end=0,
                    excerpt=(
                        f"（整体）{len(paragraphs)} 段，平均 {p_mean:.0f} 字，"
                        f"变异系数 {p_cv:.2f}"
                    ),
                    suggestion="允许一段只有一两句；长短段交错，不要每段一样厚。",
                )
            )

    # 11) 段首主题句连用：连续三段都用一句短判断开头。
    topic_run = 0
    topic_best = 0
    for paragraph in paragraphs:
        first_parts = re.split(r"(?<=[。！？!?])", paragraph)
        first_sentence = next(
            (item.strip() for item in first_parts if item.strip()), ""
        )
        is_topic = (
            bool(first_sentence)
            and len(first_sentence) <= 14
            and first_sentence[-1:] in "。！？!?"
        )
        topic_run = topic_run + 1 if is_topic else 0
        topic_best = max(topic_best, topic_run)
    if topic_best >= 3:
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.topic_sentence_openers",
                label="段首主题句连用",
                severity="warning",
                start=0,
                end=0,
                excerpt=f"（整体）连续 {topic_best} 段以短判断句开头",
                suggestion="让段首直接落在动作/对话/物件上，不要每段先给结论。",
            )
        )

    # 12) 连续同构句式：连着四句同一主语、句长接近。
    iso_run = 1
    iso_best = 1
    for index in range(1, len(sentences)):
        prev_sentence = sentences[index - 1]
        current_sentence = sentences[index]
        same_open = (
            prev_sentence[:1] in {"他", "她", "它"}
            and prev_sentence[:1] == current_sentence[:1]
        )
        similar = abs(lengths[index] - lengths[index - 1]) <= 3
        if same_open and similar:
            iso_run += 1
            iso_best = max(iso_best, iso_run)
        else:
            iso_run = 1
    if iso_best >= 4:
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.isomorphic_sentences",
                label="连续同构句式",
                severity="warning",
                start=0,
                end=0,
                excerpt=f"（整体）连续 {iso_best} 句同一起头、句长接近",
                suggestion="换主语、并句或插入短句，打破同一节拍。",
            )
        )

    # 13) 万能修饰词：高频副词把动作磨平。
    filler_matches: list[re.Match[str]] = []
    for word in _FILLER_ADVERBS:
        filler_matches.extend(re.finditer(re.escape(word), raw))
    if len(filler_matches) >= 3:
        first = min(filler_matches, key=lambda match: match.start())
        issues.append(
            _audit_issue(
                raw,
                rule_id="ai.filler_adverbs",
                label=f"万能修饰词偏多（{len(filler_matches)} 处）",
                severity="warning",
                start=first.start(),
                end=first.end(),
                suggestion="删掉副词，直接用动作和物件表达程度。",
            )
        )

    issues.sort(key=lambda item: (item.start, item.rule_id))
    limited = issues[:limit]
    counts: Counter[str] = Counter(item.rule_id for item in limited)
    return {
        "issues": [asdict(item) for item in limited],
        "stats": {
            "chars": chars,
            "paragraphs": len(paragraphs),
            "sentences": len(sentences),
            "avg_sentence_chars": round(mean, 1),
            "sentence_cv": round(cv, 2),
            "dialogue_ratio": round(dialogue_chars / chars, 2) if chars else 0,
            "first_person_count": len(first_person_matches),
            "simile_count": len(simile_matches),
            "exclamation_count": len(exclamation_matches),
            "punctuation_count": len(punctuation_matches),
        },
        "counts": dict(counts),
    }