"""故事树路径服务（设计说明 3.1）。

当前路径 = 从根节点沿 `selected_child_id` 一直走到空。
选中任意节点时，需要把「根 → 该节点」整条祖先链的 `selected_child_id`
都指向对应的子节点，否则深层分支无法进入当前路径。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Node, Project

SELECTED = "selected"
BRANCH = "branch"

# SQLite 旧版本的绑定参数上限是 999；批量取节点时按 500 分段，任何版本都安全。
_LOAD_CHUNK = 500
# 同一 Session / 同一事务内的结构列缓存；写事务（flush / 提交 / 回滚）立即失效。
_LINKS_CACHE_KEY = "_sw_path_links"


def _drop_path_link_cache(session: Session, *args: object) -> None:
    session.info.pop(_LINKS_CACHE_KEY, None)


for _event_name in ("after_flush", "after_commit", "after_rollback", "after_soft_rollback"):
    event.listen(Session, _event_name, _drop_path_link_cache)


@dataclass(frozen=True, slots=True)
class _Link:
    """节点结构的最小列：只用来走链，不取正文。"""

    id: str
    parent_id: str | None
    selected_child_id: str | None
    project_id: str
    is_placeholder: bool


def _load_links(session: Session, project_id: str) -> dict[str, _Link]:
    """一次轻量查询取项目内全部节点的父子 / 选中结构（不读正文）。

    已修改未提交的节点（`session.dirty`）覆盖到结构上，与 `session.get`
    能看到会话内改动的行为一致。
    """
    cache = session.info.get(_LINKS_CACHE_KEY)
    cached = cache.get(project_id) if isinstance(cache, dict) else None
    if cached is None:
        cached = {}
        rows = session.execute(
            select(
                Node.id,
                Node.parent_id,
                Node.selected_child_id,
                Node.project_id,
                Node.is_placeholder,
            ).where(Node.project_id == project_id)
        ).all()
        for row in rows:
            cached[row.id] = _Link(
                row.id,
                row.parent_id,
                row.selected_child_id,
                row.project_id,
                bool(row.is_placeholder),
            )
        if not isinstance(cache, dict):
            cache = {}
            session.info[_LINKS_CACHE_KEY] = cache
        cache[project_id] = cached
    # 浅拷贝后再叠加会话内未提交改动，不污染缓存。
    links = dict(cached)
    for obj in session.dirty:
        if not isinstance(obj, Node) or obj.project_id != project_id:
            continue
        links[obj.id] = _Link(
            obj.id,
            obj.parent_id,
            obj.selected_child_id,
            obj.project_id,
            bool(obj.is_placeholder),
        )
    return links


def _load_nodes(session: Session, ids: list[str]) -> dict[str, Node]:
    """按 id 批量取完整节点（分段 IN，避免 N+1 与参数上限）。"""
    result: dict[str, Node] = {}
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return result
    identity = session.identity_map
    missing: list[str] = []
    for node_id in wanted:
        # identity_map 的键是 (类, (主键,), 多态标识)；直接传字符串永远取不到。
        existing = identity.get((Node, (node_id,), None))
        if isinstance(existing, Node):
            result[node_id] = existing
        else:
            missing.append(node_id)
    for start in range(0, len(missing), _LOAD_CHUNK):
        chunk = missing[start : start + _LOAD_CHUNK]
        for node in session.scalars(select(Node).where(Node.id.in_(chunk))):
            result[node.id] = node
    return result


def _root_link(links: dict[str, _Link]) -> _Link | None:
    """项目根节点对应的结构行；唯一索引保证最多一个。"""
    for link in links.values():
        if link.parent_id is None:
            return link
    return None


def _walk_link_ids(root: _Link, links: dict[str, _Link]) -> list[str]:
    path: list[str] = []
    seen: set[str] = set()
    current: _Link | None = root
    while current is not None and current.id not in seen:
        seen.add(current.id)
        path.append(current.id)
        child_id = current.selected_child_id
        if not child_id:
            break
        child = links.get(child_id)
        if (
            child is None
            or child.parent_id != current.id
            or child.project_id != root.project_id
        ):
            break
        current = child
    return path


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
    """从根沿 `selected_child_id` 走到空；遇到断链或环时提前截断。

    只走「结构列 + 路径正文」两次查询，不再沿路径逐节点 `session.get`
    （长篇 2000 章时旧实现是 2000 次往返）。
    """
    links = _load_links(session, project_id)
    root = _root_link(links)
    if root is None or root.is_placeholder:
        return []
    path_ids = _walk_link_ids(root, links)
    loaded = _load_nodes(session, path_ids)
    return [loaded[node_id] for node_id in path_ids if node_id in loaded]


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


def _ancestor_links(session: Session, node: Node, project: Project) -> list[_Link]:
    """返回 `[node, parent, ..., root]` 的结构行；父链断裂或成环时报错。"""
    links = _load_links(session, project.id)
    chain: list[_Link] = []
    seen: set[str] = set()
    current: _Link | None = _Link(
        node.id,
        node.parent_id,
        node.selected_child_id,
        node.project_id,
        bool(node.is_placeholder),
    )
    while current is not None:
        if current.id in seen or current.project_id != project.id:
            raise AppError(409, "INVALID_TREE", "节点父子关系异常")
        seen.add(current.id)
        chain.append(current)
        if current.parent_id is None:
            break
        parent = links.get(current.parent_id)
        if parent is None:
            raise AppError(409, "INVALID_TREE", "节点父链不完整")
        current = parent

    roots = [link for link in links.values() if link.parent_id is None]
    if len(roots) != 1 or chain[-1].id != roots[0].id:
        raise AppError(409, "INVALID_TREE", "节点不在项目根链上")
    return chain


def _ancestor_chain(session: Session, node: Node, project: Project) -> list[Node]:
    """返回 `[node, parent, ..., root]`；父链断裂或成环时报错。

    旧实现为了走一条祖先链把项目全部节点（含正文）读进内存；这里只读
    结构列，走完链后再按 id 批量取链上节点的正文。
    """
    chain = _ancestor_links(session, node, project)
    loaded = _load_nodes(session, [link.id for link in chain])
    ordered: list[Node] = []
    for link in chain:
        if link.id == node.id:
            ordered.append(node)
            continue
        item = loaded.get(link.id)
        if item is None:
            raise AppError(409, "INVALID_TREE", "节点父链不完整")
        ordered.append(item)
    return ordered


class PathRef:
    """只带 id 的路径占位对象；台账重放只读取 path 的节点 id。"""

    __slots__ = ("id",)

    def __init__(self, node_id: str) -> None:
        self.id = node_id


def leaf_path_refs(
    leaf_id: str, parent_of: dict[str, str | None], root_ids: list[str]
) -> list[PathRef]:
    """从结构表还原「根 → 叶子」路径；核对规则与 _ancestor_chain 一致。"""
    chain: list[str] = []
    seen: set[str] = set()
    current: str | None = leaf_id
    while current is not None:
        if current in seen or current not in parent_of:
            raise AppError(409, "INVALID_TREE", "节点父子关系异常")
        seen.add(current)
        chain.append(current)
        parent = parent_of[current]
        if parent is None:
            break
        if parent not in parent_of:
            raise AppError(409, "INVALID_TREE", "节点父链不完整")
        current = parent
    if len(root_ids) != 1 or chain[-1] != root_ids[0]:
        raise AppError(409, "INVALID_TREE", "节点不在项目根链上")
    return [PathRef(node_id) for node_id in reversed(chain)]


def compute_active_path_refs(session: Session, project_id: str) -> list[PathRef]:
    """当前选中路径的轻量 id 占位列表；语义同 compute_active_path，但不加载节点实体/正文。"""
    links = _load_links(session, project_id)
    root = _root_link(links)
    if root is None or root.is_placeholder:
        return []
    return [PathRef(node_id) for node_id in _walk_link_ids(root, links)]


def compute_path_refs_to_node(
    session: Session, project: Project, node: Node
) -> list[PathRef]:
    """根 → `node` 的轻量 id 占位列表；校验规则同 compute_path_to_node，但不加载节点实体。"""
    chain = _ancestor_links(session, node, project)
    return [PathRef(link.id) for link in reversed(chain)]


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