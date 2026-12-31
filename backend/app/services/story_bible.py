"""故事事实的校验、同步合并、审计结果与 retcon 版本（设计说明 12.13）。

- 六字段固定：logline / characters / world / tone / rules / ending_direction；
- sync 由后端强制「只增补、不改旧值」，不信任模型的 no_changes；
- audit 只处理请求里改动过的字段；
- retcon 用叙事台账的 `valid_from_node` / `valid_to_node` 记录版本边界。
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.llm.story_bible import STORY_BIBLE_FIELD_LABELS, STORY_BIBLE_FIELDS
from app.models import NarrativeFact, Node, Project, utc_now_iso
from app.schemas import (
    StoryBibleAuditFieldRead,
    StoryBibleMetaUpdate,
    load_json,
)

VERDICTS = {"no_conflict", "text_wins", "retcon", "plan", "uncertain"}
APPEND_FIELDS = {"characters", "world", "rules"}
FILL_IF_EMPTY_FIELDS = {"logline", "tone"}


def _text(value: Any, limit: int = 4000) -> str:
    return str(value or "").strip()[:limit]


def normalize_story_bible(value: dict[str, Any] | None) -> dict[str, str]:
    """只保留六个固定字段，统一成字符串。"""
    source = value or {}
    return {
        field: _text(source.get(field))
        for field in STORY_BIBLE_FIELDS
    }


def _clean_field_list(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        field = str(value or "").strip()
        if not field:
            continue
        if field not in STORY_BIBLE_FIELDS:
            raise AppError(
                422,
                "STORY_BIBLE_INVALID_FIELD",
                f"未知的故事事实字段：{field}",
            )
        if field not in result:
            result.append(field)
    return result


def _evidence_text(value: Any) -> str:
    if isinstance(value, list):
        return "；".join(
            str(item).strip() for item in value if str(item).strip()
        )[:1000]
    if isinstance(value, dict):
        return "；".join(
            f"{key}：{item}" for key, item in value.items() if str(item).strip()
        )[:1000]
    return _text(value, 1000)


def _dedupe_addition(old: str, addition: str) -> str:
    """模型若把旧值一起返回，只留下真正新增的部分；已存在的内容跳过。"""
    old_clean = old.strip()
    addition = addition.strip()
    if not addition:
        return ""
    if not old_clean:
        return addition
    if addition == old_clean or addition in old_clean:
        return ""
    if addition.startswith(old_clean):
        addition = addition[len(old_clean):].lstrip(" \n\t，。；;、")
    return addition if addition and addition not in old_clean else ""


def _verified_body_proof(value: Any, body_sources: tuple[tuple[int, str], ...]) -> str:
    """Only actual words from an included manuscript body qualify, never metadata."""
    raw = _evidence_text(value)
    if not raw:
        return ""
    # Preserve exact text first; optionally unwrap a recognized node label or quotation.
    variants = [raw, raw.strip("“”「」『』\"")]
    match = re.fullmatch(r"节点\s*(\d+)\s*[：:]\s*(.+)", raw, re.DOTALL)
    if match:
        index = int(match.group(1))
        quote = match.group(2).strip().strip("“”「」『』\"")
        if quote and any(i == index and quote in body for i, body in body_sources):
            return quote
    return next((q for q in variants if q and any(q in body for _, body in body_sources)), "")


def normalize_sync_result(
    parsed: dict[str, Any],
    current_bible: dict[str, Any],
    *,
    body_sources: tuple[tuple[int, str], ...],
) -> tuple[dict[str, str], dict[str, str], bool]:
    """按设计规则合并同步结果；返回 (additions, evidence, no_changes)。"""
    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回同步结果", True)

    raw_additions = parsed.get("additions")
    raw_evidence = parsed.get("evidence")
    additions = raw_additions if isinstance(raw_additions, dict) else {}
    evidence = raw_evidence if isinstance(raw_evidence, dict) else {}
    old = normalize_story_bible(current_bible)

    merged: dict[str, str] = {}
    evidence_out: dict[str, str] = {}
    for field in STORY_BIBLE_FIELDS:
        if field == "ending_direction":
            # 结局方向只保留旧值；正文没写到就不补。
            continue
        if field not in additions:
            continue
        addition = _dedupe_addition(old[field], _text(additions.get(field)))
        if not addition:
            continue
        if field in APPEND_FIELDS:
            if old[field]:
                merged[field] = f"{old[field]}\n{addition}"
            else:
                merged[field] = addition
        elif field in FILL_IF_EMPTY_FIELDS:
            if old[field]:
                continue
            merged[field] = addition
        if field in merged:
            proof = _verified_body_proof(evidence.get(field), body_sources)
            # 没有正文证据的内容不写入，避免模型凭空补充。
            if not proof:
                merged.pop(field, None)
                continue
            evidence_out[field] = proof

    return merged, evidence_out, not merged


def _resolve_evidence_node(value: Any, path: list[Node]) -> Node | None:
    raw = _text(value, 200)
    if not raw:
        return None
    by_id = {node.id: node for node in path}
    if raw in by_id:
        return by_id[raw]

    id_match = re.search(r"id\s*=\s*([0-9a-fA-F-]{8,})", raw)
    if id_match and id_match.group(1) in by_id:
        return by_id[id_match.group(1)]

    index_match = re.search(r"节点\s*(\d+)", raw)
    if index_match:
        index = int(index_match.group(1)) - 1
        if 0 <= index < len(path):
            return path[index]

    for node in path:
        if raw == node.title.strip():
            return node
    return None


def normalize_audit_result(
    parsed: dict[str, Any] | list[Any],
    *,
    old_bible: dict[str, Any],
    changed_fields: dict[str, str],
    path: list[Node],
) -> list[StoryBibleAuditFieldRead]:
    """逐字段归一化；缺失或证据不足的字段降级为 uncertain。"""
    raw_fields: Any = parsed.get("fields") if isinstance(parsed, dict) else parsed
    if not isinstance(raw_fields, list):
        raw_fields = []
    by_field: dict[str, dict[str, Any]] = {}
    for item in raw_fields:
        if not isinstance(item, dict):
            continue
        field = str(item.get("field") or "").strip()
        if field in changed_fields and field not in by_field:
            by_field[field] = item

    old = normalize_story_bible(old_bible)
    result: list[StoryBibleAuditFieldRead] = []
    for field in STORY_BIBLE_FIELDS:
        if field not in changed_fields:
            continue
        item = by_field.get(field) or {}
        verdict = str(item.get("verdict") or "").strip()
        reason = _text(item.get("reason"), 500) or None
        evidence = _evidence_text(item.get("evidence")) or None
        node = _resolve_evidence_node(item.get("evidence_node_id"), path)
        if node is None and len(path) == 1 and evidence:
            node = path[0]
        if verdict not in VERDICTS:
            verdict = "uncertain"
            reason = reason or "模型没有返回可识别的判断"
        if verdict != "no_conflict" and not evidence:
            verdict = "uncertain"
            reason = f"{reason + '；' if reason else ''}模型未给出正文证据"
        suggested = _text(item.get("suggested_value")) or None
        if verdict == "text_wins" and not suggested:
            verdict = "uncertain"
            reason = f"{reason + '；' if reason else ''}模型未给出按正文修正后的值"
        result.append(
            StoryBibleAuditFieldRead(
                field=field,  # type: ignore[arg-type]
                old_value=old[field],
                new_value=_text(changed_fields.get(field)),
                verdict=verdict,  # type: ignore[arg-type]
                reason=reason,
                evidence=evidence,
                evidence_node_id=node.id if node else None,
                evidence_node_title=node.title if node else None,
                suggested_value=suggested if verdict == "text_wins" else None,
            )
        )
    return result


def _story_fact_subject(field: str) -> str:
    return f"故事事实·{STORY_BIBLE_FIELD_LABELS.get(field, field)}"


def record_retcon_versions(
    session: Session,
    project: Project,
    node: Node,
    fields: list[str],
    old_bible: dict[str, str],
    new_bible: dict[str, str],
) -> None:
    """把 retcon 字段写成台账版本：旧事实截止当前节点，新事实从当前节点生效。"""
    from app.services import ledger
    for field in fields:
        old_value=old_bible.get(field,"").strip()
        new_value=new_bible.get(field,"").strip()
        if old_value==new_value:
            continue
        subject_name=_story_fact_subject(field)
        payload={"subject_type":"world","subject_name":subject_name,"predicate":"设定","confidence":"fact"}
        facts,_,_=ledger.collect_valid(session,project.id,[],node.id)
        active=next((row for row in facts if row.subject_type=="world" and row.subject_name==subject_name and row.predicate=="设定"),None)
        if active is not None and active.value.strip()==new_value:
            continue
        if active is None and old_value:
            active,_,_=ledger.write_fact(session,project,None,{**payload,"value":old_value,
                "evidence":"故事事实旧值（retcon 保留）"},source="author")
        if new_value:
            ledger.write_fact(session,project,node,{**payload,"value":new_value,
                "evidence":"故事事实重设（retcon），只从当前节点起生效"},source="author")
        elif active is not None:
            ledger.resolve_entry(session,project.id,"fact",active.id,"void",node_id=node.id,source="author")


def scoped_story_bible(session: Session, project: Project, node: Node, *, phase: str = "before", resolved_facts=None) -> dict[str,str]:
    """Resolve retcon-backed project fields against the requested branch.

    The project JSON remains the author's current editor value, not a
    historical truth source after a forward-only retcon.
    """
    from app.services import ledger
    bible=normalize_story_bible(load_json(project.story_bible_json) or {})
    field_by_subject={_story_fact_subject(field):field for field in STORY_BIBLE_FIELDS}
    registry=set(session.scalars(select(NarrativeFact.subject_name).where(
        NarrativeFact.project_id==project.id,NarrativeFact.subject_type=="world",
        NarrativeFact.subject_name.in_(field_by_subject),NarrativeFact.predicate=="设定")))
    if not registry: return bible
    facts=resolved_facts
    if facts is None: facts,_,_=ledger.collect_valid(session,project.id,[],node.id,phase=phase)
    values={row.subject_name:row.value for row in facts if row.subject_type=="world" and row.predicate=="设定"}
    for name in registry:
        field=field_by_subject[name]
        if name in values: bible[field]=values[name]
        else: bible.pop(field,None)
    return bible


def apply_story_bible_meta(
    session: Session,
    project: Project,
    *,
    payload: StoryBibleMetaUpdate,
    node: Node | None,
    old_bible: dict[str, Any],
    new_bible: dict[str, Any],
) -> dict[str, Any]:
    """合并 planned_fields、写 retcon 版本，并保存 last_audited_at。"""
    existing = load_json(project.story_bible_meta_json) or {}
    current_planned = [
        str(field)
        for field in existing.get("planned_fields", [])
        if str(field) in STORY_BIBLE_FIELDS
    ]
    planned = _clean_field_list(payload.planned_fields)
    retcon = _clean_field_list(payload.retcon_fields)

    old_normalized = normalize_story_bible(old_bible)
    new_normalized = normalize_story_bible(new_bible)
    actual_retcon = [
        field
        for field in retcon
        if old_normalized.get(field, "") != new_normalized.get(field, "")
    ]
    if actual_retcon:
        if node is None:
            raise AppError(
                422,
                "STORY_BIBLE_CONTENT_REQUIRED",
                "当前路径没有正文，无法把改动标为只影响后续",
            )
        record_retcon_versions(
            session, project, node, actual_retcon, old_normalized, new_normalized
        )

    merged_planned: list[str] = []
    for field in [*current_planned, *planned]:
        if field in actual_retcon or field in merged_planned:
            continue
        merged_planned.append(field)

    meta = {
        "planned_fields": merged_planned,
        "retcon_from_node": (
            node.id if actual_retcon and node is not None else existing.get("retcon_from_node")
        ),
        "last_audited_at": payload.last_audited_at or existing.get("last_audited_at"),
    }
    project.story_bible_meta_json = json.dumps(meta, ensure_ascii=False)
    return meta


def ensure_path_has_content(path: list[Node]) -> None:
    if not any((node.content or "").strip() for node in path):
        raise AppError(
            422,
            "STORY_BIBLE_CONTENT_REQUIRED",
            "当前路径还没有正文，无法同步或审计故事事实",
        )


__all__ = [
    "APPEND_FIELDS",
    "FILL_IF_EMPTY_FIELDS",
    "apply_story_bible_meta",
    "ensure_path_has_content",
    "normalize_audit_result",
    "normalize_story_bible",
    "normalize_sync_result",
    "record_retcon_versions",
]