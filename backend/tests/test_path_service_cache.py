"""路径结构会话缓存（_load_links）的正确性：未提交改动可见、写事务失效、项目隔离。"""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.models import Node, Project, new_id
from app.path_service import (
    compute_active_path,
    compute_active_path_refs,
    compute_path_refs_to_node,
    compute_path_to_node,
)


def _add(session, **kwargs) -> Node:
    node = Node(summary="s", **kwargs)
    session.add(node)
    session.flush()
    return node


def test_dirty_overlay_and_invalidation(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        project = Project(id=new_id(), title="缓存正确性")
        session.add(project)
        session.flush()
        root = _add(session, project_id=project.id, title="根")
        left = _add(session, project_id=project.id, parent_id=root.id, title="左")
        right = _add(session, project_id=project.id, parent_id=root.id, title="右")
        session.commit()

        # 第一次调用填充会话缓存。
        assert [n.id for n in compute_active_path(session, project.id)] == [root.id]

        # 会话内未提交的选中改动（dirty，未 flush）必须通过叠加层立即生效。
        root.selected_child_id = right.id
        assert [n.id for n in compute_active_path(session, project.id)] == [root.id, right.id]

        # flush 触发缓存失效；落库后结果一致。
        session.flush()
        assert [n.id for n in compute_active_path(session, project.id)] == [root.id, right.id]

        # 切到左分支并提交：提交后缓存重建为最新结构。
        root.selected_child_id = left.id
        session.commit()
        assert [n.id for n in compute_active_path(session, project.id)] == [root.id, left.id]

        # 回滚丢弃未提交的切换，回滚后仍读到已提交的左分支。
        root.selected_child_id = right.id
        session.rollback()
        assert [n.id for n in compute_active_path(session, project.id)] == [root.id, left.id]

        # 新增并 flush 的节点立刻能参与祖先链（select 不再返回旧缓存）。
        fresh = _add(session, project_id=project.id, parent_id=left.id, title="新章")
        session.flush()
        path = compute_path_to_node(session, project, fresh)
        assert [n.id for n in path] == [root.id, left.id, fresh.id]
        left.selected_child_id = fresh.id
        session.flush()
        assert [n.id for n in compute_active_path(session, project.id)] == [root.id, left.id, fresh.id]


def test_lightweight_path_refs_match_node_paths(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        project = Project(id=new_id(), title="轻量路径")
        session.add(project)
        session.flush()
        root = _add(session, project_id=project.id, title="根")
        child = _add(session, project_id=project.id, parent_id=root.id, title="章")
        branch = _add(session, project_id=project.id, parent_id=root.id, title="候选")
        root.selected_child_id = child.id
        session.commit()

        assert [ref.id for ref in compute_active_path_refs(session, project.id)] == [
            node.id for node in compute_active_path(session, project.id)
        ]
        assert [ref.id for ref in compute_path_refs_to_node(session, project, branch)] == [
            node.id for node in compute_path_to_node(session, project, branch)
        ]
        # 未提交的选中改动同样叠加可见（与完整路径口径一致）。
        root.selected_child_id = branch.id
        assert [ref.id for ref in compute_active_path_refs(session, project.id)] == [
            root.id, branch.id
        ]


def test_cache_is_scoped_per_project(session_factory: sessionmaker) -> None:
    with session_factory() as session:
        first = Project(id=new_id(), title="甲")
        second = Project(id=new_id(), title="乙")
        session.add_all([first, second])
        session.flush()
        root_a = _add(session, project_id=first.id, title="甲根")
        child_a = _add(session, project_id=first.id, parent_id=root_a.id, title="甲章")
        root_b = _add(session, project_id=second.id, title="乙根")
        root_a.selected_child_id = child_a.id
        session.commit()

        assert [n.id for n in compute_active_path(session, first.id)] == [root_a.id, child_a.id]
        assert [n.id for n in compute_active_path(session, second.id)] == [root_b.id]
        # 删除项目甲后再次计算不应拿到旧缓存。
        session.delete(root_a)
        session.flush()
        session.expire_all()
        assert compute_active_path(session, first.id) == []
        assert [n.id for n in compute_active_path(session, second.id)] == [root_b.id]
