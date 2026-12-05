"""正文版本快照：每个节点保留最近 10 条（设计说明 3.3）。

排序不能只看 `created_at`：它精确到秒，同一秒内的连续保存会并列，而 id
是随机 UUID，并列时的顺序不确定。`seq` 记录写入顺序，是唯一可靠的
「新的在前」依据；旧数据（seq=0）回退到 `created_at + id`。

裁剪只删**没有被引用**的版本（评审 B1）：提案的 `base_revision_id`、批次
替换的 `revision_id`、快照引用的版本都会在 `revision_pins` 里登记一行。
否则「上限 10 条」会在几天后静默删掉提案 diff 的基线，而那时已经无法
复现当初的对比。
"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import Node, NodeRevision, RevisionPin, utc_now_iso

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


def pin_revision(
    session: Session,
    *,
    revision_id: str,
    node_id: str,
    reason: str,
    ref_id: str | None = None,
) -> RevisionPin:
    """登记一条引用；同一 `(revision_id, reason, ref_id)` 只记一次。"""
    existing = session.scalars(
        select(RevisionPin).where(
            RevisionPin.revision_id == revision_id,
            RevisionPin.reason == reason,
            RevisionPin.ref_id == ref_id if ref_id is not None else RevisionPin.ref_id.is_(None),
        )
    ).first()
    if existing is not None:
        return existing
    pin = RevisionPin(
        revision_id=revision_id,
        node_id=node_id,
        reason=reason,
        ref_id=ref_id,
        created_at=utc_now_iso(),
    )
    session.add(pin)
    session.flush()
    return pin


def unpin_revision(
    session: Session,
    *,
    reason: str,
    ref_id: str,
) -> int:
    """释放某个引用方的全部钉住；返回删除行数。"""
    result = session.execute(
        delete(RevisionPin).where(
            RevisionPin.reason == reason, RevisionPin.ref_id == ref_id
        )
    )
    return int(result.rowcount or 0)


def pinned_revision_ids(session: Session, node_id: str) -> set[str]:
    rows = session.scalars(
        select(RevisionPin.revision_id).where(RevisionPin.node_id == node_id)
    ).all()
    return {str(item) for item in rows}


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
    # 只统计/删除**未被引用**的版本：有引用的视为已占位但不计入上限。
    rows = list(
        session.scalars(
            select(NodeRevision)
            .where(NodeRevision.node_id == node.id)
            .order_by(*revision_order())
        ).all()
    )
    pinned = pinned_revision_ids(session, node.id)
    deletable = [row for row in rows if row.id not in pinned]
    for stale in deletable[MAX_REVISIONS:]:
        session.delete(stale)

    return revision