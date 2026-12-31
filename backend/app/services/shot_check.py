"""分镜门禁：只阻断 100% 机械可判的问题。

设计边界（来自可行性验证）：
- **能确定判定的才阻断**。取景好不好看判不了，但「每节点是否至少一镜」
  「引用的 ID 是否存在」「景别是否在枚举内」都能确定性判定。
- **E07 按锁定词字符串检查，不按 lock_id**。实测按 id 查在两种最常见情况上全错：
  词原样出现时误判阻断，只写 id 不写词时漏判。
- **E08 只在同 node 内比较**。跨节点四字段相同是标准导演手法（新场次用
  「全景+平视」重建），实测对 15 节点合规数据误报 14 条。

本模块是纯函数，无 IO、无数据库访问，便于测试与复用（后台任务与导出共用）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.llm.shot_options import (
    NEGATIVE_BASELINE,
    SLOT_BY_ID,
    size_span,
    validate_slot,
)

# 提示词长度上限。可行性验证实测：典型单人镜头正向 200 字、满载双人 406 字，
# 900 字过于宽松会让生图工具忽略后半段（光线/排除项）。取 600。
PROMPT_MAX_CHARS = 600
PROMPT_WARN_CHARS = 500

# 8 块的正向部分预算（排除块不占）。
BLOCK_BUDGETS: dict[str, int] = {
    "style": 60,
    "framing": 60,
    "subject": 160,
    "expression": 60,
    "environment": 140,
    "light": 60,
}

REQUIRED_BLOCKS: tuple[str, ...] = (
    "aspect",
    "style",
    "framing",
    "subject",
    "expression",
    "environment",
    "light",
    "exclusions",
)

# 同节点内相邻两镜不得同时相同的四字段。
SAME_QUAD: tuple[str, ...] = ("shot_type", "angle", "composition", "lighting")


@dataclass
class Issue:
    level: str  # "error" | "warning"
    code: str
    message: str
    shot_id: str | None = None
    shot_index: int | None = None
    field: str | None = None
    fix_hint: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "shot_id": self.shot_id,
            "shot_index": self.shot_index,
            "field": self.field,
            "fix_hint": self.fix_hint,
        }


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def by_shot(self) -> dict[str, list[Issue]]:
        grouped: dict[str, list[Issue]] = {}
        for issue in self.issues:
            key = issue.shot_id or ""
            grouped.setdefault(key, []).append(issue)
        return grouped

    def summary(self) -> dict[str, Any]:
        codes: dict[str, int] = {}
        for issue in self.issues:
            codes[issue.code] = codes.get(issue.code, 0) + 1
        return {
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "codes": codes,
            "ok": self.ok,
        }


def _get(shot: Any, key: str, default: Any = None) -> Any:
    """同时支持 dict 与 ORM 对象，让门禁在落库前后都能跑。"""
    if isinstance(shot, dict):
        return shot.get(key, default)
    return getattr(shot, key, default)


def _blocks(shot: Any) -> dict[str, Any]:
    raw = _get(shot, "prompt_blocks") or _get(shot, "prompt_blocks_json")
    if isinstance(raw, str):
        import json

        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return {}
    return raw if isinstance(raw, dict) else {}


def _text(value: Any) -> str:
    return str(value or "").strip()


def check_shots(
    *,
    shots: list[Any],
    path_node_ids: list[str],
    characters: dict[str, Any] | None = None,
    scenes: dict[str, Any] | None = None,
    locks_by_item: dict[str, list[dict[str, Any]]] | None = None,
    legacy: bool = False,
) -> Report:
    """校验一批镜头。

    - `path_node_ids`：当前路径节点 id，按顺序；用于覆盖检查与序号单调检查。
    - `characters` / `scenes`：合法 ID 集合（dict 的键即为 id）。
      **传 `None` 表示「不校验引用」，传 `{}` 表示「项目里一个合法值都没有」**——
      后者下任何引用都必然是脏数据，必须报 E02。若把两者都折叠成 `{}` 再判
      `if characters and ...`，脏引用会被静默放行（实测导出直接漏检）。
    - `locks_by_item`：setting_item_id → 该卡的锁定词列表。
    - `legacy=True`：老数据没有新字段，E04/E05/E06 降级为 warning，不阻断。
    """
    report = Report()
    # 两个集合分开判：只传 characters 时不应顺手校验 scenes。
    check_characters = characters is not None
    check_scenes = scenes is not None
    characters = characters or {}
    scenes = scenes or {}
    locks_by_item = locks_by_item or {}

    if not shots:
        report.issues.append(
            Issue(
                level="error",
                code="E01_COVERAGE",
                message="没有生成任何镜头",
                fix_hint="检查当前路径是否有节点，或重新执行拆镜",
            )
        )
        return report

    # ---------- E01 覆盖：每个路径节点至少一镜 ----------
    covered: dict[str, int] = {}
    for index, shot in enumerate(shots, start=1):
        node_id = _text(_get(shot, "node_id"))
        if node_id:
            covered[node_id] = covered.get(node_id, 0) + 1
    path_positions = {node_id: i for i, node_id in enumerate(path_node_ids)}
    # 旧版 UI 允许「不挂节点」手动建镜头，这类数据整批都没有 node_id。
    # 此时覆盖检查无意义（无法判断归属），降级为警告而不是阻断整批导出。
    detached = not covered
    if detached and shots:
        report.issues.append(
            Issue(
                level="warning",
                code="E01_COVERAGE",
                message="所有镜头都没有关联节点，无法核对场次覆盖",
                field="node_id",
                fix_hint="重新从当前路径生成分镜，或手工给镜头挂上所属节点",
            )
        )
    for node_id in path_node_ids:
        if detached:
            break
        if node_id not in covered:
            position = path_positions[node_id] + 1
            report.issues.append(
                Issue(
                    level="error",
                    code="E01_COVERAGE",
                    message=f"路径第 {position} 个节点没有任何镜头",
                    field="node_id",
                    fix_hint="给这个节点补至少一镜；纯过渡可用空镜表达",
                )
            )

    # ---------- 逐镜检查 ----------
    prev_shot: Any = None
    for index, shot in enumerate(shots, start=1):
        shot_id = _text(_get(shot, "id")) or None
        node_id = _text(_get(shot, "node_id"))

        # E01b：node_id 必须属于当前路径（否则镜头挂在不存在的章节上）
        if node_id and path_node_ids and node_id not in path_positions:
            report.issues.append(
                Issue(
                    level="error",
                    code="E01_COVERAGE",
                    message=f"镜头 {index} 挂在当前路径之外的节点上",
                    shot_id=shot_id,
                    shot_index=index,
                    field="node_id",
                    fix_hint="删除该镜头，或先把它所属节点加到当前路径",
                )
            )

        # E02 引用存在性。集合传 None 时跳过该项校验（见 check_shots 文档）。
        char_ids = _get(shot, "character_ids") or []
        if isinstance(char_ids, str):
            char_ids = [char_ids]
        for char_id in char_ids if check_characters else []:
            if char_id not in characters:
                report.issues.append(
                    Issue(
                        level="error",
                        code="E02_UNKNOWN_REF",
                        message=f"镜头 {index} 引用了不存在的角色：{char_id}",
                        shot_id=shot_id,
                        shot_index=index,
                        field="character_ids",
                        fix_hint="从视觉设定里选一个已存在的角色，或先把该角色建卡",
                    )
                )
        scene_id = _text(_get(shot, "scene_id"))
        if check_scenes and scene_id and scene_id not in scenes:
            report.issues.append(
                Issue(
                    level="error",
                    code="E02_UNKNOWN_REF",
                    message=f"镜头 {index} 引用了不存在的场景：{scene_id}",
                    shot_id=shot_id,
                    shot_index=index,
                    field="scene_id",
                    fix_hint="从视觉设定里选一个已存在的场景",
                )
            )

        # E03 枚举校验（5 个槽位）
        for slot_id in ("shot_type", "angle", "camera_motion", "lighting", "composition"):
            value = _get(shot, slot_id)
            if not _text(value):
                continue
            ok, reason = validate_slot(slot_id, value)
            if not ok:
                report.issues.append(
                    Issue(
                        level="error",
                        code="E03_ENUM",
                        message=f"镜头 {index} {reason}",
                        shot_id=shot_id,
                        shot_index=index,
                        field=slot_id,
                        fix_hint=(
                            "只选枚举内的一个值；"
                            f"可选：{'、'.join(SLOT_BY_ID[slot_id].options)}"
                        ),
                    )
                )
        # beat 也走枚举，但属结构性字段，缺失不阻断
        beat = _text(_get(shot, "beat"))
        if beat and beat not in SLOT_BY_ID["beat"].options:
            report.issues.append(
                Issue(
                    level="error",
                    code="W06_BEAT",
                    message=f"镜头 {index} 节拍「{beat}」不在枚举内",
                    shot_id=shot_id,
                    shot_index=index,
                    field="beat",
                )
            )

        # A changed drawing/narration cannot silently reuse its previous prompt.
        blocks = _get(shot, "prompt_blocks")
        if _get(shot, "prompt_stale") or isinstance(blocks, dict) and blocks.get("_stale") is True:
            report.issues.append(Issue(level="error",code="E07_STALE_PROMPT",
                message=f"镜头 {index} 的提示词已过期，请重新装配后导出",
                shot_id=shot_id,shot_index=index,field="positive_prompt"))
        # E04 起止状态（下一镜接力依赖它）
        start_state = _text(_get(shot, "start_state"))
        end_state = _text(_get(shot, "end_state"))
        if not end_state:
            report.issues.append(
                Issue(
                    level="warning" if legacy else "error",
                    code="E04_STATE",
                    message=f"镜头 {index} 缺少结束状态",
                    shot_id=shot_id,
                    shot_index=index,
                    field="end_state",
                    fix_hint="补一句本镜结束时人和物的位置，下一镜要靠它接力",
                )
            )
        elif index == 1 and not start_state:
            report.issues.append(
                Issue(
                    level="warning" if legacy else "error",
                    code="E04_STATE",
                    message="首镜缺少起始状态",
                    shot_id=shot_id,
                    shot_index=index,
                    field="start_state",
                    fix_hint="首镜要写清开场时人与物的位置",
                )
            )

        # E05 8 块齐全
        blocks = _blocks(shot)
        if blocks:
            missing: list[str] = []
            for key in REQUIRED_BLOCKS:
                if key == "exclusions":
                    has = bool(blocks.get("exclusions")) or bool(
                        _text(_get(shot, "negative_prompt"))
                    )
                else:
                    has = bool(_text(blocks.get(key)))
                if not has:
                    missing.append(key)
            if missing:
                report.issues.append(
                    Issue(
                        level="warning" if legacy else "error",
                        code="E05_BLOCKS",
                        message=f"镜头 {index} 缺少装配块：{'、'.join(missing)}",
                        shot_id=shot_id,
                        shot_index=index,
                        field="prompt_blocks",
                        fix_hint="重新装配该镜提示词",
                    )
                )
        elif not _text(_get(shot, "positive_prompt")):
            report.issues.append(
                Issue(
                    level="warning" if legacy else "error",
                    code="E05_BLOCKS",
                    message=f"镜头 {index} 既没有装配块也没有正向提示词",
                    shot_id=shot_id,
                    shot_index=index,
                    field="positive_prompt",
                    fix_hint="点击装配生成 8 块提示词",
                )
            )

        # E06 长度：总长与单块预算
        positive = _text(_get(shot, "positive_prompt"))
        if positive:
            length = len(positive)
            if length > PROMPT_MAX_CHARS:
                report.issues.append(
                    Issue(
                        level="warning" if legacy else "error",
                        code="E06_LENGTH",
                        message=f"镜头 {index} 正向提示词 {length} 字，超过 {PROMPT_MAX_CHARS}",
                        shot_id=shot_id,
                        shot_index=index,
                        field="positive_prompt",
                        fix_hint="砍掉风格修辞与环境铺陈，保留主体与锁定词",
                    )
                )
            elif length > PROMPT_WARN_CHARS:
                report.issues.append(
                    Issue(
                        level="warning",
                        code="W04_LONG",
                        message=f"镜头 {index} 正向提示词 {length} 字，接近上限",
                        shot_id=shot_id,
                        shot_index=index,
                        field="positive_prompt",
                    )
                )
        for block_key, budget in BLOCK_BUDGETS.items():
            value = _text(blocks.get(block_key))
            if value and len(value) > budget:
                report.issues.append(
                    Issue(
                        level="error",
                        code="E06_LENGTH",
                        message=(
                            f"镜头 {index} 的「{block_key}」块 {len(value)} 字，"
                            f"超过预算 {budget}"
                        ),
                        shot_id=shot_id,
                        shot_index=index,
                        field=f"prompt_blocks.{block_key}",
                        fix_hint="精简该块；锁定词不受预算限制",
                    )
                )

        # E07 连戏锁：按「锁定词完整字符串」检查，不按 lock_id。
        # 实测按 id 检查在两种最常见情况上全错（词原样出现时误判、只写 id 时漏判）。
        referenced = _get(shot, "lock_ids") or []
        if isinstance(referenced, str):
            referenced = [referenced]
        referenced = [_text(value) for value in referenced if _text(value)]
        if referenced:
            haystack = "\n".join(
                _text(blocks.get(key)) for key in ("subject", "environment")
            ) or positive
            pool: list[dict[str, Any]] = []
            for item_locks in locks_by_item.values():
                pool.extend(item_locks)
            by_id = {
                _text(lock.get("id")): lock
                for lock in pool
                if _text(lock.get("id"))
            }
            for lock_id in referenced:
                lock = by_id.get(lock_id)
                if lock is None:
                    report.issues.append(
                        Issue(
                            level="error",
                            code="E07_LOCK",
                            message=f"镜头 {index} 引用了未定义的锁定词：{lock_id}",
                            shot_id=shot_id,
                            shot_index=index,
                            field="lock_ids",
                            fix_hint="在视觉设定的连戏锁里先定义这条锁定词",
                        )
                    )
                    continue
                words = _text(lock.get("words"))
                if not words:
                    continue
                if words not in haystack:
                    report.issues.append(
                        Issue(
                            level="error",
                            code="E07_LOCK",
                            message=(
                                f"镜头 {index} 引用了 {lock_id}，但锁定词"
                                f"「{words}」没有原样出现在主体或环境块"
                            ),
                            shot_id=shot_id,
                            shot_index=index,
                            field="prompt_blocks.subject",
                            fix_hint="把锁定词原样粘进主体块，不要改写、不要翻译",
                        )
                    )

        # E08 同节点相邻两镜四字段全同（只在本节点内比较）
        if prev_shot is not None:
            prev_node = _text(_get(prev_shot, "node_id"))
            same_node = bool(node_id) and node_id == prev_node
            if same_node and all(
                _text(_get(shot, key)) == _text(_get(prev_shot, key)) and _text(_get(shot, key))
                for key in SAME_QUAD
            ):
                report.issues.append(
                    Issue(
                        level="error",
                        code="E08_SAME",
                        message=(
                            f"镜头 {index - 1}、{index} 的景别/角度/构图/光线完全相同"
                        ),
                        shot_id=shot_id,
                        shot_index=index,
                        field="shot_type",
                        fix_hint="改一个维度；同场戏内景别至少挪一档，或换机位/光线",
                    )
                )
        prev_shot = shot

    # ---------- E09 节点序号单调 ----------
    if path_node_ids:
        last_position = -1
        for index, shot in enumerate(shots, start=1):
            node_id = _text(_get(shot, "node_id"))
            if not node_id or node_id not in path_positions:
                continue
            position = path_positions[node_id]
            if position < last_position:
                report.issues.append(
                    Issue(
                        level="error",
                        code="E09_ORDER",
                        message=f"镜头 {index} 所属节点在路径上早于前一镜，顺序错乱",
                        shot_id=_text(_get(shot, "id")) or None,
                        shot_index=index,
                        field="node_id",
                        fix_hint="按当前路径顺序重排镜头，或重新拆镜",
                    )
                )
                break
            last_position = position

    # ---------- E10 旁白非空 ----------
    for index, shot in enumerate(shots, start=1):
        if not _text(_get(shot, "narration")):
            report.issues.append(
                Issue(
                    level="warning" if legacy else "error",
                    code="E10_NARRATION",
                    message=f"镜头 {index} 没有旁白",
                    shot_id=_text(_get(shot, "id")) or None,
                    shot_index=index,
                    field="narration",
                    fix_hint="一镜一段旁白；没有台词也要写画外音或留空镜说明",
                )
            )

    # ---------- E11 同场次光线一致 ----------
    by_scene: dict[str, dict[str, list[int]]] = {}
    for index, shot in enumerate(shots, start=1):
        scene_id = _text(_get(shot, "scene_id"))
        lighting = _text(_get(shot, "lighting"))
        if not scene_id or not lighting:
            continue
        by_scene.setdefault(scene_id, {}).setdefault(lighting, []).append(index)
    for scene_id, buckets in by_scene.items():
        if len(buckets) <= 2:
            continue
        detail = "；".join(
            f"{lighting}（镜头 {'、'.join(str(i) for i in indexes)}）"
            for lighting, indexes in buckets.items()
        )
        report.issues.append(
            Issue(
                level="error",
                code="E11_SCENE_LIGHT",
                message=f"同一场景出现 {len(buckets)} 种光线：{detail}",
                field="lighting",
                fix_hint="同场戏光线应统一；确需变化时最多两种（如开灯前后）",
            )
        )

    # ---------- 警告项 ----------
    _breath_warnings(shots, report)
    _closeup_warnings(shots, report)
    _insert_chain_warnings(shots, report)
    _mood_warnings(shots, report)
    _negative_warnings(shots, report)

    return report


def _breath_warnings(shots: list[Any], report: Report) -> None:
    """W01：同节点景别跨度 > 2 档。一个节点内从大远景直切大特写，生图会崩。"""
    by_node: dict[str, list[tuple[int, str]]] = {}
    for index, shot in enumerate(shots, start=1):
        node_id = _text(_get(shot, "node_id"))
        size = _text(_get(shot, "shot_type"))
        if not node_id or not size:
            continue
        by_node.setdefault(node_id, []).append((index, size))
    for node_id, entries in by_node.items():
        span = size_span(entries[0][1], entries[-1][1])
        if span is None or span <= 2:
            continue
        report.issues.append(
            Issue(
                level="warning",
                code="W01_BREATH",
                message=(
                    f"节点内景别从「{entries[0][1]}」到「{entries[-1][1]}」，"
                    f"跨 {span} 档"
                ),
                field="shot_type",
                fix_hint="跨度超两档时补一个中间景别过渡",
            )
        )


def _closeup_warnings(shots: list[Any], report: Report) -> None:
    """W02：同节点特写占比 > 50%。全程怼脸会让观众疲劳，也难出图。"""
    by_node: dict[str, list[str]] = {}
    for shot in shots:
        node_id = _text(_get(shot, "node_id"))
        size = _text(_get(shot, "shot_type"))
        if not node_id or not size:
            continue
        by_node.setdefault(node_id, []).append(size)
    for node_id, sizes in by_node.items():
        tight = sum(1 for size in sizes if size in {"特写", "大特写"})
        if len(sizes) >= 3 and tight / len(sizes) > 0.5:
            report.issues.append(
                Issue(
                    level="warning",
                    code="W02_CLOSEUP",
                    message=f"节点内特写占 {tight}/{len(sizes)}",
                    field="shot_type",
                    fix_hint="重音之外的镜头放回中景/中近景",
                )
            )


def _insert_chain_warnings(shots: list[Any], report: Report) -> None:
    """W03：连续两镜都是空镜/插入镜，观众会失去人物线索。"""
    run = 0
    for index, shot in enumerate(shots, start=1):
        size = _text(_get(shot, "shot_type"))
        if size in {"空镜", "插入镜"}:
            run += 1
            if run >= 2:
                report.issues.append(
                    Issue(
                        level="warning",
                        code="W03_INSERT_CHAIN",
                        message=f"镜头 {index - 1}、{index} 连续两镜是空镜或插入镜",
                        shot_id=_text(_get(shot, "id")) or None,
                        shot_index=index,
                        field="shot_type",
                        fix_hint="中间插一个带人物的镜头，避免失去叙事主体",
                    )
                )
            continue
        run = 0


def _mood_warnings(shots: list[Any], report: Report) -> None:
    """W05：mood 为空。mood 是给生图模型的氛围提示，缺失会退化成平均脸。"""
    for index, shot in enumerate(shots, start=1):
        if _text(_get(shot, "mood")):
            continue
        report.issues.append(
            Issue(
                level="warning",
                code="W05_NO_MOOD",
                message=f"镜头 {index} 没有氛围描述",
                shot_id=_text(_get(shot, "id")) or None,
                shot_index=index,
                field="mood",
                fix_hint="补两个字的情绪基调，例如「压抑」「松弛」",
            )
        )


def _negative_warnings(shots: list[Any], report: Report) -> None:
    """W07：负向词缺基线项。缺「文字水印」是最常见的一类返工。"""
    for index, shot in enumerate(shots, start=1):
        negative = _text(_get(shot, "negative_prompt"))
        if not negative:
            continue
        missing = [token for token in NEGATIVE_BASELINE[:6] if token not in negative]
        if not missing:
            continue
        report.issues.append(
            Issue(
                level="warning",
                code="W07_NEGATIVE",
                message=f"镜头 {index} 负向词缺少：{'、'.join(missing)}",
                shot_id=_text(_get(shot, "id")) or None,
                shot_index=index,
                field="negative_prompt",
                fix_hint="点装配重新合并基线负向词",
            )
        )


def needs_review(report: Report, *, repair_rounds: int, max_rounds: int = 2) -> bool:
    """多轮修复后仍有 ERROR 时标记待人工确认；不阻断落库。"""
    return bool(report.errors) and repair_rounds >= max_rounds