"""正文版本快照：每个节点保留最近 10 条（设计说明 3.3）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Node, NodeRevision

MAX_REVISIONS = 10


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
    )
    session.add(revision)
    session.flush()

    rows = session.scalars(
        select(NodeRevision)
        .where(NodeRevision.node_id == node.id)
        .order_by(NodeRevision.created_at.desc(), NodeRevision.id.desc())
    ).all()
    for stale in rows[MAX_REVISIONS:]:
        session.delete(stale)

    return revision