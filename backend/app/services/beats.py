"""节拍卡（方案 §3.3）：挂在节点上的场景/节拍清单。

边界写清楚，因为「把规划变成约束」是这个项目明确要避免的：

- 节拍卡**不进正文 prompt**，也不参与冲突检测或质量门禁；作者写不写、
  按不按节拍写，都是作者的事。
- 一张卡 = 一行（类型 + 一句话 + 可选补充 + 状态）。
- 顺序由 `order_index` 决定，追加时排在末尾。
- 节点删除 → 外键级联删除；项目删除同理。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import BeatCard, Node, Project
from app.schemas import (
    BEAT_DETAIL_MAX_CHARS,
    BEAT_KINDS,
    BEAT_TITLE_MAX_CHARS,
    BeatCardCreate,
    BeatCardRead,
    BeatCardUpdate,
)

# 展示用中文标签：导出文档与界面都读这一份，避免同一套类型两种叫法。
KIND_LABELS: dict[str, str] = {
    "scene": "场景",
    "beat": "节拍",
    "info": "信息",
    "turn": "转折",
    "conflict": "冲突",
    "hook": "钩子",
}
STATUS_LABELS: dict[str, str] = {
    "planned": "计划",
    "done": "已写",
    "skipped": "略过",
}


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
    """新建一张卡。`source` 固定为 human——AI 生成走 `apply_items`。"""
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


def normalize_generated(data: dict[str, Any]) -> tuple[list[dict[str, str]], list[str]]:
    """把模型输出整理成可用的节拍条目；不合格的跳过并记进 warnings。

    「不合格就跳过、不静默吞掉」是这个模块的通用做法：作者要知道模型
    到底给了几条、哪一条被丢了，而不是看到列表凭空少了一项。
    """
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        return [], ["模型没有返回节拍列表"]
    items: list[dict[str, str]] = []
    warnings: list[str] = []
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            warnings.append(f"第 {index + 1} 条不是对象，已跳过")
            continue
        kind = str(raw.get("kind") or "beat").strip().lower()
        if kind not in BEAT_KINDS:
            warnings.append(f"第 {index + 1} 条的类型「{kind}」不认识，按「节拍」处理")
            kind = "beat"
        title = str(raw.get("title") or "").strip()
        if not title:
            warnings.append(f"第 {index + 1} 条没有标题，已跳过")
            continue
        if len(title) > BEAT_TITLE_MAX_CHARS:
            title = title[:BEAT_TITLE_MAX_CHARS]
            warnings.append(f"第 {index + 1} 条标题过长，已截断")
        detail = str(raw.get("detail") or "").strip()
        if len(detail) > BEAT_DETAIL_MAX_CHARS:
            detail = detail[:BEAT_DETAIL_MAX_CHARS]
            warnings.append(f"第 {index + 1} 条补充过长，已截断")
        items.append({"kind": kind, "title": title, "detail": detail})
    return items, warnings


def apply_items(
    session: Session,
    project: Project,
    node: Node,
    items: list[Any],
) -> list[BeatCard]:
    """把作者勾选的 AI 条目落库；来源固定 ai，作者手写的卡不受影响。"""
    created: list[BeatCard] = []
    for item in items:
        beat = BeatCard(
            project_id=project.id,
            node_id=node.id,
            order_index=next_order_index(session, node.id),
            kind=item.kind,
            title=item.title,
            detail=item.detail,
            status="planned",
            source="ai",
        )
        session.add(beat)
        created.append(beat)
    session.commit()
    return created


def reorder(
    session: Session, node_id: str, ordered_ids: list[str]
) -> list[BeatCard]:
    """按给定顺序重排该节点的全部卡。

    要求 `ordered_ids` 与当前卡集合**完全一致**：少传一个会让那张卡掉到
    末尾，多传一个说明前端拿的是过期列表——两种都直接拒绝，而不是猜。
    """
    current = list_beats(session, node_id)
    existing = {beat.id for beat in current}
    given = list(ordered_ids)
    if len(set(given)) != len(given):
        raise AppError(422, "BEAT_ORDER_INVALID", "顺序里有重复的卡", False)
    if set(given) != existing:
        raise AppError(
            409,
            "BEAT_ORDER_STALE",
            "节拍卡已变化，请刷新后重试",
            True,
        )
    by_id = {beat.id: beat for beat in current}
    for index, beat_id in enumerate(given):
        by_id[beat_id].order_index = index
    session.commit()
    return list_beats(session, node_id)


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
