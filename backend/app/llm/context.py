"""W2 生成上下文：故事圣经与风格卡（设计说明第 7 节）。"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any

from app.llm.continuation_visibility import Visibility
from app.llm.length_target import DEFAULT_RANGES
from app.llm.style_contract import (
    audit_text,
    compile_style_contract,
    relax_contract,
    relaxed_rule_labels,
    render_contract,
    render_final_reminder,
    render_path_facts,
    render_story_facts,
)
from app.models import Node, Project, SettingItem
from app.schemas import load_json, load_json_value

MAX_BLOCK_CHARS = 2400
VISUAL_FIELD_LABELS = {
    "medium": "媒介/技法",
    "lighting": "光线/曝光",
    "palette": "色彩/色调",
    "composition": "构图/镜头/景别",
    "texture": "质感/后期",
    "visual_prohibitions": "禁止的视觉习惯",
}


def _visual_block(project: Project) -> str:
    """画风卡只给有内容的字段，避免空字段和整段 JSON 噪声。"""
    visual = load_json(project.visual_style_json) or {}
    style = visual.get("style") if isinstance(visual.get("style"), dict) else {}
    style = style or {}
    lines: list[str] = []
    presets = [str(item).strip() for item in visual.get("presets", []) if str(item).strip()]
    if presets:
        lines.append("预设：" + "、".join(dict.fromkeys(presets)))
    for key, label in VISUAL_FIELD_LABELS.items():
        value = str(style.get(key) or "").strip()
        if value:
            lines.append(f"{label}：{value[:MAX_BLOCK_CHARS]}")
    return "\n".join(lines) if lines else "（暂无画风卡）"


def _json_block(value: Any) -> str:
    """把已有 JSON 设定压成可读文本，并限制长度。"""
    if value in (None, {}, []):
        return "（暂无）"
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(value)
    return text[:MAX_BLOCK_CHARS]


def build_story_bible_prompt(
    project: Project, instruction: str | None = None
) -> tuple[str, str]:
    """返回 (system, user) 提示词；故事圣经只写事实，不写文笔。"""
    system = (
        "你是中文故事策划助手。根据用户给出的项目信息，生成一份可编辑的故事圣经。"
        "故事圣经只写世界事实、人物与剧情方向，不写文笔、视角、句法、标点或描写方式。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    existing = load_json(project.story_bible_json)
    user = f"""项目标题：{project.title}
灵感：{project.inspiration or '（未填写）'}
主旨：{project.theme or '（未填写）'}
已有故事圣经：{_json_block(existing)}
附加指令：{instruction or '（无）'}

请输出 JSON 对象，字段为：
- logline：一句话故事梗概
- characters：主要人物及关系
- world：世界/环境设定
- tone：不超过 30 字的情绪基调，只写氛围，不写视角/句法/用词/标点/描写方式
- rules：故事世界内的规则或限制，不写写作规则
- ending_direction：结局方向（不要写死具体结局）
要求：中文；人物不要凭空增加与已有设定冲突的关键角色；
不要写“白描/中长句/落在具体物件上/每句话留下物证/镜头/构图”等写法说明；
tone 与 rules 不要重复文风卡的职责。"""
    return system, user


STYLE_FIELD_LABELS = {
    "narrative_voice": "叙述声音（视角/时态/语气）",
    "syntax": "句法与节奏",
    "diction": "用词与意象",
    "dialogue": "对白",
    "paragraph": "段落开头/收束",
    "prohibitions": "禁止的文笔习惯",
    "medium": "媒介/技法",
    "lighting": "光线/曝光",
    "palette": "色彩/色调",
    "composition": "构图/镜头/景别",
    "texture": "质感/后期",
    "visual_prohibitions": "禁止的视觉习惯",
}


def _style_context_block(
    context: dict[str, Any] | None,
    saved: Any,
    *,
    include_sample: bool,
) -> str:
    """把当前表单风格卡压成提示词；没有表单上下文时退回已保存 JSON。"""
    if context is None:
        return _json_block(saved)

    def clean_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    presets = clean_list(context.get("presets"))
    custom = [item for item in clean_list(context.get("custom_presets")) if item not in presets]
    lines = [
        f"预设：{'、'.join(presets) if presets else '（无）'}",
        f"自定义预设（未选）：{'、'.join(custom) if custom else '（无）'}",
    ]
    style = context.get("style")
    if isinstance(style, dict):
        for key, label in STYLE_FIELD_LABELS.items():
            value = str(style.get(key) or "").strip()
            if value:
                lines.append(f"{label}：{value[:MAX_BLOCK_CHARS]}")
    description = str(context.get("description") or "").strip()
    if description:
        lines.append(f"旧版综合描述：{description[:MAX_BLOCK_CHARS]}")
    if include_sample:
        sample = str(context.get("sample") or "").strip()
        lines.append(f"样例：{sample[:MAX_BLOCK_CHARS] or '（未填写）'}")
    return "\n".join(lines)


def build_style_cards_prompt(
    project: Project,
    kind: str,
    instruction: str | None = None,
    writing_context: dict[str, Any] | None = None,
    visual_context: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """返回 (system, user) 提示词；`kind` 为 writing / visual / both。"""
    system = (
        "你是中文小说的文风与画风策划助手。只整理“怎么写/怎么画”的风格，"
        "不写故事内容。只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    writing = load_json(project.writing_style_json) or {}
    visual = load_json(project.visual_style_json) or {}
    bible = load_json(project.story_bible_json) or {}

    writing_shape = """{
  "presets": ["预设1", "预设2"],
  "style": {
    "narrative_voice": "视角/时态/叙述距离/语气",
    "syntax": "句长、节奏、标点习惯",
    "diction": "用词范围、意象与比喻来源",
    "dialogue": "对白比例、打断、潜台词",
    "paragraph": "段落开头与收束方式",
    "prohibitions": "禁止的文笔习惯（每条写成“禁止X；改为Y”的可执行规则）"
  },
  "sample": "200–500 字正文片段（不是故事梗概）"
}"""
    visual_shape = """{
  "presets": ["预设1", "预设2"],
  "style": {
    "medium": "媒介/技法",
    "lighting": "光线/曝光",
    "palette": "色彩/色调",
    "composition": "构图/镜头/景别",
    "texture": "质感/后期",
    "visual_prohibitions": "禁止的视觉习惯"
  }
}"""
    if kind == "writing":
        shape = f'{{"writing": {writing_shape}}}'
    elif kind == "visual":
        shape = f'{{"visual": {visual_shape}}}'
    else:
        shape = f'{{"writing": {writing_shape}, "visual": {visual_shape}}}'

    active_cards = []
    if kind in {"writing", "both"}:
        active_cards.append("文风卡：\n" + _style_context_block(writing_context, writing, include_sample=True))
    if kind in {"visual", "both"}:
        active_cards.append("画风卡：\n" + _style_context_block(visual_context, visual, include_sample=False))
    user = f"""项目标题：{project.title}
灵感：{project.inspiration or '（未填写）'}
主旨：{project.theme or '（未填写）'}
故事圣经（只用于提炼文笔/视觉特征，禁止复制人物、剧情、怪物规则、世界观、主题）：
{_json_block(bible)}
用户当前正在编辑的风格卡（优先参考；presets 是已选内置预设，custom_presets 是自定义预设）：
{chr(10).join(active_cards)}
附加指令：{instruction or '（无）'}

只生成 {kind} 范围的内容，输出 JSON 形状：
{shape}
要求：
- 文风卡只写叙述声音、句法与节奏、用词与意象、对白、段落收束、禁止的文笔习惯和样例。
- 画风卡只写媒介、光线、色彩、构图、质感、禁止的视觉习惯。
- 严禁写入人物姓名/关系、剧情事件、怪物或世界规则、主题、讽刺对象、生成限制（如禁止血浆、禁止 Jump Scare、对白比例）。
- 必须保留用户已选预设和自定义预设，可按需追加最多 2 个相近预设，不得删除或替换用户项。
- 必须逐字保留用户当前 prohibitions 的每一条；可以改写成可执行规则，但不得删除、清空或概括掉。
- 每条禁令必须可观察、可执行：写成“禁止 X；改为 Y”，不要写“禁止细节描写”这种无法执行的绝对句。
- 文风卡样例必须是 200–500 字的正文片段，展示目标叙述粒度与句长；不是故事梗概、人物介绍或设定说明。
- 样例参考用户当前样例的意图与语气；没有样例时再生成。"""
    return system, user


# 模板里的固定字数；有 length_hint 时整段替换成按前文体量算出的区间。
_LENGTH_PLACEHOLDERS = (
    "目标 400–700 字",
    "目标 800–1400 字",
    "目标 1000–1800 字",
)

# 停手规则：字数只作参照，事件链写完就收。缺了这句，模型会为了达标注水。
_LENGTH_STOP_RULE = (
    "\n\n【篇幅】以「把本节点事件链写完」为准："
    "写不到目标不要注水，超出目标只在必要时（多个节拍冲突）才允许。"
)


def _apply_length_target(task: str, length_text: str) -> str:
    """把模板里的固定字数换成实际目标，并补上停手规则。"""
    for placeholder in _LENGTH_PLACEHOLDERS:
        task = task.replace(placeholder, length_text)
    return task + _LENGTH_STOP_RULE

def build_content_prompt(
    *,
    project: Project,
    node: Node,
    active_path: list[Node],
    mode: str,
    instruction: str | None = None,
    direction: str | None = None,
    relaxed_rule_ids: list[str] | None = None,
    ledger_block: str = "",
    adjacent_block: str = "",
    omit_source: bool = False,
    granularity: str | None = None,
    include_style_contract: bool = True,
    story_context: str | None = None,
    path_context: str | None = None,
    length_hint: tuple[int, int] | None = None,
    visibility: Visibility | None = None,
) -> tuple[str, str]:
    """正文起草/润色提示词：合同在 system，事实/路径/方向/任务在 user，末尾复述。

    `ledger_block`（P0 台账）与 `adjacent_block`（P2 前 3 章全文）由
    `llm.context_pack` 装配；直接调用时不传即保持旧行为。
    `granularity` 覆盖文风卡的叙述粒度（summary/scene/mixed），只影响起草。
    """
    action = "润色" if mode == "polish" else "起草"
    contract = compile_style_contract(project, visibility=visibility)
    active_contract = relax_contract(contract, relaxed_rule_ids)
    effective_granularity = granularity or contract.granularity
    if mode != "polish" and effective_granularity != active_contract.granularity:
        # 用户本次选择的粒度优先；同时剔除旧的 detail_density 规则，
        # 避免合同块继续写“概述式/2–5 句”与新粒度自相矛盾。
        active_contract = replace(
            active_contract,
            granularity=effective_granularity,
            rules=tuple(
                rule
                for rule in active_contract.rules
                if rule.check != "detail_density"
            ),
        )
    relaxed_labels = relaxed_rule_labels(contract, relaxed_rule_ids)
    has_contract = (
        bool(active_contract.rules)
        or bool(active_contract.sample)
        or active_contract.primary != "未指定"
    )
    contract_block = (
        render_contract(active_contract, mode="content") if has_contract else ""
    )
    # 策略可以整块排除文风合同（方案 C1）：排除时 system 里连带去掉复述，
    # 否则「清单说排除了、system 里还有合同」就是另一种漂移。
    contract_part = (
        "本次写作必须服从下面的【文风合同】；它高于情节惯性、故事圣经的写法描述和旧稿。\n\n"
        + contract_block
        + "\n\n"
        if has_contract and include_style_contract
        else ""
    )
    system = (
        f"你是中文小说写作助手，负责{action}单个故事节点的正文。"
        + contract_part
        + "【输出】只输出正文本身，不要标题、解释、Markdown 代码块或 JSON。"
    )

    if mode == "polish":
        if omit_source:
            # 重写轮次的 instruction 已包含上一稿；这里不再重复注入正文，
            # 避免同一份源文本在 prompt 里出现两次（CG-09）。
            task = """【本次任务】
按【上一稿】润色。保持情节、人物、信息、视角、结尾和段落顺序不变；
只改善语言与节奏；不增加细节、不扩写、不把概述改成场景；遵守文风合同。"""
        else:
            task = f"""【本次任务】
润色下面这段正文。保持情节、人物、信息、视角、结尾和段落顺序不变；
只改善语言与节奏；不增加细节、不扩写、不把概述改成场景；遵守文风合同。

【待润色正文｜只改语言，不是风格样例】
{node.content or ''}"""
    else:
        if effective_granularity == "summary":
            task = """【本次任务】
请把当前节点写成正文。按事件链推进：一般 2–5 句，目标 400–700 字；
事件复杂时可到 1–3 段，但不要为了长度扩写。写完事件就收，不要为了长度补充
洗漱、吃饭、通勤等无关过程；不要展开单个动作；不要新增“本节点事件链/结束时状态变化”
之外的事件、人物或关键物件；只允许一句必要的过渡动作；不要自行收尾整个故事，
除非当前节点已标记结尾。"""
        elif effective_granularity == "mixed":
            task = """【本次任务】
请把当前节点写成正文，目标 800–1400 字。按节点需要混合概述与场景：
事件链用概述推进，关键转折写成完整场景；必须写出“本节点事件链”的每个节拍，
结尾落在“结束时状态变化”上。可以写与冲突、人物、氛围直接相关的动作/对白/感官细节，
但不要为了长度补充无关过程；不要新增事件链之外的关键事件、人物或物件；
不要自行收尾整条故事，除非当前节点已标记结尾。不要输出标题。"""
        else:
            task = """【本次任务】
请把当前节点写成一个完整场景，目标 1000–1800 字。按 2–4 个节拍展开：
根据人物当下的处境、动机和已知信息安排动作与对白，不强求反转或悬念。必须写出“本节点事件链”的每个节拍，
结尾落在“结束时状态变化”上。可以写与冲突、人物、氛围直接相关的动作/对白/感官细节，
但不要为了长度补充洗漱、吃饭、通勤等无关过程；不要新增事件链之外的关键事件、
人物或物件；不要自行收尾整条故事，除非当前节点已标记结尾。不要输出标题。"""

    # core 为空时，任务里「结尾落在『结束时状态变化』上」这句硬要求也要改：
    # 它要求落在一个不存在的落点上，模型只能自由发挥或原地打转。
    if not (node.core or "").strip():
        task = task.replace(
            "结尾落在“结束时状态变化”上。",
            "本节点未指定结束状态变化，请让局面在这一章自然改变。",
        )
        task = task.replace(
            "不要新增“本节点事件链/结束时状态变化”",
            "不要新增“本节点事件链”",
        )
    if mode != "polish":
        task += "\n让读者从人物的选择或具体变化感受本章作用。前文仅供承接，不重复叙述已经写过的情节。"
        default_low, default_high = DEFAULT_RANGES.get(
            effective_granularity, DEFAULT_RANGES["scene"]
        )
        if length_hint is not None:
            low, high = length_hint
            length_text = f"目标约 {low}–{high} 字（与前几章体量相当）"
        else:
            low, high = default_low, default_high
            length_text = f"目标 {low}–{high} 字"
        task = _apply_length_target(task, length_text)

    summary_note = ""
    if include_style_contract and "第三" in active_contract.narrative_voice and re.search(
        r"我(?:们)?", node.summary
    ):
        summary_note = "（摘要人称混用；正文统一按第三人称写）"
    reminder = (
        f"\n\n{render_final_reminder(active_contract)}"
        if active_contract.rules and include_style_contract
        else ""
    )
    direction_block = ""
    if direction and direction.strip():
        direction_block = f"""【本次写作方向】
{direction.strip()}
这是用户本次选择的方向；在未放宽的合同条款内执行；若与合同冲突，以合同为准。

"""
    exception_block = ""
    if include_style_contract and relaxed_labels:
        exception_block = (
            "【本次例外】用户明确放宽以下规则："
            + "、".join(relaxed_labels)
            + "；这些规则本次不作为硬约束，其他合同仍然生效。\n\n"
        )

    extra_parts = [
        part.strip()
        for part in (ledger_block, adjacent_block)
        if part and part.strip()
    ]
    extra_section = ("\n\n".join(extra_parts) + "\n\n") if extra_parts else ""
    # 「结束时状态变化」为空时不能硬要求模型落点——作者先写正文、后补核心
    # 是常态，那句「结尾落在（未填写）上」会让模型自由发挥，甚至原地打转。
    # 降级成「按事件链推进并让状态自然改变」，同时把任务里的硬要求改掉。
    core_text = (node.core or "").strip()
    if core_text:
        state_line = f"结束时状态变化：{core_text}"
    else:
        state_line = (
            "结束时状态变化：（作者未指定——请按事件链自然推进，"
            "并让这一章结束时人物/局面的状态与开头不同）"
        )
    user = f"""{direction_block}{exception_block}{task}

{render_story_facts(project) if story_context is None else story_context}

{render_path_facts(active_path, node.id) if path_context is None else path_context}

{extra_section}【当前节点】
标题：{node.title}
本节点事件链：{node.summary}{summary_note}
{state_line}

附加指令：{instruction or '（无）'}{reminder}"""
    return system, user


DIRECTION_OLD_DRAFT_CHARS = 300
DIRECTION_AUDIT_MAX_ISSUES = 12


def _render_direction_audit(content: str, contract: Any) -> str:
    """润色方向用的确定性体检块：只列可观察问题与统计。"""
    result = audit_text(content, contract, limit=DIRECTION_AUDIT_MAX_ISSUES)
    issues = result.get("issues") or []
    stats = result.get("stats") or {}
    lines = ["【确定性体检】"]
    if issues:
        lines.append(f"可观察问题 {len(issues)} 处：")
        for issue in issues:
            lines.append(
                "- [{}] {}｜「{}」→ {}".format(
                    issue.get("severity"),
                    issue.get("label"),
                    issue.get("excerpt") or "（整体）",
                    issue.get("suggestion"),
                )
            )
    else:
        lines.append("（未发现可观察的硬问题；仍需按文风合同自查语言）")
    lines.append(
        "统计：字数 {}，段落 {}，句数 {}，平均句长 {}，句长变异系数 {}，"
        "对话占比 {}，比喻 {} 处，感叹号 {} 个".format(
            stats.get("chars", 0),
            stats.get("paragraphs", 0),
            stats.get("sentences", 0),
            stats.get("avg_sentence_chars", 0),
            stats.get("sentence_cv", 0),
            stats.get("dialogue_ratio", 0),
            stats.get("simile_count", 0),
            stats.get("exclamation_count", 0),
        )
    )
    return "\n".join(lines)


def _direction_contract_block(contract: Any) -> str:
    """方向建议用的合同块；去掉合同里“只输出正文、不要 JSON”的尾部指令。"""
    if not (contract.rules or contract.sample or contract.primary != "未指定"):
        return "（暂无文风合同）"
    rendered = render_contract(contract, mode="content")
    lines = [
        line for line in rendered.splitlines() if not line.startswith("【输出】")
    ]
    return "\n".join(lines).strip()


def build_content_directions_prompt(
    *,
    project: Project,
    node: Node,
    mode: str,
    active_path: list[Node] | None = None,
    ledger_block: str = "",
    settings_block: str = "",
) -> tuple[str, str]:
    """给出 3–5 个改进方向；起草与润色读不同的上下文（矩阵 6a / 6b）。

    - 起草（generate，6a）：故事事实、当前路径、完整台账渲染（调用方用
      `context_pack.render_fact_block / render_relation_block /
      render_event_block` 拼好传入，不设条数与字数上限）、文风合同、
      旧稿 ≤300 字诊断片段、AI 写作设置（可选）；不回灌整段旧稿。
    - 润色（polish，6b）：当前正文全文（不设字数上限）、文风合同、
      确定性体检；不读故事事实/当前路径/台账/写作设置。
    """
    contract = compile_style_contract(project)
    is_polish = mode == "polish"
    action = "润色" if is_polish else "起草"
    header = f"""项目标题：{project.title}
当前节点：{node.title}
一句话事件：{node.summary}
核心/作用：{node.core or '（未填写）'}
当前模式：{action}"""
    contract_text = _direction_contract_block(contract)
    def json_block(reason_hint: str) -> str:
        return f"""请输出 JSON：
{{"directions": [{{"text": "一句话方向", "reason": "{reason_hint}"}}]}}
要求：
- 3–5 个，彼此差异明显；
- 具体、可执行；不要写“更好/更生动”这类空话；
- 优先给不违反合同的方向；如果确实建议放宽某条，在 reason 里说明。
"""

    if is_polish:
        system = (
            "你是中文小说写作教练，负责润色前的语言体检。"
            "基于当前正文给出下一稿可执行的语言修改方向，"
            "只改语言不改情节，不重写结构；"
            "只输出合法 JSON 对象，不要写正文、不要解释。"
        )
        task = """【本次任务】
给出 3–5 个润色方向，只改语言，不改情节：
- 聚焦删冗余、节奏与句长、意象/比喻复读、对白、段落收束、视角/时态一致；
- 禁止建议新增事件、人物或信息，禁止改结尾事实；
- 禁止建议调整结构、重写场景或改情节顺序；
- reason 必须指出正文里的具体问题，可以引用短语作证据；
- 不要写成品句子，也不要把方向写成逐句改写稿。"""
        content = (node.content or "").strip()
        polish_parts = [
            header,
            f"文风合同（方向尽量不违反这些规则）：\n{contract_text}",
            "【待润色正文｜只改语言，不改情节｜全文，不设字数上限】\n"
            f"{content or '（无正文）'}",
            _render_direction_audit(content, contract),
            task,
            json_block("为什么适合当前正文"),
        ]
        return system, "\n\n".join(polish_parts)

    system = (
        "你是中文小说写作教练，负责重写前的结构判断。"
        "基于故事事实、当前路径与台账给出下一稿可执行的重写策略，"
        "旧稿只用于判断哪里写偏；禁止逐句润色式建议；"
        "只输出合法 JSON 对象，不要写正文、不要解释。"
    )
    task = """【本次任务】
给出 3–5 个“重写策略”方向，不是逐句润色：
- 聚焦从哪个动作/画面/信息切入、写到哪停、哪些信息必须出现、哪些略过、视角贴谁；
- 方向要对齐故事事实、当前路径与台账，不与已确立的事实/伏笔冲突；
- 指出旧稿哪里写偏或写满；旧稿只作参考，不要求保留；
- 禁止“把某句改得更…”这类润色式建议，不要写成品句子。"""
    old_draft = (node.content or "").strip()[:DIRECTION_OLD_DRAFT_CHARS]
    parts = [
        header,
        render_story_facts(project),
    ]
    if active_path:
        end = next((i + 1 for i, item in enumerate(active_path) if item.id == node.id), 0)
        parts.append(render_path_facts(active_path[:end], node.id))
    parts.append(ledger_block.strip() or "【叙事台账】\n（暂无台账）")
    if settings_block.strip():
        parts.append(settings_block.strip())
    parts.append(f"文风合同（方向尽量不违反这些规则）：\n{contract_text}")
    parts.append(
        f"【旧稿｜仅用于判断哪里写偏，不要围绕它给建议；不要求保留，"
        f"本次会从摘要/核心重新起草｜最多 {DIRECTION_OLD_DRAFT_CHARS} 字】\n"
        f"{old_draft or '（无旧稿）'}"
    )
    parts.append(task)
    parts.append(json_block("为什么适合本次重写"))
    return system, "\n\n".join(parts)


def build_setting_prompt(
    *,
    project: Project,
    item: SettingItem,
    instruction: str | None = None,
    evidence: str = "",
) -> tuple[str, str]:
    """人物/场景/道具设定提示词（设计说明 2.3 / 第 7 节）。输出 JSON。"""
    type_label = {"character": "人物", "scene": "场景", "prop": "道具"}[item.type]
    if item.type == "character":
        shape = """{
  "description": "画面可见特征（体型/发型/肤色/年龄感/标志物）；不写身世、性格、人物关系",
  "appearance": "外貌细节（脸型、五官、发型、肤色、疤痕等可画出来的部分）",
  "outfit": "服装",
  "traits": {"age": "", "gender": "", "signature": "标志特征"},
  "three_view_prompt": "正面/侧面/背面三视图的中文提示词，强调一致性",
  "view_prompts": {"front": "", "side": "", "back": ""},
  "tags": ["一致性标签1", "标签2"]
}"""
    elif item.type == "scene":
        shape = """{
  "description": "场景描述",
  "traits": {"interior_exterior": "", "time_weather": "", "layout": "", "key_props": "", "lighting": "", "palette": ""},
  "view_prompts": {"wide": "", "medium": "", "detail": ""},
  "tags": ["一致性标签1", "标签2"]
}"""
    else:
        shape = """{
  "description": "道具描述",
  "appearance": "外观",
  "traits": {"purpose": "", "shots": "出现镜头"},
  "view_prompts": {"front": "", "detail": ""},
  "tags": ["一致性标签1"]
}"""

    existing_traits = load_json_value(item.traits_json)
    existing_views = load_json_value(item.view_prompts_json)
    system = (
        f"你是中文{type_label}视觉设定助手，负责补齐可用于 AI 生图的设定卡。"
        "只写画面里看得见的东西；人物身世、性格、动机、人物关系属于故事事实，"
        "不要写进本卡。只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    bible = load_json(project.story_bible_json) or {}
    facts = {key: bible[key] for key in ("world", "characters", "rules") if bible.get(key)}
    user = f"""项目标题：{project.title}
故事背景：{_json_block(facts)}
{evidence}
画风卡：
{_visual_block(project)}

当前{type_label}：{item.name}
定位/角色：{item.role or '（未填写）'}
已有描述：{item.description or '（未填写）'}
已有外观：{item.appearance or '（未填写）'}
已有服装：{item.outfit or '（未填写）'}
已有特征：{_json_block(existing_traits)}
已有视角提示词：{_json_block(existing_views)}
已有标签：{item.tags_json or '（无）'}
本卡连戏锁（原样保留）：{_json_block(_lock_words(item))}
附加指令：{instruction or '（无）'}

输出 JSON 形状：
{shape}
要求：中文；写具体、可直接用于生图；强调角色/场景一致性；
按作者已有设定和原文补齐细节，不要用暂时的场景变化改掉固定特征；
description 只写画面可见特征，不要写人物小传、身世或关系。"""
    return system, user


SETTINGS_BLOCK_ITEM_BUDGET = 400
SETTINGS_BLOCK_TOTAL_BUDGET = 6000


def _clip_text(value: str | None, limit: int) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    return text if len(text) <= limit else text[:limit] + "…"


def _lock_words(item: SettingItem) -> list[dict[str, Any]]:
    """读取连戏锁词表；结构错的行直接丢弃，不让脏数据进 prompt。"""
    raw = load_json_value(item.lock_words_json) if hasattr(item, "lock_words_json") else None
    if not isinstance(raw, list):
        return []
    locks: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        words = str(entry.get("words") or "").strip()
        if not words:
            continue
        locks.append(
            {
                "id": str(entry.get("id") or "").strip() or None,
                "label": str(entry.get("label") or "").strip() or None,
                "words": words,
                "controls": [
                    str(value).strip()
                    for value in (entry.get("controls") or [])
                    if str(value).strip()
                ],
            }
        )
    return locks


def _setting_row(item: SettingItem) -> dict[str, Any]:
    """按类型组装一张设定卡的视觉字段；空值不进 JSON，省预算。"""
    traits = load_json_value(item.traits_json)
    if not isinstance(traits, dict):
        traits = {}
    views = load_json_value(item.view_prompts_json)
    if not isinstance(views, dict):
        views = {}

    row: dict[str, Any] = {"id": item.id, "name": item.name}
    if item.type == "character":
        row.update(
            {
                "role": item.role,
                "appearance": _clip_text(item.appearance, 200),
                "outfit": _clip_text(item.outfit, 200),
                "signature": _clip_text(str(traits.get("signature") or ""), 120),
                "three_view_prompt": _clip_text(item.three_view_prompt, 200),
            }
        )
    elif item.type == "scene":
        row.update(
            {
                "description": _clip_text(item.description, 160),
                "interior_exterior": _clip_text(str(traits.get("interior_exterior") or ""), 40),
                "layout": _clip_text(str(traits.get("layout") or ""), 160),
                "key_props": _clip_text(str(traits.get("key_props") or ""), 160),
                "lighting": _clip_text(str(traits.get("lighting") or ""), 80),
                "palette": _clip_text(str(traits.get("palette") or ""), 80),
                "view_prompts": {
                    key: _clip_text(str(value or ""), 140)
                    for key, value in views.items()
                    if str(value or "").strip()
                },
            }
        )
    else:
        row.update(
            {
                "appearance": _clip_text(item.appearance, 200),
                "purpose": _clip_text(str(traits.get("purpose") or ""), 120),
                "shots": _clip_text(str(traits.get("shots") or ""), 80),
            }
        )
    locks = _lock_words(item)
    if locks:
        row["lock_words"] = locks
    tags = load_json_value(item.tags_json)
    if isinstance(tags, list) and tags:
        row["tags"] = [str(value) for value in tags if str(value).strip()][:8]
    # 丢弃所有空值，避免 prompt 里出现一堆 null
    return {
        key: value
        for key, value in row.items()
        if value not in (None, "", [], {})
    }


def _settings_block(items: list[SettingItem]) -> str:
    """设定卡进 prompt 的唯一入口：只给视觉事实，不给写作指令。

    改造前只输出 id/name/role/description/tags，用户认真填的外貌、服装、
    三视图提示词全部丢弃，模型只能猜长相。现在按类型输出视觉字段，
    单卡 ≤400 字、全块 ≤6000 字，超出按「锁定词 > 外貌 > 服装 > 特征 > 三视图」
    顺序丢弃尾部——锁定词永不丢。
    """
    if not items:
        return "（暂无设定卡）"
    rows: list[dict[str, Any]] = []
    used = 0
    for item in items:
        row = _setting_row(item)
        size = len(json.dumps(row, ensure_ascii=False))
        if used + size > SETTINGS_BLOCK_TOTAL_BUDGET and rows:
            break
        rows.append(row)
        used += size
    return _json_block(rows)


def build_shots_prompt(
    *,
    project: Project,
    active_path: list[Node],
    setting_items: list[SettingItem],
    mode: str,
    instruction: str | None = None,
) -> tuple[str, str]:
    """从当前路径生成分镜（设计说明 2.4 / 第 7 节）。输出 JSON。"""
    system = (
        "你是中文短片分镜师。把当前故事路径拆成一镜一图一段旁白的分镜。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    path_lines = []
    for index, node in enumerate(active_path, start=1):
        detail = (node.content or node.summary or "").strip()
        path_lines.append(f"{index}. {node.title}｜{detail[:600]}")
    path_text = "\n".join(path_lines) or "（当前还没有故事路径）"
    characters = [item for item in setting_items if item.type == "character"]
    scenes = [item for item in setting_items if item.type == "scene"]
    props = [item for item in setting_items if item.type == "prop"]
    contract = compile_style_contract(project)

    user = f"""项目标题：{project.title}
故事圣经：{_json_block(load_json(project.story_bible_json))}
画风卡：
{_visual_block(project)}

{render_contract(contract, mode='narration')}

当前路径：
{path_text}

可用设定（必须只引用这些 ID）：
人物：{_settings_block(characters)}
场景：{_settings_block(scenes)}
道具：{_settings_block(props)}

模式：{mode}
附加指令：{instruction or '（无）'}

输出 JSON：
{{"shots": [{{
  "node_index": 1,
  "narration": "口语旁白，一镜一段",
  "visual_description": "画面描述",
  "shot_type": "景别",
  "angle": "角度",
  "composition": "构图",
  "lighting": "光线",
  "mood": "氛围",
  "character_ids": ["设定卡 ID"],
  "scene_id": "场景设定卡 ID 或 null",
  "positive_prompt": "中文正向提示词",
  "negative_prompt": "中文负向提示词",
  "continuity_note": "连续性备注"
}}]}}
要求：
- 覆盖当前路径的关键事件，一镜一图一段旁白；
- 镜头数量要覆盖完整路径，通常不少于当前路径节点数；
- node_index 是该镜头对应“当前路径”中的序号（从 1 开始）；
- 不计算时长，不写转场/字幕/音频；
- character_ids/scene_id 只能使用上面出现过的 ID；没有就留空或 null；
- 中文提示词具体、可执行；负向词写常见问题（文字水印、畸形手指、低清晰度等）。"""
    return system, user


def build_narration_prompt(
    *,
    project: Project,
    node: Node | None,
    shot: Any,
    instruction: str | None = None,
) -> tuple[str, str]:
    """把节点正文改写为口语旁白（设计说明 2.4 / 第 7 节）。"""
    from app.llm.shot_context import narration_source

    system = (
        "你是中文短片旁白编剧。把文学正文改写成自然、可朗读的口语旁白。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )
    node_title = node.title if node else "（未关联节点）"
    contract = compile_style_contract(project)
    user = f"""项目标题：{project.title}

{render_contract(contract, mode='narration')}

节点标题：{node_title}
正文依据（节选，仅供核对）：{narration_source(node, shot)}
镜头画面：{shot.visual_description or '（未填写）'}
镜头氛围：{shot.mood or '（未填写）'}
待改旁白：{shot.narration or '（按画面补写）'}
附加指令：{instruction or '（无）'}

输出 JSON：{{"narration": "口语旁白"}}
只写本镜，保留原意，正文中的后续情节不要提前讲。"""
    return system, user


def build_opening_candidates_prompt(
    *,
    project: Project,
    count: int,
    batch: int,
    instruction: str | None = None,
    outline_block: str = "",
) -> tuple[str, str]:
    """空树开篇候选：没有父节点与路径，只给项目级事实与文风坐标。

    故事圣经为空时仍允许生成：用标题、灵感、主题兜底。
    有大纲时注入「大纲块」（12.14），开篇候选围绕第一条展开。
    """
    system = (
        "你是中文故事开篇策划助手。基于故事事实与项目设定，"
        "围绕作者的灵感设计一个能直接动笔的开场。只输出合法 JSON 对象，"
        "不要 Markdown 代码块或解释。"
    )
    contract = compile_style_contract(project)
    inspiration = (project.inspiration or "").strip() or "（未填写）"
    theme = (project.theme or "").strip() or "（未填写）"
    outline_section = f"{outline_block.strip()}\n\n" if outline_block.strip() else ""
    user = f"""{render_story_facts(project)}

【项目设定】
标题：{project.title}
灵感/一句话故事：{inspiration}
主题：{theme}

{render_contract(contract, mode='candidates')}

{outline_section}候选数量：{count}
批次：{batch}
附加指令：{instruction or '（无）'}

请输出 JSON：
{candidate_shape(False)}
要求：
{_candidate_brief(count)}
- core 写开篇结束时主角/世界发生的状态变化：谁变了、目标/关系/信息/风险/位置/资源哪一项变了、代价或新问题；禁止“推进剧情/制造悬念”这类空话；
- 不引入故事圣经里没有的关键人物；如需新角色，给最小理由；
- 优先从灵感、主题和故事事实里取材，不要空泛抒情；
- 每个候选是“故事的开篇场景/小章节”，不是整篇故事梗概。"""
    return system, user


def build_ledger_extraction_prompt(
    *,
    project: Project,
    node: Node,
    existing_summary: str,
    text: str,
) -> tuple[str, str]:
    """从已确认正文提取台账变化（设计说明 12.3 写入源①）。"""
    return build_ledger_extraction_prompt_text(
        project_title=project.title,
        node_title=node.title,
        node_summary=node.summary,
        existing_summary=existing_summary,
        text=text,
    )


def build_ledger_extraction_prompt_text(
    *,
    project_title: str,
    node_title: str,
    node_summary: str,
    existing_summary: str,
    text: str,
) -> tuple[str, str]:
    """接受纯文本的 prompt 构造；提取期间不持有 ORM 读事务。"""
    system = (
        "你是中文故事的叙事台账提取助手。只从已确认正文中提取可复用的事实、"
        "人物关系与伏笔/转折变化。只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
        "没有可逐字定位的证据不写；有明确原文支持但属于稳妥推断的标为 inferred，"
        "不要把推测、传言、未完成计划或引语当成客观事实。"
    )
    user = f"""项目标题：{project_title}
当前节点：{node_title}｜{node_summary}

【已有台账｜避免重复；状态变化时复用相同 description】
{existing_summary or '（暂无台账）'}

【已确认正文】
{text}

输出 JSON：
{{"no_changes": false, "reason": "",
 "facts": [{{"subject_type": "character|scene|prop|world", "subject_name": "主体名", "predicate": "短谓词", "value": "值", "confidence": "fact|inferred", "evidence": "原文短句"}}],
 "relations": [{{"a_name": "人物A", "b_name": "人物B", "surface": "表面关系", "true_relation": "真实关系/动机", "known_by": {{"人物名": true, "读者": true}}, "facade": false, "evidence": "原文短句"}}],
 "events": [{{"kind": "foreshadow|twist|reveal|payoff", "description": "事件描述", "keywords": ["检索词1", "检索词2"], "related": ["人物或物件"], "state": "planned|planted|recovered", "evidence": "原文短句"}}]}}

要求：
- no_changes：本章确实没有新的可复用事实/关系/伏笔变化时为 true，并在 reason 用一句话说明原因；只有 no_changes=true 时 facts/relations/events 才允许全空。
- no_changes=false 时至少写一条带证据的条目；不要为凑数写背景常识或重复已有台账。
- facts：谓词用短词（status/location/knows/owns/goal/relationship 等）；只写正文明确写出或可稳妥推断的；背景常识不要写。
- relations：只在正文给出关系信息时写；表面与真实不同或有演戏时 facade=true，known_by 写清谁知道真相。
- events：伏笔用 foreshadow，计划中的反转用 twist，揭示用 reveal，回收用 payoff；keywords 用 2–4 个可在后文检索的词。
- 已有伏笔状态推进时复用完全相同的 description，不要重复创建。
- 不要输出解释或 Markdown。"""
    return system, user


def _candidate_brief(count: int) -> str:
    choice = (
        "只给 1 个最贴合作者意图的方案。summary 用 40–90 字"
        if count == 1 else
        f"给出 {count} 个候选，人物的选择或处境变化应彼此差异明显。summary 用 80–140 字"
    )
    return f"- {choice}，用具体行动串起起因和结果。顺着作品节奏收束，不强加悬念，不为篇幅添情节。"


def candidate_shape(has_outline: bool) -> str:
    """候选的 JSON 形状；有大纲时多一个 `outline_step` 报数字段（12.14）。

    篇幅与候选数量由本次任务决定。
    """
    base = (
        '{"candidates": [{"title": "标题", "summary": "本章事件链", '
        '"core": "本节点结束时的状态变化", "purpose": "叙事作用（可选）"'
    )
    return base + (', "outline_step": "stay|advance"' if has_outline else "") + "}]}"


def build_candidates_prompt(
    *,
    project: Project,
    parent: Node,
    active_path: list[Node],
    sibling_titles: list[str],
    count: int,
    batch: int,
    instruction: str | None = None,
    ledger_block: str = "",
    recent_chapters: list[tuple[str, str]] | None = None,
    outline_block: str = "",
) -> tuple[str, str]:
    """构造候选分支生成提示词；`active_path` 是「根 → 父节点」的路径。

    结合叙事台账和最近章节，长章优先保留结尾。
    有大纲时注入「大纲块」（12.14）：全部条目 + 当前条 + 下一条，候选围绕当前条展开。
    """
    system = (
        "你是中文故事分支策划助手。基于故事事实、叙事台账与当前路径，"
        "从最近一章结束时的局面继续，不重复已完成的事件。只输出合法 JSON 对象，"
        "不要 Markdown 代码块或解释。"
    )
    contract = compile_style_contract(project)
    path_lines = []
    for index, node in enumerate(active_path[-20:], start=max(1, len(active_path) - 19)):
        if node.id == parent.id:
            continue
        detail = (node.summary or node.core or "").strip()
        path_lines.append(f"{index}. {node.title}｜{detail[:200]}")
    path_text = "\n".join(path_lines) or "（从下方父节点继续）"
    siblings_text = "、".join(sibling_titles) if sibling_titles else "（暂无）"
    ledger_text = ledger_block.strip() or "【叙事台账】\n（暂无台账）"
    recent_text = ""
    if recent_chapters:
        chapters = []
        remaining = 7000
        truncated = False
        for title, content in reversed(recent_chapters[-2:]):
            body = content.strip()
            if len(body) > remaining:
                truncated = True
            if body and remaining:
                excerpt = body[-remaining:]
                chapters.insert(0, f"## {title}\n{excerpt}")
                remaining -= len(excerpt)
        if chapters:
            header = "【前两章正文（结尾节选）】" if truncated else "【前两章正文（全文）】"
            recent_text = header + "\n" + "\n\n".join(chapters)
    recent_section = f"{recent_text}\n\n" if recent_text else ""
    outline_section = f"{outline_block.strip()}\n\n" if outline_block.strip() else ""
    has_outline = bool(outline_block.strip())
    user = f"""{render_story_facts(project)}

{render_contract(contract, mode='candidates')}

{ledger_text}

{outline_section}当前路径：
{path_text}

{recent_section}当前节点（父节点）：{parent.title}
本节点事件链：{parent.summary}
结束时状态变化：{parent.core or '（未填写）'}

同级已探索节点标题：{siblings_text}
候选数量：{count}
批次：{batch}
附加指令：{instruction or '（无）'}

请输出 JSON：
{candidate_shape(has_outline)}
要求：
{_candidate_brief(count)}
- core 写本节点结束时的状态变化：谁变了、目标/关系/信息/风险/位置/资源哪一项变了、代价或新问题；禁止“推进剧情/制造悬念”这类空话；
- 不引入故事事实/台账里没有的关键人物；如需新角色，给最小理由；
- 不要与同级已探索标题重复；
- 每个候选是“下一步的一个场景/小章节”，不是结局总结。{outline_step_rules(outline_block)}"""
    return system, user


def outline_step_rules(outline_block: str) -> str:
    """有大纲时追加的报数规则（12.14）；没有大纲时原样返回空，不改变旧 prompt。"""
    if not outline_block.strip():
        return ""
    return """
- 有大纲时：候选都要服务于「当前条」的内容，不要提前写下一条；不要跳过大纲；
- outline_step 是候选对自己归属的报数：本章还在「当前条」范围内写 stay；本章把「当前条」的内容写完、下一步该进入下一条时写 advance。只能 stay 或 advance，不能跳到更后面。"""
