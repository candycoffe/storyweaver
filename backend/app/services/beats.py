"""节拍卡（方案 §3.3）：挂在节点上的场景/节拍清单。

边界写清楚，因为「把规划变成约束」是这个项目明确要避免的：

- 节拍卡**不进正文 prompt**，也不参与冲突检测或质量门禁；作者写不写、
  按不按节拍写，都是作者的事。
- 一张卡 = 一行（类型 + 一句话 + 可选补充 + 状态）。
- 顺序由 `order_index` 决定，追加时排在末尾。
- 节点删除 → 外键级联删除；项目删除同理。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import BeatCard, Node, Project
from app.schemas import BeatCardCreate, BeatCardRead, BeatCardUpdate


def list_beats(session: Session, node_id: str) -> list[BeatCard]:
    """节点下的节拍卡，按 `order_index` 排；同序时按创建时间兜底。"""
    return list(
        session.scalars(
            select(BeatCard)
            .where(BeatCard.node_id == node_id)
            .order_by(BeatCard.order_index, BeatCard.created_at, BeatCard.id)
        ).all()
    )


def next_order_index(session: Session, node_id: str) -> int:
    """下一张卡的序号：排在该节点现有卡之后。"""
    current = session.scalar(
        select(func.max(BeatCard.order_index)).where(BeatCard.node_id == node_id)
    )
    return 0 if current is None else int(current) + 1


def create_beat(
    session: Session,
    project: Project,
    node: Node,
    payload: BeatCardCreate,
) -> BeatCard:
    """新建一张卡。`source` 固定为 human——AI 生成走另一条入口。"""
    beat = BeatCard(
        project_id=project.id,
        node_id=node.id,
        order_index=next_order_index(session, node.id),
        kind=payload.kind,
        title=payload.title,
        detail=payload.detail,
        status=payload.status,
        source="human",
    )
    session.add(beat)
    session.commit()
    return beat


def update_beat(
    session: Session, beat: BeatCard, payload: BeatCardUpdate
) -> BeatCard:
    """改一张卡；只传要改的字段。标题去掉空白后不能为空。"""
    data = payload.model_dump(exclude_unset=True)
    if "title" in data and not (data["title"] or "").strip():
        raise AppError(422, "VALIDATION_ERROR", "节拍标题不能为空", False)
    for key, value in data.items():
        setattr(beat, key, value)
    session.commit()
    return beat


def delete_beat(session: Session, beat: BeatCard) -> None:
    """删一张卡。
""""删一张卡（节点被删时由外键级联，不必走这里）。"""""""
    session.delete(beat)
    session.commit()


def to_read(beat: BeatCard) -> BeatCardRead:
    """ORM 行 → 接口结构。"""
    return BeatCardRead(
        id=beat.id,
        project_id=beat.project_id,
        node_id=beat.node_id,
        order_index=beat.order_index,
        kind=beat.kind,
        title=beat.title,
        detail=beat.detail or "",
        status=beat.status,
        source=beat.source,
        created_at=beat.created_at,
        updated_at=beat.updated_at,
    )
