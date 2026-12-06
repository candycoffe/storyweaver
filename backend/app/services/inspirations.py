"""灵感花园（方案 §3.2）：作者的原始素材与「还没想清楚」的探索。

三条硬规则，代码里都守：

1. **原文不动**——AI 的前提候选是**另开一份**，不覆盖任何卡；卡上的
   content 永远是作者自己写下的句子。
2. **归档而非删除**——灵感的价值在于「当时想到过」。归档后不出现在默认
   列表与随机组合里，数据留着可恢复。
3. **只有作者的选择才进故事事实**——这里不写项目的一句话故事、不写
   故事事实；选中的前提要作者在设置页点保存才落库。

随机组合为什么不用 AI：把两个碎片并置本身就是启发，模型介入只会把它
变成「一个完整的故事」——那正是方案里「AI 输出套路化」的风险。
"""

from __future__ import annotations

import random
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import InspirationCard, Project
from app.schemas import (
    InspirationCreate,
    InspirationRead,
    InspirationUpdate,
    load_json_value,
)

# 随机组合至少要有两张卡，否则组合不成立。
COMBO_MIN_CARDS = 2
# 一次送进 AI 的灵感卡上限：再多也读不完，只会稀释重点。
PREMISE_MAX_CARDS = 20


def list_cards(
    session: Session, project_id: str, *, include_archived: bool = False
) -> list[InspirationCard]:
    """项目的灵感卡，新的在前；归档默认不出现。"""
    statement = select(InspirationCard).where(
        InspirationCard.project_id == project_id
    )
    if not include_archived:
        statement = statement.where(InspirationCard.status == "active")
    return list(
        session.scalars(
            statement.order_by(
                InspirationCard.created_at.desc(), InspirationCard.id.desc()
            )
        ).all()
    )


def count_archived(session: Session, project_id: str) -> int:
    """归档了多少张：列表头用它提示「还有东西在归档里」。"""
    return int(
        session.scalar(
            select(func.count())
            .select_from(InspirationCard)
            .where(
                InspirationCard.project_id == project_id,
                InspirationCard.status == "archived",
            )
        )
        or 0
    )


def create_card(project: Project, payload: InspirationCreate) -> InspirationCard:
    """新建一张卡；来源固定 human——AI 不会直接往这里写。"""
    return InspirationCard(
        project_id=project.id,
        kind=payload.kind,
        content=payload.content,
        note=payload.note,
        source="human",
        status="active",
    )


def create_cards(
    session: Session, project: Project, payloads: list[InspirationCreate]
) -> list[InspirationCard]:
    """一次建多条；同一事务，要么全成要么全不成。"""
    cards = [create_card(project, payload) for payload in payloads]
    session.add_all(cards)
    session.commit()
    return cards


def update_card(
    session: Session, card: InspirationCard, payload: InspirationUpdate
) -> InspirationCard:
    """改一张卡；内容清空到空白直接拒。"""
    data = payload.model_dump(exclude_unset=True)
    if "content" in data and not (data["content"] or "").strip():
        raise AppError(422, "VALIDATION_ERROR", "灵感内容不能为空", False)
    for key, value in data.items():
        setattr(card, key, value)
    session.commit()
    return card


def to_read(card: InspirationCard) -> InspirationRead:
    """ORM 行 → 接口结构。"""
    derived = load_json_value(card.derived_from_json)
    return InspirationRead(
        id=card.id,
        project_id=card.project_id,
        kind=card.kind,
        content=card.content,
        note=card.note or "",
        derived_from=(
            [str(item) for item in derived] if isinstance(derived, list) else []
        ),
        source=card.source,
        status=card.status,
        created_at=card.created_at,
        updated_at=card.updated_at,
    )


def build_combo(
    cards: list[InspirationCard], *, seed: int | None = None
) -> dict[str, Any]:
    """把两张卡并置成一个「如果……会怎样」的提示；只返回，不落库。

    seed 让测试可复现：同一个种子得到同一组卡。
    """
    usable = [
        card for card in cards if card.status == "active" and card.content.strip()
    ]
    if len(usable) < COMBO_MIN_CARDS:
        raise AppError(
            422,
            "INSPIRATION_TOO_FEW",
            f"至少要 {COMBO_MIN_CARDS} 张灵感卡才能组合",
            False,
        )
    rng = random.Random(seed)
    first, second = rng.sample(usable, 2)
    return {
        "content": f"如果「{first.content}」，又遇上「{second.content}」——会怎样？",
        "derived_from": [first.id, second.id],
        "titles": [first.content[:20], second.content[:20]],
    }


def cards_for_premises(session: Session, project_id: str) -> list[InspirationCard]:
    """送进 AI 的灵感卡：只取 active，按创建时间正序，最多 20 张。"""
    return list(
        session.scalars(
            select(InspirationCard)
            .where(
                InspirationCard.project_id == project_id,
                InspirationCard.status == "active",
            )
            .order_by(InspirationCard.created_at, InspirationCard.id)
            .limit(PREMISE_MAX_CARDS)
        ).all()
    )


def normalize_premises(data: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """整理模型输出的前提候选；不合格的跳过并留下提示。"""
    raw_items = data.get("premises")
    if not isinstance(raw_items, list):
        return [], ["模型没有返回前提列表"]
    items: list[dict[str, Any]] = []
    warnings: list[str] = []
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            warnings.append(f"第 {index + 1} 条不是对象，已跳过")
            continue
        premise = str(raw.get("premise") or "").strip()
        if not premise:
            warnings.append(f"第 {index + 1} 条没有前提正文，已跳过")
            continue
        uses = raw.get("uses")
        items.append(
            {
                "premise": premise,
                "goal": str(raw.get("goal") or "").strip(),
                "obstacle": str(raw.get("obstacle") or "").strip(),
                "cost": str(raw.get("cost") or "").strip(),
                "uses": [str(item) for item in uses] if isinstance(uses, list) else [],
            }
        )
    if not items:
        warnings.append("模型给的前提都不合格")
    return items, warnings
