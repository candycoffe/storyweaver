"""叙事台账服务（设计说明 2.2.2 / 12.3 / 12.6）。

三张表：事实、关系、叙事事件。要点：

- 确认正文后由提取流程自动写入，没有待确认/待裁决队列；
- 新条目与旧条目矛盾时，以确认正文为准：旧条目标 `superseded`；
- 事实/关系按当前路径的节点有效性过滤后，才注入生成上下文。
"""

from __future__ import annotations

import json
import hashlib
from typing import Any
from dataclasses import dataclass

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.errors import AppError
from app.knowledge import knowledge_dict
from app.models import (
    CharacterRelation,
    LedgerStateChange,
    NarrativeEvent,
    NarrativeFact,
    Node,
    Project,
    SettingItem,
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
    return knowledge_dict(value)


def dump_json(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def path_index(path: list[Node]) -> dict[str, int]:
    """当前路径的节点 id → 序号。"""
    return {node.id: index for index, node in enumerate(path)}


def valid_at_node(entry: Any, indexes: dict[str, int], current_index: int) -> bool:
    """事实/关系是否对当前节点有效。

    生效章不在当前路径意味着他支的局部事实不可见；截止章可能
    只存在于另一分支，因而不应令本支事实提前失效。
    """
    if getattr(entry, "status", "active") != "active":
        return False
    from_node = getattr(entry, "valid_from_node", None)
    to_node = getattr(entry, "valid_to_node", None)
    if from_node:
        from_index = indexes.get(from_node)
        if from_index is None or from_index > current_index:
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


MODELS = {"fact": NarrativeFact, "relation": CharacterRelation, "event": NarrativeEvent}
NODE_FIELDS = {"valid_from_node","valid_to_node","planted_node","planned_reveal_node","recovered_node"}


def _snapshot(row):
    result={col.name:getattr(row,col.name) for col in row.__table__.columns}
    if getattr(row,"_multi_value",False): result["_multi_value"]=True
    return result


_RESOLVED_ATTRS = ("_resolved_scope","_resolved_source","_resolved_generation","_resolved_hash","_resolved_seq","_resolved_evidence_start","_resolved_evidence_end")
_MODEL_COLUMN_NAMES = {
    kind: frozenset(column.name for column in model.__table__.columns)
    for kind, model in MODELS.items()
}
_NODE_FIELD_TUPLE = tuple(sorted(NODE_FIELDS))


def _semantic_json(data: dict[str, Any]) -> str:
    """同一条目在不同路径上的稳定排序键（不含 id / 时间戳 / 解析元数据）。"""
    return json.dumps(
        {
            k: v
            for k, v in data.items()
            if k not in {"id", "project_id", "created_at", "updated_at"}
            and not k.startswith("_resolved_")
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _entry_identity(kind: str, entry_id: str, data: dict[str, Any]):
    """有效状态重放里的「同一事实 / 关系」判重键；事件按条目 id 独立。"""
    if kind == "event":
        return entry_id
    if kind == "fact":
        return (
            data["subject_type"],
            data.get("subject_id") or data["subject_name"],
            data["predicate"],
            data["value"] if data.get("_multi_value") else None,
        )
    return tuple(sorted((data["a_name"], data["b_name"])))


def _snapshot_row(kind, data):
    columns = _MODEL_COLUMN_NAMES[kind]
    row = MODELS[kind](**{k: v for k, v in data.items() if k in columns})
    if kind == "fact":
        row._multi_value = bool(data.get("_multi_value"))
    for key in _RESOLVED_ATTRS:
        setattr(row, key, data.get(key))
    return row


def _serialize_state_writes(session: Session) -> None:
    """Reserve the SQLite write transaction before state replay."""
    connection=session.connection()
    if connection.dialect.name=="sqlite":
        driver=connection.connection.driver_connection
        if not driver.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")


def _scope_path(session, project_id, path, node_id):
    from app.path_service import compute_path_to_node
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404,"PROJECT_NOT_FOUND","项目不存在")
    if any(x.project_id != project_id for x in path):
        raise AppError(409,"INVALID_TREE","节点归属异常")
    if node_id is None:
        node_id = path[-1].id if path else None
    if node_id is None:
        return []
    node = session.get(Node,node_id)
    if node is None or node.project_id != project_id:
        raise AppError(404,"NODE_NOT_FOUND","节点不存在")
    return compute_path_to_node(session,project,node)


def _validate_scope(session, project_id, scope_node, data):
    """All linked chapters must belong to project and a coherent lineage."""
    path = _scope_path(session,project_id,[],scope_node) if scope_node else []
    ancestors = {n.id for n in path}
    for key in NODE_FIELDS:
        value = data.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, str):
            raise AppError(422,"LEDGER_INVALID_SCOPE","台账关联节点标识无效")
        target = session.get(Node,value)
        if target is None or target.project_id != project_id:
            raise AppError(422,"LEDGER_INVALID_SCOPE","台账关联节点不存在")
        if scope_node and key in {"valid_from_node","planted_node","recovered_node"} and value not in ancestors:
            raise AppError(422,"LEDGER_INVALID_SCOPE","台账关联节点不在目标祖先链")
        if scope_node and key in {"valid_to_node","planned_reveal_node"} and value not in ancestors:
            if scope_node not in {n.id for n in _scope_path(session,project_id,[],value)}:
                raise AppError(422,"LEDGER_INVALID_SCOPE","台账关联节点不在同一支线")
    start = data.get("valid_from_node")
    cutoff = data.get("valid_to_node")
    if start and cutoff and ((start==cutoff and data.get("status")!="superseded") or start not in {n.id for n in _scope_path(session,project_id,[],cutoff)}):
        raise AppError(422,"LEDGER_INVALID_SCOPE","截止章须在生效章之后")
    planted = data.get("planted_node")
    for endpoint in (data.get("recovered_node"),data.get("planned_reveal_node")):
        if planted and endpoint and planted not in {n.id for n in _scope_path(session,project_id,[],endpoint)}:
            raise AppError(422,"LEDGER_INVALID_SCOPE","回收或揭示计划不得早于埋设或跨支线")
    subject_id = data.get("subject_id")
    if subject_id:
        # The schema allows stable author-provided IDs as well as links to
        # setting items. If it resolves to a setting item, ownership is strict.
        if not isinstance(subject_id, str):
            raise AppError(422,"LEDGER_INVALID_SCOPE","台账主体标识无效")
        setting = session.get(SettingItem,subject_id)
        if setting is not None and setting.project_id!=project_id:
            raise AppError(422,"LEDGER_INVALID_SCOPE","台账主体不属于项目")


def _record(session, kind, row, node_id, source, *, data=None, evidence_range=None, validation_scope=None):
    payload = dict(data or _snapshot(row))
    _validate_scope(session,row.project_id,validation_scope or node_id,payload)
    if source == "author" and node_id is None:
        payload["_scope_explicit"] = True
    node = session.get(Node,node_id) if node_id else None
    content = node.content or "" if node is not None else ""
    evidence=payload.get("evidence") or ""
    start=content.find(evidence) if evidence else -1
    if evidence_range is not None:
        lo,hi=evidence_range
        if lo is not None or hi is not None:
            if not isinstance(lo,int) or not isinstance(hi,int) or lo<0 or hi<lo or content[lo:hi]!=evidence:
                raise AppError(422,"LEDGER_INVALID_EVIDENCE","证据区间与确认正文不一致")
            start=lo
    session.flush()
    # ORM defaults (including row ID) are assigned on the first flush.
    if data is None:
        payload = {**_snapshot(row), **({"_scope_explicit":True} if source=="author" and node_id is None else {})}
    change=LedgerStateChange(project_id=row.project_id,kind=kind,entry_id=row.id,scope_node=node_id,
        source=source,snapshot_json=json.dumps(payload,ensure_ascii=False),
        generation=node.content_generation if node and source!="author" else None,
        content_hash=hashlib.sha256(content.encode()).hexdigest() if node and source!="author" else None,
        evidence_start=start if start>=0 else None,evidence_end=start+len(evidence) if start>=0 else None)
    session.add(change)
    session.flush()
    return change


def invalidate_node_state(session,project_id,node_id):
    """Expire only confirmed/model-derived versions of the replaced manuscript."""
    session.execute(update(LedgerStateChange).where(LedgerStateChange.project_id==project_id,
        LedgerStateChange.scope_node==node_id,LedgerStateChange.source!="author").values(invalidated=1))
    # A downstream inferred statement without its own verified quote may depend
    # on the changed ancestor. Keep its original row and mark only that
    # uncertain candidate as pending review, not all confirmed later facts.
    nodes=list(session.scalars(select(Node).where(Node.project_id==project_id)))
    children={}
    for node in nodes: children.setdefault(node.parent_id,[]).append(node.id)
    descendants=set(); frontier=list(children.get(node_id,[]))
    while frontier:
        child=frontier.pop()
        if child not in descendants:
            descendants.add(child); frontier.extend(children.get(child,[]))
    if descendants:
        changes=session.scalars(select(LedgerStateChange).where(
            LedgerStateChange.project_id==project_id,LedgerStateChange.kind=="fact",
            LedgerStateChange.scope_node.in_(descendants),LedgerStateChange.source!="author",
            LedgerStateChange.invalidated==0,LedgerStateChange.quarantine_reason.is_(None),
            LedgerStateChange.evidence_start.is_(None))).all()
        for change in changes:
            if json.loads(change.snapshot_json).get("confidence")=="inferred":
                change.quarantine_reason="ancestor_changed_unverified_inference"
    session.flush()


@dataclass(frozen=True)
class ResolvedVersion:
    """State replay's explicit temporal source, separate from model row fields."""
    rank: tuple[int, int]
    scope: str | None
    source: str
    data: dict[str, Any]

    def with_period_correction(self, correction: "ResolvedVersion") -> "ResolvedVersion":
        if correction.rank[1] <= self.rank[1]:
            return self
        data = {**self.data, "valid_from_node": correction.data["valid_from_node"],
                "_resolved_period_source": correction.source}
        if correction.data.get("_period_corrects_cutoff"):
            data["valid_to_node"] = correction.data["valid_to_node"]
        return ResolvedVersion(self.rank, self.scope, self.source, data)


def _active_interval(version: ResolvedVersion, indexes, current_id, phase, *, include_inactive=False):
    """One time-boundary rule for effective facts and relations (end excluded)."""
    if include_inactive:
        return True
    data = version.data
    cutoff = data.get("valid_to_node")
    if data.get("status") == "superseded" and not cutoff:
        return False
    source = data.get("_resolved_period_source",version.source)
    return not (cutoff in indexes and (phase == "after" or cutoff != current_id or source == "author"))


_UNSET = object()
_LOAD_CHUNK = 500


class LedgerInputs:
    """一次请求内可复用的台账只读快照（collect_valid 的加载阶段）。

    加载阶段只做查询与快照拷贝；按路径 / 阶段的过滤与重放在每次
    collect_valid 调用中完成。同一项目在一次请求里对多个叶子节点
    反复求有效状态时（故事线、建卡候选）复用同一份快照，避免每个
    叶子都重读全项目的节点、台账与状态变更。
    """

    __slots__ = (
        "project_id",
        "node_ids",
        "changes",
        "raw",
        "identity_nodes",
        "node_content",
        "parsed_changes",
        "change_identities",
        "semantic_cache",
        "hash_cache",
        "_referenced",
        "_clean_identities",
        "_leaf_identities",
        "_entry_ids",
    )

    def __init__(self, session: Session, project_id: str) -> None:
        self.project_id = project_id
        self.node_ids = set(
            session.scalars(select(Node.id).where(Node.project_id == project_id))
        )
        # Single ordered read; per-entry replay does not query the database.
        self.changes = list(
            session.scalars(
                select(LedgerStateChange)
                .where(LedgerStateChange.project_id == project_id)
                .order_by(LedgerStateChange.seq)
            )
        )
        raw_rows = {
            "fact": list_facts(session, project_id, include_superseded=True),
            "relation": list_relations(session, project_id, include_superseded=True),
            "event": list_events(session, project_id),
        }
        raw: dict[str, list[tuple[str, dict[str, Any], str | None, str, Any, bool]]] = {}
        for kind, rows in raw_rows.items():
            prepared: list[tuple[str, dict[str, Any], str | None, str, Any, bool]] = []
            for row in rows:
                snapshot = _snapshot(row)
                scope = (
                    snapshot.get("valid_from_node")
                    if kind != "event"
                    else snapshot.get("planted_node") or snapshot.get("recovered_node")
                )
                source = snapshot.get(
                    "source", "author" if not scope else "confirmed_text"
                )
                try:
                    identity: Any = _entry_identity(kind, row.id, snapshot)
                except (KeyError, TypeError, AttributeError):
                    identity = _UNSET
                valid_nodes = not any(
                    snapshot.get(key) and snapshot[key] not in self.node_ids
                    for key in NODE_FIELDS
                )
                prepared.append(
                    (row.id, snapshot, scope, source, identity, valid_nodes)
                )
            raw[kind] = prepared
        self.raw = raw
        self.parsed_changes: dict[int, Any] = {}
        self.change_identities: dict[int, Any] = {}
        self.semantic_cache: dict[int, str] = {}
        self.hash_cache: dict[tuple[str, int, str], bool] = {}
        self._referenced: Any = _UNSET
        self._clean_identities: Any = _UNSET
        self._leaf_identities: Any = _UNSET
        self._entry_ids: Any = _UNSET
        # 内容校验只读「有 content_hash 的变更」作用域下的节点正文列，
        # 不再为每条变更把整本书的节点实体（含正文）都实例化一遍。
        needed = {
            c.scope_node
            for c in self.changes
            if c.content_hash is not None
            and c.scope_node
            and c.scope_node in self.node_ids
            and not c.invalidated
            and not c.quarantine_reason
        }
        self.identity_nodes: dict[str, Node] = {}
        self.node_content: dict[str, tuple[Any, str]] = {}
        missing: list[str] = []
        for node_id in needed:
            # identity_map 的键是 (类, (主键,), 多态标识)。
            existing = session.identity_map.get((Node, (node_id,), None))
            if isinstance(existing, Node):
                self.identity_nodes[node_id] = existing
            else:
                missing.append(node_id)
        for start in range(0, len(missing), _LOAD_CHUNK):
            chunk = missing[start : start + _LOAD_CHUNK]
            for row in session.execute(
                select(Node.id, Node.content_generation, Node.content).where(
                    Node.id.in_(chunk)
                )
            ):
                self.node_content[row.id] = (row.content_generation, row.content or "")

    def entry_ids_by_kind(self) -> dict[str, set[str]]:
        """所有可能被 collect_valid 返回的行 id（按类型）；用于跳过必然重复的叶子重放。"""
        cached = self._entry_ids
        if cached is not _UNSET:
            return cached
        ids: dict[str, set[str]] = {"fact": set(), "relation": set(), "event": set()}
        for kind, rows in self.raw.items():
            if kind in ids:
                ids[kind].update(row[0] for row in rows)
        for change in self.changes:
            if change.kind in ids:
                ids[change.kind].add(change.entry_id)
        self._entry_ids = ids
        return ids

    def clean_leaf_identities(self) -> set | None:
        """干净叶子可能新追加条目的身份集合（来源节点全空的那些条目）。

        干净叶子（自身不被任何台账数据引用、父节点在当前路径上）在
        逐条过滤后只剩「来源字段为空」的条目可能被追加；把重放限制在
        这些身份桶上，结果与完整重放逐条一致。返回 None 表示数据有
        异常（快照无法解析或身份字段缺失），调用方应退回完整重放。
        """
        cached = self._clean_identities
        if cached is not _UNSET:
            return cached
        try:
            identities: set = set()
            for index, change in enumerate(self.changes):
                if change.invalidated or change.quarantine_reason:
                    continue
                if change.kind not in MODELS:
                    continue
                snapshot = self.parsed_change(index, change)
                if not isinstance(snapshot, dict):
                    self._clean_identities = None
                    return None
                if (
                    snapshot.get("project_id") != self.project_id
                    or snapshot.get("id") != change.entry_id
                ):
                    continue
                identity = _entry_identity(change.kind, change.entry_id, snapshot)
                self.change_identities[index] = identity
                anchor = (
                    snapshot.get("planted_node")
                    if change.kind == "event"
                    else snapshot.get("valid_from_node")
                )
                if anchor is None or anchor == "":
                    identities.add(identity)
            for kind, rows in self.raw.items():
                for entry_id, snapshot, scope, source, identity, _valid in rows:
                    if kind == "event":
                        anchor = snapshot.get("planted_node")
                    else:
                        anchor = snapshot.get("valid_from_node")
                        if kind == "fact" and not scope and source != "author":
                            continue
                    if anchor:
                        continue
                    identities.add(identity if identity is not _UNSET else _entry_identity(kind, entry_id, snapshot))
            self._clean_identities = identities
            return identities
        except (KeyError, TypeError, ValueError, AttributeError):
            self._clean_identities = None
            return None

    def leaf_identity_buckets(
        self, active_path_ids
    ) -> tuple[set, dict[int, set]] | None:
        """干净叶子逐层重放的身份过滤表：(always, by_depth)。

        - always：来源字段全空（孤儿）条目的身份，所有干净叶子都可能追加；
        - by_depth[d]：存在「作用域 / 起始 / 截止 / 回收节点」落在当前路径
          深度 d 上的条目的身份。

        分支点序号为 i 的干净叶子（父节点在路径深度 i-1，前缀为深度
        0..i-1 的节点）只需重放 always 与 ⋃_{d ≥ i} by_depth[d]：深度
          小于 i 的条目在每个这样的叶子上可见性与当前路径末端一致，
          不会产生当前路径结果之外的新条目。返回 None 表示数据异常，
        调用方应退回逐叶子完整重放。
        """
        cached = self._leaf_identities
        if cached is not _UNSET:
            return cached
        always = self.clean_leaf_identities()
        if always is None:
            self._leaf_identities = None
            return None
        depth = {node_id: index for index, node_id in enumerate(active_path_ids)}
        by_depth: dict[int, set] = {}

        def note(identity, d: int) -> None:
            if d >= 0:
                by_depth.setdefault(d, set()).add(identity)

        try:
            for index, change in enumerate(self.changes):
                if change.invalidated or change.quarantine_reason:
                    continue
                if change.kind not in MODELS:
                    continue
                snapshot = self.parsed_change(index, change)
                if not isinstance(snapshot, dict):
                    self._leaf_identities = None
                    return None
                if (
                    snapshot.get("project_id") != self.project_id
                    or snapshot.get("id") != change.entry_id
                ):
                    continue
                scope_depth = -1
                if change.scope_node:
                    found = depth.get(change.scope_node)
                    if found is None:
                        continue
                    scope_depth = found
                anchor_depth = -1
                if change.kind == "event":
                    planted = snapshot.get("planted_node")
                    if planted:
                        found = depth.get(planted)
                        if found is None:
                            continue
                        anchor_depth = found
                    recovered = snapshot.get("recovered_node")
                    if recovered:
                        found = depth.get(recovered)
                        if found is not None:
                            anchor_depth = max(anchor_depth, found)
                else:
                    origin = snapshot.get("valid_from_node")
                    if origin:
                        found = depth.get(origin)
                        if found is None:
                            continue
                        anchor_depth = found
                identity = _entry_identity(change.kind, change.entry_id, snapshot)
                self.change_identities[index] = identity
                note(identity, max(scope_depth, anchor_depth))
                if change.kind != "event":
                    cutoff = snapshot.get("valid_to_node")
                    if cutoff:
                        found = depth.get(cutoff)
                        if found is not None:
                            note(identity, found)
            for kind, rows in self.raw.items():
                for entry_id, snapshot, scope, source, identity, _valid in rows:
                    if kind == "fact" and not scope and source != "author":
                        continue
                    scope_depth = -1
                    if scope:
                        found = depth.get(scope)
                        if found is None:
                            continue
                        scope_depth = found
                    anchor_depth = -1
                    if kind == "event":
                        planted = snapshot.get("planted_node")
                        if planted:
                            found = depth.get(planted)
                            if found is None:
                                continue
                            anchor_depth = found
                        recovered = snapshot.get("recovered_node")
                        if recovered:
                            found = depth.get(recovered)
                            if found is not None:
                                anchor_depth = max(anchor_depth, found)
                    if identity is _UNSET:
                        identity = _entry_identity(kind, entry_id, snapshot)
                    note(identity, max(scope_depth, anchor_depth))
                    if kind != "event":
                        cutoff = snapshot.get("valid_to_node")
                        if cutoff:
                            found = depth.get(cutoff)
                            if found is not None:
                                note(identity, found)
            self._leaf_identities = (always, by_depth)
            return self._leaf_identities
        except (KeyError, TypeError, ValueError, AttributeError):
            self._leaf_identities = None
            return None

    def parsed_change(self, index: int, change: Any) -> Any:
        cached = self.parsed_changes.get(index, _UNSET)
        if cached is _UNSET:
            cached = json.loads(change.snapshot_json)
            self.parsed_changes[index] = cached
        return cached

    def referenced_node_ids(self) -> set[str] | None:
        """台账数据里引用过的节点 id（作用域、起止、埋设 / 回收 / 揭示）。

        返回 None 表示有变更快照无法解析：调用方应退回逐叶子求值。
        只被台账数据「点名」的叶子才可能有独立结果；同名父节点下的
        干净叶子共享祖先前缀，结果完全一致，可以在一次请求内复用。
        """
        cached = self._referenced
        if cached is not _UNSET:
            return cached
        referenced: set[str] = set()
        for index, change in enumerate(self.changes):
            if change.scope_node:
                referenced.add(change.scope_node)
            try:
                snapshot = self.parsed_change(index, change)
            except (TypeError, ValueError):
                self._referenced = None
                return None
            if isinstance(snapshot, dict):
                for key in NODE_FIELDS:
                    value = snapshot.get(key)
                    if isinstance(value, str) and value:
                        referenced.add(value)
        for rows in self.raw.values():
            for _entry_id, snapshot, scope, _source, _identity, _valid in rows:
                if scope:
                    referenced.add(scope)
                for key in NODE_FIELDS:
                    value = snapshot.get(key)
                    if isinstance(value, str) and value:
                        referenced.add(value)
        self._referenced = referenced
        return referenced

    def content_matches(self, change: Any) -> bool:
        node = self.identity_nodes.get(change.scope_node)
        if node is not None:
            generation = node.content_generation
            content = node.content or ""
        else:
            found = self.node_content.get(change.scope_node)
            if found is None:
                return False
            generation, content = found
        if generation != change.generation:
            return False
        key = (change.scope_node, generation, change.content_hash)
        cached = self.hash_cache.get(key)
        if cached is None:
            cached = (
                hashlib.sha256(content.encode()).hexdigest() == change.content_hash
            )
            self.hash_cache[key] = cached
        return cached


class LeafScopeIndex:
    """干净叶子的祖先索引视图：当前路径深度 0..prefix-1 的节点加叶子自身。

    与 `path_index([根, ..., 父, 叶子])` 的查询结果一致（get / in），但不需
    要为每个叶子重建一条长链对象，把「叶子数 × 路径长度」的构造开销降为
    O(1)。前提：叶子不在当前路径上（干净叶子的定义）。
    """

    __slots__ = ("_active", "_prefix", "_leaf_id", "_leaf_depth")

    def __init__(
        self,
        active_depth: dict[str, int],
        prefix: int,
        leaf_id: str,
        leaf_depth: int,
    ) -> None:
        self._active = active_depth
        self._prefix = prefix
        self._leaf_id = leaf_id
        self._leaf_depth = leaf_depth

    def get(self, node_id, default=None):
        if node_id == self._leaf_id:
            return self._leaf_depth
        depth = self._active.get(node_id)
        if depth is not None and depth < self._prefix:
            return depth
        return default

    def __contains__(self, node_id) -> bool:
        return self.get(node_id) is not None


def ledger_inputs(session: Session, project_id: str) -> LedgerInputs:
    """构造可复用的台账只读快照（供同一次请求内多次 collect_valid 共享）。"""
    return LedgerInputs(session, project_id)


def collect_valid(session, project_id, path, current_node_id, *, include_off_path=False,
                  phase="after", include_recovered=False, include_inactive=False,
                  inputs: LedgerInputs | None = None, scope_resolved: bool = False,
                  row_filter=None, identity_filter=None, scope_index=None):
    if phase not in {"before","after"}:
        raise ValueError("invalid ledger phase")
    if scope_index is not None:
        # 调用方直接给出祖先前缀索引视图（干净叶子），跳过路径与索引构造。
        indexes = scope_index
        current_id = current_node_id
    else:
        if scope_resolved:
            # 调用方（故事线 / 建卡候选的叶子循环）已按同一棵树核对过祖先链。
            path = list(path)
        else:
            path = _scope_path(session,project_id,path,current_node_id)
        indexes = path_index(path)
        current_id = path[-1].id if path else None
    prepared = (
        inputs
        if inputs is not None and inputs.project_id == project_id
        else LedgerInputs(session, project_id)
    )
    node_ids = prepared.node_ids
    changes = prepared.changes
    # value 同时持有 dict 引用：既避免同一 dict 重复序列化，也保证缓存键
    # （id(data)）在本次调用内不会被回收复用。
    order_cache: dict[int, tuple[dict, str]] = {}
    controlled={(c.kind,c.entry_id) for c in changes}
    by_entry={}
    period_corrections={}
    def allowed(scope,source):
        return scope is None or (scope in indexes and not (phase=="before" and scope==current_id and source!="author"))
    for c_index, c in enumerate(changes):
        if c.invalidated or c.quarantine_reason or not allowed(c.scope_node,c.source):
            continue
        if identity_filter is not None:
            known = prepared.change_identities.get(c_index)
            if known is not None:
                if known not in identity_filter:
                    continue
            elif c.kind == "event" and c.entry_id not in identity_filter:
                continue
        if c.scope_node and c.scope_node not in node_ids:
            continue
        if c.content_hash is not None:
            if c.scope_node is None or not prepared.content_matches(c):
                continue
        base = prepared.parsed_change(c_index, c)
        if base.get("project_id")!=project_id or base.get("id")!=c.entry_id or c.kind not in MODELS:
            continue
        if identity_filter is not None and c.kind != "event" and prepared.change_identities.get(c_index) is None:
            try:
                tentative = _entry_identity(c.kind, c.entry_id, base)
            except (KeyError, TypeError, AttributeError):
                tentative = None
            if tentative is not None and tentative not in identity_filter:
                continue
        data={**base}
        data.update(_resolved_scope=c.scope_node,_resolved_source=c.source,_resolved_generation=c.generation,
            _resolved_hash=c.content_hash,_resolved_seq=c.seq,_resolved_evidence_start=c.evidence_start,
            _resolved_evidence_end=c.evidence_end)
        cached_order = prepared.semantic_cache.get(id(base))
        if cached_order is None:
            cached_order = _semantic_json(base)
            prepared.semantic_cache[id(base)] = cached_order
        order_cache[id(data)] = (data, cached_order)
        key=(c.kind,c.entry_id)
        rank=(indexes.get(c.scope_node,-1),c.seq)
        version = ResolvedVersion(rank,c.scope_node,c.source,data)
        if c.source == "author" and data.get("_period_correction"):
            old = period_corrections.get(key)
            if old is None or c.seq > old.rank[1]:
                period_corrections[key] = version
        if key not in by_entry or rank>by_entry[key].rank:
            by_entry[key]=version
    # Unversioned objects may still be introduced by test/import adapters; strict
    # scope checks apply equally. Existing databases are mapped by migration.
    for kind, rows in prepared.raw.items():
        for entry_id, snapshot, scope, source, identity, valid_nodes in rows:
            if identity_filter is not None and identity is not _UNSET and identity not in identity_filter:
                continue
            if (kind,entry_id) in controlled:
                continue
            if not allowed(scope,source):
                continue
            if not scope and kind=="fact" and source!="author":
                continue
            if not valid_nodes:
                continue
            data={**snapshot,"_resolved_scope":scope,"_resolved_source":source}
            cached_order = prepared.semantic_cache.get(id(snapshot))
            if cached_order is None:
                cached_order = _semantic_json(snapshot)
                prepared.semantic_cache[id(snapshot)] = cached_order
            order_cache[id(data)] = (data, cached_order)
            by_entry[(kind,entry_id)]=ResolvedVersion((indexes.get(scope,-1),0),scope,source,data)
    buckets={"fact":{},"relation":{},"event":{}}
    raw_candidates={}
    for (kind,entry_id),version in by_entry.items():
        correction = period_corrections.get((kind,entry_id))
        if correction:
            version = version.with_period_correction(correction)
        rank,data,source=version.rank,version.data,version.source
        if kind=="event":
            if data.get("planted_node") and data["planted_node"] not in indexes:
                continue
            # A known same-project recovery on another branch can reconstruct
            # the pre-payoff state. Missing/unverified recovery provenance is
            # not proof of an open event and must never restore reveal authority.
            recovery=data.get("recovered_node")
            if data.get("state")=="recovered" and recovery in node_ids and recovery not in indexes:
                data={**data,"state":"planted","recovered_node":None}
            if data.get("state")=="recovered" and not include_recovered:
                continue
            identity=entry_id
            if identity_filter is not None and identity not in identity_filter:
                continue
        else:
            origin=data.get("valid_from_node")
            cutoff=data.get("valid_to_node")
            if origin and origin not in indexes:
                continue
            identity=_entry_identity(kind,entry_id,data)
            if include_inactive:
                identity=entry_id
            if identity_filter is not None and identity not in identity_filter:
                continue
        if rank[1]==0 and kind!="event" and not include_inactive:
            raw_candidates.setdefault((kind,identity,rank),[]).append(data)
        old=buckets[kind].get(identity)
        # Same-depth authors beat inferred assertions; explicit later confirmed
        # changes still supersede an earlier author-defined story state.
        r=(rank[0],rank[1])
        if old and kind=="fact" and data.get("confidence")=="inferred" and old[1].get("confidence")=="fact":
            continue
        if old is None or r>old[0] or (kind=="fact" and old[1].get("confidence")=="inferred" and data.get("confidence")=="fact"):
            buckets[kind][identity]=(r,data)
    def usable(kind,data):
        for key in _NODE_FIELD_TUPLE:
            value = data.get(key)
            if value and value not in node_ids:
                return False
        if kind=="event" or include_inactive:
            return True
        cutoff = data.get("valid_to_node")
        if data.get("status") == "superseded" and not cutoff:
            return False
        source = data.get("_resolved_period_source", data.get("_resolved_source", "legacy"))
        return not (cutoff in indexes and (phase=="after" or cutoff != current_id or source == "author"))
    def semantic_order(data):
        # UUIDs and second-precision insertion timestamps are not story order.
        cached = order_cache.get(id(data))
        if cached is not None:
            return cached[1]
        rendered = _semantic_json(data)
        order_cache[id(data)] = (data, rendered)
        return rendered
    def assertion_value(kind,data):
        if kind=="fact": return data.get("value"),data.get("confidence")
        return (data.get("surface"),data.get("true_relation"),data.get("facade"),
                json.dumps(_json_dict(data.get("known_by_json")),sort_keys=True))
    result=[]
    for kind,bucket in buckets.items():
        versioned,unversioned=[],[]
        for identity,(rank,data) in bucket.items():
            if rank[1]==0 and kind!="event" and not include_inactive:
                # Old adapters can supply multiple records at the same chapter
                # without a persisted within-chapter sequence. At the winning
                # depth only, select a clearly live interval over an expired
                # peer. If two live peers conflict, no order is knowable, so
                # withhold rather than guess from random primary keys.
                candidates=[c for c in raw_candidates.get((kind,identity,rank),[])
                            if usable(kind,c) and (kind!="fact" or c.get("confidence")==data.get("confidence"))]
                if not candidates or len({assertion_value(kind,c) for c in candidates})!=1:
                    continue
                data=min(candidates,key=semantic_order)
            if usable(kind,data):
                row=(rank,data)
                (versioned if rank[1] else unversioned).append(row)
        unversioned.sort(key=lambda item:(item[0][0],semantic_order(item[1])))
        rows = versioned + unversioned
        if row_filter is not None:
            # 调用方只关心一部分条目时（如故事线的叶子分支），先过滤再
            # 实例化行对象：结果与「实例化后再筛」逐条一致，但省掉大量
            # 注定被丢弃的 ORM 构造。
            rows = [(rank, data) for rank, data in rows if row_filter(kind, data)]
        result.append([_snapshot_row(kind,data) for _,data in rows])
    return tuple(result)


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
    _serialize_state_writes(session)
    subject_type = _text(payload.get("subject_type"), 20) or "character"
    if subject_type not in FACT_SUBJECT_TYPES:
        subject_type = "character"
    subject_name = _text(payload.get("subject_name"), 100)
    predicate = _text(payload.get("predicate"), 100)
    value = _text(payload.get("value"), 1000)
    if not subject_name or not predicate or not value:
        raise AppError(422, "LEDGER_INVALID_ENTRY", "事实条目缺少主体、谓词或值")

    # The public extraction schema has no multi_value flag. A character
    # acquiring another object does not implicitly relinquish the first one.
    multi_value = bool(payload.get("multi_value", subject_type == "character" and
                                    predicate.casefold() in {"owns", "possessions", "持有", "拥有"}))
    confidence = _text(payload.get("confidence"), 20) or "fact"
    if confidence not in CONFIDENCE_LEVELS:
        confidence = "inferred"
    node_id = node.id if node is not None else None
    if "valid_from_node" in payload and payload["valid_from_node"] != node_id:
        raise AppError(422,"LEDGER_INVALID_SCOPE","生效节点与写入章节不一致")
    _validate_scope(session,project.id,node_id,{**payload,"valid_from_node":node_id})
    if node_id is None and source!="author":
        raise AppError(422,"LEDGER_INVALID_SCOPE","非作者来源必须有确认章节")
    lo,hi=payload.get("evidence_start"),payload.get("evidence_end")
    if lo is not None or hi is not None:
        content=node.content or "" if node is not None else ""
        if not isinstance(lo,int) or not isinstance(hi,int) or lo<0 or hi<lo or content[lo:hi]!=_text(payload.get("evidence"),1000):
            raise AppError(422,"LEDGER_INVALID_EVIDENCE","证据区间与确认正文不一致")
    # 12.15：Session 以 autoflush=False 创建，select 看不到同事务内刚 add 未落库的
    # 行，若模型一次输出同谓词两条，第二条就查不到第一条 → supersede 失效，
    # 会出现同一人物两个矛盾取值同时 active。这里显式 flush，保证写入可见。
    session.flush()
    if node is not None:
        from app.path_service import compute_path_to_node
        scoped_facts, _, _ = collect_valid(session,project.id,compute_path_to_node(session,project,node),node.id)
    else:
        scoped_facts,_,_=collect_valid(session,project.id,[],None)
    existing=next((row for row in scoped_facts if row.subject_type==subject_type and
        (row.subject_id or row.subject_name)==(_text(payload.get("subject_id"),100) or subject_name) and
        row.predicate==predicate and (not multi_value or row.value==value)),None)
    if existing is not None:
        if confidence == "inferred" and existing.confidence == "fact":
            return existing, False, False
        # An explicit confirmation is stronger evidence even if the words
        # match. Reusing a manuscript-bound row would lose it on revision.
        stronger = (source == "author" and existing.source != "author"
                    or confidence == "fact" and existing.confidence == "inferred")
        if existing.value == value and existing.valid_from_node == node_id and not stronger:
            return existing, False, False
        if existing.value != value or existing.valid_from_node == node_id:
            # Original table remains a historical mirror for older views.
            original=session.get(NarrativeFact,existing.id)
            if original is not None:
                if not session.scalar(select(LedgerStateChange.seq).where(LedgerStateChange.kind=="fact",LedgerStateChange.entry_id==original.id).limit(1)):
                    _record(session,"fact",original,original.valid_from_node,original.source)
                _supersede(original,node_id)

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
    fact.valid_to_node=payload.get("valid_to_node")
    fact._multi_value=multi_value
    session.add(fact)
    _record(session,"fact",fact,node_id,source,evidence_range=(payload.get("evidence_start"),payload.get("evidence_end")))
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
    _serialize_state_writes(session)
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
    if "valid_from_node" in payload and payload["valid_from_node"] != node_id:
        raise AppError(422,"LEDGER_INVALID_SCOPE","生效节点与写入章节不一致")
    _validate_scope(session,project.id,node_id,{**payload,"valid_from_node":node_id})
    if node_id is None and source!="author":
        raise AppError(422,"LEDGER_INVALID_SCOPE","非作者来源必须有确认章节")
    lo,hi=payload.get("evidence_start"),payload.get("evidence_end")
    if lo is not None or hi is not None:
        content=node.content or "" if node is not None else ""
        if not isinstance(lo,int) or not isinstance(hi,int) or lo<0 or hi<lo or content[lo:hi]!=_text(payload.get("evidence"),1000):
            raise AppError(422,"LEDGER_INVALID_EVIDENCE","证据区间与确认正文不一致")

    # 12.15：同 write_fact，autoflush=False 下必须先 flush 才能查到同事务内
    # 刚写入的关系，否则同两人重复写入会累积多条 active。
    session.flush()
    if node is not None:
        from app.path_service import compute_path_to_node
        _, scoped_relations, _ = collect_valid(session,project.id,compute_path_to_node(session,project,node),node.id)
        existing = next((row for row in scoped_relations if {row.a_name,row.b_name}=={a_name,b_name}),None)
    else:
        _,scoped_relations,_=collect_valid(session,project.id,[],None)
        existing=next((row for row in scoped_relations if {row.a_name,row.b_name}=={a_name,b_name}),None)
    if existing is not None:
        same = (
            existing.a_name == a_name
            and existing.b_name == b_name
            and (existing.surface or None) == surface
            and (existing.true_relation or None) == true_relation
            and existing.facade == facade
            and _json_dict(existing.known_by_json) == known_by
        )
        reaffirmed = source == "author" and existing._resolved_source != "author"
        if same and existing.valid_from_node==node_id and not reaffirmed:
            return existing, False, False
        if not same or existing.valid_from_node==node_id:
            original=session.get(CharacterRelation,existing.id)
            if original is not None:
                if not session.scalar(select(LedgerStateChange.seq).where(LedgerStateChange.kind=="relation",LedgerStateChange.entry_id==original.id).limit(1)):
                    _record(session,"relation",original,original.valid_from_node,"confirmed_text")
                _supersede(original,node_id)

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
    relation.valid_to_node=payload.get("valid_to_node")
    session.add(relation)
    _record(session,"relation",relation,node_id,source,evidence_range=(payload.get("evidence_start"),payload.get("evidence_end")))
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
    _serialize_state_writes(session)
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
    _validate_scope(session,project.id,node_id,payload)
    if node_id is None and source!="author":
        raise AppError(422,"LEDGER_INVALID_SCOPE","非作者来源必须有确认章节")
    lo,hi=payload.get("evidence_start"),payload.get("evidence_end")
    if lo is not None or hi is not None:
        content=node.content or "" if node is not None else ""
        if not isinstance(lo,int) or not isinstance(hi,int) or lo<0 or hi<lo or content[lo:hi]!=_text(payload.get("evidence"),1000):
            raise AppError(422,"LEDGER_INVALID_EVIDENCE","证据区间与确认正文不一致")
    keywords = _json_list(payload.get("keywords"))
    related = _json_list(payload.get("related"))
    evidence = _text(payload.get("evidence"), 1000) or None
    planned_reveal = _text(payload.get("planned_reveal_node"), 100) or None

    session.flush()
    _,_,events=collect_valid(session,project.id,[],node_id,include_recovered=True)
    requested_id=payload.get("id") or payload.get("event_id")
    matches=[e for e in events if (e.id==requested_id if requested_id else e.kind==kind and e.description==description)]
    if requested_id and not matches:
        raise AppError(422,"LEDGER_INVALID_SCOPE","伏笔不在当前支线")
    # Author creating a distinct entry is intentional. For model updates,
    # stable ID wins; otherwise a shared description alone is not an identity.
    # Exact independent metadata can disambiguate, but a shared or partial
    # keyword overlap cannot. An unresolved model event becomes a skipped
    # partial extraction, not an invented third event or arbitrary overwrite.
    if not requested_id and source!="author" and len(matches)>1:
        if keywords or related:
            matches=[event for event in matches
                     if (not keywords or set(keywords)==set(_json_list(event.keywords_json)))
                     and (not related or set(related)==set(_json_list(event.related_json)))]
        if len(matches)!=1:
            raise AppError(422,"LEDGER_EVENT_AMBIGUOUS","同描述存在多个叙事事件，请核对独立身份后再同步")
    existing=matches[0] if len(matches)==1 and (requested_id or source!="author") else None
    if existing is not None:
        data=_snapshot(existing)
        if keywords: data["keywords_json"]=dump_json(keywords)
        if related: data["related_json"]=dump_json(related)
        if evidence: data["evidence"]=evidence
        if planned_reveal: data["planned_reveal_node"]=planned_reveal
        if EVENT_STATE_RANK[state]>EVENT_STATE_RANK[data["state"]]:
            data["state"]=state
            if state=="planted": data["planted_node"]=node_id
            if state=="recovered": data["recovered_node"]=node_id
        if data!=_snapshot(existing):
            _record(session,"event",existing,node_id,source,data=data,evidence_range=(payload.get("evidence_start"),payload.get("evidence_end")))
        return _snapshot_row("event",data),False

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
    _record(session,"event",event,node_id,source,evidence_range=(payload.get("evidence_start"),payload.get("evidence_end")))
    return event, True


def _entries(parsed: dict[str, Any], key: str) -> list[Any]:
    value = parsed.get(key)
    return value if isinstance(value, list) else []


def validate_extraction_scope(session, project, node, parsed, *, source="confirmed_text"):
    """Structural ownership violations are never partially accepted.

    Run before evidence/patch filters, which may remove the very invalid item.
    Model-derived facts/relations originate at the current confirmed node: a
    supplied different start isn't merely ignored, even if it is an ancestor.
    """
    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回台账 JSON", True)
    node_id = node.id if node is not None else None
    if node is not None and node.project_id != project.id:
        raise AppError(422, "LEDGER_INVALID_SCOPE", "目标章节不属于项目")
    if node_id is None and source != "author":
        raise AppError(422, "LEDGER_INVALID_SCOPE", "非作者来源必须有确认章节")
    explicit_events = []
    for kind in ("facts", "relations", "events"):
        for payload in _entries(parsed, kind):
            if not isinstance(payload, dict):
                # Schema/semantic partial extraction remains possible.
                continue
            _validate_scope(session, project.id, node_id, payload)
            if kind in {"facts", "relations"} and "valid_from_node" in payload and payload["valid_from_node"] != node_id:
                raise AppError(422, "LEDGER_INVALID_SCOPE", "抽取生效章须为确认章节")
            if kind == "events" and (event_id := payload.get("id") or payload.get("event_id")):
                explicit_events.append(event_id)
    if explicit_events:
        _, _, events = collect_valid(session, project.id, [], node_id, include_recovered=True)
        valid_ids = {event.id for event in events}
        if any(event_id not in valid_ids for event_id in explicit_events):
            raise AppError(422, "LEDGER_INVALID_SCOPE", "伏笔不在当前支线")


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

    validate_extraction_scope(session, project, node, parsed, source=source)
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
        except AppError as error:
            if error.code == "LEDGER_INVALID_SCOPE":
                raise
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
        except AppError as error:
            if error.code == "LEDGER_INVALID_SCOPE":
                raise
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
        except AppError as error:
            if error.code == "LEDGER_INVALID_SCOPE":
                raise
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


def mark_due_events_deferred(session,project_id,node_id):
    _,_,events=collect_valid(session,project_id,[],node_id)
    count=0
    for event in events:
        if event.planned_reveal_node==node_id:
            changed=resolve_entry(session,project_id,"event",event.id,"defer",node_id=node_id,reason="本章评估未回收",source="confirmed_text")
            count+=int(changed.review_count!=event.review_count)
    return count


def create_entry(
    session: Session,
    project: Project,
    kind: str,
    data: dict[str, Any],
    node: Node | None = None,
) -> Any:
    """作者手动新增一条台账；等同于作者确认的写入源。"""
    if kind in {"fact","relation"} and "valid_from_node" in data:
        # Check both endpoints against the author's operation branch before
        # switching the write scope to an earlier (possibly shared) ancestor.
        if node is not None and data.get("valid_to_node"):
            _validate_scope(session,project.id,node.id,{"valid_to_node":data["valid_to_node"]})
        origin=data.get("valid_from_node")
        if origin:
            if not isinstance(origin,str):
                raise AppError(422,"LEDGER_INVALID_SCOPE","生效节点标识无效")
            target=session.get(Node,origin)
            if target is None or target.project_id!=project.id:
                raise AppError(422,"LEDGER_INVALID_SCOPE","生效节点不存在")
            if node is not None and (origin not in {n.id for n in _scope_path(session,project.id,[],node.id)}
                    and node.id not in {n.id for n in _scope_path(session,project.id,[],origin)}):
                raise AppError(422,"LEDGER_INVALID_SCOPE","生效节点不在同一支线")
            node=target
        else:
            node=None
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


def _visible_entry(session,project_id,kind,entry_id,node_id):
    original=_get_entry(session,project_id,kind,entry_id)
    if node_id is None:
        data=_snapshot(original)
        if data.get("valid_from_node") or data.get("planted_node"):
            node_id=data.get("valid_from_node") or data.get("planted_node")
    rows=collect_valid(session,project_id,[],node_id,include_recovered=True,include_inactive=True)[list(MODELS).index(kind)]
    row=next((e for e in rows if e.id==entry_id),None)
    if row is None:
        # For explicit restore, retain the identity but not an off-path row.
        raise AppError(422,"LEDGER_INVALID_SCOPE","台账条目不在目标支线或已失效")
    return row,node_id


def update_entry(session,project_id,kind,entry_id,data,node_id=None,source="author"):
    _serialize_state_writes(session)
    entry,node_id=_visible_entry(session,project_id,kind,entry_id,node_id)
    result=_snapshot(entry)
    allowed={"fact":FACT_EDITABLE,"relation":RELATION_EDITABLE,"event":EVENT_EDITABLE}[kind]
    for key,value in data.items():
        key={"known_by":"known_by_json","keywords":"keywords_json","related":"related_json"}.get(key,key)
        if key not in allowed or key=="source":
            continue
        if key in {"known_by_json","keywords_json","related_json"}:
            parsed=_json_dict(value) if key=="known_by_json" else _json_list(value)
            result[key]=dump_json(parsed) if parsed else None
        elif key in NODE_FIELDS:
            result[key]=value or None
        elif key=="facade":
            result[key]=int(bool(value))
        elif key=="review_count":
            result[key]=max(0,int(value))
        elif key=="status" and value not in {"active","superseded"}:
            raise AppError(422,"LEDGER_INVALID_ENTRY","无效状态")
        elif key=="state" and value not in EVENT_STATE_RANK:
            raise AppError(422,"LEDGER_INVALID_ENTRY","无效事件状态")
        elif key in {"kind","subject_type","confidence"} and value not in {"kind":EVENT_KINDS,"subject_type":FACT_SUBJECT_TYPES,"confidence":CONFIDENCE_LEVELS}[key]:
            raise AppError(422,"LEDGER_INVALID_ENTRY","无效类别")
        else:
            result[key]=_text(value,2000) if value is not None else None
    if kind=="event" and result.get("state")!=entry.state:
        if result["state"]=="recovered":
            if not node_id: raise AppError(422,"LEDGER_INVALID_SCOPE","回收需指定章节")
            result["recovered_node"]=node_id
        elif result["state"]=="planted":
            if not node_id: raise AppError(422,"LEDGER_INVALID_SCOPE","埋设需指定章节")
            result["planted_node"]=node_id; result["recovered_node"]=None
        else: result["recovered_node"]=None
    if kind=="fact": result["source"]=source
    if result==_snapshot(entry): return entry
    result["updated_at"]=utc_now_iso()
    period_edit = source == "author" and kind in {"fact", "relation"}
    if period_edit and data.get("valid_to_node"):
        _validate_scope(session,project_id,node_id,{"valid_to_node":data["valid_to_node"]})
    # Retain a baseline before editing an unversioned row.
    original=session.get(MODELS[kind],entry_id)
    if not session.scalar(select(LedgerStateChange.seq).where(LedgerStateChange.kind==kind,LedgerStateChange.entry_id==entry_id).limit(1)):
        scope=entry.valid_from_node if kind!="event" else entry.planted_node
        _record(session,kind,original,scope,_snapshot(original).get("source","legacy"))
    scope = node_id
    validation_scope = None
    if (period_edit and entry.valid_from_node == result["valid_from_node"]
            and entry.valid_to_node != result["valid_to_node"]
            and result["status"] == entry.status == "active" and node_id):
        # A backdated end (or moving/removing a previous end) must change
        # history starting at the earliest affected chapter on *this* branch.
        # Replay that chapter's fields so a later edit never leaks backwards.
        operation_path = _scope_path(session, project_id, [], node_id)
        boundaries = {entry.valid_to_node, result["valid_to_node"]}
        first = next((n.id for n in operation_path[:-1] if n.id in boundaries), None)
        if first:
            kind_index = list(MODELS).index(kind)
            earlier = collect_valid(session, project_id, [], first, include_inactive=True)[kind_index]
            previous = next((row for row in earlier if row.id == entry_id), None)
            if previous is not None:
                correction = {**_snapshot(previous), "valid_to_node": result["valid_to_node"],
                              "_period_correction": True, "_period_corrects_cutoff": True,
                              "updated_at": result["updated_at"]}
                if kind == "fact":
                    correction["source"] = source
                _record(session, kind, entry, first, source, data=correction)
    if period_edit and "valid_from_node" in data:
        old_start, new_start = entry.valid_from_node, result["valid_from_node"]
        if old_start != new_start:
            def related(left,right):
                return not left or not right or left in {n.id for n in _scope_path(session,project_id,[],right)} or right in {n.id for n in _scope_path(session,project_id,[],left)}
            if not related(old_start,new_start) or not related(node_id,new_start):
                raise AppError(422,"LEDGER_INVALID_SCOPE","生效节点不在同一支线")
            if new_start:
                _scope_path(session,project_id,[],new_start)
            if not old_start or not new_start:
                scope = None
            elif old_start in {n.id for n in _scope_path(session,project_id,[],new_start)}:
                scope = old_start
            else:
                scope = new_start
            validation_scope = new_start
            original_rows=collect_valid(session,project_id,[],old_start,include_inactive=True)[list(MODELS).index(kind)]
            start_row=next((row for row in original_rows if row.id==entry_id),entry)
            correction=_snapshot(start_row)
            correction["valid_from_node"]=new_start
            if "valid_to_node" in data:
                correction["valid_to_node"]=result["valid_to_node"]
                correction["_period_corrects_cutoff"]=True
            correction["updated_at"]=result["updated_at"]
            correction["_period_correction"]=True
            if kind=="fact": correction["source"]=source
            _record(session,kind,entry,scope,source,data=correction,validation_scope=validation_scope)
            # Preserve explicit non-period edits as changes at the actual
            # operation chapter; avoid leaking a later branch's knowledge or
            # relationships into earlier chapters via the correction.
            other_changes=set(data)-{"valid_from_node","valid_to_node"}
            if other_changes:
                _record(session,kind,entry,node_id,source,data=result,
                        validation_scope=new_start if new_start else None)
        else:
            _record(session,kind,entry,scope,source,data=result)
    else:
        _record(session,kind,entry,scope,source,data=result)
    # Historical/raw views keep a mirror; authoritative readers replay changes.
    if original is not None:
        for key,value in result.items():
            if key in original.__table__.columns and key not in {"id","project_id"}: setattr(original,key,value)
    return _snapshot_row(kind,result)


def pending_scope_reviews(session, project_id):
    """Author-only inventory, not part of collect_valid or generation inputs."""
    changes=session.scalars(select(LedgerStateChange).where(
        LedgerStateChange.project_id==project_id,
        or_(LedgerStateChange.quarantine_reason.is_not(None),
            LedgerStateChange.snapshot_json.contains('"_pending_resolution"'))
    ).order_by(LedgerStateChange.seq)).all()
    pending={}
    for change in changes:
        key=(change.kind,change.entry_id)
        data=json.loads(change.snapshot_json)
        if data.get("_pending_resolution") is True:
            pending.pop(key,None)
        elif change.quarantine_reason and change.quarantine_reason.startswith("legacy_"):
            pending[key]=(change,data)
    return pending


def _can_confirm_scope(change, data):
    return (change.quarantine_reason in {"legacy_ambiguous_author_scope","legacy_unknown_origin","legacy_unverified_manuscript"}
            and (change.kind in {"fact","relation"} and data.get("status")=="active"
                 or change.kind=="event" and data.get("state")=="planned"))


def list_pending_scope_reviews(session,project_id):
    results=[]
    for (kind,entry_id),(change,data) in pending_scope_reviews(session,project_id).items():
        if kind=="fact":
            title=f'{data.get("subject_name","")}｜{data.get("predicate","")}：{data.get("value","")}'
        elif kind=="relation":
            title=f'{data.get("a_name","")}／{data.get("b_name","")}：{data.get("surface") or ""}（{data.get("true_relation") or ""}）'
        elif kind=="event": title=data.get("description","")
        else: continue
        results.append({"id":entry_id,"kind":kind,"reason":change.quarantine_reason,
                        "summary":title,"can_confirm":_can_confirm_scope(change,data)})
    return results


def confirm_pending_scope(session,project_id,kind,entry_id,*,node_id,source):
    if source!="author":
        raise AppError(422,"LEDGER_INVALID_SCOPE","必须由作者确认待核来源")
    _serialize_state_writes(session)
    original=_get_entry(session,project_id,kind,entry_id)
    found=pending_scope_reviews(session,project_id).get((kind,entry_id))
    if not found or not _can_confirm_scope(*found):
        raise AppError(422,"LEDGER_INVALID_SCOPE","条目不能直接认领，请人工核对关联章节并补录")
    change,old_data=found
    data=dict(old_data)
    if kind in {"fact","relation"}:
        data["valid_from_node"]=node_id
    if kind=="fact":
        data["source"]="author"
    data["updated_at"]=utc_now_iso()
    data["_pending_resolution"]=True
    # Explicit scope confirmation deliberately creates an author version; the
    # original quarantined version remains intact for later reconciliation.
    _record(session,kind,original,node_id,source,data=data)
    for key,value in data.items():
        if key in original.__table__.columns and key not in {"id","project_id"}:
            setattr(original,key,value)
    return _snapshot_row(kind,data)


def resolve_entry(session,project_id,kind,entry_id,action,*,node_id=None,reason=None,source="author"):
    if action in {"confirm_origin_here","confirm_origin_global"}:
        if action=="confirm_origin_here" and not node_id:
            raise AppError(422,"LEDGER_INVALID_SCOPE","请明确选择生效章节")
        return confirm_pending_scope(session,project_id,kind,entry_id,
                                     node_id=node_id if action=="confirm_origin_here" else None,source=source)
    _serialize_state_writes(session)
    entry,node_id=_visible_entry(session,project_id,kind,entry_id,node_id)
    if kind=="event":
        if action=="plant": data={"state":"planted","planted_node":node_id,"recovered_node":None}
        elif action=="recover": data={"state":"recovered","recovered_node":node_id}
        elif action in {"replan","restore"}: data={"state":"planned","recovered_node":None}
        elif action=="defer":
            reason=_text(reason,500) or None
            if entry.defer_reason==reason and entry.last_reviewed_at and session.scalar(select(LedgerStateChange.seq).where(
                LedgerStateChange.kind=="event",LedgerStateChange.entry_id==entry_id,LedgerStateChange.scope_node==node_id,
                LedgerStateChange.source==source).limit(1)):
                return entry
            data={"review_count":int(entry.review_count or 0)+1,"last_reviewed_at":utc_now_iso(),"defer_reason":reason}
        else: raise AppError(422,"LEDGER_ACTION_INVALID","无效事件操作")
    else:
        if action=="void": data={"status":"superseded","valid_to_node":node_id}
        elif action=="restore": data={"status":"active","valid_to_node":None}
        else: raise AppError(422,"LEDGER_ACTION_INVALID","无效台账操作")
    return update_entry(session,project_id,kind,entry_id,data,node_id=node_id,source=source)


def ledger_summary(
    session: Session,
    project_id: str,
    path: list[Node],
    current_node_id: str | None,
) -> dict[str, Any]:
    """给前端台账页与上下文注入共用的一份快照。"""
    facts,relations,events=collect_valid(session,project_id,path,current_node_id,include_recovered=True)
    return {"facts":facts,"relations":relations,"events":events,
        "valid_fact_ids":{row.id for row in facts},"valid_relation_ids":{row.id for row in relations}}
