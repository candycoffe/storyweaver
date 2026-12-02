"""文风卡 v2 的选项字典：7 个板块 + 禁止项。

这是前后端共用的单一真相：
- 前端只拿标签与板块结构；
- 后端拿标签背后的合同提示词、冲突对与体检项；
- AI 匹配只允许在预置标签里选，或每块提名 1 个自定义标签。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StyleOption:
    label: str
    prompt: str


@dataclass(frozen=True)
class StyleBoard:
    id: str
    label: str
    kind: str  # "hard" | "soft"
    common_count: int
    options: tuple[StyleOption, ...]


BOARDS: tuple[StyleBoard, ...] = (
    StyleBoard(
        id="genre_tone",
        label="类型/基调",
        kind="soft",
        common_count=6,
        options=(
            StyleOption("悬疑", "以信息差和未解问题推进；少解释，多留钩子。"),
            StyleOption("冷硬", "冷、硬、少抒情；人物用动作和短句暴露态度。"),
            StyleOption("黑色幽默", "用平静的叙述写荒谬或残酷；不抖机灵。"),
            StyleOption("温情", "克制地写人与人之间的善意；不煽情。"),
            StyleOption("荒诞", "规则错位但叙述认真；不解释荒诞。"),
            StyleOption("现实主义", "具体的社会环境、职业和物质细节；不浪漫化。"),
            StyleOption("恐怖", "用日常细节积累不安；不靠血浆和尖叫。"),
            StyleOption("科幻", "用具体技术和制度细节支撑世界；不堆术语。"),
            StyleOption("武侠", "动作有招式和重量；江湖规矩落在具体行为上。"),
            StyleOption("犯罪", "程序、证据和利益驱动；不美化暴力。"),
            StyleOption("青春", "具体的校园或成长细节；不喊口号。"),
            StyleOption("日常", "生活流程和微小摩擦；不强行戏剧化。"),
        ),
    ),
    StyleBoard(
        id="pov",
        label="视角/人称",
        kind="hard",
        common_count=6,
        options=(
            StyleOption("第三人称限知", "只写视角人物能看到、听到、知道的事。"),
            StyleOption("第一人称", "全文用“我”叙述；不写“我”不可能知道的事。"),
            StyleOption("第三人称全知", "可以进入多人内心；但每场只跟一个重心。"),
            StyleOption("多视角", "按章节或场景切换视角；每次切换有明确标记。"),
            StyleOption("客观镜头", "只写外部可见的动作和画面；不进入任何人的内心。"),
            StyleOption("第二人称", "用“你”叙述；不滑回第三人称。"),
            StyleOption("贴身第三人称", "第三人称，但贴着主角的感官和判断。"),
            StyleOption("说书人", "有一个显性的叙述者；可以插话、评论。"),
            StyleOption("书信/日记体", "由书信、日记或记录构成；保持文体一致。"),
            StyleOption("不可靠叙述者", "叙述者的认知有缺口或偏差；让读者能察觉。"),
            StyleOption("儿童视角", "用儿童的词汇和注意力；不写成人判断。"),
            StyleOption("意识流视角", "跟随思绪流动；但保留可读的锚点。"),
        ),
    ),
    StyleBoard(
        id="voice",
        label="语气/叙述距离",
        kind="soft",
        common_count=6,
        options=(
            StyleOption("克制", "少形容词、少解释；情绪落在动作和物件上。"),
            StyleOption("冷峻", "语气冷、判断少；不替人物抒情。"),
            StyleOption("抒情", "允许有节奏的抒情句；但不堆比喻。"),
            StyleOption("反讽", "表面陈述与真实态度有落差；不直接点破。"),
            StyleOption("口语", "像人在说话；允许停顿、重复、不完整句。"),
            StyleOption("纪实", "像记录或报道；时间、地点、动作具体。"),
            StyleOption("温柔", "语气柔和；不居高临下。"),
            StyleOption("疏离", "保持距离；不与人物的情绪合流。"),
            StyleOption("戏谑", "轻松、促狭；不恶意。"),
            StyleOption("庄重", "用词正式；不轻浮。"),
            StyleOption("热烈", "情绪浓度高；但不喊口号。"),
            StyleOption("厌世", "疲惫、低期待；不故作深沉。"),
        ),
    ),
    StyleBoard(
        id="syntax",
        label="句法/节奏",
        kind="soft",
        common_count=6,
        options=(
            StyleOption("短句推进", "短句为主；一句一件事。"),
            StyleOption("长短交替", "长句后接短句；避免连续同长。"),
            StyleOption("长句铺陈", "允许长句；但每句只承载一个主要信息。"),
            StyleOption("断句/意识流", "用断句和跳跃模拟思绪；保留可读性。"),
            StyleOption("口语停顿", "用停顿、重复、未完成句模拟口语。"),
            StyleOption("绵密长句", "句子绵密、从句多；但逻辑线要清楚。"),
            StyleOption("电报体", "极短句、名词句；少连接词。"),
            StyleOption("排比/复沓", "用排比或复沓制造节奏；不滥用。"),
            StyleOption("一逗到底", "用逗号串联长句；但每段有一个落点。"),
            StyleOption("顿挫", "句短、停顿重；像一刀一刀切。"),
            StyleOption("循环句式", "重复句式制造回环；每次略有变化。"),
            StyleOption("留白断句", "句与句之间留缺口；不把话说完。"),
        ),
    ),
    StyleBoard(
        id="diction",
        label="用词/意象",
        kind="soft",
        common_count=6,
        options=(
            StyleOption("日常白描", "用日常物件和动作；不用宏大词。"),
            StyleOption("文学书面", "书面语、文学化措辞；但不堆形容词。"),
            StyleOption("方言口语", "适量方言词和口语；不猎奇。"),
            StyleOption("感官密集", "气味、触感、声音、温度具体。"),
            StyleOption("抽象哲思", "允许概念和思辨；但落在具体场景上。"),
            StyleOption("古典白话", "文白夹杂；不文言堆砌。"),
            StyleOption("专业术语", "用行业词和技术细节；给读者必要的解释。"),
            StyleOption("网络语", "适量网络语；不堆梗。"),
            StyleOption("自然意象", "天气、动植物、地貌作意象；不套模板。"),
            StyleOption("工业意象", "机械、金属、流程、管道作意象。"),
            StyleOption("新闻体", "中性、信息密度高；少抒情。"),
            StyleOption("身体意象", "用身体反应和生理细节；不猎奇。"),
        ),
    ),
    StyleBoard(
        id="dialogue",
        label="对白",
        kind="soft",
        common_count=6,
        options=(
            StyleOption("少而潜台词", "对白少；每句有潜台词；不用 said 标签。"),
            StyleOption("多而生活流", "对白多；允许打断、重复、答非所问。"),
            StyleOption("短而冷硬", "对白短、硬；少解释。"),
            StyleOption("完整书面对白", "对白完整、书面；少口语杂质。"),
            StyleOption("群像抢话", "多人对白；允许抢话和重叠。"),
            StyleOption("机锋幽默", "对白有机锋和反差；不抖机灵。"),
            StyleOption("独白体", "以独白或自述为主；少互动。"),
            StyleOption("消息体", "电话、短信、留言；保留媒介格式。"),
            StyleOption("方言对白", "对白带方言色彩；不猎奇。"),
            StyleOption("无对白", "全篇不出现对白；只写动作和叙述。"),
            StyleOption("问答体", "对白以问答推进；问题具体。"),
            StyleOption("审讯式", "一问一答、压迫感；不写旁白解释。"),
        ),
    ),
    StyleBoard(
        id="paragraph",
        label="段落/场景",
        kind="hard",
        common_count=6,
        options=(
            StyleOption("一段一件事", "一段只写一件事；按事件链推进；2–5 句。"),
            StyleOption("完整场景", "一段写一个完整场景；只写相关细节。"),
            StyleOption("概述推进", "用概述推进事件；不展开场景。"),
            StyleOption("蒙太奇跳切", "段落按镜头或事件跳切；不写过渡过程。"),
            StyleOption("长段铺陈", "允许长段落；每段只围绕一个事件或场景。"),
            StyleOption("对白驱动", "段落由对白推进；叙述只保留必要动作。"),
            StyleOption("物件收束", "每段收在一个物件或动作上；不升华。"),
            StyleOption("留白跳跃", "段与段之间留空白；不解释过渡。"),
            StyleOption("日记分节", "按日记或记录分节；每节有日期或标题。"),
            StyleOption("单句成段", "允许单句成段；用短段制造节奏。"),
            StyleOption("循环段落", "重复段落结构；每次变化一个细节。"),
            StyleOption("多线并置", "多线交替；每次切换有清晰锚点。"),
        ),
    ),
)

BOARD_BY_ID: dict[str, StyleBoard] = {board.id: board for board in BOARDS}
BOARD_LABELS: dict[str, str] = {board.id: board.label for board in BOARDS}


PROHIBITIONS: tuple[StyleOption, ...] = (
    StyleOption("形容词堆叠", "同一名词前最多 1 个修饰语；不连续堆 2 个以上形容词。"),
    StyleOption("连续比喻", "每个节点最多 1 个明喻；不连续使用两个比喻。"),
    StyleOption("成段内心戏", "每个节点最多 1 句简短心理判断；不展开成段内心分析。"),
    StyleOption("二元对照句式", "不用“不是X而是Y”“不仅…还…”的对照句。"),
    StyleOption("段末升华", "段落收在动作、物件或事实上；不写格言式总结。"),
    StyleOption("万能过渡词", "不用“首先/其次/总之/值得注意的是/综上所述”等过渡词。"),
    StyleOption("助手腔/元话语", "不写“以下是/希望这对你有帮助/作为AI”等元话语。"),
    StyleOption("感叹号煽情", "全文不用感叹号；情绪用动作和短句。"),
    StyleOption("抽象大词", "不用“命运/时代/灵魂/意义”等抽象大词代替具体细节。"),
    StyleOption("网络烂梗", "不用网络流行梗和谐音梗。"),
    StyleOption("金句总结", "不写金句式总结和每段收束。"),
    StyleOption("直接解释主题", "不写议论句；主题只通过事件和动作呈现。"),
)

PROHIBITION_BY_LABEL: dict[str, StyleOption] = {
    option.label: option for option in PROHIBITIONS
}
DEFAULT_PROHIBITIONS: tuple[str, ...] = (
    "形容词堆叠",
    "连续比喻",
    "成段内心戏",
    "二元对照句式",
    "段末升华",
)

# 跨板块冲突：key 格式为 "board_id:label"。只保留真正互斥的组合。
CONFLICT_PAIRS: tuple[tuple[str, str, str], ...] = (
    (
        "dialogue:无对白",
        "paragraph:对白驱动",
        "「无对白」与「对白驱动」互相矛盾，段落无法由对白推进。",
    ),
    (
        "dialogue:少而潜台词",
        "paragraph:对白驱动",
        "「少而潜台词」与「对白驱动」互相矛盾，对白数量不足。",
    ),
    (
        "dialogue:独白体",
        "paragraph:对白驱动",
        "「独白体」与「对白驱动」互相矛盾，缺少多人对白。",
    ),
)


def option_for(board_id: str, label: str) -> StyleOption | None:
    """按板块 + 标签查预置选项；没有则是自定义项。"""
    board = BOARD_BY_ID.get(board_id)
    if board is None:
        return None
    for option in board.options:
        if option.label == label:
            return option
    return None


def prohibition_for(label: str) -> StyleOption | None:
    return PROHIBITION_BY_LABEL.get(label)


def selected_keys(profile: dict[str, str]) -> set[str]:
    return {
        f"{board_id}:{label}"
        for board_id, label in profile.items()
        if label
    }


def conflict_messages(profile: dict[str, str]) -> list[str]:
    """返回当前选择里的跨板块冲突说明；空列表表示没有冲突。"""
    selected = selected_keys(profile)
    messages: list[str] = []
    for left, right, reason in CONFLICT_PAIRS:
        if left in selected and right in selected:
            messages.append(reason)
    return messages


def options_payload() -> dict[str, object]:
    """给 GET /style-options 的纯数据；不暴露提示词。"""
    return {
        "boards": [
            {
                "id": board.id,
                "label": board.label,
                "kind": board.kind,
                "common_count": board.common_count,
                "options": [option.label for option in board.options],
            }
            for board in BOARDS
        ],
        "prohibitions": [option.label for option in PROHIBITIONS],
        "default_prohibitions": list(DEFAULT_PROHIBITIONS),
        "conflicts": [
            {"a": left, "b": right, "reason": reason}
            for left, right, reason in CONFLICT_PAIRS
        ],
        # 12.15：分镜受控槽位与负向基线也在这里暴露，前端下拉直接用。
        "shot_slots": _shot_slots_payload(),
        "negative_baseline": list(_negative_baseline()),
    }


def _shot_slots_payload() -> list[dict[str, object]]:
    # 延迟导入，避免 style_options ↔ shot_options 循环引用。
    from app.llm.shot_options import slots_payload

    return slots_payload()


def _negative_baseline() -> tuple[str, ...]:
    from app.llm.shot_options import NEGATIVE_BASELINE

    return NEGATIVE_BASELINE