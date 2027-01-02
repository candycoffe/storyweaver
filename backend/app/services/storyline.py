"""长篇故事线（方案 §3.4）：把大纲、路径、台账拼成一张只读的「写到哪儿了」。

三条约束：

1. **只读**——不新建表、不写任何东西；时间轴实体后续再建，本期不碰。
2. **不推断时间线**——每条事实/伏笔只显示它自己记录的来源节点；没有来源就
   空着。方案把「自动推断时间线造成错误确定性」列为本节主要风险。
3. **分支过滤无串线**——只用当前路径做有效集合（`ledger.collect_valid`），
   别的分支上的事实、关系、伏笔不会混进来。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from typing import Any

from app.models import Node, NodeSummary, Project
from app.services import summaries
from app.knowledge import knowledge_dict
from app.schemas import (
    StorylineCountsRead,
    StorylineEventRead,
    StorylineFactRead,
    StorylineNodeRead,
    StorylineOutlineRead,
    StorylineRead,
    StorylineRelationRead,
    load_json_value,
)
from app.path_service import (
    compute_active_path,
    compute_active_path_refs,
    compute_path_refs_to_node,
    compute_path_to_node,
    leaf_path_refs,
)
from app.errors import AppError
from app.services import ledger, outline

# 列查询只取故事线展示需要的字段（不加载整棵 Node ORM 实体）。
_PATH_COLUMNS = (
    Node.id,
    Node.title,
    Node.summary,
    Node.content,
    Node.outline_item_id,
)


def _has_unsaved_model_state(session: Session, *classes: type) -> bool:
    """会话内有未提交的增删改时回退 ORM 路径读取，保持与 identity map 一致的可见性。"""
    return any(
        isinstance(obj, classes)
        for collection in (session.dirty, session.new, session.deleted)
        for obj in collection
    )


def _path_column_rows(session: Session, ids: list[str]) -> list[Any]:
    rows: dict[str, Any] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for row in session.execute(select(*_PATH_COLUMNS).where(Node.id.in_(chunk))):
            rows[row.id] = row
    return [rows[node_id] for node_id in ids if node_id in rows]


def _on_path(source_node: str | None, indexes: dict[str, int]) -> bool:
    """来源节点是否在当前路径上。没有来源（项目级）算在上。

    只用于「默认视图要不要显示」，不改有效性判断——
    `ledger.valid_at_node` 故意让跨分支的旧事实继续有效。
    """
    if not source_node:
        return True
    return source_node in indexes


def _index_map(path_nodes) -> dict[str, int]:
    """节点 id → 路径序号（1 起）。用于把台账里的来源节点翻成「第几章」。"""
    return {node.id: index for index, node in enumerate(path_nodes, start=1)}


def build_storyline(session: Session, project: Project, node_id: str | None = None) -> StorylineRead:
    """装配故事线视图。全部只读。"""
    explicit_target=node_id is not None
    target = None
    if explicit_target:
        target=session.get(Node,node_id)
        if target is None or target.project_id!=project.id:
            raise AppError(404,"NODE_NOT_FOUND","节点不存在")
    if _has_unsaved_model_state(session, Node):
        if explicit_target:
            path_nodes=compute_path_to_node(session,project,target)
        else:
            path_nodes = compute_active_path(session, project.id)
    else:
        refs = (
            compute_path_refs_to_node(session, project, target)
            if explicit_target
            else compute_active_path_refs(session, project.id)
        )
        path_nodes = _path_column_rows(session, [ref.id for ref in refs])
    indexes = _index_map(path_nodes)
    current_id = path_nodes[-1].id if path_nodes else None

    items = outline.list_items(session, project.id)
    nodes = outline.item_nodes(session, project.id)
    counts_by_item = outline.node_counts(items, nodes if not explicit_target else [n for n in nodes if n.id in indexes])
    item_order = {item.id: index for index, item in enumerate(items, start=1)}
    item_text = {item.id: item.text for item in items}

    # C2：一次批量取每个节点的最新摘要（含 stale），避免逐节点查询。
    summary_by_node: dict[str, tuple[str, str]] = {}
    if path_nodes:
        path_node_ids = [node.id for node in path_nodes]
        if _has_unsaved_model_state(session, NodeSummary):
            rows = session.scalars(
                summaries.ordered_by_recency(
                    session,
                    select(NodeSummary).where(NodeSummary.node_id.in_(path_node_ids)),
                )
            ).all()
        else:
            rows = session.execute(
                summaries.ordered_by_recency(
                    session,
                    select(NodeSummary.node_id, NodeSummary.summary, NodeSummary.status).where(
                        NodeSummary.node_id.in_(path_node_ids)
                    ),
                )
            ).all()
        for row in rows:
            summary_by_node.setdefault(row.node_id, (row.summary, row.status))

    path_read: list[StorylineNodeRead] = []
    for index, node in enumerate(path_nodes, start=1):
        item_id = node.outline_item_id
        summary_text, summary_state = summary_by_node.get(
            node.id, (None, "none")
        )
        path_read.append(
            StorylineNodeRead(
                id=node.id,
                index=index,
                title=node.title,
                summary=node.summary,
                has_content=bool((node.content or "").strip()),
                outline_index=item_order.get(item_id) if item_id else None,
                outline_text=item_text.get(item_id) if item_id else None,
                summary_status=summary_state,
                chapter_summary=summary_text,
            )
        )

    outline_read = [
        StorylineOutlineRead(
            id=item.id,
            index=index,
            text=item.text,
            node_count=int(counts_by_item.get(item.id, 0)),
            covered=int(counts_by_item.get(item.id, 0)) > 0,
        )
        for index, item in enumerate(items, start=1)
    ]

    ledger_inputs = ledger.ledger_inputs(session, project.id)
    facts, relations, events = ledger.collect_valid(
        session, project.id, path_nodes, current_id, inputs=ledger_inputs,
        scope_resolved=True,
    )
    fact_ids={row.id for row in facts}
    relation_ids={row.id for row in relations}
    event_ids={row.id for row in events}
    # Preserve the established whole-book author browse when no target is
    # explicitly supplied. Branch snapshots are separate from current facts.
    if not explicit_target:
        # 只取结构列（id / parent_id）。旧实现为每个叶子都重读整棵树的
        # 节点实体与整本台账，候选多的长篇会退化成「叶子数 × 全书大小」。
        node_rows = session.execute(
            select(Node.id, Node.parent_id).where(Node.project_id == project.id)
        ).all()
        parent_of = {row.id: row.parent_id for row in node_rows}
        parents = {row.parent_id for row in node_rows if row.parent_id is not None}
        root_ids = [
            node_id for node_id, parent_id in parent_of.items() if parent_id is None
        ]
        leaves = sorted(
            row.id
            for row in node_rows
            if row.id not in parents and row.id not in indexes
        )
        selected_groups = (facts, relations, events)
        seen_ids = [{row.id for row in group} for group in selected_groups]
        seen_by_kind = {
            "fact": seen_ids[0],
            "relation": seen_ids[1],
            "event": seen_ids[2],
        }
        referenced = ledger_inputs.referenced_node_ids()
        clean_identities = ledger_inputs.clean_leaf_identities()
        clean_cache: dict[str | None, tuple] = {}
        active_depth = {node.id: index for index, node in enumerate(path_nodes)}

        def keep_leaf_row(kind: str, data: dict, leaf_id: str) -> bool:
            if data.get("id") in seen_by_kind[kind]:
                return False
            source = (
                data.get("valid_from_node")
                or data.get("planted_node")
                or data.get("recovered_node")
                or leaf_id
            )
            return source not in indexes

        for leaf_id in leaves:
            parent_id = parent_of.get(leaf_id)
            # 只有「父节点在当前路径上、自身不被台账引用」的叶子才符合
            # 干净叶子的前提：祖先 ⊆ 当前路径。岔路深处的叶子祖先含
            # 路径外节点，必须完整重放。
            cacheable = (
                referenced is not None
                and leaf_id not in referenced
                and len(root_ids) == 1
                and (parent_id is None or parent_id in indexes)
            )
            if cacheable and parent_id in clean_cache:
                other = clean_cache[parent_id]
            elif cacheable and clean_identities is not None and not clean_identities:
                # 干净叶子只能追加来源字段全空的条目；一条都没有时无需重放。
                other = ((), (), ())
                clean_cache[parent_id] = other
            elif cacheable:
                parent_depth = (
                    active_depth.get(parent_id) if parent_id is not None else None
                )
                branch = (parent_depth + 1) if parent_depth is not None else 0
                other = ledger.collect_valid(
                    session,
                    project.id,
                    (),
                    leaf_id,
                    inputs=ledger_inputs,
                    row_filter=lambda kind, data, _leaf=leaf_id: keep_leaf_row(
                        kind, data, _leaf
                    ),
                    identity_filter=clean_identities,
                    scope_index=ledger.LeafScopeIndex(
                        active_depth, branch, leaf_id, branch
                    ),
                )
                clean_cache[parent_id] = other
            else:
                leaf_path = leaf_path_refs(leaf_id, parent_of, root_ids)
                other = ledger.collect_valid(
                    session,
                    project.id,
                    leaf_path,
                    leaf_id,
                    inputs=ledger_inputs,
                    scope_resolved=True,
                    row_filter=lambda kind, data, _leaf=leaf_id: keep_leaf_row(
                        kind, data, _leaf
                    ),
                )
            for selected, candidates, ids in zip(
                selected_groups, other, seen_ids
            ):
                for row in candidates:
                    if row.id in ids:
                        continue
                    source_node = (
                        getattr(row, "valid_from_node", None)
                        or getattr(row, "planted_node", None)
                        or getattr(row, "recovered_node", None)
                        or leaf_id
                    )
                    if source_node in indexes:
                        continue
                    selected.append(row)
                    ids.add(row.id)


    fact_read = [
        StorylineFactRead(
            id=fact.id,
            subject_name=fact.subject_name,
            predicate=fact.predicate,
            value=fact.value,
            confidence=fact.confidence,
            valid_from_node=fact.valid_from_node,
            valid_from_index=(
                indexes.get(fact.valid_from_node) if fact.valid_from_node else None
            ),
            evidence=fact.evidence or "",
            source=fact.source,
            on_path=fact.id in fact_ids,
        )
        for fact in facts
    ]

    relation_read = [
        StorylineRelationRead(
            id=relation.id,
            a_name=relation.a_name,
            b_name=relation.b_name,
            surface=relation.surface or "",
            true_relation=relation.true_relation or "",
            facade=bool(relation.facade),
            known_by=knowledge_dict(relation.known_by_json),
            valid_from_node=relation.valid_from_node,
            valid_from_index=(
                indexes.get(relation.valid_from_node)
                if relation.valid_from_node
                else None
            ),
            on_path=relation.id in relation_ids,
        )
        for relation in relations
    ]

    current_index = len(path_nodes)
    event_read: list[StorylineEventRead] = []
    for event in events:
        planned_index = (
            indexes.get(event.planned_reveal_node)
            if event.planned_reveal_node
            else None
        )
        event_read.append(
            StorylineEventRead(
                id=event.id,
                kind=event.kind,
                state=event.state,
                description=event.description,
                keywords=[
                    str(item)
                    for item in (load_json_value(event.keywords_json) or [])
                    if str(item)
                ],
                related=[
                    str(item)
                    for item in (load_json_value(event.related_json) or [])
                    if str(item)
                ],
                planted_node=event.planted_node,
                planted_index=(
                    indexes.get(event.planted_node) if event.planted_node else None
                ),
                planned_reveal_node=event.planned_reveal_node,
                planned_reveal_index=planned_index,
                review_count=int(event.review_count or 0),
                due=bool(event.id in event_ids and planned_index is not None and planned_index <= current_index),
                on_path=event.id in event_ids,
            )
        )

    # 按角色筛选的名字来源：事实主体 + 关系两端。
    #
    # 排序而不是「首次出现顺序」：`list_facts` 按 `created_at, id` 排，而
    # `created_at` 只精确到秒——同一秒写入的几条顺序由随机 uuid 决定，
    # 不排序的话界面上的人物 chips 每次刷新都会换位置。
    #
    # 只收 `on_path` 的条目：跨分支仍有效的旧事实不算「这个分支上的角色」，
    # 否则筛选维度自己就把别的分支串进来了（默认视图藏了事实、却给出了
    # 一个只为岔路存在的名字 chip）。
    characters = sorted(
        {
            (name or "").strip()
            for name in (
                [fact.subject_name for fact in fact_read if fact.on_path]
                + [relation.a_name for relation in relation_read if relation.on_path]
                + [relation.b_name for relation in relation_read if relation.on_path]
            )
            if (name or "").strip()
        }
    )

    counts = StorylineCountsRead(
        nodes=len(path_read),
        nodes_without_content=sum(1 for node in path_read if not node.has_content),
        outline_items=len(outline_read),
        uncovered_outline_items=sum(1 for item in outline_read if not item.covered),
        facts=len(fact_read),
        inferred_facts=sum(1 for fact in fact_read if fact.confidence == "inferred"),
        off_path_facts=sum(1 for fact in fact_read if not fact.on_path),
        relations=len(relation_read),
        open_events=len(event_read),
        due_events=sum(1 for event in event_read if event.due),
        off_path_events=sum(1 for event in event_read if not event.on_path),
    )
    return StorylineRead(
        path=path_read,
        characters=characters,
        outline=outline_read,
        facts=fact_read,
        relations=relation_read,
        events=event_read,
        counts=counts,
    )
