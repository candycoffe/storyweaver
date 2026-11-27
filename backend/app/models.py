"""SQLite 数据模型（对应设计说明第 4 节）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    REAL,
    Text,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_id() -> str:
    """生成 UUID v4 字符串主键。"""
    return str(uuid.uuid4())


def utc_now_iso() -> str:
    """生成 ISO 8601 UTC 时间串，如 `2026-11-24T15:00:00Z`。"""
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


class Base(DeclarativeBase):
    """所有模型的声明式基类。"""


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    inspiration: Mapped[Optional[str]] = mapped_column(Text)
    theme: Mapped[Optional[str]] = mapped_column(Text)
    writing_style_json: Mapped[Optional[str]] = mapped_column(Text)
    visual_style_json: Mapped[Optional[str]] = mapped_column(Text)
    story_bible_json: Mapped[Optional[str]] = mapped_column(Text)
    generation_settings_json: Mapped[Optional[str]] = mapped_column(Text)
    active_node_id: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )

    nodes: Mapped[list[Node]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Node(Base):
    __tablename__ = "nodes"
    __table_args__ = (
        CheckConstraint(
            "writing_mode IN ('ai','human','polish')",
            name="ck_nodes_writing_mode",
        ),
        CheckConstraint(
            "status IN ('candidate','selected','branch')",
            name="ck_nodes_status",
        ),
        Index(
            "ux_nodes_one_root",
            "project_id",
            unique=True,
            sqlite_where=text("parent_id IS NULL"),
        ),
        Index("ix_nodes_project", "project_id"),
        Index("ix_nodes_parent", "parent_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE")
    )
    selected_child_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    core: Mapped[Optional[str]] = mapped_column(Text)
    content: Mapped[Optional[str]] = mapped_column(Text)
    writing_mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="ai", server_default=text("'ai'")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="candidate", server_default=text("'candidate'")
    )
    source: Mapped[str] = mapped_column(
        Text, nullable=False, default="human", server_default=text("'human'")
    )
    generation_batch: Mapped[Optional[int]] = mapped_column(Integer)
    # 空树 AI 开篇用的临时根：只承载候选，不进入当前路径、计数与导出。
    is_placeholder: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_ending: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    order_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    position_x: Mapped[Optional[float]] = mapped_column(REAL)
    position_y: Mapped[Optional[float]] = mapped_column(REAL)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )

    project: Mapped[Project] = relationship(back_populates="nodes")
    parent: Mapped[Optional[Node]] = relationship(
        back_populates="children",
        remote_side=[id],
        foreign_keys=[parent_id],
    )
    children: Mapped[list[Node]] = relationship(
        back_populates="parent",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys=[parent_id],
    )
    revisions: Mapped[list[NodeRevision]] = relationship(
        back_populates="node",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class NodeRevision(Base):
    __tablename__ = "node_revisions"
    __table_args__ = (Index("ix_revisions_node", "node_id"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    node_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[Optional[str]] = mapped_column(Text)
    summary: Mapped[Optional[str]] = mapped_column(Text)
    core: Mapped[Optional[str]] = mapped_column(Text)
    content: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    node: Mapped[Node] = relationship(back_populates="revisions")


class SettingItem(Base):
    __tablename__ = "setting_items"
    __table_args__ = (
        CheckConstraint(
            "type IN ('character','scene','prop')",
            name="ck_setting_items_type",
        ),
        Index("ix_setting_project", "project_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    appearance: Mapped[Optional[str]] = mapped_column(Text)
    outfit: Mapped[Optional[str]] = mapped_column(Text)
    traits_json: Mapped[Optional[str]] = mapped_column(Text)
    three_view_prompt: Mapped[Optional[str]] = mapped_column(Text)
    view_prompts_json: Mapped[Optional[str]] = mapped_column(Text)
    reference_images_json: Mapped[Optional[str]] = mapped_column(Text)
    tags_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


class Shot(Base):
    __tablename__ = "shots"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('prompt','handoff','api')",
            name="ck_shots_mode",
        ),
        Index("ix_shots_project", "project_id"),
        Index("ix_shots_order", "project_id", "order_index"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    narration: Mapped[Optional[str]] = mapped_column(Text)
    visual_description: Mapped[Optional[str]] = mapped_column(Text)
    shot_type: Mapped[Optional[str]] = mapped_column(Text)
    angle: Mapped[Optional[str]] = mapped_column(Text)
    composition: Mapped[Optional[str]] = mapped_column(Text)
    lighting: Mapped[Optional[str]] = mapped_column(Text)
    mood: Mapped[Optional[str]] = mapped_column(Text)
    character_ids_json: Mapped[Optional[str]] = mapped_column(Text)
    scene_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("setting_items.id", ondelete="SET NULL")
    )
    positive_prompt: Mapped[Optional[str]] = mapped_column(Text)
    negative_prompt: Mapped[Optional[str]] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="prompt", server_default=text("'prompt'")
    )
    continuity_note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


class LLMCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="SET NULL")
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    completion_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    cost_estimate: Mapped[Optional[float]] = mapped_column(REAL)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class AppConfig(Base):
    __tablename__ = "app_config"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)