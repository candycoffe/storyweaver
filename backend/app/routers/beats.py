"""节拍卡 API（方案 §3.3）：节点的场景/节拍清单。

作者侧的四个端点没有 AI、没有门禁：

- `GET /projects/{id}/nodes/{node_id}/beats` 列表
- `POST /projects/{id}/nodes/{node_id}/beats` 新建（追加到末尾）
- `PATCH /projects/{id}/beats/{beat_id}` 改
- `DELETE /projects/{id}/beats/{beat_id}` 删

另有两个 AI 端点，形状与大纲生成一致——**先预览、再应用**：

- `POST /projects/{id}/nodes/{node_id}/beats:generate` 只返回预览，一条都不写库
- `POST /projects/{id}/nodes/{node_id}/beats:apply` 把作者勾选的条目落库（来源写死 ai）
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.beats import BEATS_MAX_OUTPUT_TOKENS, BEATS_MIN_COUNT, build_beats_prompt
from app.llm.generation_settings import apply_generation_settings
from app.models import BeatCard, Node, Project
from app.path_service import compute_path_to_node
from app.schemas import (
    BeatApplyRequest,
    BeatCardCreate,
    BeatCardRead,
    BeatCardUpdate,
    BeatGenerateRead,
    BeatGenerateRequest,
    BeatGeneratedItem,
    BeatList,
    BeatReorderRequest,
    GenerationMeta,
)
from app.services import ai_cancel, beats

router = APIRouter(prefix="/projects", tags=["beats"])


def _project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _node_or_404(session: Session, project_id: str, node_id: str) -> Node:
    """节点必须属于这个项目；跨项目一律 404，不泄露别的项目结构。"""
    node = session.get(Node, node_id)
    if node is None or node.project_id != project_id:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


def _beat_or_404(session: Session, project_id: str, beat_id: str) -> BeatCard:
    beat = session.get(BeatCard, beat_id)
    if beat is None or beat.project_id != project_id:
        raise AppError(404, "BEAT_NOT_FOUND", "节拍卡不存在")
    return beat


def _generate_json(
    *,
    project_id: str,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
    task: str,
) -> tuple[Any, GenerationMeta]:
    """调用一次 JSON 生成；结果只预览，不写项目表。"""
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project_id,
            max_output_tokens=min(
                settings.max_output_tokens, BEATS_MAX_OUTPUT_TOKENS
            ),
            deadline=time.monotonic() + settings.ai_request_deadline_seconds,
        )
        parsed, result = service.generate_json(
            endpoint=endpoint,
            system=system,
            user=user,
            task=task,
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    if not isinstance(parsed, dict):
        raise AppError(502, "LLM_INVALID_SCHEMA", "模型返回的结构不是对象", True)

    return parsed, GenerationMeta(
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
    )


@router.get("/{project_id}/nodes/{node_id}/beats", response_model=BeatList)
def list_beats(
    project_id: str,
    node_id: str,
    session: Session = Depends(get_db),
) -> BeatList:
    """某节点的节拍卡列表。"""
    _project_or_404(session, project_id)
    _node_or_404(session, project_id, node_id)
    items = beats.list_beats(session, node_id)
    return BeatList(items=[beats.to_read(item) for item in items], total=len(items))


@router.post(
    "/{project_id}/nodes/{node_id}/beats",
    response_model=BeatCardRead,
    status_code=status.HTTP_201_CREATED,
)
def create_beat(
    project_id: str,
    node_id: str,
    payload: BeatCardCreate,
    session: Session = Depends(get_db),
) -> BeatCardRead:
    """新建一张节拍卡，追加到该节点卡列表末尾。"""
    project = _project_or_404(session, project_id)
    node = _node_or_404(session, project_id, node_id)
    beat = beats.create_beat(session, project, node, payload)
    return beats.to_read(beat)


@router.patch("/{project_id}/beats/{beat_id}", response_model=BeatCardRead)
def update_beat(
    project_id: str,
    beat_id: str,
    payload: BeatCardUpdate,
    session: Session = Depends(get_db),
) -> BeatCardRead:
    """改一张节拍卡；只传要改的字段。"""
    _project_or_404(session, project_id)
    beat = _beat_or_404(session, project_id, beat_id)
    return beats.to_read(beats.update_beat(session, beat, payload))


@router.delete("/{project_id}/beats/{beat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_beat(
    project_id: str,
    beat_id: str,
    session: Session = Depends(get_db),
) -> Response:
    """删一张节拍卡。"""
    _project_or_404(session, project_id)
    beat = _beat_or_404(session, project_id, beat_id)
    beats.delete_beat(session, beat)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/nodes/{node_id}/beats:reorder", response_model=BeatList
)
def reorder_beats(
    project_id: str,
    node_id: str,
    payload: BeatReorderRequest,
    session: Session = Depends(get_db),
) -> BeatList:
    """按给定顺序重排该节点的全部节拍卡（必须传全量 id）。"""
    _project_or_404(session, project_id)
    _node_or_404(session, project_id, node_id)
    items = beats.reorder(session, node_id, payload.ids)
    return BeatList(items=[beats.to_read(item) for item in items], total=len(items))


@router.post(
    "/{project_id}/nodes/{node_id}/beats:generate",
    response_model=BeatGenerateRead,
    tags=["generation"],
)
def generate_beats(
    project_id: str,
    node_id: str,
    payload: BeatGenerateRequest,
    session: Session = Depends(get_db),
) -> BeatGenerateRead:
    """AI 生成这一章的节拍清单；**只预览，一条都不写库**。

    读故事事实、项目设定、当前节点与本章已有的节拍卡；有效条目不足时
    直接报 502 `BEATS_TOO_FEW`，由作者重试。
    """
    project = _project_or_404(session, project_id)
    node = _node_or_404(session, project_id, node_id)
    path = compute_path_to_node(session, project, node)
    existing = [item.title for item in beats.list_beats(session, node_id)]
    system, user = build_beats_prompt(
        project=project,
        node=node,
        active_path=path,
        instruction=payload.instruction,
        existing=existing,
    )
    user = apply_generation_settings(
        user, session, project, allowed_node_ids={item.id for item in path if item.id != node.id},
    )

    with ai_cancel.track(payload.request_id):
        data, meta = _generate_json(
            project_id=project_id,
            session=session,
            endpoint="beats:generate",
            system=system,
            user=user,
            task="beats",
        )
    items, warnings = beats.normalize_generated(data)
    if len(items) < BEATS_MIN_COUNT:
        raise AppError(
            502,
            "BEATS_TOO_FEW",
            f"模型只返回 {len(items)} 条可用节拍；请重试",
            True,
        )
    return BeatGenerateRead(
        items=[BeatGeneratedItem(**item) for item in items],
        warnings=warnings,
        meta=meta,
    )


@router.post("/{project_id}/nodes/{node_id}/beats:apply", response_model=BeatList)
def apply_beats(
    project_id: str,
    node_id: str,
    payload: BeatApplyRequest,
    session: Session = Depends(get_db),
) -> BeatList:
    """把预览里作者勾选的条目落库。

    来源不由客户端决定：单卡创建端点固定 human，这里固定 ai。
    但要清楚这条端点收的是**客户端提交的条目**——它标的是「经 AI 生成
    流程落库」，不是内容来源的证明。真要证明来源，得由服务端记住上一次
    生成的结果并只接受它的子集；本期不做。
    """
    project = _project_or_404(session, project_id)
    node = _node_or_404(session, project_id, node_id)
    beats.apply_items(session, project, node, payload.items)
    items = beats.list_beats(session, node_id)
    return BeatList(items=[beats.to_read(item) for item in items], total=len(items))
