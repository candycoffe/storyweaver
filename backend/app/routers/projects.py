"""项目 API：列表（含统计）/ 新建 / 详情 / 更新 / 删除（设计说明 5.1）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Node, Project, Shot
from app.schemas import (
    ProjectCreate,
    ProjectList,
    ProjectRead,
    ProjectUpdate,
    dump_json,
    project_to_list_item,
    project_to_read,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def _get_project_or_404(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", "项目不存在")
    return project


@router.get("", response_model=ProjectList)
def list_projects(session: Session = Depends(get_db)) -> ProjectList:
    """项目列表，附带节点数与镜头数。"""
    node_counts = (
        select(Node.project_id, func.count(Node.id).label("node_count"))
        .group_by(Node.project_id)
        .subquery()
    )
    shot_counts = (
        select(Shot.project_id, func.count(Shot.id).label("shot_count"))
        .group_by(Shot.project_id)
        .subquery()
    )
    rows = session.execute(
        select(
            Project,
            func.coalesce(node_counts.c.node_count, 0),
            func.coalesce(shot_counts.c.shot_count, 0),
        )
        .outerjoin(node_counts, node_counts.c.project_id == Project.id)
        .outerjoin(shot_counts, shot_counts.c.project_id == Project.id)
        .order_by(Project.updated_at.desc(), Project.created_at.desc())
    ).all()

    items = [
        project_to_list_item(project, int(nodes), int(shots))
        for project, nodes, shots in rows
    ]
    return ProjectList(items=items, total=len(items))


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate, session: Session = Depends(get_db)
) -> ProjectRead:
    project = Project(
        title=payload.title,
        inspiration=payload.inspiration,
        theme=payload.theme,
    )
    session.add(project)
    session.commit()
    return project_to_read(project)


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: str, session: Session = Depends(get_db)) -> ProjectRead:
    return project_to_read(_get_project_or_404(session, project_id))


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    session: Session = Depends(get_db),
) -> ProjectRead:
    project = _get_project_or_404(session, project_id)
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)

    if "title" in data:
        # 标题列为 NOT NULL；显式传 null 视为参数错误，而不是清空。
        if data["title"] is None:
            raise AppError(422, "VALIDATION_ERROR", "标题不能为空")
        project.title = data.pop("title")

    if "inspiration" in data:
        project.inspiration = data.pop("inspiration")
    if "theme" in data:
        project.theme = data.pop("theme")
    if "writing_style" in data:
        project.writing_style_json = dump_json(data.pop("writing_style"))
    if "visual_style" in data:
        project.visual_style_json = dump_json(data.pop("visual_style"))
    if "story_bible" in data:
        project.story_bible_json = dump_json(data.pop("story_bible"))

    session.commit()
    return project_to_read(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, session: Session = Depends(get_db)) -> Response:
    """删除项目；节点、设定集、分镜由外键级联清理。"""
    project = _get_project_or_404(session, project_id)
    session.delete(project)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)