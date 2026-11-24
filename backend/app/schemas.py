"""项目相关请求/响应模型。

JSON 列（文风卡、画风卡、故事圣经）在数据库里存 TEXT；API 层暴露为对象，
避免前端自行解析字符串。
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models import Project


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    inspiration: str | None = None
    theme: str | None = None

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("标题不能为空")
        return value


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    inspiration: str | None = None
    theme: str | None = None
    writing_style: dict[str, Any] | None = None
    visual_style: dict[str, Any] | None = None
    story_bible: dict[str, Any] | None = None

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("标题不能为空")
        return value


class ProjectRead(BaseModel):
    id: str
    title: str
    inspiration: str | None
    theme: str | None
    writing_style: dict[str, Any] | None
    visual_style: dict[str, Any] | None
    story_bible: dict[str, Any] | None
    active_node_id: str | None
    created_at: str
    updated_at: str


class ProjectListItem(ProjectRead):
    node_count: int
    shot_count: int


class ProjectList(BaseModel):
    items: list[ProjectListItem]
    total: int


def load_json(raw: str | None) -> dict[str, Any] | None:
    """TEXT 列里的 JSON 解析为对象；空值或脏数据按 None 处理。"""
    if not raw:
        return None
    try:
        loaded = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def dump_json(value: dict[str, Any] | None) -> str | None:
    """对象序列化为 TEXT 列；None 原样返回。"""
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def project_to_read(project: Project) -> ProjectRead:
    return ProjectRead(
        id=project.id,
        title=project.title,
        inspiration=project.inspiration,
        theme=project.theme,
        writing_style=load_json(project.writing_style_json),
        visual_style=load_json(project.visual_style_json),
        story_bible=load_json(project.story_bible_json),
        active_node_id=project.active_node_id,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def project_to_list_item(
    project: Project, node_count: int, shot_count: int
) -> ProjectListItem:
    base = project_to_read(project)
    return ProjectListItem(
        **base.model_dump(), node_count=node_count, shot_count=shot_count
    )