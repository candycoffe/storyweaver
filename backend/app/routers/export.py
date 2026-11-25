"""导出 API：检查、Markdown 预览、md/json/zip 下载（设计说明 2.5 / 5.5 / 6）。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.export import build_zip, collect_export_data, export_check, render_json, render_markdown
from app.models import Project
from app.schemas import ExportCheckRead

router = APIRouter(tags=["export"])


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


@router.get("/projects/{project_id}/export/check", response_model=ExportCheckRead)
def check_export(
    project_id: str, session: Session = Depends(get_db)
) -> ExportCheckRead:
    project = _get_project_or_404(session, project_id)
    data = collect_export_data(session, project)
    return ExportCheckRead(**export_check(data))


@router.get("/projects/{project_id}/export/preview")
def preview_export(
    project_id: str, session: Session = Depends(get_db)
) -> Response:
    project = _get_project_or_404(session, project_id)
    data = collect_export_data(session, project)
    return Response(
        content=render_markdown(data),
        media_type="text/markdown; charset=utf-8",
    )


@router.get("/projects/{project_id}/export")
def download_export(
    project_id: str,
    format: Literal["md", "json", "zip"] = Query(default="md"),
    session: Session = Depends(get_db),
) -> Response:
    project = _get_project_or_404(session, project_id)
    data = collect_export_data(session, project)

    if format == "md":
        content: bytes | str = render_markdown(data)
        media_type = "text/markdown; charset=utf-8"
        suffix = "md"
    elif format == "json":
        content = render_json(data)
        media_type = "application/json; charset=utf-8"
        suffix = "json"
    else:
        content = build_zip(data)
        media_type = "application/zip"
        suffix = "zip"

    filename = f"storyweaver-{project.id[:8]}.{suffix}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )