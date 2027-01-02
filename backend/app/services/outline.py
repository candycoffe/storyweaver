"""大纲的读写、校验与节点归属（设计说明 12.14）。

大纲是计划、正文是真相：这里只做确定性校验与归属，不阻断任何生成/保存。
每一条被丢弃/回退的内容都计入 warnings 回报，不静默。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import AppError
from app.llm.outline import (
    OUTLINE_MAX_COUNT,
    OUTLINE_STEP_ADVANCE,
    OUTLINE_STEP_STAY,
    clean_outline_text,
    normalize_step,
)
from app.models import Node, OutlineItem, Project
from app.path_service import compute_active_path_refs
from app.schemas import (
    OUTLINE_ITEM_MAX_CHARS,
    OutlineGeneratedItem,
    OutlineItemInput,
    OutlineList,
    outline_to_list,
)


def list_items(session: Session, project_id: str) -> list[OutlineItem]:
    """按顺序返回项目的大纲条目。"""
    return list(
        session.scalars(
            select(OutlineItem)
            .where(OutlineItem.project_id == project_id)
            .order_by(OutlineItem.order_index, OutlineItem.created_at, OutlineItem.id)
        )
    )


def item_nodes(session: Session, project_id: str):
    """引用了任意大纲条目的节点（只取归属 / 排序 / 展示所需列，不读正文）。

    返回的是列行对象：调用方只读取 id / outline_item_id / created_at /
    title / status。旧实现加载 Node 实体，长篇里每个章节都归属大纲时
    会把整本书的正文读进内存。会话内存在未提交的 Node 改动时回退
    ORM 查询，保证 identity map 里的新标题/归属/状态可见。
    """
    order = (Node.created_at, Node.id)
    if any(
        isinstance(obj, Node)
        for collection in (session.dirty, session.deleted)
        for obj in collection
    ):
        # 未提交修改/删除的节点按 identity map 读取；不可变列过滤后，
        # 可变的 outline_item_id 在 Python 里过滤（autoflush=False 时 SQL 只看旧值）。
        # pending new 节点本来就不会被 SELECT 返回，与旧 ORM 查询语义一致。
        return [
            node
            for node in session.scalars(
                select(Node).where(Node.project_id == project_id).order_by(*order)
            )
            if node.outline_item_id is not None
        ]
    return list(
        session.execute(
            select(
                Node.id,
                Node.outline_item_id,
                Node.created_at,
                Node.title,
                Node.status,
            )
            .where(
                Node.project_id == project_id,
                Node.outline_item_id.is_not(None),
            )
            .order_by(*order)
        )
    )


def read_outline(session: Session, project: Project) -> OutlineList:
    items = list_items(session, project.id)
    # 大纲只消费路径节点 id 来标记 on_active_path，轻量引用避免加载千章节点实体。
    path = compute_active_path_refs(session, project.id)
    result = outline_to_list(items, item_nodes(session, project.id), path)
    rows = [[item.id, item.text, item.order_index, sorted(node.id for node in item.nodes)] for item in result.items]
    result.revision = hashlib.sha256(json.dumps([rows, result.active_path], ensure_ascii=False).encode()).hexdigest()
    return result


def node_counts(items: list[OutlineItem], nodes: Iterable[Node]) -> dict[str, int]:
    """每条大纲下已有几个节点。"""
    counts = {item.id: 0 for item in items}
    for node in nodes:
        if node.outline_item_id in counts:
            counts[node.outline_item_id] += 1
    return counts


def resolve_current_item(
    items: list[OutlineItem], path: list[Node], node: Node
) -> OutlineItem | None:
    """当前条：父节点有归属取该条；没有则取路径上最近的有归属祖先；再没有取第一条。

    `path` 是「根 → 父节点」的祖先链，父节点在最后。没有大纲时返回 None。
    """
    if not items:
        return None
    by_id = {item.id: item for item in items}
    if node.outline_item_id in by_id:
        return by_id[node.outline_item_id]
    for ancestor in reversed(path):
        if ancestor.id == node.id:
            continue
        if ancestor.outline_item_id in by_id:
            return by_id[ancestor.outline_item_id]
    return items[0]


def validate_item(session: Session, project_id: str, item_id: str) -> OutlineItem:
    """手动改归属时：条目必须存在且属于同一项目。"""
    item = session.get(OutlineItem, item_id)
    if item is None or item.project_id != project_id:
        raise AppError(
            422, "OUTLINE_ITEM_NOT_FOUND", "大纲条目不存在或不属于当前项目"
        )
    return item


def resolve_candidate_item(
    items: list[OutlineItem],
    current_item: OutlineItem | None,
    raw_step: Any,
    *,
    title: str,
) -> tuple[OutlineItem | None, list[str]]:
    """把候选的报数落成归属：只能停在当前条或走到下一条，不能跳。

    非法报数、或当前条已是最后一条时，按留在当前条处理并计入 warnings。
    """
    if current_item is None:
        return None, []
    step = normalize_step(raw_step)
    warnings: list[str] = []
    if step is None:
        step = OUTLINE_STEP_STAY
        warnings.append(
            f"候选「{title}」的大纲标记无效，已按留在当前条处理。"
        )
    if step == OUTLINE_STEP_ADVANCE:
        position = next(
            (
                index
                for index, item in enumerate(items)
                if item.id == current_item.id
            ),
            0,
        )
        if position + 1 < len(items):
            return items[position + 1], warnings
        warnings.append(
            f"候选「{title}」想进入下一条大纲，但「{current_item.text}」"
            "已是最后一条；已按留在本条处理。"
        )
    return current_item, warnings


def _node_order(raw: Any, path: list[Node]) -> int | None:
    """节点序号：接受 1..len(path) 的整数（含数字字符串），其余返回 None。"""
    if isinstance(raw, bool):
        return None
    try:
        order = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return order if 1 <= order <= len(path) else None


def normalize_outline_result(
    data: Any, path: list[Node]
) -> tuple[list[OutlineGeneratedItem], list[str]]:
    """清洗模型返回的大纲：去空、去重、限长；越界/重复的节点归属丢弃并计 warning。

    每个当前路径节点最多归属一条；还没写到的条目不应带节点，由 prompt 约束，
    这里不做语义判断。
    """
    raw_items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(raw_items, list):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型未返回大纲列表", True)

    items: list[OutlineGeneratedItem] = []
    warnings: list[str] = []
    seen_texts: set[str] = set()
    assigned_nodes: set[str] = set()
    truncated = False
    for index, raw in enumerate(raw_items):
        label = f"第 {index + 1} 条"
        if not isinstance(raw, dict):
            warnings.append(f"大纲{label}格式不对，已跳过")
            continue
        text = clean_outline_text(raw.get("text"))
        if not text:
            warnings.append(f"大纲{label}内容为空，已跳过")
            continue
        if len(str(raw.get("text") or "").strip()) > OUTLINE_ITEM_MAX_CHARS:
            truncated = True
        if text in seen_texts:
            warnings.append(f"大纲{label}「{text[:20]}」重复，已跳过")
            continue
        seen_texts.add(text)

        raw_orders = raw.get("node_orders")
        node_ids: list[str] = []
        if isinstance(raw_orders, list):
            for raw_order in raw_orders:
                order = _node_order(raw_order, path)
                if order is None:
                    warnings.append(
                        f"大纲{label}的节点序号 {raw_order!r} 不在当前路径里，已忽略"
                    )
                    continue
                node = path[order - 1]
                if node.id in assigned_nodes:
                    warnings.append(
                        f"节点{order}（{node.title}）被分到多条大纲，只保留第一条"
                    )
                    continue
                assigned_nodes.add(node.id)
                node_ids.append(node.id)
        items.append(OutlineGeneratedItem(text=text, node_ids=node_ids))

    if len(items) > OUTLINE_MAX_COUNT:
        warnings.append(
            f"大纲超过 {OUTLINE_MAX_COUNT} 条，已截断后 {len(items) - OUTLINE_MAX_COUNT} 条"
        )
        items = items[:OUTLINE_MAX_COUNT]
    if truncated:
        warnings.append(f"有的大纲超过 {OUTLINE_ITEM_MAX_CHARS} 字，已截断")
    return items, warnings


def _titles_by_id(path: list[Node]) -> dict[str, str]:
    return {node.id: node.title for node in path}


def with_node_titles(
    items: list[OutlineGeneratedItem], path: list[Node]
) -> list[OutlineGeneratedItem]:
    """给预览条目补上节点标题，前端不用再查一次。"""
    titles = _titles_by_id(path)
    return [
        item.model_copy(update={"node_titles": [titles.get(i, "") for i in item.node_ids]})
        for item in items
    ]


def save_outline(
    session: Session, project: Project, entries: list[OutlineItemInput], base_version: str | None = None
) -> OutlineList:
    """整体保存：带 id 更新、不带 id 新增、缺席删除。

    节点归属：`node_ids` 列出的节点设为该条，未列的不变；被删条目下的节点
    显式置为未归属（与 ORM 状态一致，不依赖数据库层的 SET NULL）。
    """
    if base_version is not None:
        # 同 SQLite 写事务校验基线，避免预览等待期间覆盖作者在另一窗口的修改。
        session.execute(update(Project).where(Project.id == project.id).values(updated_at=Project.updated_at))
        if read_outline(session, project).revision != base_version:
            raise AppError(409, 'OUTLINE_STALE', '大纲或活动路径已变化，预览尚未保存，请核对最新版本')
    existing = {item.id: item for item in list_items(session, project.id)}
    project_nodes = {
        node.id: node
        for node in session.scalars(
            select(Node).where(Node.project_id == project.id)
        )
    }

    kept_ids: set[str] = set()
    used_ids: set[str] = set()
    assignment: list[tuple[OutlineItemInput, OutlineItem]] = []
    for order, entry in enumerate(entries):
        if entry.id is not None:
            if entry.id in used_ids:
                raise AppError(
                    422, "OUTLINE_ITEM_DUPLICATE", "同一条大纲在请求里出现了两次"
                )
            item = existing.get(entry.id)
            if item is None:
                raise AppError(
                    409,
                    "OUTLINE_ITEM_NOT_FOUND",
                    "要更新的大纲条目已不存在，请刷新后重试",
                )
            used_ids.add(entry.id)
        else:
            item = OutlineItem(project_id=project.id, text=entry.text, source="human")
            session.add(item)
            session.flush()
        item.text = entry.text
        item.order_index = order
        kept_ids.add(item.id)
        assignment.append((entry, item))

    for item_id, item in existing.items():
        if item_id in kept_ids:
            continue
        for node in project_nodes.values():
            if node.outline_item_id == item_id:
                node.outline_item_id = None
        session.delete(item)

    resolved: dict[str, str] = {}
    for entry, item in assignment:
        for node_id in entry.node_ids:
            if node_id in project_nodes:
                resolved[node_id] = item.id
    for node_id, item_id in resolved.items():
        project_nodes[node_id].outline_item_id = item_id

    session.commit()
    session.expire_all()
    return read_outline(session, project)
