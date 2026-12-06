"""章节状态摘要 API（方案 §4 C2）：生成与读取。

只有两个端点，都挂在节点上：

- `GET /nodes/{id}/summary`：读最近一条（含 stale，作者要能看到「已过期」）；
- `POST /nodes/{id}/summary`：生成一条；同一份正文（hash 相同）直接复用，不再调模型。

摘要是派生内容：不写正文、不写版本、不进台账；正文一变它自动变 stale。
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.llm import LLMService, build_provider
from app.models import Node, Project
from app.revisions import list_revisions
from app.schemas import GenerationMeta, SummaryGenerateRead, SummaryRead
from app.services import ai_cancel, summaries

router = APIRouter(prefix="/nodes", tags=["summaries"])


def _node_or_404(session: Session, node_id: str) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise AppError(404, "NODE_NOT_FOUND", "节点不存在")
    return node


@router.get("/{node_id}/summary", response_model=SummaryRead | None)
def get_summary(
    node_id: str,
    session: Session = Depends(get_db),
):
    """读最近一条摘要；没有就返回 null（前端据此显示「未生成」）。"""
    _node_or_404(session, node_id)
    row = summaries.latest_summary(session, node_id)
    if row is None:
        return None
    return SummaryRead(**summaries.as_read(row))


@router.post("/{node_id}/summary", response_model=SummaryGenerateRead)
def generate_summary(
    node_id: str,
    session: Session = Depends(get_db),
) -> SummaryGenerateRead:
    """生成章节摘要；同一份正文已生成过就直接复用（不调模型）。"""
    node = _node_or_404(session, node_id)
    project = session.get(Project, node.project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")

    body = (node.content or "").strip()
    if len(body) < summaries.MIN_CONTENT_CHARS:
        raise AppError(
            422,
            "SUMMARY_CONTENT_TOO_SHORT",
            f"正文不足 {summaries.MIN_CONTENT_CHARS} 字，暂不需要摘要",
            False,
        )

    existing = summaries.latest_summary(session, node.id)
    if existing is not None and summaries.is_fresh(existing, node):
        return SummaryGenerateRead(
            summary=SummaryRead(**summaries.as_read(existing)),
            reused=True,
        )

    low, high = summaries.target_range(len(body))
    system, user = summaries.build_prompt(node, low=low, high=high)
    settings = get_settings()
    provider = build_provider(settings)
    try:
        service = LLMService(
            provider=provider,
            session=session,
            project_id=project.id,
            max_output_tokens=min(settings.max_output_tokens, 1200),
            deadline=time.monotonic() + settings.ai_request_deadline_seconds,
        )
        parsed, result = service.generate_json(
            endpoint="node:summary",
            system=system,
            user=user,
            task="node_summary",
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    text, warnings = summaries.normalize(parsed, low=low, high=high)
    revisions = list_revisions(session, node.id, limit=1)
    revision_id = revisions[0].id if revisions else None
    row = summaries.store(
        session,
        project,
        node,
        summary=text,
        revision_id=revision_id,
    )
    session.commit()
    return SummaryGenerateRead(
        summary=SummaryRead(**summaries.as_read(row)),
        reused=False,
        warnings=warnings,
        meta=GenerationMeta(
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
        ),
    )
