"""外部稿件导入 API（方案 §3.11 后半段）：先预览章节映射，再落库。

两个端点，形状与大纲生成一致——**先看再写**：

- `POST /projects/{id}/import:text:preview`：上传文件，只解析不写库；
- `POST /projects/{id}/import:text:apply`：作者确认后的章节整批落成一个事务。

为什么不做成一次上传就入库：切章规则（标题 / 章节关键字 / 空行）对排版很敏感，
作者必须先看到「切成了哪几章、标题是什么」再决定——猜错一次就要删一堆节点。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Project
from app.path_service import compute_active_path
from app.schemas import (
    IMPORT_MAX_BYTES,
    ImportApplyRead,
    ImportApplyRequest,
    ImportChapterRead,
    ImportPreviewRead,
)
from app.services import text_import

router = APIRouter(prefix="/projects", tags=["import"])


def _project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


def _decode(raw: bytes) -> str:
    """按 UTF-8 解码；失败时提示换编码，不猜。"""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise AppError(
                422,
                "IMPORT_ENCODING",
                "文件不是 UTF-8 或 GB18030 编码；请另存为 UTF-8 后重试",
                False,
            ) from exc


@router.post("/{project_id}/import:text:preview", response_model=ImportPreviewRead)
async def preview_text_import(
    project_id: str,
    file: UploadFile = File(...),
    format: str = Query(default="auto", pattern="^(auto|txt|md)$"),
    session: Session = Depends(get_db),
) -> ImportPreviewRead:
    """解析上传的稿件并返回章节预览；**不写库**。"""
    _project_or_404(session, project_id)
    raw = await file.read()
    if len(raw) > IMPORT_MAX_BYTES:
        raise AppError(
            413,
            "IMPORT_TOO_LARGE",
            f"文件超过 {IMPORT_MAX_BYTES // (1024 * 1024)} MB；请先拆分后再导入",
            False,
        )
    text = _decode(raw)
    parsed = text_import.parse_chapters(text, fmt=format)
    return ImportPreviewRead(
        chapters=[
            ImportChapterRead(
                index=item.index,
                title=item.title,
                chars=item.chars,
                preview=item.preview(),
                content=item.content,
                truncated=item.truncated,
            )
            for item in parsed.chapters
        ],
        detected=parsed.detected,
        warnings=parsed.warnings,
        total_chars=sum(item.chars for item in parsed.chapters),
    )


@router.post(
    "/{project_id}/import:text:apply",
    response_model=ImportApplyRead,
    status_code=status.HTTP_201_CREATED,
)
def apply_text_import(
    project_id: str,
    payload: ImportApplyRequest,
    session: Session = Depends(get_db),
) -> ImportApplyRead:
    """把作者确认后的章节整批落成节点链；**一个事务，要么全成要么全不成**。"""
    project = _project_or_404(session, project_id)
    created = text_import.apply_chapters(
        session,
        project,
        [item.model_dump() for item in payload.chapters],
        mode=payload.mode,
    )
    path = compute_active_path(session, project.id)
    return ImportApplyRead(
        node_ids=[node.id for node in created],
        active_path=[node.id for node in path],
        mode=payload.mode,
        revisions_created=0,
        ledger_sync_queued=0,
    )
