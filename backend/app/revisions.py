"""正文版本快照：每个节点保留最近 10 条（设计说明 3.3）。

排序不能只看 `created_at`：它精确到秒，同一秒内的连续保存会并列，而 id
是随机 UUID，并列时的顺序不确定。`seq` 记录写入顺序，是唯一可靠的
「新的在前」依据；旧数据（seq=0）回退到 `created_at + id`。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Node, NodeRevision

MAX_REVISIONS = 10


def next_revision_seq(session: Session, node_id: str) -> int:
    """该节点下一条版本的写入序号（从 1 开始）。"""
    current = session.scalar(
        select(func.max(NodeRevision.seq)).where(
            NodeRevision.node_id == node_id
        )
    )
    return int(current or 0) + 1


def revision_order() -> tuple:
    """统一的版本排序键：新的在前。

    旧库里 `seq` 全为 0，此时按 `created_at` 倒序仍有意义；两种情况都用
    id 兜底，保证顺序稳定（不依赖数据库的隐式行序）。
    """
    return (
        NodeRevision.seq.desc(),
        NodeRevision.created_at.desc(),
        NodeRevision.id.desc(),
    )


def list_revisions(
    session: Session, node_id: str, limit: int = MAX_REVISIONS
) -> list[NodeRevision]:
    """读取最近若干版本，新的在前。"""
    return list(
        session.scalars(
            select(NodeRevision)
            .where(NodeRevision.node_id == node_id)
            .order_by(*revision_order())
            .limit(limit)
        ).all()
    )


def record_revision(session: Session, node: Node) -> NodeRevision | None:
    """在覆盖正文前保存旧版本；正文为空时不产生空版本。"""
    if not (node.content or "").strip():
        return None

    revision = NodeRevision(
        node_id=node.id,
        title=node.title,
        summary=node.summary,
        core=node.core,
        content=node.content,
        seq=next_revision_seq(session, node.id),
    )
    session.add(revision)
    session.flush()

    # 裁剪按同一排序键：超出上限时删掉最旧的，而不是靠时间戳猜。
    rows = list(
        session.scalars(
            select(NodeRevision)
            .where(NodeRevision.node_id == node.id)
            .order_by(*revision_order())
        ).all()
    )
    for stale in rows[MAX_REVISIONS:]:
        session.delete(stale)

    return revision