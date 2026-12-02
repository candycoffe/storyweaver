"""分镜受控词表与负向词基线。

设计原则：模型只负责「看到什么」，不负责组织词表。景别、角度、运镜、焦段、
光线、构图全部走枚举，写自由文本一律判错（E03）。这样同一镜头的提示词才能
被代码稳定装配，也才能被门禁机械判定。

单一真相：本模块是唯一来源——prompt 里列可选值、门禁校验、前端下拉都读这里。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ShotSlot:
    """一个受控槽位：能选哪些值、每个值是什么意思。"""

    id: str
    label: str
    options: tuple[str, ...]
    note: str = ""


# 景别：14 项，按景别宽度从宽到窄排列（索引差 = 跨几档）。
# 门禁的「景别呼吸」与「跨度 ≤2 档」都依赖这个顺序。
SHOT_SIZES: tuple[str, ...] = (
    "大远景",
    "远景",
    "全景",
    "中全景",
    "中景",
    "中近景",
    "近景",
    "特写",
    "大特写",
    "过肩",
    "空镜",
    "插入镜",
    "双人镜",
    "群像",
)

# 有实体画面的景别才参与「宽度」比较；空镜/插入镜/双人镜/群像 不占档位。
FRAMED_SIZES: tuple[str, ...] = (
    "大远景",
    "远景",
    "全景",
    "中全景",
    "中景",
    "中近景",
    "近景",
    "特写",
    "大特写",
)

SIZE_INDEX: dict[str, int] = {label: index for index, label in enumerate(FRAMED_SIZES)}

ANGLES: tuple[str, ...] = (
    "平视",
    "俯视",
    "仰视",
    "斜角",
    "顶拍",
)

CAMERA_MOTIONS: tuple[str, ...] = (
    "固定",
    "推",
    "拉",
    "摇",
    "移",
    "跟",
)

FOCAL_LENGTHS: tuple[str, ...] = (
    "24mm",
    "35mm",
    "50mm",
    "85mm",
)

LIGHTINGS: tuple[str, ...] = (
    "顺光",
    "侧光",
    "逆光",
    "顶光",
    "底光",
    "散射光",
)

COMPOSITIONS: tuple[str, ...] = (
    "三分",
    "中心对称",
    "对角线",
    "框架式",
    "前景遮挡",
    "留白",
    "低角度仰拍",
    "过肩构图",
)

BEATS: tuple[str, ...] = (
    "establish",  # 建立空间
    "turn",       # 转折
    "react",      # 反应
    "action",     # 动作
    "insert",     # 插入细节
    "silent",     # 沉默/停顿
)

SLOTS: tuple[ShotSlot, ...] = (
    ShotSlot("shot_type", "景别", SHOT_SIZES, "只能选枚举值，不许写「中近景偏特写」这类混合写法"),
    ShotSlot("angle", "机位角度", ANGLES, "决定观众与人物视线的相对高度"),
    ShotSlot("camera_motion", "运镜", CAMERA_MOTIONS, "静帧生图只取首帧构图，运镜是给后期/视频用的备注"),
    ShotSlot("focal_length", "焦段", FOCAL_LENGTHS, "24mm 广角带空间，85mm 压缩背景"),
    ShotSlot("lighting", "光线", LIGHTINGS, "写光位，不写「氛围压抑」这类心理判断"),
    ShotSlot("composition", "构图", COMPOSITIONS, "写画面骨架，不写「好看」这类评价"),
    ShotSlot("beat", "节拍", BEATS, "这一镜在整场戏里承担什么功能"),
)

SLOT_BY_ID: dict[str, ShotSlot] = {slot.id: slot for slot in SLOTS}

# 负向词基线：所有镜头都带的通用排除项。
# 分三组，便于按需合并与排查。
NEGATIVE_BASELINE: tuple[str, ...] = (
    # 画面污染
    "文字",
    "水印",
    "签名",
    "logo",
    "字幕",
    "边框",
    # 人体结构
    "多手指",
    "六指",
    "畸形手",
    "断肢",
    "融脸",
    "双头",
    "比例失调",
    # 画质
    "低清晰度",
    "模糊",
    "噪点",
    "过曝",
    "欠曝",
    "塑料感",
    # 一致性
    "画风不一致",
    "多余人物",
    "重复人物",
    "镜像错误",
)

# 按画风媒介追加的互斥项：避免同一次生成里混进别种画风。
# key 是**子串**，不是精确值——画风卡的 medium 是自由文本
# （「35mm 胶片摄影」「日式漫画」都常见），精确匹配会全部落空。
MEDIUM_EXCLUSIONS: dict[str, tuple[str, ...]] = {
    "写实": ("cartoon", "anime", "illustration", "3D render"),
    "摄影": ("cartoon", "anime", "illustration"),
    "胶片": ("cartoon", "anime", "illustration"),
    "日漫": ("photorealistic", "3D render"),
    "漫画": ("photorealistic", "3D render"),
    "国漫": ("photorealistic", "3D render"),
    "动画": ("photorealistic",),
    "水墨": ("hard-edge", "vector", "3D render"),
    "油画": ("cartoon", "anime", "vector"),
    "像素": ("photorealistic", "smooth gradient"),
    "3D": ("anime", "hand-drawn"),
}


def medium_exclusions(medium: str | None) -> tuple[str, ...]:
    """按媒介文本找互斥项；子串命中即算，多个命中按 key 顺序合并去重。

    只看第一个命中会漏：`「水墨风摄影」` 同时该禁 hard-edge 与 anime。
    """
    text = (medium or "").strip()
    if not text:
        return ()
    merged: list[str] = []
    for key, tokens in MEDIUM_EXCLUSIONS.items():
        if key not in text:
            continue
        for token in tokens:
            if token not in merged:
                merged.append(token)
    return tuple(merged)


def validate_slot(slot_id: str, value: str | None) -> tuple[bool, str]:
    """校验一个槽位取值；返回 (是否合法, 说明)。

    空值视为「未填」，不算错误（旧数据兼容），由门禁决定是否阻断。
    """
    slot = SLOT_BY_ID.get(slot_id)
    if slot is None:
        return False, f"未知槽位：{slot_id}"
    text = (value or "").strip()
    if not text:
        return True, "未填写"
    if text in slot.options:
        return True, ""
    return False, f"{slot.label}「{text}」不在枚举内；可选：{'、'.join(slot.options)}"


def size_index(value: str | None) -> int | None:
    """景别在宽度序列里的下标；非画面景别或空值返回 None。"""
    return SIZE_INDEX.get((value or "").strip())


def size_span(left: str | None, right: str | None) -> int | None:
    """两个景别跨几档；任一无法定位时返回 None（门禁据此跳过比较）。"""
    a = size_index(left)
    b = size_index(right)
    if a is None or b is None:
        return None
    return abs(a - b)


def merge_negative(
    *,
    existing: str | None = None,
    prohibitions: list[str] | tuple[str, ...] | None = None,
    extra: list[str] | tuple[str, ...] | None = None,
    medium: str | None = None,
) -> list[str]:
    """负向词并集：基线 ∪ 画风禁止 ∪ 已有 ∪ 本次补充 ∪ 媒介互斥项，按出现顺序去重。

    顺序稳定是故意的：同一镜头装配多次必须得到逐字相同的结果。
    """
    merged: list[str] = []

    def push(value: str) -> None:
        token = (value or "").strip()
        if token and token not in merged:
            merged.append(token)

    for token in NEGATIVE_BASELINE:
        push(token)
    for token in medium_exclusions(medium):
        push(token)
    for token in prohibitions or ():
        push(str(token))
    if existing:
        for token in existing.replace("，", ",").replace("、", ",").split(","):
            push(token)
    for token in extra or ():
        push(str(token))
    return merged


def slots_payload() -> list[dict[str, object]]:
    """给 GET /style-options 的分镜槽位；前端下拉直接用。"""
    return [
        {
            "id": slot.id,
            "label": slot.label,
            "options": list(slot.options),
            "note": slot.note,
        }
        for slot in SLOTS
    ]


def enum_hint(slot_ids: tuple[str, ...] | None = None) -> str:
    """给 prompt 用的可选值清单；只列指定槽位，减少无关 token。"""
    wanted = set(slot_ids) if slot_ids else set(SLOT_BY_ID)
    lines = []
    for slot in SLOTS:
        if slot.id not in wanted:
            continue
        lines.append(f"- {slot.label}（{slot.id}）：{'、'.join(slot.options)}")
    return "\n".join(lines)