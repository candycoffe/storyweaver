"""大纲 API（设计说明 12.14）：读取 / 整体保存 / AI 生成预览。

AI 只推进到预览：`outline:generate` 不写库，由前端「应用所选」回填草稿后
PUT 保存。大纲是方向不是锁死，这里没有任何阻断逻辑。
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.llm.generation_settings import apply_generation_settings
from app.llm.outline import (
    OUTLINE_MAX_OUTPUT_TOKENS,
    OUTLINE_MIN_COUNT,
    build_outline_prompt,
    render_repair_instruction,
)
from app.models import Project
from app.path_service import compute_active_path
from app.schemas import (
    GenerationMeta,
    OutlineGenerateRead,
    OutlineGenerateRequest,
    OutlineList,
    OutlineSaveRequest,
    load_json,
)
from app.services import ai_cancel, outline

router = APIRouter(prefix="/projects", tags=["outline"])


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _generate_json(
    *,
    project_id: str,
    session: Session,
    endpoint: str,
    system: str,
    user: str,
    task: str,
) -> tuple[Any, GenerationMeta]:
    """调用一次 JSON 生成；结果只预览，不写项目表。

    大纲输出很短，单独限制输出上限；并受全局 AI 并发与总时限约束。
    """
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project_id,
            max_output_tokens=min(
                settings.max_output_tokens, OUTLINE_MAX_OUTPUT_TOKENS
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


@router.get("/{project_id}/outline", response_model=OutlineList)
def get_outline(project_id: str, session: Session = Depends(get_db)) -> OutlineList:
    """大纲列表 + 每条下引用的节点。"""
    project = _get_project_or_404(session, project_id)
    return outline.read_outline(session, project)


@router.put("/{project_id}/outline", response_model=OutlineList)
def save_outline(
    project_id: str,
    payload: OutlineSaveRequest,
    session: Session = Depends(get_db),
) -> OutlineList:
    """整体保存：带 id 更新、不带 id 新增、缺席删除；节点归属随 `node_ids`。"""
    project = _get_project_or_404(session, project_id)
    return outline.save_outline(session, project, payload.items, payload.base_version)


@router.post(
    "/{project_id}/outline:generate",
    response_model=OutlineGenerateRead,
    tags=["generation"],
)
def generate_outline(
    project_id: str,
    payload: OutlineGenerateRequest,
    session: Session = Depends(get_db),
) -> OutlineGenerateRead:
    """AI 生成整部故事的大纲；只返回预览，不落库。

    读故事事实、标题/灵感、当前路径与 AI 写作设置；至少要有灵感或一句话梗概。
    有效条目不足时补全一次，仍不足返回 502 `OUTLINE_TOO_FEW`。
    """
    project = _get_project_or_404(session, project_id)
    bible = load_json(project.story_bible_json) or {}
    has_source = bool(
        (project.inspiration or "").strip() or str(bible.get("logline") or "").strip()
    )
    if not has_source:
        raise AppError(
            422,
            "OUTLINE_SOURCE_REQUIRED",
            "请先填写灵感 / 一句话故事，或先生成故事事实",
        )

    path = compute_active_path(session, project_id)
    system, user = build_outline_prompt(
        project=project, path=path, instruction=payload.instruction
    )
    user = apply_generation_settings(user, session, project, payload.settings)

    with ai_cancel.track(payload.request_id):
        data, meta = _generate_json(
            project_id=project_id,
            session=session,
            endpoint="outline:generate",
            system=system,
            user=user,
            task="outline",
        )
        items, warnings = outline.normalize_outline_result(data, path)
        if len(items) < OUTLINE_MIN_COUNT:
            if ai_cancel.is_cancelled(payload.request_id):
                raise AppError(499, "AI_CANCELLED", "生成已取消", False)
            data, meta = _generate_json(
                project_id=project_id,
                session=session,
                endpoint="outline:generate:repair",
                system=system,
                user=user + render_repair_instruction(len(items)),
                task="outline",
            )
            items, warnings = outline.normalize_outline_result(data, path)
            if len(items) < OUTLINE_MIN_COUNT:
                raise AppError(
                    502,
                    "OUTLINE_TOO_FEW",
                    f"模型只返回 {len(items)} 条有效大纲；请重试",
                    True,
                )

    return OutlineGenerateRead(
        items=outline.with_node_titles(items, path),
        warnings=warnings,
        meta=meta,
    )
