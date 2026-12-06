"""附件治理 API：孤儿附件预览与确认清理（方案 §9.3）。

为什么分两个端点：方案要求「先列预览，再确认执行」。预览是只读的，
执行必须带 `confirm=true` 且只删请求里列出的路径——执行时还会重算一次
引用集，预览之后被重新引用的文件一律跳过，不删。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Project
from app.schemas import (
    AttachmentCleanupRead,
    AttachmentCleanupRequest,
    AttachmentCleanupSkipped,
    AttachmentFileRead,
    AttachmentOrphanPreviewRead,
)
from app.services import attachments

router = APIRouter(tags=["attachments"])


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


@router.get(
    "/projects/{project_id}/attachments:orphans",
    response_model=AttachmentOrphanPreviewRead,
)
def preview_orphan_attachments(
    project_id: str,
    session: Session = Depends(get_db),
) -> AttachmentOrphanPreviewRead:
    """列出孤儿附件（只读，不删任何东西）。

    「孤儿」= 磁盘上有、数据库里没有任何引用。`missing` 反过来：数据库引用
    还在、文件没了——那是数据缺口，清理流程不碰它，但要让人看见。
    """
    _get_project_or_404(session, project_id)
    result = attachments.scan(session, project_id)
    referenced_files = result.referenced_files
    return AttachmentOrphanPreviewRead(
        files=len(result.files),
        referenced=len(referenced_files),
        referenced_bytes=sum(item.bytes for item in referenced_files),
        orphans=[
            AttachmentFileRead(
                path=item.relative, bytes=item.bytes, modified_at=item.modified_at
            )
            for item in result.orphans
        ],
        orphan_bytes=sum(item.bytes for item in result.orphans),
        missing=result.missing,
    )


@router.post(
    "/projects/{project_id}/attachments:orphans:cleanup",
    response_model=AttachmentCleanupRead,
)
def cleanup_orphan_attachments(
    project_id: str,
    payload: AttachmentCleanupRequest,
    session: Session = Depends(get_db),
) -> AttachmentCleanupRead:
    """按预览结果清理孤儿附件；必须显式 `confirm=true`。

    只删 `paths` 里列出的文件。没列到的孤儿不动——预览时用户可能只勾了
    一部分，执行端点不能替他把剩下的也删了。
    """
    _get_project_or_404(session, project_id)
    if not payload.confirm:
        raise AppError(
            400,
            "CONFIRMATION_REQUIRED",
            "清理前需要确认：请先预览，再勾选要清理的文件并确认",
            False,
        )
    outcome = attachments.cleanup_orphans(session, project_id, payload.paths)
    return AttachmentCleanupRead(
        deleted=outcome.deleted,
        skipped=[
            AttachmentCleanupSkipped(path=path, reason=reason)
            for path, reason in outcome.skipped
        ],
        freed_bytes=outcome.freed_bytes,
    )
