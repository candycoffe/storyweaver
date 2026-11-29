"""生成期台账补丁（设计说明 12.11）。

`LedgerPatch` 是模型把作者理由翻译成的一次性结构化补丁：

- 最多 5 条操作：add_event / add_fact / supersede_fact / update_known_by / framing；
- `allow_conflicts` 只放行被补丁解释的方向冲突；
- 每条操作必须带「方向原文 + 台账条目」证据，无证据拒绝；
- 补丁不改数据库；只在本次生成生效，正文确认保存时与正文一起提交。

本模块只依赖 ORM 与错误类型，不反向依赖 `consistency_audit`，避免循环导入。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import AppConfig, CharacterRelation, NarrativeEvent, NarrativeFact, Node, Project, utc_now_iso

PATCH_MAX_OPERATIONS = 5
PATCH_COMMIT_KEY_PREFIX = "ledger_patch_commit:"

STATUS_PREDICATES = {"状态", "status", "生死", "存活", "结局", "state"}
ALIVE_WORDS = ("活着", "存活", "未死", "没死", "生还", "健在", "安然无恙", "复活")


class PatchEvidence(BaseModel):
    """一条操作的理由证据：方向原文 + 台账条目。"""

    direction_quote: str = Field(min_length=1, max_length=500)
    ledger_entry: str = Field(min_length=1, max_length=500)


class AllowedConflict(BaseModel):
    """本次审计放行的一条冲突；不写数据库。"""

    rule_id: str = Field(min_length=1, max_length=100)
    entity: str = Field(min_length=1, max_length=200)


class AddEventOperation(BaseModel):
    type: Literal["add_event"] = "add_event"
    kind: Literal["foreshadow", "twist", "reveal", "payoff"] = "foreshadow"
    description: str = Field(min_length=1, max_length=500)
    related: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    state: Literal["planned", "planted", "recovered"] = "planned"
    planned_reveal_node: str | None = None
    evidence: PatchEvidence


class AddFactOperation(BaseModel):
    type: Literal["add_fact"] = "add_fact"
    subject_type: Literal["character", "scene", "prop", "world"] = "character"
    subject_name: str = Field(min_length=1, max_length=100)
    predicate: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=1000)
    confidence: Literal["fact", "inferred"] = "fact"
    evidence: PatchEvidence


class SupersedeFactOperation(BaseModel):
    type: Literal["supersede_fact"] = "supersede_fact"
    target_fact_id: str = Field(min_length=1, max_length=100)
    evidence: PatchEvidence


class UpdateKnownByOperation(BaseModel):
    type: Literal["update_known_by"] = "update_known_by"
    relation_id: str = Field(min_length=1, max_length=100)
    known_by: dict[str, bool] = Field(min_length=1)
    evidence: PatchEvidence


class FramingOperation(BaseModel):
    """幻觉/回忆/传闻/不可靠叙述等一次性写法；不写数据库。"""

    type: Literal["framing"] = "framing"
    description: str = Field(min_length=1, max_length=500)
    evidence: PatchEvidence


LedgerPatchOperation = Annotated[
    Union[
        AddEventOperation,
        AddFactOperation,
        SupersedeFactOperation,
        UpdateKnownByOperation,
        FramingOperation,
    ],
    Field(discriminator="type"),
]


class LedgerPatch(BaseModel):
    """一次性生成补丁；字段与设计说明 12.11 第 2 节一致。"""

    operations: list[LedgerPatchOperation] = Field(
        default_factory=list, max_length=PATCH_MAX_OPERATIONS
    )
    allow_conflicts: list[AllowedConflict] = Field(default_factory=list)
    prompt_note: str | None = Field(default=None, max_length=500)
    summary: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _not_empty(self) -> "LedgerPatch":
        if (
            not self.operations
            and not self.allow_conflicts
            and not (self.prompt_note or "").strip()
            and not (self.summary or "").strip()
        ):
            raise ValueError("补丁不能为空：至少需要一条操作、放行冲突或写作约束")
        return self

    def operation_dicts(self) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in self.operations]


@dataclass(frozen=True)
class OverlayFact:
    """overlay 里的事实快照；字段名与 NarrativeFact 对齐，供渲染/审计复用。"""

    id: str
    subject_type: str
    subject_name: str
    predicate: str
    value: str
    valid_from_node: str | None
    valid_to_node: str | None = None
    confidence: str = "fact"
    evidence: str | None = None


@dataclass(frozen=True)
class OverlayEvent:
    """overlay 里的事件快照；字段名与 NarrativeEvent 对齐。"""

    id: str
    kind: str
    description: str
    keywords_json: str | None = None
    related_json: str | None = None
    state: str = "planned"
    planted_node: str | None = None
    planned_reveal_node: str | None = None
    recovered_node: str | None = None
    review_count: int = 0
    defer_reason: str | None = None


@dataclass(frozen=True)
class OverlayRelation:
    """overlay 里的关系快照；只用于本次注入与审计。"""

    id: str
    a_name: str
    b_name: str
    surface: str | None = None
    true_relation: str | None = None
    known_by_json: str | None = None
    facade: int = 0


@dataclass
class LedgerOverlay:
    """一次生成使用的内存台账基线；不修改 session 里的 ORM 对象。"""

    patch: LedgerPatch
    added_facts: list[OverlayFact] = field(default_factory=list)
    added_events: list[OverlayEvent] = field(default_factory=list)
    superseded_fact_ids: set[str] = field(default_factory=set)
    known_by_updates: dict[str, dict[str, bool]] = field(default_factory=dict)
    framed_notes: list[str] = field(default_factory=list)
    # 给前端 diff 用的可读标签；构建 overlay 时由数据库补全。
    superseded_labels: list[str] = field(default_factory=list)
    known_by_labels: list[str] = field(default_factory=list)

    def apply_facts(self, facts: list[Any]) -> list[Any]:
        kept = [
            fact for fact in facts if getattr(fact, "id", None) not in self.superseded_fact_ids
        ]
        return kept + list(self.added_facts)

    def apply_relations(self, relations: list[Any]) -> list[Any]:
        result: list[Any] = []
        for relation in relations:
            update = self.known_by_updates.get(getattr(relation, "id", ""))
            if update is None:
                result.append(relation)
                continue
            result.append(
                OverlayRelation(
                    id=relation.id,
                    a_name=relation.a_name,
                    b_name=relation.b_name,
                    surface=relation.surface,
                    true_relation=relation.true_relation,
                    known_by_json=json.dumps(update, ensure_ascii=False),
                    facade=relation.facade,
                )
            )
        return result

    def apply_events(self, events: list[Any]) -> list[Any]:
        added_keys = {(event.kind, event.description) for event in self.added_events}
        kept = [
            event
            for event in events
            if (getattr(event, "kind", ""), getattr(event, "description", ""))
            not in added_keys
        ]
        return kept + list(self.added_events)

    def allows(self, rule_id: str, entity: str) -> bool:
        """`allow_conflicts` 命中：rule_id 与实体都相同才放行。"""
        allowed = _norm(entity)
        return any(
            item.rule_id == rule_id and _norm(item.entity) == allowed
            for item in self.patch.allow_conflicts
        )

    def prompt_text(self) -> str:
        """注入生成提示词与 context_manifest 的 overlay 块。"""
        lines = ["【本次生成临时台账补丁｜只对本次生成有效，确认前不写库】"]
        if self.patch.summary:
            lines.append(f"说明：{self.patch.summary.strip()}")
        if self.patch.prompt_note:
            lines.append(f"写作约束：{self.patch.prompt_note.strip()}")
        for event in self.added_events:
            related = _string_list(event.related_json)
            detail = f"- 临时事件：[{event.kind}/{event.state}] {event.description}"
            if related:
                detail += f"｜关联：{'、'.join(related)}"
            lines.append(detail)
        for fact in self.added_facts:
            lines.append(
                f"- 临时事实：{fact.subject_name}｜{fact.predicate}：{fact.value}"
            )
        for label in self.superseded_labels:
            lines.append(f"- 临时覆盖：{label}")
        for label in self.known_by_labels:
            lines.append(f"- 临时知情更新：{label}")
        for note in self.framed_notes:
            lines.append(f"- 一次性写法：{note}")
        return "\n".join(lines)


def _norm(value: str) -> str:
    return "".join(str(value or "").split())


def _string_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _bool_dict(raw: str | None) -> dict[str, bool]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    return {str(key): bool(item) for key, item in value.items()}


def _fact_label(fact: NarrativeFact) -> str:
    return f"{fact.subject_name}｜{fact.predicate}：{fact.value}"


def patch_hash(patch: LedgerPatch) -> str:
    """稳定的补丁指纹；前端保存时回传，后端重算校验。"""
    payload = patch.model_dump(mode="json", exclude_none=True)
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _invalid(message: str) -> AppError:
    return AppError(422, "LEDGER_PATCH_INVALID", message, False)


def _validate_evidence(operation: Any, direction: str | None) -> None:
    evidence = getattr(operation, "evidence", None)
    if evidence is None:
        raise _invalid("补丁操作缺少 evidence（方向原文 + 台账条目）")
    if direction is not None:
        quote = evidence.direction_quote.strip()
        if quote and quote not in direction:
            raise _invalid("补丁证据必须引用方向原文中的原句")
    if not evidence.ledger_entry.strip():
        raise _invalid("补丁证据缺少台账条目")


def build_overlay(
    session: Session,
    project: Project,
    patch: LedgerPatch,
    *,
    direction: str | None = None,
    node_id: str | None = None,
) -> LedgerOverlay:
    """校验补丁并构造一次性 overlay；非法操作一律 422。"""
    overlay = LedgerOverlay(patch=patch)
    operation_index = 0
    for operation in patch.operations:
        operation_index += 1
        _validate_evidence(operation, direction)
        if isinstance(operation, AddEventOperation):
            overlay.added_events.append(
                OverlayEvent(
                    id=f"patch-event-{operation_index}",
                    kind=operation.kind,
                    description=operation.description.strip(),
                    keywords_json=json.dumps(
                        _clean_list(operation.keywords), ensure_ascii=False
                    )
                    if operation.keywords
                    else None,
                    related_json=json.dumps(
                        _clean_list(operation.related), ensure_ascii=False
                    )
                    if operation.related
                    else None,
                    state=operation.state,
                    planted_node=node_id if operation.state == "planted" else None,
                    planned_reveal_node=operation.planned_reveal_node,
                    recovered_node=node_id if operation.state == "recovered" else None,
                )
            )
        elif isinstance(operation, AddFactOperation):
            overlay.added_facts.append(
                OverlayFact(
                    id=f"patch-fact-{operation_index}",
                    subject_type=operation.subject_type,
                    subject_name=operation.subject_name.strip(),
                    predicate=operation.predicate.strip(),
                    value=operation.value.strip(),
                    valid_from_node=node_id,
                    confidence=operation.confidence,
                    evidence=operation.evidence.ledger_entry.strip(),
                )
            )
        elif isinstance(operation, SupersedeFactOperation):
            fact = session.get(NarrativeFact, operation.target_fact_id)
            if fact is None or fact.project_id != project.id:
                raise _invalid(
                    f"supersede_fact 目标不存在：{operation.target_fact_id}"
                )
            # 补丁已随同一节点保存过时，目标可能已 superseded；允许幂等复读
            # （生成期复检 / 确认后提取），但不允许覆盖别的节点上的旧条目。
            if fact.status != "active" and (
                node_id is None or fact.valid_to_node != node_id
            ):
                raise _invalid(
                    f"supersede_fact 目标已失效：{operation.target_fact_id}"
                )
            overlay.superseded_fact_ids.add(fact.id)
            overlay.superseded_labels.append(_fact_label(fact))
        elif isinstance(operation, UpdateKnownByOperation):
            relation = session.get(CharacterRelation, operation.relation_id)
            if relation is None or relation.project_id != project.id:
                raise _invalid(
                    f"update_known_by 目标关系不存在：{operation.relation_id}"
                )
            merged = _bool_dict(relation.known_by_json)
            merged.update(
                {str(key): bool(value) for key, value in operation.known_by.items()}
            )
            overlay.known_by_updates[relation.id] = merged
            known_text = "、".join(
                f"{name}{'知' if value else '不知'}"
                for name, value in operation.known_by.items()
            )
            overlay.known_by_labels.append(
                f"{relation.a_name} → {relation.b_name}｜{known_text}"
            )
        elif isinstance(operation, FramingOperation):
            overlay.framed_notes.append(operation.description.strip())
        else:  # pragma: no cover - Pydantic 已限制类型
            raise _invalid("不支持的补丁操作")
    return overlay


def _clean_list(values: list[str]) -> list[str]:
    return [str(value).strip() for value in values if str(value).strip()]


def commit_overlay(
    session: Session,
    project: Project,
    node: Node,
    overlay: LedgerOverlay,
) -> dict[str, dict[str, int]]:
    """把补丁操作写入当前事务；调用方负责 commit / rollback。"""
    counts = {
        "events": {"created": 0, "updated": 0},
        "facts": {"created": 0, "superseded": 0},
        "relations": {"updated": 0},
    }
    for fact_id in overlay.superseded_fact_ids:
        fact = session.get(NarrativeFact, fact_id)
        if fact is None or fact.project_id != project.id or fact.status != "active":
            continue
        fact.status = "superseded"
        fact.valid_to_node = node.id
        fact.updated_at = utc_now_iso()
        counts["facts"]["superseded"] += 1
    if overlay.superseded_fact_ids:
        # autoflush=False；先落库，后面的 add_fact 才能查到「已无 active 旧值」。
        session.flush()

    for operation in overlay.patch.operations:
        if isinstance(operation, AddFactOperation):
            _, created, replaced = _write_patch_fact(session, project, node, operation)
            counts["facts"]["created"] += int(created)
            counts["facts"]["superseded"] += int(replaced)
        elif isinstance(operation, UpdateKnownByOperation):
            relation = session.get(CharacterRelation, operation.relation_id)
            if relation is None or relation.project_id != project.id:
                continue
            merged = _bool_dict(relation.known_by_json)
            merged.update(
                {str(key): bool(value) for key, value in operation.known_by.items()}
            )
            relation.known_by_json = json.dumps(merged, ensure_ascii=False)
            relation.updated_at = utc_now_iso()
            counts["relations"]["updated"] += 1
        elif isinstance(operation, AddEventOperation):
            _, created = _write_patch_event(session, project, node, operation)
            key = "created" if created else "updated"
            counts["events"][key] += 1
    return counts


def _write_patch_fact(
    session: Session,
    project: Project,
    node: Node,
    operation: AddFactOperation,
) -> tuple[NarrativeFact, bool, bool]:
    from app.services import ledger

    return ledger.write_fact(
        session,
        project,
        node,
        {
            "subject_type": operation.subject_type,
            "subject_name": operation.subject_name,
            "predicate": operation.predicate,
            "value": operation.value,
            "confidence": operation.confidence,
            "evidence": operation.evidence.ledger_entry,
        },
        source="model_declared",
    )


def _write_patch_event(
    session: Session,
    project: Project,
    node: Node,
    operation: AddEventOperation,
) -> tuple[NarrativeEvent, bool]:
    from app.services import ledger

    return ledger.write_event(
        session,
        project,
        node,
        {
            "kind": operation.kind,
            "description": operation.description,
            "keywords": operation.keywords,
            "related": operation.related,
            "state": operation.state,
            "planned_reveal_node": operation.planned_reveal_node,
            "evidence": operation.evidence.ledger_entry,
        },
        source="model_declared",
    )


def describe_patch(
    session: Session,
    project_id: str,
    patch: LedgerPatch,
) -> dict[str, Any]:
    """把补丁压成前端可读 diff；不写库。"""
    added_events: list[str] = []
    added_facts: list[str] = []
    superseded_facts: list[str] = []
    known_by_updates: list[str] = []
    for operation in patch.operations:
        if isinstance(operation, AddEventOperation):
            detail = f"新增[{operation.kind}/{operation.state}]：{operation.description}"
            if operation.related:
                detail += f"（关联：{'、'.join(operation.related)}）"
            added_events.append(detail)
        elif isinstance(operation, AddFactOperation):
            added_facts.append(
                f"新增事实：{operation.subject_name}｜{operation.predicate}：{operation.value}"
            )
        elif isinstance(operation, SupersedeFactOperation):
            fact = session.get(NarrativeFact, operation.target_fact_id)
            if fact is not None and fact.project_id == project_id:
                superseded_facts.append(f"覆盖事实：{_fact_label(fact)}")
            else:
                superseded_facts.append(f"覆盖事实：{operation.target_fact_id}")
        elif isinstance(operation, UpdateKnownByOperation):
            relation = session.get(CharacterRelation, operation.relation_id)
            if relation is not None and relation.project_id == project_id:
                known_text = "、".join(
                    f"{name}{'知' if value else '不知'}"
                    for name, value in operation.known_by.items()
                )
                known_by_updates.append(
                    f"知情更新：{relation.a_name} → {relation.b_name}｜{known_text}"
                )
            else:
                known_by_updates.append(f"知情更新：关系 {operation.relation_id}")
    allowed_conflicts = [
        f"放行：{item.rule_id}（{item.entity}）" for item in patch.allow_conflicts
    ]
    return {
        "added_events": added_events,
        "added_facts": added_facts,
        "superseded_facts": superseded_facts,
        "known_by_updates": known_by_updates,
        "allowed_conflicts": allowed_conflicts,
        "prompt_note": patch.prompt_note,
        "summary": patch.summary,
    }


def render_patch_note(
    patch: LedgerPatch,
    *,
    direction: str | None = None,
    diff: dict[str, Any] | None = None,
) -> str:
    """预览底部「方向应用说明」；由补丁字段确定性拼接，不调模型。"""
    diff = diff or {}
    writes: list[str] = []
    writes.extend(diff.get("added_events") or [])
    writes.extend(diff.get("added_facts") or [])
    writes.extend(diff.get("superseded_facts") or [])
    writes.extend(diff.get("known_by_updates") or [])
    framing = [
        item.description
        for item in patch.operations
        if isinstance(item, FramingOperation)
    ]
    lines = ["【方向应用说明】"]
    lines.append(f"方向原文：{(direction or '').strip() or '（未提供）'}")
    lines.append(f"临时假设：{(patch.summary or '').strip() or '（无）'}")
    if framing:
        lines.append("一次性写法：" + "；".join(framing))
    lines.append(
        f"正文怎么处理：{(patch.prompt_note or '').strip() or '按临时假设写，不解释原因。'}"
    )
    lines.append(
        "确认保存后写入：" + ("；".join(writes) if writes else "仅保存正文，不改台账。")
    )
    lines.append("放弃预览：不写数据库，临时假设与补丁一并丢弃。")
    return "\n".join(lines)


def extraction_note_for_patch(patch: LedgerPatch) -> str:
    """`ledger:extract` 的提示词块：说明已提交补丁的临时假设。"""
    lines = ["【已提交的方向补丁｜作者理由确认的临时假设】"]
    if patch.summary:
        lines.append(f"说明：{patch.summary.strip()}")
    for operation in patch.operations:
        if isinstance(operation, AddEventOperation):
            lines.append(
                f"- 已登记事件：[{operation.kind}/{operation.state}] "
                f"{operation.description}（关联：{'、'.join(operation.related) or '无'}）"
            )
        elif isinstance(operation, AddFactOperation):
            lines.append(
                f"- 已登记事实：{operation.subject_name}｜"
                f"{operation.predicate}：{operation.value}"
            )
        elif isinstance(operation, SupersedeFactOperation):
            lines.append(f"- 已覆盖事实：{operation.target_fact_id}")
        elif isinstance(operation, UpdateKnownByOperation):
            lines.append(f"- 已更新知情：关系 {operation.relation_id}")
        elif isinstance(operation, FramingOperation):
            lines.append(f"- 一次性写法：{operation.description}")
    lines.append(
        "提取约束：不要把补丁解释的「伏笔性出场/幻觉/回忆」提取成存活或复活事实；"
        "补丁新增的事件不要重复提取；理由与正文冲突时以补丁说明为准。"
    )
    return "\n".join(lines)


def filter_extraction_for_patch(
    parsed: dict[str, Any],
    patch: LedgerPatch,
) -> tuple[dict[str, Any], int]:
    """确认后提取的确定性防误写：补丁解释的出场不写成存活事实。

    返回 `(过滤后的 parsed, 丢弃条数)`；不修改入参。
    """
    if not isinstance(parsed, dict):
        return parsed, 0
    related_entities = {
        _norm(name)
        for operation in patch.operations
        if isinstance(operation, AddEventOperation)
        for name in operation.related
        if str(name).strip()
    }
    # 方向补丁明确放行的「死亡角色出场」也不能被提取成存活事实。
    related_entities |= {
        _norm(item.entity)
        for item in patch.allow_conflicts
        if item.rule_id == "ledger.dead_character" and item.entity.strip()
    }
    framing_texts = [
        _norm(operation.description)
        for operation in patch.operations
        if isinstance(operation, FramingOperation)
    ]
    patch_facts = {
        (_norm(operation.subject_name), _norm(operation.predicate)): _norm(operation.value)
        for operation in patch.operations
        if isinstance(operation, AddFactOperation)
    }
    dropped = 0
    result = dict(parsed)
    facts = parsed.get("facts")
    if isinstance(facts, list):
        kept: list[Any] = []
        for item in facts:
            if not isinstance(item, dict):
                kept.append(item)
                continue
            subject = _norm(item.get("subject_name"))
            predicate = _norm(item.get("predicate"))
            value = _norm(item.get("value"))
            is_status_fact = predicate in {
                _norm(word) for word in STATUS_PREDICATES
            }
            is_alive = any(
                word in str(item.get("value") or "") for word in ALIVE_WORDS
            )
            framed = bool(subject) and any(
                subject in text for text in framing_texts
            )
            if is_status_fact and is_alive and (
                subject in related_entities or framed
            ):
                dropped += 1
                continue
            patch_value = patch_facts.get((subject, predicate))
            if patch_value is not None and patch_value != value:
                dropped += 1
                continue
            kept.append(item)
        result["facts"] = kept
    return result, dropped


def find_unapplied_patch_events(
    content: str | None,
    patch: LedgerPatch,
) -> list[dict[str, Any]]:
    """检查补丁里的 add_event 是否落到最终正文（12.11 收尾）。

    只做保守检查：事件的 keywords / related 任一在正文出现即视为已落地；
    两类信号都为空时无法验证，直接跳过，避免误报。纯 allow_conflicts /
    framing 补丁没有 add_event，自然不触发。
    """
    content_norm = (content or "").lower()
    missing: list[dict[str, Any]] = []
    for index, operation in enumerate(patch.operations, start=1):
        if not isinstance(operation, AddEventOperation):
            continue
        signals = [
            str(value).strip()
            for value in (*operation.keywords, *operation.related)
            if str(value).strip()
        ]
        if not signals:
            continue
        if any(signal.lower() in content_norm for signal in signals):
            continue
        missing.append(
            {
                "operation_index": index,
                "kind": operation.kind,
                "description": operation.description,
                "related": list(operation.related),
                "keywords": list(operation.keywords),
            }
        )
    return missing


def clear_committed_patch_if_matches(
    session: Session, node_id: str, digest: str | None
) -> bool:
    """只清除属于指定补丁 hash 的提交标记；不匹配则不动。

    stale/cancelled 任务可能在与新保存并发后完成；此时 marker 可能已经是
    新保存写入的补丁，不能盲删。`digest` 为空时同样不动。
    """
    if not digest:
        return False
    row = session.get(AppConfig, f"{PATCH_COMMIT_KEY_PREFIX}{node_id}")
    if row is None:
        return False
    try:
        payload = json.loads(row.value)
    except (AttributeError, TypeError, ValueError):
        return False
    if not isinstance(payload, dict) or payload.get("patch_hash") != digest:
        return False
    session.delete(row)
    session.flush()
    return True


def cleanup_orphan_committed_patches(session: Session) -> int:
    """启动补跑时清理节点已不存在的提交标记；返回删除条数。"""
    rows = session.scalars(
        select(AppConfig).where(
            AppConfig.key.like(f"{PATCH_COMMIT_KEY_PREFIX}%")
        )
    ).all()
    removed = 0
    for row in rows:
        node_id = row.key[len(PATCH_COMMIT_KEY_PREFIX) :]
        if not node_id or session.get(Node, node_id) is None:
            session.delete(row)
            removed += 1
    if removed:
        session.flush()
    return removed


def save_committed_patch(
    session: Session,
    node_id: str,
    patch: LedgerPatch,
    digest: str,
) -> None:
    """记录「补丁已随正文提交」；供同节点的 ledger:extract 读取。"""
    key = f"{PATCH_COMMIT_KEY_PREFIX}{node_id}"
    value = json.dumps(
        {
            "patch_hash": digest,
            "patch": patch.model_dump(mode="json", exclude_none=True),
            "committed_at": utc_now_iso(),
        },
        ensure_ascii=False,
    )
    row = session.get(AppConfig, key)
    if row is None:
        session.add(AppConfig(key=key, value=value))
    else:
        row.value = value


def load_committed_patch(session: Session, node_id: str) -> LedgerPatch | None:
    row = session.get(AppConfig, f"{PATCH_COMMIT_KEY_PREFIX}{node_id}")
    if row is None:
        return None
    try:
        payload = json.loads(row.value)
        return LedgerPatch.model_validate(payload.get("patch"))
    except (AttributeError, TypeError, ValueError, ValidationError):
        return None


def clear_committed_patch(session: Session, node_id: str) -> None:
    """删除补丁提交标记；调用方负责 commit / rollback。

    gate / background 提取成功后调用：补丁已随正文提交，标记的使命结束，
    不能让旧补丁继续过滤后续提取。失败/回滚时不调用，保留标记供重试。
    立即 flush，保证同一会话里随后的 `load_committed_patch` 读到 None。
    """
    row = session.get(AppConfig, f"{PATCH_COMMIT_KEY_PREFIX}{node_id}")
    if row is not None:
        session.delete(row)
        session.flush()