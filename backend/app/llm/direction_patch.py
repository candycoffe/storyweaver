"""方向补丁提示词与 JSON 解析（设计说明 12.11 第 2 节）。

输入：方向、冲突证据、当前节点、相关有效台账、设定卡硬字段、用户理由。
输出：`LedgerPatch` JSON，或 `{"status": "needs_fix", "reason": "..."}`。

模型失败/超时/字段非法由路由层降级为 `needs_fix`，不阻塞手动编辑。
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from app.models import CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project, SettingItem
from app.schemas import load_json_value
from app.services.consistency_audit import Conflict
from app.services.ledger_patch import LedgerPatch


def _string_list(raw: str | None) -> list[str]:
    value = load_json_value(raw)
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _bool_dict(raw: str | None) -> dict[str, bool]:
    value = load_json_value(raw)
    if not isinstance(value, dict):
        return {}
    return {str(key): bool(item) for key, item in value.items()}


def _fact_line(fact: NarrativeFact) -> str:
    return (
        f"- id={fact.id}｜subject={fact.subject_name}｜"
        f"predicate={fact.predicate}｜value={fact.value}"
    )


def _relation_line(relation: CharacterRelation) -> str:
    known = "、".join(
        f"{name}{'知' if value else '不知'}"
        for name, value in _bool_dict(relation.known_by_json).items()
    )
    return (
        f"- id={relation.id}｜a={relation.a_name} → b={relation.b_name}｜"
        f"surface={relation.surface or '（空）'}｜"
        f"true={relation.true_relation or '（空）'}｜"
        f"facade={'是' if relation.facade else '否'}｜"
        f"known_by={known or '（空）'}"
    )


def _event_line(event: NarrativeEvent) -> str:
    related = "、".join(_string_list(event.related_json)) or "（无）"
    keywords = "、".join(_string_list(event.keywords_json)) or "（无）"
    return (
        f"- id={event.id}｜[{event.kind}/{event.state}] {event.description}｜"
        f"related={related}｜keywords={keywords}"
    )


def _setting_line(item: SettingItem) -> str:
    traits = load_json_value(item.traits_json)
    if not isinstance(traits, dict):
        traits = {}
    hard_fields = []
    for key in ("gender", "性别", "age", "年龄", "signature", "标志特征"):
        value = str(traits.get(key) or "").strip()
        if value:
            hard_fields.append(f"{key}={value}")
    if not hard_fields:
        return ""
    return f"- {item.name}｜" + "｜".join(hard_fields)


def build_direction_patch_prompt(
    *,
    project: Project,
    node: Node,
    direction: str,
    reason: str,
    conflicts: list[Conflict],
    facts: list[NarrativeFact],
    relations: list[CharacterRelation],
    events: list[NarrativeEvent],
    settings: list[SettingItem],
) -> tuple[str, str]:
    """构造方向补丁提示词；输出 JSON 结构固定，便于 fake provider 与真实模型。"""
    system = (
        "你是中文故事的叙事台账补丁助手。作者给了一个写作方向，但方向与现有"
        "台账冲突。你的任务是把作者理由翻译成一次性、可校验的 LedgerPatch；"
        "不写正文，不直接改数据库，只输出合法 JSON 对象，不要 Markdown 或解释。"
    )

    conflict_lines = []
    for index, item in enumerate(conflicts, start=1):
        conflict_lines.append(
            f"{index}. rule_id={item.rule_id}｜entity={item.entity or item.label}｜"
            f"label={item.label}｜excerpt={item.excerpt}｜"
            f"ledger={item.ledger_entry}｜severity={item.severity}"
        )
    if not conflict_lines:
        conflict_lines.append("（无冲突）")

    facts_text = "\n".join(_fact_line(fact) for fact in facts) or "（无）"
    relations_text = "\n".join(
        _relation_line(relation) for relation in relations
    ) or "（无）"
    events_text = "\n".join(_event_line(event) for event in events) or "（无）"
    settings_text = "\n".join(
        line for line in (_setting_line(item) for item in settings) if line
    ) or "（无硬字段）"

    user = f"""项目标题：{project.title}
当前节点：{node.title}｜{node.summary}｜核心：{node.core or '（无）'}

【方向原文】
{direction.strip()}

【用户理由】
{reason.strip()}

【方向冲突｜每条都必须被解释或标记 needs_fix】
{chr(10).join(conflict_lines)}

【相关有效台账】
事实：
{facts_text}
关系：
{relations_text}
事件：
{events_text}

【设定卡硬字段】
{settings_text}

输出 JSON：
{{
  "status": "ok",
  "patch": {{
    "operations": [
      {{"type": "add_event", "kind": "foreshadow|twist|reveal|payoff",
        "description": "事件描述", "related": ["人物或物件"],
        "keywords": ["检索词"], "state": "planned|planted|recovered",
        "planned_reveal_node": null,
        "evidence": {{"direction_quote": "方向原文中的原句", "ledger_entry": "台账条目"}}}},
      {{"type": "add_fact", "subject_type": "character|scene|prop|world",
        "subject_name": "主体", "predicate": "短谓词", "value": "值",
        "confidence": "fact|inferred",
        "evidence": {{"direction_quote": "方向原文中的原句", "ledger_entry": "台账条目"}}}},
      {{"type": "supersede_fact", "target_fact_id": "事实 id",
        "evidence": {{"direction_quote": "方向原文中的原句", "ledger_entry": "台账条目"}}}},
      {{"type": "update_known_by", "relation_id": "关系 id",
        "known_by": {{"人物名": true}},
        "evidence": {{"direction_quote": "方向原文中的原句", "ledger_entry": "台账条目"}}}},
      {{"type": "framing", "description": "幻觉/回忆/传闻/不可靠叙述等一次性写法",
        "evidence": {{"direction_quote": "方向原文中的原句", "ledger_entry": "台账条目"}}}}
    ],
    "allow_conflicts": [{{"rule_id": "上面冲突的 rule_id", "entity": "上面冲突的 entity"}}],
    "prompt_note": "注入本次正文的约束，例如「只写成他出现，不解释原因」",
    "summary": "给作者看的一句话说明"
  }}
}}

要求：
- operations 最多 5 条；每条操作必须带 evidence，direction_quote 必须逐字出现在方向原文里，
  ledger_entry 引用上面台账条目；没有证据就不要输出该操作。
- 每个上面列出的方向冲突都必须在 allow_conflicts 里给出相同 rule_id + entity；
  只放行被理由解释的冲突，不能顺手放行别的冲突。
- add_event 用于伏笔/揭示/假死/幻觉等叙事事件；确属 canon 变化（真实复活、真实知情）
  才用 supersede_fact / add_fact；update_known_by 只在揭示后更新知情。
- framing 只用于一次性写法，不写数据库。
- 补丁不能删除台账条目；不能把伏笔性出场写成「存活/复活」事实。
- 如果用户理由与冲突无关、不足以解释，输出：
  {{"status": "needs_fix", "reason": "用中文说明需要作者补充什么"}}
"""
    return system, user


def parse_direction_patch_output(
    parsed: Any,
) -> tuple[LedgerPatch | None, str | None]:
    """解析模型输出；返回 `(patch, needs_fix_reason)`。

    `patch` 非空表示结构合法；深度校验（id 归属、方向原文引用）由
    `ledger_patch.build_overlay` 在路由层完成。
    """
    if not isinstance(parsed, dict):
        return None, "补丁校验失败：模型没有返回 JSON 对象"
    status = str(parsed.get("status") or "").strip()
    if status == "needs_fix":
        reason = str(parsed.get("reason") or "").strip()
        return None, reason or "模型认为理由不足以解释冲突，请补充更具体的理由"
    candidate = parsed.get("patch") if isinstance(parsed.get("patch"), dict) else parsed
    try:
        patch = LedgerPatch.model_validate(candidate)
    except ValidationError as exc:
        details = []
        for error in exc.errors()[:5]:
            location = ".".join(str(item) for item in error.get("loc", ()))
            details.append(f"{location}: {error.get('msg')}")
        return None, "补丁校验失败：" + "；".join(details)
    return patch, None


def dump_patch_json(patch: LedgerPatch) -> str:
    """调试/日志用；不写库。"""
    return json.dumps(
        patch.model_dump(mode="json", exclude_none=True), ensure_ascii=False
    )