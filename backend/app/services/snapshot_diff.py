"""上下文快照对比（方案 §4.7 C3）：两次装配到底差在哪。

只读、只比清单，不改任何东西。三条判定口径：

1. **块按 id 对齐**：同一块 id 才有「变没变」可比，否则是新增或删除。
2. **内容看 content_hash**：它是装配时对块文本算的，最可靠。
3. **光看 hash 会漏**：被预算丢掉的块文本为空，hash 恒等于空串的 hash；
   「作者排除」和「预算不足」的 hash 完全一样。所以 dropped / reason 必须
   单独比——把「从已注入变成作者排除」判成没变化，正是这张表要回答的问题。

旧格式清单（纯块数组、没有 content_hash）不假装相同：缺 hash 时只能按
字数与状态比较，并在响应里标 `hash_available=false`。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.errors import AppError
from app.llm.context_manifest import upgrade_legacy_manifest
from app.models import AgentContextSnapshot, AgentRun

SCOPE_SAME_RUN = "same_run"
SCOPE_CROSS_RUN = "cross_run"
SCOPE_EXPLICIT = "explicit"

CHANGE_CONTENT = "content"
CHANGE_REASON = "reason"
CHANGE_DROPPED = "dropped"
CHANGE_CHARS = "chars"

STATUS_ADDED = "added"
STATUS_REMOVED = "removed"
STATUS_CHANGED = "changed"
STATUS_UNCHANGED = "unchanged"
# 两份清单都没有可比的内容 hash，且字数与注入状态一致：**不能**说没变，
# 只能说判不出来。把它并进 unchanged 就是把「不知道」写成「相同」。
STATUS_UNKNOWN = "unknown"


def ordered_snapshots(
    session: Session,
    *,
    run_id: str | None = None,
    project_id: str | None = None,
) -> list[AgentContextSnapshot]:
    """按**插入顺序**列出快照。

    为什么不用 `created_at` 排序：它只精确到秒（`utc_now_iso` 去掉了微秒），
    同一秒内两次生成的两条快照会并列，再按 uuid 主键排就是随机顺序——
    「上一次」和「这一次」会随机对调，对比结果跟着翻。SQLite 的 rowid 是
    插入顺序，才是先后关系的真相；非 SQLite 退回时间 + 主键。
    """
    statement = select(AgentContextSnapshot)
    if run_id is not None:
        statement = statement.where(AgentContextSnapshot.run_id == run_id)
    if project_id is not None:
        statement = statement.where(
            AgentContextSnapshot.project_id == project_id
        )
    if session.get_bind().dialect.name == "sqlite":
        statement = statement.order_by(text("rowid"))
    else:
        statement = statement.order_by(
            AgentContextSnapshot.created_at, AgentContextSnapshot.id
        )
    return list(session.scalars(statement))


def resolve_pair(
    session: Session,
    run: AgentRun,
    against_id: str | None = None,
) -> tuple[AgentContextSnapshot, AgentContextSnapshot, str]:
    """决定「拿哪两份快照比」。

    默认比较本轮相邻的两次快照（最后两次）。本轮只有一次时，退一步和
    **同一项目里更早的那一次**比（通常是上一轮 Run）——作者真正想知道的
    是「这次和上次生成看到的上下文差在哪」，而不是「本轮只有一份所以没法比」。
    再没有就更早也没有，直接 409，不返回一份假的「没有变化」。
    """
    if against_id:
        base = session.get(AgentContextSnapshot, against_id)
        if base is None or base.project_id != run.project_id:
            raise AppError(
                404, "AGENT_CONTEXT_NOT_FOUND", "用于对比的上下文快照不存在"
            )
    else:
        base = None

    mine = ordered_snapshots(session, run_id=run.id)
    if not mine:
        raise AppError(
            409,
            "AGENT_SNAPSHOT_DIFF_NEEDS_TWO",
            "本轮还没有上下文快照，无从对比",
            False,
        )
    target = mine[-1]

    if against_id:
        if base is not None and base.id == target.id:
            raise AppError(
                422,
                "AGENT_SNAPSHOT_DIFF_SAME",
                "不能拿一次快照和它自己对比",
                False,
            )
        assert base is not None
        return base, target, SCOPE_EXPLICIT

    if len(mine) >= 2:
        return mine[-2], target, SCOPE_SAME_RUN

    everything = ordered_snapshots(session, project_id=run.project_id)
    position = next(
        (index for index, item in enumerate(everything) if item.id == target.id),
        -1,
    )
    earlier = everything[:position] if position > 0 else []
    if not earlier:
        raise AppError(
            409,
            "AGENT_SNAPSHOT_DIFF_NEEDS_TWO",
            "这是本项目第一次上下文快照，还没有可对比的上一次",
            False,
        )
    return earlier[-1], target, SCOPE_CROSS_RUN


def _excerpts(snapshot: AgentContextSnapshot) -> dict[str, str]:
    try:
        value = json.loads(snapshot.excerpt_json or "{}")
    except ValueError:
        return {}
    if not isinstance(value, dict):
        return {}
    return {
        str(key): str(item)
        for key, item in value.items()
        if isinstance(item, str) and item
    }


def _block_states(snapshot: AgentContextSnapshot) -> tuple[dict[str, dict[str, Any]], str | None]:
    """把一份快照读成 {块 id: 状态}；旧格式清单也能读。"""
    manifest = upgrade_legacy_manifest(snapshot.manifest_json) or {}
    blocks = manifest.get("blocks")
    version = manifest.get("version")
    excerpts = _excerpts(snapshot)
    states: dict[str, dict[str, Any]] = {}
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict):
            continue
        block_id = str(block.get("id") or "")
        if not block_id:
            continue
        excerpt = excerpts.get(block_id)
        raw_hash = block.get("content_hash")
        states[block_id] = {
            "id": block_id,
            "label": str(block.get("label") or block_id),
            "source_type": block.get("source_type") or block.get("source"),
            "kind": block.get("kind"),
            "priority": block.get("priority"),
            "chars": int(block.get("chars") or 0),
            "dropped": bool(block.get("dropped")),
            "reason": block.get("reason"),
            "content_hash": raw_hash if isinstance(raw_hash, str) and raw_hash else None,
            # 旧清单没有 content_hash 时，摘录副本是唯一能比的内容凭据。
            "excerpt_hash": _sha(excerpt) if excerpt else None,
            "excerpt": excerpt,
        }
    return states, version if isinstance(version, str) else None


def _sha(text_value: str) -> str:
    return hashlib.sha256(text_value.encode("utf-8")).hexdigest()


def _fingerprint(state: dict[str, Any]) -> str | None:
    return state.get("content_hash") or state.get("excerpt_hash")


def _changed_fields(base: dict[str, Any], target: dict[str, Any]) -> list[str]:
    fields: list[str] = []
    base_hash = _fingerprint(base)
    target_hash = _fingerprint(target)
    if base_hash and target_hash:
        if base_hash != target_hash:
            fields.append(CHANGE_CONTENT)
    elif base.get("chars") != target.get("chars"):
        # 没有可靠 hash 时，字数不同至少说明文本不同；字数相同不能反推相同。
        fields.append(CHANGE_CHARS)
    if bool(base.get("dropped")) != bool(target.get("dropped")):
        fields.append(CHANGE_DROPPED)
    if (base.get("reason") or "") != (target.get("reason") or ""):
        fields.append(CHANGE_REASON)
    return fields


def _public(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if state is None:
        return None
    return {
        "content_hash": state.get("content_hash"),
        "chars": state.get("chars"),
        "dropped": state.get("dropped"),
        "reason": state.get("reason"),
        "excerpt": state.get("excerpt"),
    }


def _ref(snapshot: AgentContextSnapshot) -> dict[str, Any]:
    return {
        "id": snapshot.id,
        "run_id": snapshot.run_id,
        "node_id": snapshot.node_id,
        "created_at": snapshot.created_at,
        "context_fingerprint": snapshot.context_fingerprint,
        "trigger": snapshot.trigger,
    }


def diff(
    base: AgentContextSnapshot,
    target: AgentContextSnapshot,
    *,
    scope: str,
) -> dict[str, Any]:
    """比较两份快照，返回块级新增 / 删除 / 变化 / 未变。"""
    base_states, base_version = _block_states(base)
    target_states, target_version = _block_states(target)
    legacy = base_version in (None, "legacy") or target_version in (None, "legacy")

    order: list[str] = []
    seen: set[str] = set()
    for states in (target_states, base_states):
        for block_id in states:
            if block_id in seen:
                continue
            seen.add(block_id)
            order.append(block_id)

    blocks: list[dict[str, Any]] = []
    totals = {
        STATUS_ADDED: 0,
        STATUS_REMOVED: 0,
        STATUS_CHANGED: 0,
        STATUS_UNCHANGED: 0,
        STATUS_UNKNOWN: 0,
    }
    missing_hash = 0
    for block_id in order:
        before = base_states.get(block_id)
        after = target_states.get(block_id)
        available = True
        if before is not None and after is not None:
            available = bool(_fingerprint(before) and _fingerprint(after))
        elif before is not None:
            available = bool(_fingerprint(before))
        else:
            available = bool(_fingerprint(after)) if after is not None else False
        if before is None:
            status, fields = STATUS_ADDED, []
        elif after is None:
            status, fields = STATUS_REMOVED, []
        else:
            fields = _changed_fields(before, after)
            if fields:
                status = STATUS_CHANGED
            elif available:
                status = STATUS_UNCHANGED
            else:
                status = STATUS_UNKNOWN
        totals[status] += 1
        if before is not None and after is not None and not available:
            missing_hash += 1
        source = after or before or {}
        blocks.append(
            {
                "id": block_id,
                "label": str(source.get("label") or block_id),
                "source_type": source.get("source_type"),
                "kind": source.get("kind"),
                "priority": source.get("priority"),
                "status": status,
                "changed_fields": fields,
                "hash_available": available,
                "base": _public(before),
                "target": _public(after),
            }
        )

    notes: list[str] = []
    if legacy:
        notes.append(
            "其中一份清单是旧格式（没有块内容 hash），只能按字数、字数变化与注入状态判断。"
        )
    if missing_hash:
        notes.append(
            f"{missing_hash} 个块缺少内容 hash，无法据此确认原文相同。"
        )

    return {
        "run_id": target.run_id,
        "scope": scope,
        "base": _ref(base),
        "target": _ref(target),
        "fingerprint_changed": base.context_fingerprint
        != target.context_fingerprint,
        "legacy": legacy,
        "totals": totals,
        "blocks": blocks,
        "notes": notes,
    }
