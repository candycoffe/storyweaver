"""灵感花园 API（方案 §3.2）：灵感卡 CRUD + 随机组合 + AI 前提候选。

两个端点的语义要分清：

- **随机组合**（`inspirations:combo`）纯确定性拼接，不调模型、不写库；
  作者觉得有用再自己存成一张卡。
- **前提候选**（`inspirations:premises`）调模型，但**只返回候选**——
  不写灵感卡、不写故事事实。选中的前提由前端填进设置页，仍要作者点保存。
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.generation_settings import apply_generation_settings
from app.llm.inspirations import (
    PREMISE_MAX_OUTPUT_TOKENS,
    build_premise_draft_prompt,
    build_premises_prompt,
)
from app.models import InspirationCard, Project
from app.schemas import (
    ComboResult,
    GenerationMeta,
    InspirationBatchRequest,
    InspirationCreate,
    InspirationList,
    InspirationRead,
    InspirationUpdate,
    PremiseDraft,
    PremiseDraftRead,
    PremiseDraftRequest,
    PremiseGenerateRead,
    PremiseGenerateRequest,
)
from app.services import ai_cancel, inspirations
from app.services.story_bible import normalize_story_bible

router = APIRouter(prefix="/projects", tags=["inspirations"])


def _project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _card_or_404(session: Session, project_id: str, card_id: str) -> InspirationCard:
    card = session.get(InspirationCard, card_id)
    if card is None or card.project_id != project_id:
        raise AppError(404, "INSPIRATION_NOT_FOUND", "灵感卡不存在")
    return card


@router.get("/{project_id}/inspirations", response_model=InspirationList)
def list_inspirations(
    project_id: str,
    include_archived: bool = Query(default=False),
    session: Session = Depends(get_db),
) -> InspirationList:
    """灵感卡列表；归档默认不出现，但总数照报。"""
    _project_or_404(session, project_id)
    cards = inspirations.list_cards(
        session, project_id, include_archived=include_archived
    )
    return InspirationList(
        items=[inspirations.to_read(card) for card in cards],
        total=len(cards),
        archived=inspirations.count_archived(session, project_id),
    )


@router.post(
    "/{project_id}/inspirations",
    response_model=InspirationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_inspiration(
    project_id: str,
    payload: InspirationCreate,
    session: Session = Depends(get_db),
) -> InspirationRead:
    """新建一张灵感卡。保存即落库——「中断后灵感仍保存」就是这条。"""
    project = _project_or_404(session, project_id)
    card = inspirations.create_card(project, payload)
    session.add(card)
    session.commit()
    return inspirations.to_read(card)


@router.post(
    "/{project_id}/inspirations:batch",
    response_model=InspirationList,
    status_code=status.HTTP_201_CREATED,
)
def batch_create_inspirations(
    project_id: str,
    payload: InspirationBatchRequest,
    session: Session = Depends(get_db),
) -> InspirationList:
    """一次存多条灵感卡（向导问答用）：同一事务，要么全成要么全不成。"""
    project = _project_or_404(session, project_id)
    inspirations.create_cards(session, project, payload.items)
    cards = inspirations.list_cards(session, project_id)
    return InspirationList(
        items=[inspirations.to_read(card) for card in cards],
        total=len(cards),
        archived=inspirations.count_archived(session, project_id),
    )


@router.patch(
    "/{project_id}/inspirations/{card_id}", response_model=InspirationRead
)
def update_inspiration(
    project_id: str,
    card_id: str,
    payload: InspirationUpdate,
    session: Session = Depends(get_db),
) -> InspirationRead:
    """改一张灵感卡；归档 / 恢复也走这里（`status`）。"""
    _project_or_404(session, project_id)
    card = _card_or_404(session, project_id, card_id)
    return inspirations.to_read(inspirations.update_card(session, card, payload))


@router.delete(
    "/{project_id}/inspirations/{card_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_inspiration(
    project_id: str,
    card_id: str,
    session: Session = Depends(get_db),
) -> Response:
    """彻底删掉一张卡。界面默认给的是「归档」，这条留给确实写错了的碎片。"""
    _project_or_404(session, project_id)
    card = _card_or_404(session, project_id, card_id)
    session.delete(card)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{project_id}/inspirations:combo", response_model=ComboResult)
def combine_inspirations(
    project_id: str,
    seed: int | None = Query(default=None),
    session: Session = Depends(get_db),
) -> ComboResult:
    """随机把两张卡并置成「如果……会怎样」；不调模型、不写库。

    `seed` 只给测试用：同一个种子得到同一组卡。
    """
    _project_or_404(session, project_id)
    cards = inspirations.list_cards(session, project_id)
    return ComboResult(**inspirations.build_combo(cards, seed=seed))


@router.post(
    "/{project_id}/inspirations:premises",
    response_model=PremiseGenerateRead,
    tags=["generation"],
)
def generate_premises(
    project_id: str,
    payload: PremiseGenerateRequest,
    session: Session = Depends(get_db),
) -> PremiseGenerateRead:
    """基于灵感卡给出 2–4 个方向不同的故事前提；**只返回候选，不写库**。"""
    project = _project_or_404(session, project_id)
    cards = inspirations.cards_for_premises(session, project_id)
    if not cards:
        raise AppError(
            422,
            "INSPIRATION_EMPTY",
            "先记几条灵感，再让 AI 提前提",
            False,
        )
    avoid = [item.strip()[:200] for item in payload.avoid if item.strip()]
    system, user = build_premises_prompt(
        project=project,
        cards=cards,
        instruction=payload.instruction,
        avoid=avoid or None,
    )
    # 灵感构思只看作者的选题边界和点子；不要把尚未采用的其他分支当事实。
    user = apply_generation_settings(user, session, project, allowed_node_ids=set())

    settings = get_settings()
    with ai_cancel.track(payload.request_id):
        provider = build_provider(settings)
        try:
            service = LLMService(
                provider=provider,
                session=session,
                project_id=project_id,
                max_output_tokens=min(
                    settings.max_output_tokens, PREMISE_MAX_OUTPUT_TOKENS
                ),
                deadline=time.monotonic() + settings.ai_request_deadline_seconds,
            )
            parsed, result = service.generate_json(
                endpoint="inspirations:premises",
                system=system,
                user=user,
                task="premises",
            )
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()

    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回的结构不是对象", True)
    items, warnings = inspirations.normalize_premises(parsed)
    if not items:
        raise AppError(
            502, "PREMISES_EMPTY", "模型没有给出可用的前提；请重试", True
        )

    return PremiseGenerateRead(
        items=[PremiseDraft(**item) for item in items],
        warnings=warnings,
        meta=GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
        ),
    )


@router.post(
    "/{project_id}/inspirations:premise:draft",
    response_model=PremiseDraftRead,
    tags=["generation"],
)
def draft_from_premise(
    project_id: str,
    payload: PremiseDraftRequest,
    session: Session = Depends(get_db),
) -> PremiseDraftRead:
    """把选中的前提展开成故事事实六字段草稿；**只返回草稿，不写库**。

    返回的结构与 `story_bible` 一致，前端直接塞进现有的逐字段预览——
    这样「从任一候选进入现有预览/应用/保存流程」走的是同一条路，
    不需要为灵感花园另造一套确认界面。
    """
    project = _project_or_404(session, project_id)
    cards = inspirations.cards_for_premises(session, project_id)
    system, user = build_premise_draft_prompt(
        project=project,
        premise=payload.premise,
        goal=payload.goal,
        obstacle=payload.obstacle,
        cost=payload.cost,
        cards=cards,
    )
    user = apply_generation_settings(user, session, project, allowed_node_ids=set())

    settings = get_settings()
    with ai_cancel.track(payload.request_id):
        provider = build_provider(settings)
        try:
            service = LLMService(
                provider=provider,
                session=session,
                project_id=project_id,
                max_output_tokens=min(
                    settings.max_output_tokens, PREMISE_MAX_OUTPUT_TOKENS
                ),
                deadline=time.monotonic() + settings.ai_request_deadline_seconds,
            )
            parsed, result = service.generate_json(
                endpoint="inspirations:premise:draft",
                system=system,
                user=user,
                task="premise_draft",
            )
        finally:
            close = getattr(provider, "close", None)
            if callable(close):
                close()

    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回的结构不是对象", True)
    draft = normalize_story_bible(parsed)
    if not any(draft.values()):
        raise AppError(502, "PREMISE_DRAFT_EMPTY", "模型没有给出可用草稿；请重试", True)
    return PremiseDraftRead(
        draft=draft,
        meta=GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
        ),
    )

