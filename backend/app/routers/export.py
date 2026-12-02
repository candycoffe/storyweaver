"""导出 API：检查、Markdown 预览、md/json/zip 下载（设计说明 2.5 / 5.5 / 6）。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.export import collect_export_data, export_check, render_json, render_markdown
from app.models import Project
from app.schemas import ExportCheckRead
from app.services.handoff import build_handoff_zip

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
    force: bool = Query(default=False),
    session: Session = Depends(get_db),
) -> Response:
    project = _get_project_or_404(session, project_id)
    data = collect_export_data(session, project)

    # 12.15：有确定性阻断时拒绝导出，避免交付包默默缺场次。
    # `force=true` 让人在知情下仍可导出（前端弹窗二次确认）。
    if not force:
        check = export_check(data)
        if check["blocking_errors"]:
            raise AppError(
                422,
                "EXPORT_BLOCKED",
                "导出被阻断：" + "；".join(check["blocking_errors"][:5]),
                False,
            )

    if format == "md":
        content: bytes | str = render_markdown(data)
        media_type = "text/markdown; charset=utf-8"
        suffix = "md"
    elif format == "json":
        content = render_json(data)
        media_type = "application/json; charset=utf-8"
        suffix = "json"
    else:
        # 12.15：zip 改成交接包 v2（逐镜一页 + manifest + README）。
        # 大表给不了「逐镜出图」这件事，而交接包就是为它设计的。
        content = build_handoff_zip(data, export_check(data))
        media_type = "application/zip"
        suffix = "zip"

    filename = f"storyweaver-{project.id[:8]}.{suffix}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )