"""故事树路径服务（设计说明 3.1）。

当前路径 = 从根节点沿 `selected_child_id` 一直走到空。
选中任意节点时，需要把「根 → 该节点」整条祖先链的 `selected_child_id`
都指向对应的子节点，否则深层分支无法进入当前路径。
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Node, Project

SELECTED = "selected"
BRANCH = "branch"


def get_root(session: Session, project_id: str) -> Node | None:
    """项目根节点（`parent_id IS NULL`，唯一索引保证最多一个）。"""
    return session.scalar(
        select(Node).where(
            Node.project_id == project_id,
            Node.parent_id.is_(None),
        )
    )


def get_opening_placeholder(session: Session, project_id: str) -> Node | None:
    """空树 AI 开篇的临时根；它不进入路径、计数与导出。"""
    root = get_root(session, project_id)
    if root is not None and bool(root.is_placeholder):
        return root
    return None


def compute_active_path(session: Session, project_id: str) -> list[Node]:
    """从根沿 `selected_child_id` 走到空；遇到断链或环时提前截断。"""
    return walk_active_path(
        get_root(session, project_id), lambda child_id: session.get(Node, child_id)
    )


def walk_active_path(
    root: Node | None, lookup: Callable[[str], Node | None]
) -> list[Node]:
    """已载入整棵树时用 ID 索引，单独取路径时按需加载。"""
    if root is None or bool(root.is_placeholder):
        return []

    path: list[Node] = []
    seen: set[str] = set()
    current: Node | None = root
    while current is not None and current.id not in seen:
        seen.add(current.id)
        path.append(current)
        child_id = current.selected_child_id
        if not child_id:
            break
        child = lookup(child_id)
        if (
            child is None
            or child.parent_id != current.id
            or child.project_id != root.project_id
        ):
            break
        current = child
    return path


def _ancestor_chain(session: Session, node: Node, project: Project) -> list[Node]:
    """返回 `[node, parent, ..., root]`；父链断裂或成环时报错。"""
    nodes={item.id:item for item in session.scalars(select(Node).where(Node.project_id==project.id))}
    chain: list[Node] = []
    seen: set[str] = set()
    current: Node | None = node
    while current is not None:
        if current.id in seen or current.project_id != project.id:
            raise AppError(409, "INVALID_TREE", "节点父子关系异常")
        seen.add(current.id)
        chain.append(current)
        if current.parent_id is None:
            break
        parent = nodes.get(current.parent_id)
        if parent is None:
            raise AppError(409, "INVALID_TREE", "节点父链不完整")
        current = parent

    roots=[item for item in nodes.values() if item.parent_id is None]
    if len(roots)!=1 or chain[-1].id!=roots[0].id:
        raise AppError(409, "INVALID_TREE", "节点不在项目根链上")
    return chain


def compute_path_to_node(
    session: Session, project: Project, node: Node
) -> list[Node]:
    """返回根 → `node` 的祖先链；`node` 可以在当前活动路径之外。

    候选分支可能从尚未选中的候选节点继续生成，不能直接用
    `compute_active_path`（那条路径可能不包含父节点）。
    """
    chain = _ancestor_chain(session, node, project)
    return list(reversed(chain))


def select_node(
    session: Session, project: Project, node: Node
) -> tuple[list[str], list[str]]:
    """选中节点并切换当前路径。

    返回 `(switched_from, active_path_ids)`，两者均为节点 id 列表。
    """
    old_path = compute_active_path(session, project.id)
    old_ids = [item.id for item in old_path]

    root = get_root(session, project.id)
    if root is not None and bool(root.is_placeholder):
        raise AppError(
            409, "OPENING_SELECT_REQUIRED", "请用开篇候选的「选中」操作"
        )

    chain = _ancestor_chain(session, node, project)
    # 祖先链从上到下逐个指向下一级，保证根能走到 node。
    for index in range(len(chain) - 1):
        parent = chain[index + 1]
        child = chain[index]
        parent.selected_child_id = child.id

    # 「选中此节点」让当前路径以它为末端：旧的后继回到 branch，
    # 但仍保留在树中，之后可以再次选中恢复（对应设计说明 5.6 示例）。
    node.selected_child_id = None

    project.active_node_id = node.id
    new_path = compute_active_path(session, project.id)
    new_ids = [item.id for item in new_path]
    if node.id not in new_ids:
        raise AppError(409, "INVALID_TREE", "节点无法进入当前路径")

    for old in old_path:
        if old.id not in new_ids and old.status == SELECTED:
            old.status = BRANCH
    for current in new_path:
        current.status = SELECTED

    return old_ids, new_ids


def collect_subtree_ids(session: Session, node_id: str) -> set[str]:
    """收集节点自身及全部后代 id（删除前用于判断活动节点是否被移除）。"""
    ids = {node_id}
    frontier = [node_id]
    while frontier:
        children = session.scalars(
            select(Node.id).where(Node.parent_id.in_(frontier))
        ).all()
        frontier = [child_id for child_id in children if child_id not in ids]
        ids.update(frontier)
    return ids


def _reconcile_statuses(
    session: Session, project_id: str, path: list[Node]
) -> None:
    """路径内节点标 `selected`；曾选中但已不在路径上的标 `branch`。

    `candidate`（从未被选中的候选）保持不变。
    """
    path_ids = {item.id for item in path}
    for node in session.scalars(
        select(Node).where(Node.project_id == project_id)
    ):
        if node.id in path_ids:
            node.status = SELECTED
        elif node.status == SELECTED:
            node.status = BRANCH


def delete_node(session: Session, node: Node) -> None:
    """删除节点及其子分支，并修复当前路径、活动节点与节点状态。"""
    project_id = node.project_id
    removed_ids = collect_subtree_ids(session, node.id)

    session.delete(node)
    session.flush()
    # 数据库的 ON DELETE SET NULL 已改写了父节点的 selected_child_id，
    # 但 ORM 身份映射里可能仍是旧值，需要过期后重新查询。
    session.expire_all()

    project = session.get(Project, project_id)
    if project is None:
        return

    path = compute_active_path(session, project_id)
    if project.active_node_id in removed_ids:
        project.active_node_id = None
    if project.active_node_id is None and path:
        project.active_node_id = path[-1].id

    _reconcile_statuses(session, project_id, path)