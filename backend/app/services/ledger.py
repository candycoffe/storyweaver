"""叙事台账服务（设计说明 2.2.2 / 12.3 / 12.6）。

三张表：事实、关系、叙事事件。要点：

- 确认正文后由提取流程自动写入，没有待确认/待裁决队列；
- 新条目与旧条目矛盾时，以确认正文为准：旧条目标 `superseded`；
- 事实/关系按当前路径的节点有效性过滤后，才注入生成上下文。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import (
    CharacterRelation,
    NarrativeEvent,
    NarrativeFact,
    Node,
    Project,
    utc_now_iso,
)
from app.schemas import load_json_value

FACT_SUBJECT_TYPES = {"character", "scene", "prop", "world"}
CONFIDENCE_LEVELS = {"fact", "inferred"}
EVENT_KINDS = {"foreshadow", "twist", "reveal", "payoff"}
EVENT_STATE_RANK = {"planned": 0, "planted": 1, "recovered": 2}
RELATION_FIELDS = ("surface", "true_relation", "facade")
FACT_EDITABLE = {
    "subject_type",
    "subject_id",
    "subject_name",
    "predicate",
    "value",
    "valid_from_node",
    "valid_to_node",
    "status",
    "confidence",
    "evidence",
    "source",
}
RELATION_EDITABLE = {
    "a_name",
    "b_name",
    "surface",
    "true_relation",
    "known_by_json",
    "facade",
    "evidence",
    "valid_from_node",
    "valid_to_node",
    "status",
}
EVENT_EDITABLE = {
    "kind",
    "description",
    "keywords_json",
    "related_json",
    "state",
    "planted_node",
    "planned_reveal_node",
    "recovered_node",
    "review_count",
    "last_reviewed_at",
    "defer_reason",
    "evidence",
}


def _text(value: Any, limit: int = 2000) -> str:
    """统一把输入压成去空白字符串；避免 None 进入 NOT NULL 列。"""
    return str(value or "").strip()[:limit]


def _json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        raw = load_json_value(value)
        return _json_list(raw)
    return []


def _json_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return {str(key): bool(item) for key, item in value.items()}
    if isinstance(value, str):
        raw = load_json_value(value)
        return _json_dict(raw)
    return {}


def dump_json(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def path_index(path: list[Node]) -> dict[str, int]:
    """当前路径的节点 id → 序号。"""
    return {node.id: index for index, node in enumerate(path)}


def valid_at_node(entry: Any, indexes: dict[str, int], current_index: int) -> bool:
    """事实/关系是否对当前节点有效。

    边界节点不在当前路径上时不限制：分支切换不应让旧事实凭空失效。
    """
    if getattr(entry, "status", "active") != "active":
        return False
    from_node = getattr(entry, "valid_from_node", None)
    to_node = getattr(entry, "valid_to_node", None)
    if from_node:
        from_index = indexes.get(from_node)
        if from_index is not None and from_index > current_index:
            return False
    if to_node:
        to_index = indexes.get(to_node)
        if to_index is not None and current_index >= to_index:
            return False
    return True


def list_facts(
    session: Session, project_id: str, *, include_superseded: bool = False
) -> list[NarrativeFact]:
    statement = select(NarrativeFact).where(
        NarrativeFact.project_id == project_id
    )
    if not include_superseded:
        statement = statement.where(NarrativeFact.status == "active")
    return list(
        session.scalars(
            statement.order_by(NarrativeFact.created_at, NarrativeFact.id)
        )
    )


def list_relations(
    session: Session, project_id: str, *, include_superseded: bool = False
) -> list[CharacterRelation]:
    statement = select(CharacterRelation).where(
        CharacterRelation.project_id == project_id
    )
    if not include_superseded:
        statement = statement.where(CharacterRelation.status == "active")
    return list(
        session.scalars(
            statement.order_by(CharacterRelation.created_at, CharacterRelation.id)
        )
    )


def list_events(
    session: Session, project_id: str, *, include_recovered: bool = True
) -> list[NarrativeEvent]:
    statement = select(NarrativeEvent).where(
        NarrativeEvent.project_id == project_id
    )
    if not include_recovered:
        statement = statement.where(NarrativeEvent.state != "recovered")
    return list(
        session.scalars(
            statement.order_by(NarrativeEvent.created_at, NarrativeEvent.id)
        )
    )


def collect_valid(
    session: Session,
    project_id: str,
    path: list[Node],
    current_node_id: str | None,
) -> tuple[list[NarrativeFact], list[CharacterRelation], list[NarrativeEvent]]:
    """返回当前节点有效的三类台账条目；事件只返回未回收项。"""
    indexes = path_index(path)
    current_index = (
        indexes[current_node_id]
        if current_node_id and current_node_id in indexes
        else (len(path) - 1 if path else -1)
    )
    facts = [
        fact
        for fact in list_facts(session, project_id)
        if valid_at_node(fact, indexes, current_index)
    ]
    relations = [
        relation
        for relation in list_relations(session, project_id)
        if valid_at_node(relation, indexes, current_index)
    ]
    events = [
        event
        for event in list_events(session, project_id, include_recovered=False)
        if event.state in ("planned", "planted")
    ]
    return facts, relations, events


def _supersede(entry: Any, node_id: str | None) -> None:
    """旧条目退场：保留记录，标 superseded 并在当前节点截止。"""
    entry.status = "superseded"
    if node_id:
        entry.valid_to_node = node_id
    entry.updated_at = utc_now_iso()


def write_fact(
    session: Session,
    project: Project,
    node: Node | None,
    payload: dict[str, Any],
    *,
    source: str = "confirmed_text",
) -> tuple[NarrativeFact, bool, bool]:
    """写入一条事实；同主语+同谓词的旧值自动 superseded。

    返回 `(entry, created, superseded_old)`。
    """
    subject_type = _text(payload.get("subject_type"), 20) or "character"
    if subject_type not in FACT_SUBJECT_TYPES:
        subject_type = "character"
    subject_name = _text(payload.get("subject_name"), 100)
    predicate = _text(payload.get("predicate"), 100)
    value = _text(payload.get("value"), 1000)
    if not subject_name or not predicate or not value:
        raise AppError(422, "LEDGER_INVALID_ENTRY", "事实条目缺少主体、谓词或值")

    confidence = _text(payload.get("confidence"), 20) or "fact"
    if confidence not in CONFIDENCE_LEVELS:
        confidence = "inferred"
    node_id = node.id if node is not None else None
    # 12.15：Session 以 autoflush=False 创建，select 看不到同事务内刚 add 未落库的
    # 行，若模型一次输出同谓词两条，第二条就查不到第一条 → supersede 失效，
    # 会出现同一人物两个矛盾取值同时 active。这里显式 flush，保证写入可见。
    session.flush()
    existing = session.scalar(
        select(NarrativeFact).where(
            NarrativeFact.project_id == project.id,
            NarrativeFact.status == "active",
            NarrativeFact.subject_type == subject_type,
            NarrativeFact.subject_name == subject_name,
            NarrativeFact.predicate == predicate,
        )
    )
    if existing is not None:
        if existing.value == value:
            evidence = _text(payload.get("evidence"), 1000)
            if evidence and not existing.evidence:
                existing.evidence = evidence
            return existing, False, False
        _supersede(existing, node_id)

    fact = NarrativeFact(
        project_id=project.id,
        subject_type=subject_type,
        subject_id=_text(payload.get("subject_id"), 100) or None,
        subject_name=subject_name,
        predicate=predicate,
        value=value,
        valid_from_node=node_id,
        status="active",
        confidence=confidence,
        evidence=_text(payload.get("evidence"), 1000) or None,
        source=source if source in {"confirmed_text", "model_declared", "author"} else "confirmed_text",
    )
    session.add(fact)
    return fact, True, existing is not None


def write_relation(
    session: Session,
    project: Project,
    node: Node | None,
    payload: dict[str, Any],
    *,
    source: str = "confirmed_text",
) -> tuple[CharacterRelation, bool, bool]:
    """写入人物关系；同两人旧关系被新关系取代时保留旧条目。"""
    a_name = _text(payload.get("a_name"), 100)
    b_name = _text(payload.get("b_name"), 100)
    if not a_name or not b_name or a_name == b_name:
        raise AppError(422, "LEDGER_INVALID_ENTRY", "关系条目缺少两个不同人物")

    surface = _text(payload.get("surface"), 500) or None
    true_relation = _text(payload.get("true_relation"), 500) or None
    known_by = _json_dict(payload.get("known_by"))
    facade = 1 if bool(payload.get("facade")) else 0
    evidence = _text(payload.get("evidence"), 1000) or None
    node_id = node.id if node is not None else None

    # 12.15：同 write_fact，autoflush=False 下必须先 flush 才能查到同事务内
    # 刚写入的关系，否则同两人重复写入会累积多条 active。
    session.flush()
    existing = session.scalar(
        select(CharacterRelation).where(
            CharacterRelation.project_id == project.id,
            CharacterRelation.status == "active",
            (
                ((CharacterRelation.a_name == a_name) & (CharacterRelation.b_name == b_name))
                | ((CharacterRelation.a_name == b_name) & (CharacterRelation.b_name == a_name))
            ),
        )
    )
    if existing is not None:
        same = (
            existing.a_name == a_name
            and existing.b_name == b_name
            and (existing.surface or None) == surface
            and (existing.true_relation or None) == true_relation
            and existing.facade == facade
            and _json_dict(existing.known_by_json) == known_by
        )
        if same:
            if evidence and not existing.evidence:
                existing.evidence = evidence
            return existing, False, False
        _supersede(existing, node_id)

    relation = CharacterRelation(
        project_id=project.id,
        a_name=a_name,
        b_name=b_name,
        surface=surface,
        true_relation=true_relation,
        known_by_json=dump_json(known_by) if known_by else None,
        facade=facade,
        evidence=evidence,
        valid_from_node=node_id,
        status="active",
    )
    session.add(relation)
    return relation, True, existing is not None


def write_event(
    session: Session,
    project: Project,
    node: Node | None,
    payload: dict[str, Any],
    *,
    source: str = "confirmed_text",
) -> tuple[NarrativeEvent, bool]:
    """写入/推进伏笔与转折；状态只前进，不回退。"""
    kind = _text(payload.get("kind"), 20) or "foreshadow"
    if kind not in EVENT_KINDS:
        kind = "foreshadow"
    description = _text(payload.get("description"), 500)
    if not description:
        raise AppError(422, "LEDGER_INVALID_ENTRY", "叙事事件缺少描述")
    state = _text(payload.get("state"), 20) or "planned"
    if state not in EVENT_STATE_RANK:
        state = "planned"
    node_id = node.id if node is not None else None
    keywords = _json_list(payload.get("keywords"))
    related = _json_list(payload.get("related"))
    evidence = _text(payload.get("evidence"), 1000) or None
    planned_reveal = _text(payload.get("planned_reveal_node"), 100) or None

    existing = session.scalar(
        select(NarrativeEvent).where(
            NarrativeEvent.project_id == project.id,
            NarrativeEvent.kind == kind,
            NarrativeEvent.description == description,
        )
    )
    if existing is not None:
        if keywords:
            existing.keywords_json = dump_json(keywords)
        if related:
            existing.related_json = dump_json(related)
        if evidence and not existing.evidence:
            existing.evidence = evidence
        if planned_reveal:
            existing.planned_reveal_node = planned_reveal
        if EVENT_STATE_RANK[state] > EVENT_STATE_RANK.get(existing.state, 0):
            existing.state = state
            if state == "planted" and node_id:
                existing.planted_node = node_id
            if state == "recovered" and node_id:
                existing.recovered_node = node_id
        return existing, False

    event = NarrativeEvent(
        project_id=project.id,
        kind=kind,
        description=description,
        keywords_json=dump_json(keywords) if keywords else None,
        related_json=dump_json(related) if related else None,
        state=state,
        planted_node=node_id if state == "planted" else None,
        planned_reveal_node=planned_reveal,
        recovered_node=node_id if state == "recovered" else None,
        evidence=evidence,
    )
    session.add(event)
    return event, True


def _entries(parsed: dict[str, Any], key: str) -> list[Any]:
    value = parsed.get(key)
    return value if isinstance(value, list) else []


def apply_extraction(
    session: Session,
    project: Project,
    node: Node | None,
    parsed: dict[str, Any],
    *,
    source: str = "confirmed_text",
) -> dict[str, dict[str, int]]:
    """把模型提取结果写入台账；返回新增/覆盖计数。"""
    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回台账 JSON", True)

    counts = {
        "facts": {"created": 0, "superseded": 0, "skipped": 0},
        "relations": {"created": 0, "superseded": 0, "skipped": 0},
        "events": {"created": 0, "updated": 0, "skipped": 0},
    }
    for payload in _entries(parsed, "facts"):
        if not isinstance(payload, dict):
            counts["facts"]["skipped"] += 1
            continue
        try:
            _, created, superseded = write_fact(session, project, node, payload, source=source)
        except AppError:
            counts["facts"]["skipped"] += 1
            continue
        counts["facts"]["created"] += int(created)
        counts["facts"]["superseded"] += int(superseded)

    for payload in _entries(parsed, "relations"):
        if not isinstance(payload, dict):
            counts["relations"]["skipped"] += 1
            continue
        try:
            _, created, superseded = write_relation(
                session, project, node, payload, source=source
            )
        except AppError:
            counts["relations"]["skipped"] += 1
            continue
        counts["relations"]["created"] += int(created)
        counts["relations"]["superseded"] += int(superseded)

    for payload in _entries(parsed, "events"):
        if not isinstance(payload, dict):
            counts["events"]["skipped"] += 1
            continue
        try:
            _, created = write_event(session, project, node, payload, source=source)
        except AppError:
            counts["events"]["skipped"] += 1
            continue
        if created:
            counts["events"]["created"] += 1
        else:
            counts["events"]["updated"] += 1
    return counts


def _get_entry(
    session: Session, project_id: str, kind: str, entry_id: str
) -> Any:
    model = {
        "fact": NarrativeFact,
        "relation": CharacterRelation,
        "event": NarrativeEvent,
    }.get(kind)
    if model is None:
        raise AppError(422, "LEDGER_KIND_INVALID", "台账类型只能是 fact/relation/event")
    entry = session.get(model, entry_id)
    if entry is None or entry.project_id != project_id:
        raise AppError(404, "LEDGER_ENTRY_NOT_FOUND", "台账条目不存在")
    return entry


def mark_due_events_deferred(
    session: Session, project_id: str, node_id: str
) -> int:
    """本章计划回收但确认正文未回收的伏笔：记录一次「评估未回收」。"""
    events = session.scalars(
        select(NarrativeEvent).where(
            NarrativeEvent.project_id == project_id,
            NarrativeEvent.planned_reveal_node == node_id,
            NarrativeEvent.state != "recovered",
        )
    ).all()
    now = utc_now_iso()
    for event in events:
        event.review_count = int(event.review_count or 0) + 1
        event.last_reviewed_at = now
        if not event.defer_reason:
            event.defer_reason = "本章评估未回收"
    return len(events)


def create_entry(
    session: Session,
    project: Project,
    kind: str,
    data: dict[str, Any],
    node: Node | None = None,
) -> Any:
    """作者手动新增一条台账；等同于作者确认的写入源。"""
    if kind == "fact":
        entry, _, _ = write_fact(
            session, project, node, data, source="author"
        )
        return entry
    if kind == "relation":
        entry, _, _ = write_relation(
            session, project, node, data, source="author"
        )
        return entry
    if kind == "event":
        entry, _ = write_event(
            session, project, node, data, source="author"
        )
        return entry
    raise AppError(422, "LEDGER_KIND_INVALID", "台账类型只能是 fact/relation/event")


def update_entry(
    session: Session,
    project_id: str,
    kind: str,
    entry_id: str,
    data: dict[str, Any],
) -> Any:
    """作者手动编辑；字段白名单与类型在这里收口。"""
    entry = _get_entry(session, project_id, kind, entry_id)
    allowed = {
        "fact": FACT_EDITABLE,
        "relation": RELATION_EDITABLE,
        "event": EVENT_EDITABLE,
    }[kind]
    for field, value in data.items():
        if field not in allowed or value is None:
            continue
        if field in {"known_by_json", "keywords_json", "related_json"}:
            if field == "known_by_json":
                parsed = _json_dict(value)
                setattr(entry, field, dump_json(parsed) if parsed else None)
            else:
                parsed_list = _json_list(value)
                setattr(entry, field, dump_json(parsed_list) if parsed_list else None)
            continue
        if field == "facade":
            entry.facade = 1 if bool(value) else 0
        elif field == "review_count":
            entry.review_count = max(0, int(value))
        elif field == "status" and value not in {"active", "superseded"}:
            continue
        elif field == "state" and value not in EVENT_STATE_RANK:
            continue
        elif field == "kind" and value not in EVENT_KINDS:
            continue
        elif field == "subject_type" and value not in FACT_SUBJECT_TYPES:
            continue
        elif field == "confidence" and value not in CONFIDENCE_LEVELS:
            continue
        else:
            setattr(entry, field, _text(value, 2000))
    entry.updated_at = utc_now_iso()
    return entry


def resolve_entry(
    session: Session,
    project_id: str,
    kind: str,
    entry_id: str,
    action: str,
    *,
    node_id: str | None = None,
    reason: str | None = None,
) -> Any:
    """台账条目动作：作废/恢复/埋设/回收/评估未回收。"""
    entry = _get_entry(session, project_id, kind, entry_id)
    if kind == "event":
        if action == "plant":
            entry.state = "planted"
            if node_id:
                entry.planted_node = node_id
        elif action == "recover":
            entry.state = "recovered"
            if node_id:
                entry.recovered_node = node_id
        elif action == "defer":
            entry.review_count = int(entry.review_count or 0) + 1
            entry.last_reviewed_at = utc_now_iso()
            entry.defer_reason = _text(reason, 500) or None
        elif action == "replan":
            entry.state = "planned"
            entry.recovered_node = None
        elif action != "restore":
            raise AppError(422, "LEDGER_ACTION_INVALID", f"不支持的事件动作：{action}")
    else:
        if action == "void":
            entry.status = "superseded"
            if node_id:
                entry.valid_to_node = node_id
        elif action == "restore":
            entry.status = "active"
            entry.valid_to_node = None
        else:
            raise AppError(422, "LEDGER_ACTION_INVALID", f"不支持的动作：{action}")
    entry.updated_at = utc_now_iso()
    return entry


def ledger_summary(
    session: Session,
    project_id: str,
    path: list[Node],
    current_node_id: str | None,
) -> dict[str, Any]:
    """给前端台账页与上下文注入共用的一份快照。"""
    facts = list_facts(session, project_id)
    relations = list_relations(session, project_id)
    events = list_events(session, project_id)
    indexes = path_index(path)
    current_index = (
        indexes[current_node_id]
        if current_node_id and current_node_id in indexes
        else (len(path) - 1 if path else -1)
    )
    return {
        "facts": facts,
        "relations": relations,
        "events": events,
        "valid_fact_ids": {
            fact.id for fact in facts if valid_at_node(fact, indexes, current_index)
        },
        "valid_relation_ids": {
            relation.id
            for relation in relations
            if valid_at_node(relation, indexes, current_index)
        },
    }