"""作者全文搜索与安全替换 API（方案 §3.7）。

路径按项目分段，与现有路由一致：

- `GET  /projects/{project_id}/search`          全文搜索
- `POST /projects/{project_id}/search/preview`  替换预览（只读）
- `POST /projects/{project_id}/search/replace`  应用替换（逐章保存 + 批次）
- `POST /projects/{project_id}/search/batches/{batch_id}:revert`  一键撤销
- `GET  /projects/{project_id}/search/batches`  最近批次
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Project
from app.path_service import compute_active_path
from app.schemas import (
    ReplaceApplyRead,
    ReplaceApplyRequest,
    ReplaceBatchItemRead,
    ReplaceBatchRead,
    ReplaceItemResult,
    ReplacePreviewItem,
    ReplacePreviewRead,
    ReplacePreviewRequest,
    TextSearchHit,
    TextSearchRead,
)
from app.services import batch_replace, text_search

router = APIRouter(tags=["search"])


def _project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _active_path_ids(session: Session, project: Project) -> list[str]:
    """当前路径的节点 id（含未写正文的节点）。

    搜索范围默认是"当前路径"，但路径上可能有空章节——它们搜不出东西，
    交给搜索本身返回 0 命中即可，不做额外过滤。
    """
    return [item.id for item in compute_active_path(session, project.id)]


@router.get("/projects/{project_id}/search", response_model=TextSearchRead)
def search_text(
    project_id: str,
    q: str = Query(..., min_length=1, description="关键词"),
    scope: str = Query("path", pattern="^(path|all|history)$"),
    include_history: bool = Query(False),
    case_sensitive: bool = Query(False),
    limit: int = Query(text_search.MAX_HITS, ge=1, le=text_search.MAX_HITS),
    session: Session = Depends(get_db),
) -> TextSearchRead:
    """全文搜索。

    `scope=path`（默认）只搜当前路径；`all` 搜所有分支；`history` 等价于
    `all` + 查历史版本。`include_history` 可单独开，用于"只搜当前路径的历史"。
    """
    project = _project_or_404(session, project_id)
    # 只有 scope="path" 才会用到路径 id；scope="history" 等价于 all + 历史，
    # 不需要先走一遍当前路径。
    path_ids = _active_path_ids(session, project) if scope == "path" else None
    outcome = text_search.search(
        session,
        project_id=project_id,
        query=q,
        scope=scope,  # type: ignore[arg-type]
        path_ids=path_ids,
        include_history=include_history,
        case_sensitive=case_sensitive,
        limit=limit,
    )
    return TextSearchRead(
        query=outcome.query,
        terms=outcome.terms,
        scope=outcome.scope,
        hits=[
            TextSearchHit(
                node_id=hit.node_id,
                node_title=hit.node_title,
                revision_id=hit.revision_id,
                source_kind=hit.source_kind,
                start=hit.start,
                end=hit.end,
                matched=hit.matched,
                excerpt=hit.excerpt,
                order_index=hit.order_index,
            )
            for hit in outcome.hits
        ],
        total=outcome.total,
        truncated=outcome.truncated,
        scanned_nodes=outcome.scanned_nodes,
    )


@router.post(
    "/projects/{project_id}/search/preview", response_model=ReplacePreviewRead
)
def preview_replace(
    project_id: str,
    payload: ReplacePreviewRequest,
    session: Session = Depends(get_db),
) -> ReplacePreviewRead:
    """替换预览：只读，不写库（方案「替换必须预览」）。"""
    _project_or_404(session, project_id)
    outcome = batch_replace.preview_replace(
        session,
        project_id=project_id,
        node_ids=payload.node_ids,
        find=payload.find,
        replace=payload.replace,
    )
    return ReplacePreviewRead(
        find=outcome.find,
        replace=outcome.replace,
        items=[
            ReplacePreviewItem(
                node_id=item.node_id,
                node_title=item.node_title,
                hits=item.hits,
                before_hash=item.before_hash,
                sample_before=item.sample_before,
                sample_after=item.sample_after,
                content_before=item.content_before,
                content_after=item.content_after,
            )
            for item in outcome.items
        ],
        total_hits=outcome.total_hits,
    )


@router.post(
    "/projects/{project_id}/search/replace", response_model=ReplaceApplyRead
)
def apply_replace(
    project_id: str,
    payload: ReplaceApplyRequest,
    session: Session = Depends(get_db),
) -> ReplaceApplyRead:
    """应用替换：逐章保存，任一失败即停下并返回部分成功报告。"""
    _project_or_404(session, project_id)
    expected = {
        item.node_id: item.expected_hits
        for item in payload.items
        if item.expected_hits is not None
    }
    outcome = batch_replace.apply_replace(
        session,
        project_id=project_id,
        items=[
            {"node_id": item.node_id, "before_hash": item.before_hash}
            for item in payload.items
        ],
        find=payload.find,
        replace=payload.replace,
        expected_hits={key: int(value) for key, value in expected.items()},
    )
    return ReplaceApplyRead(
        batch_id=outcome.batch_id,
        items=[
            ReplaceItemResult(
                node_id=item.node_id,
                node_title=item.node_title,
                replaced=item.replaced,
                status=item.status,
                revision_id=item.revision_id,
                ledger_job_id=item.ledger_job_id,
                error_code=item.error_code,
                error_message=item.error_message,
            )
            for item in outcome.items
        ],
        stopped_at=outcome.stopped_at,
        reverted=outcome.reverted,
    )


@router.post(
    "/projects/{project_id}/search/batches/{batch_id}:revert",
    response_model=ReplaceApplyRead,
)
def revert_batch(
    project_id: str,
    batch_id: str,
    session: Session = Depends(get_db),
) -> ReplaceApplyRead:
    """一键撤销：写回替换前正文，创建新 revision，不删历史。"""
    _project_or_404(session, project_id)
    outcome = batch_replace.revert_batch(
        session, project_id=project_id, batch_id=batch_id
    )
    return ReplaceApplyRead(
        batch_id=outcome.batch_id,
        items=[
            ReplaceItemResult(
                node_id=item.node_id,
                node_title=item.node_title,
                replaced=item.replaced,
                status=item.status,
                revision_id=item.revision_id,
                ledger_job_id=item.ledger_job_id,
                error_code=item.error_code,
                error_message=item.error_message,
            )
            for item in outcome.items
        ],
        stopped_at=outcome.stopped_at,
        reverted=True,
    )


@router.get(
    "/projects/{project_id}/search/batches", response_model=list[ReplaceBatchRead]
)
def list_batches(
    project_id: str,
    limit: int = Query(20, ge=1, le=100),
    session: Session = Depends(get_db),
) -> list[ReplaceBatchRead]:
    _project_or_404(session, project_id)
    return [
        ReplaceBatchRead(
            batch_id=entry["batch_id"],
            created_at=entry["created_at"],
            succeeded=entry["succeeded"],
            failed=entry["failed"],
            reverted=entry["reverted"],
            items=[
                ReplaceBatchItemRead(**item) for item in entry["items"]
            ],
        )
        for entry in batch_replace.list_batches(
            session, project_id=project_id, limit=limit
        )
    ]