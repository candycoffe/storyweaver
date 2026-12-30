"""拆镜与修复的 prompt 构建（总方案 §7.2–7.4）。

关键约定：**模型不再写 positive_prompt**。

早期做法让模型直接写提示词，结果是每跑一次措辞都不同、还爱加
「电影感」「杰作」这类不落地的词，把真正的约束挤到 600 字之外。
现在模型只输出结构化字段（景别/角度/起止状态/主体描述…），
提示词交给 `prompt_assembler` 用代码拼——可复现、可控长度。

本模块只构建 prompt 与解析输出，不做 IO、不调模型，便于单测。
"""

from __future__ import annotations

from typing import Any

from app.llm.shot_options import SLOTS

# 单节点镜头数上限。低于 1 说明没拆，超过 6 通常是模型把一句话拆碎了。
SHOTS_PER_NODE_MIN = 1
SHOTS_PER_NODE_MAX = 6

# 单镜头最坏输出 token（实测），用于批次预算。
WORST_OUTPUT_TOKENS_PER_NODE = 1080


ATOMIC_CONTRACT = """【一镜的定义】
一镜 = 一个连续空间 + 一段连续时间 + 一个主导景别 + 一个注意力中心
      + 一个行动单元 + 一个摄影意图 + 一个起始状态 + 一个结束状态。
八项里任何一项被违反，就说明这不是一镜。

输出前逐条自检：
1. 这一镜里空间变了吗？变了 → 该拆。
2. 时间跳了吗（过了几分钟/到了第二天）？跳了 → 该拆。
3. 主导景别是不是只有一个？混了 → 该拆。
4. 观众的注意力是不是只落在一个地方？两处 → 该拆。
5. 是不是一整套完整动作？半截动作 → 该合。"""


SPLIT_CRITERIA = """【必须拆的情况】
T1 景别要跨两档以上（如 大远景 → 特写）→ 中间必须补一镜过渡
T2 正文里有切换标记词（忽然、这时、不料、与此同时、翌日…）
T3 跨轴线（人物从画面左侧换到右侧，视线方向反转）
T4 听者的反应本身就是信息（不是陪衬）
T5 超过一个行动单元（一件事做完了又开始另一件）
T6 换空间（换房间、出门、进店）
T7 时间跳跃
T8 焦点转移（从人物身上移到道具/环境）

【必须合的情况】
M1 一句台词加一个顺手动作，起止清楚 → 一镜
M2 同空间、同时间、注意力中心不变 → 一镜
M3 动作连续、不需要单独读反应 → 一镜

【节奏要求】
- 单个节点出 1–6 镜，不要超过 6 镜；
- 同一节点内景别跨度不超过 2 档；
- 节点的开场首镜要比节点内最紧的景别宽至少 1 档（景别呼吸）。"""


STATE_RULE = """【起止状态怎么填】
start_state：本镜开始时，人和物分别在哪、朝哪、手上有什么。
end_state：本镜结束时，人和物分别在哪、朝哪、手上有什么。
下一镜要靠上一镜的 end_state 接力。这两个字段写空，等于把接力的线剪断。
只写静态位置与姿态；不要写"然后他走过去"这类动作过程。"""


def _slot_options_block() -> str:
    lines: list[str] = []
    for slot in SLOTS:
        lines.append(f"- {slot.id}（{slot.label}）：{'、'.join(slot.options)}")
    return "\n".join(lines)


def _path_block(
    nodes: list[Any], *, start_index: int = 1, char_budget: int = 3600
) -> str:
    lines: list[str] = []
    for offset, node in enumerate(nodes):
        index = start_index + offset
        detail = (getattr(node, "content", None) or getattr(node, "summary", None) or "")
        detail = detail.strip()
        if len(detail) > char_budget:
            # 保留起因、过程与结果，避免只看首尾导致中间重要动作整段丢失。
            marker = "…（节选）…"
            size = (char_budget - 2 * len(marker)) // 3
            mid = len(detail) // 2
            detail = marker.join((detail[:size], detail[mid-size//2:mid-size//2+size], detail[-size:]))
        lines.append(f"{index}. {getattr(node, 'title', '')}｜{detail or '（无正文）'}")
    return "\n".join(lines) or "（本批没有节点）"


def _settings_block(items: list[Any]) -> str:
    """可用设定清单。只给 ID 与名字，细节由装配阶段处理。"""
    if not items:
        return "（无）"
    lines: list[str] = []
    for item in items:
        item_id = getattr(item, "id", "")
        name = getattr(item, "name", "")
        role = getattr(item, "role", None)
        suffix = f"｜{role}" if role else ""
        lines.append(f"- {item_id} = {name}{suffix}")
    return "\n".join(lines)


def _lock_block(locks_by_item: dict[str, list[dict[str, Any]]], names: dict[str, str]) -> str:
    """连戏锁清单：告诉模型有哪些锁、各自的词、以及归属。"""
    lines: list[str] = []
    for item_id, entries in locks_by_item.items():
        owner = names.get(item_id, item_id)
        for entry in entries:
            lock_id = str(entry.get("id") or "").strip()
            words = str(entry.get("words") or "").strip()
            label = str(entry.get("label") or "").strip()
            if not lock_id or not words:
                continue
            lines.append(f"- {lock_id}（{label or words}）= 「{words}」｜属于 {owner}")
    return "\n".join(lines) if lines else "（本项目还没有定义任何锁定词）"


from app.llm.shot_options import BEATS

OUTPUT_SHAPE = """输出 JSON：
{"shots": [{
  "node_index": 3,
  "beat": "__BEATS__",
  "shot_type": "见上方枚举",
  "angle": "见上方枚举",
  "composition": "见上方枚举",
  "camera_motion": "见上方枚举",
  "focal_length": "见上方枚举",
  "lighting": "见上方枚举",
  "mood": "两个字的可见情绪，如「压抑」「松弛」；不写心理活动",
  "framing": "取景一句话，如「半身入画，右侧留白」",
  "subject": "画面主体，写可见特征；人物用名字",
  "expression": "可见表情，如「下颌收紧」「眼神发直」",
  "environment": "前景/中景/后景各一句",
  "start_state": "本镜开始时人与物的位置与朝向",
  "end_state": "本镜结束时人与物的位置与朝向",
  "character_ids": ["只能从上方的角色 ID 里选"],
  "scene_id": "只能从上方的场景 ID 里选，或 null",
  "lock_ids": ["本镜需要保持一致的锁定词 ID"],
  "narration": "口语旁白，一镜一段，可朗读"
}]}

不要输出 positive_prompt / negative_prompt —— 提示词由程序装配，不由你写。""".replace("__BEATS__", " | ".join(BEATS))


def build_plan_prompt(
    *,
    project: Any,
    nodes: list[Any],
    start_index: int,
    characters: list[Any],
    scenes: list[Any],
    props: list[Any],
    locks_by_item: dict[str, list[dict[str, Any]]],
    instruction: str | None = None,
    previous_end_state: str | None = None,
    style_hint: str = "",
    author_boundary: str = "",
) -> tuple[str, str]:
    """一批节点的拆镜 prompt。

    `previous_end_state` 是上一批最后一镜的结束状态，用于跨批接力——
    没有它，每批的第一镜都会重新「建立场景」，衔接会断。
    """
    system = (
        "你是中文短片分镜师。把故事正文拆成一镜一图一段旁白的分镜。"
        "你不写生图提示词，只输出结构化的镜头字段。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )

    names = {
        getattr(item, "id", ""): getattr(item, "name", "")
        for item in [*characters, *scenes, *props]
    }
    handoff = (
        f"上一批最后一镜的结束状态：{previous_end_state.strip()}\n"
        "本批首镜要从这个状态接着来，不要重新建立场景。\n"
        if previous_end_state and previous_end_state.strip()
        else ""
    )

    user = f"""项目标题：{getattr(project, 'title', '')}
画风：{style_hint or '（未设置）'}

{ATOMIC_CONTRACT}

{SPLIT_CRITERIA}

{STATE_RULE}

【受控词表】以下字段只能从枚举里选一个，不要写混合值（如「中近景偏特写」）：
{_slot_options_block()}

【本批正文】序号从 {start_index} 开始，输出里的 node_index 用这些序号：
{_path_block(nodes, start_index=start_index)}

{handoff}【可用角色】
{_settings_block(characters)}

【可用场景】
{_settings_block(scenes)}

【可用道具】
{_settings_block(props)}

【连戏锁】引用了锁，就要把它的词原样体现进 subject 或 environment：
{_lock_block(locks_by_item, names)}

作者明确的内容限制：{author_boundary or '（无）'}
附加指令：{instruction or '（无）'}

{OUTPUT_SHAPE}

要求：
- 覆盖本批每个节点，每个节点至少 1 镜；
- node_index 必须落在 {start_index}–{start_index + len(nodes) - 1} 之间；
- character_ids / scene_id / lock_ids 只能使用上面出现过的 ID；
- 旁白简短、可朗读，不念文学描写。"""

    return system, user


def build_repair_prompt(
    *,
    previous_shots: list[dict[str, Any]],
    issues: list[dict[str, Any]],
    locks_by_item: dict[str, list[dict[str, Any]]],
    names: dict[str, str],
    round_index: int,
) -> tuple[str, str]:
    """带问题清单的修复 prompt。

    只给「哪一镜、哪个字段、错在哪、可选值是什么」，不让模型整批重写——
    整批重写会把本来对的镜头也改坏，得不偿失。
    """
    system = (
        "你是中文短片分镜师。上一轮的分镜有几处不合格，请只修这些地方。"
        "不要改动没被指出的镜头，也不要改动没被指出的字段。"
        "只输出合法 JSON 对象，不要 Markdown 代码块或解释。"
    )

    issue_lines: list[str] = []
    for issue in issues:
        index = issue.get("shot_index")
        field = issue.get("field") or ""
        message = issue.get("message") or ""
        hint = issue.get("fix_hint") or ""
        target = f"第 {index} 镜" if index else "整批"
        if field:
            target += f" 的 {field}"
        line = f"- {target}：{message}"
        if hint:
            line += f"（{hint}）"
        issue_lines.append(line)

    shots_json = _shots_for_prompt(previous_shots)

    user = f"""第 {round_index} 轮修复。

【上一轮的镜头】
{shots_json}

【必须修好的问题】
{chr(10).join(issue_lines) or '（无）'}

【受控词表】改这些字段时只能从枚举里选：
{_slot_options_block()}

【连戏锁】
{_lock_block(locks_by_item, names)}

输出 JSON：{{"shots": [只输出被修改过的镜头，保留原 node_index]}}
要求：没被指出的镜头不要出现在输出里；没被指出的字段不要改动。"""

    return system, user


def _shots_for_prompt(shots: list[dict[str, Any]]) -> str:
    """把上一轮镜头压成紧凑 JSON；只留拆镜相关字段，避免提示词过长。"""
    import json

    keep = (
        "node_index",
        "beat",
        "shot_type",
        "angle",
        "composition",
        "camera_motion",
        "focal_length",
        "lighting",
        "mood",
        "subject",
        "expression",
        "environment",
        "start_state",
        "end_state",
        "character_ids",
        "scene_id",
        "lock_ids",
        "narration",
    )
    slim = [
        {key: shot.get(key) for key in keep if shot.get(key) not in (None, "", [])}
        for shot in shots
    ]
    return json.dumps(slim, ensure_ascii=False, indent=1)


def parse_plan_output(payload: Any) -> list[dict[str, Any]]:
    """从模型输出里取出 shots 数组并做最基础的类型清洗。

    枚举合法性、引用存在性交给门禁 `shot_check` 判定——
    这里只保证「是个 dict 列表」，让后续流程不因类型错误崩掉。
    """
    if isinstance(payload, dict):
        raw = payload.get("shots")
    elif isinstance(payload, list):
        raw = payload
    else:
        return []
    if not isinstance(raw, list):
        return []
    shots: list[dict[str, Any]] = []
    for entry in raw:
        if isinstance(entry, dict):
            shots.append(dict(entry))
    return shots


def batch_nodes(nodes: list[Any], size: int = 3) -> list[list[Any]]:
    """按 `size` 个节点一批切分。

    批次选 3 的实测依据：单次最坏输出 3240 tok，距 6000 上限余 46%；
    5 节点/批最坏 5400 tok 只剩 10% 余量，且单次 67.5s 超过
    `llm_timeout_seconds=60` 会必然超时。
    """
    size = max(1, int(size))
    return [nodes[index : index + size] for index in range(0, len(nodes), size)]


def estimate_tokens(nodes: list[Any]) -> int:
    """粗估一批节点的输出 token 消耗，用于预算控制。"""
    return len(nodes) * WORST_OUTPUT_TOKENS_PER_NODE


def enum_values(slot_id: str) -> list[str]:
    """给前端/日志用：某槽位的合法取值。"""
    from app.llm.shot_options import SLOT_BY_ID

    slot = SLOT_BY_ID.get(slot_id)
    return list(slot.options) if slot is not None else []