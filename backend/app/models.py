"""SQLite 数据模型（对应设计说明第 4 节）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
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


# `OutlineItem` 有一个列叫 `text`，类体里再调用 sqlalchemy `text()` 会被列属性遮住，
# 所以 server_default 在模块级先算好。
ZERO_DEFAULT_SQL = text("0")


def utc_edit_revision() -> str:
    """Microsecond write identity for optimistic locking of setting/shot rows."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
HUMAN_SOURCE_SQL = text("'human'")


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
    # 12.13：故事事实的审计元信息（计划字段、retcon 起点、最近审计时间）。
    story_bible_meta_json: Mapped[Optional[str]] = mapped_column(Text)
    generation_settings_json: Mapped[Optional[str]] = mapped_column(Text)
    # 12.15：分镜画幅（写入每镜提示词第 1 块）与风格尾缀覆盖值。
    aspect_ratio: Mapped[str] = mapped_column(
        Text, nullable=False, default="9:16", server_default=text("'9:16'")
    )
    shots_style_suffix: Mapped[Optional[str]] = mapped_column(Text)
    active_node_id: Mapped[Optional[str]] = mapped_column(Text)
    # 多用户（V2）：项目归属。本地单用户模式写 NULL；multi_user 模式下
    # 新建项目一律写入当前用户，列表按此列过滤。
    # ON DELETE SET NULL：删账号时项目先转交管理员（服务层保证），
    # 万一漏了也不会连带删掉用户的作品。
    user_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # 3.10：作品库状态。归档 = status 变成 archived，而不是删数据；
    # 永久删除仍是 DELETE。取值由 API 层 `ProjectStatus` 把关。
    #
    # 为什么不加 CheckConstraint：老库只能 `ALTER TABLE ADD COLUMN`，
    # SQLite 不支持给已有列补约束，于是会出现「新库有约束、老库没有」的
    # 假象——测试在新库上通过、线上老库不拦。要么两边都不加（依赖 API
    # 层），要么写一次整表重建。这里选前者：状态是纯展示分类，不值得
    # 为它冒搬数据的风险。
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="writing", server_default=text("'writing'")
    )
    # 3.10：用户自定义标签（JSON 数组）。默认空数组而不是 NULL，
    # 让「有没有打过标签」只需判长度、不必判 NULL。
    tags_json: Mapped[Optional[str]] = mapped_column(Text, default="[]")
    # 3.1：起步入口的两个可选分流。
    #
    # `work_type` 是**引导**而不是约束：短篇只提示「核心人物/核心冲突/
    # 变化或结尾」，长篇提示「主线/阶段目标/支线」，都不改变底层数据模型
    # ——节点、大纲、分镜一套结构。空串表示「还没选」，列表与设置页都按
    # 不限定处理，绝不因为它是空就拒绝生成。
    work_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    # `guidance` = 'guided' | 'direct'；空串表示未表态。
    # 存它的唯一用途是「下次进来还按上次的方式」；不参与任何生成逻辑。
    guidance: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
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
    content_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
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
        Index("ix_nodes_outline_item", "outline_item_id"),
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
    # 12.14：节点属于大纲第几条；一条大纲由多个节点共同完成。
    outline_item_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("outline_items.id", ondelete="SET NULL")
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




class InspirationCard(Base):
    """灵感卡（方案 §3.2）：作者的原始素材，AI 只读不写。

    三个硬规则：

    1. **原文不动**——`content` 存作者写下的原句，任何 AI 改写都另起候选，
       不覆盖这张卡。方案把「AI 覆盖原始点子」列为这一节的首要风险。
    2. **归档而不删除**——灵感的价值在于「当时想到过」；归档后不再出现在
       默认列表与随机组合里，但数据留着，能随时恢复。
    3. **只有作者的选择才进故事事实**——这里不写 projects.inspiration、
       不写故事事实；填进设置页仍需作者点保存。
    """

    __tablename__ = "inspiration_cards"
    __table_args__ = (
        CheckConstraint("source IN ('ai','human')", name="ck_inspiration_cards_source"),
        CheckConstraint(
            "status IN ('active','archived')", name="ck_inspiration_cards_status"
        ),
        CheckConstraint(
            "kind IN ('seed','what_if','combo')",
            name="ck_inspiration_cards_kind",
        ),
        Index("ix_inspiration_cards_project", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    # seed = 一句话灵感/碎片；what_if = 「如果……会怎样」；combo = 随机组合出来的提示。
    kind: Mapped[str] = mapped_column(
        Text, nullable=False, default="seed", server_default=text("'seed'")
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    # 组合卡记下用的是哪几张卡；其余类型为空数组。
    derived_from_json: Mapped[Optional[str]] = mapped_column(Text, default="[]")
    source: Mapped[str] = mapped_column(
        Text, nullable=False, default="human", server_default=HUMAN_SOURCE_SQL
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


class BeatCard(Base):
    """节拍卡（方案 §3.3）：挂在节点上的轻量场景/节拍清单。

    一张卡 = 一行（类型 + 一句话 + 可选补充 + 状态），是**作者自己的规划视图**：
    未完成的节拍可进入起草 prompt 作为软参考；不参与冲突检测、不进入润色，
    也不阻断任何生成流程。按不按节拍写仍由作者确认。

    `kind` 只做展示分类（场景/节拍/信息/转折/冲突/钩子），不参与计算；
    `status` 三态：planned（计划）/ done（已写）/ skipped（略过）。
    `source` 区分作者手写与 AI 生成，界面据此标注来源。
    """

    __tablename__ = "beat_cards"
    __table_args__ = (
        CheckConstraint("source IN ('ai','human')", name="ck_beat_cards_source"),
        CheckConstraint(
            "status IN ('planned','done','skipped')", name="ck_beat_cards_status"
        ),
        Index("ix_beat_cards_node", "node_id", "order_index"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    order_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=ZERO_DEFAULT_SQL
    )
    kind: Mapped[str] = mapped_column(
        Text, nullable=False, default="beat", server_default=text("'beat'")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="planned", server_default=text("'planned'")
    )
    source: Mapped[str] = mapped_column(
        Text, nullable=False, default="human", server_default=HUMAN_SOURCE_SQL
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )




class NodeSummary(Base):
    """章节状态摘要（方案 §4 C2）：用于检索导航的派生内容。

    三条边界：

    1. **它是派生的**——`source_hash` 记录基于哪一版正文；正文一变就标 `stale`，
       不覆盖、不静默沿用。
    2. **它不替代正文**：`source_type` 用 `summary`，检索里只作导航，不能当
       Canon 证据（不能用来证明「事实成立」）。
    3. **同 hash 复用**：同一份正文重复点生成不会重复调模型。
    """

    __tablename__ = "node_summaries"
    content_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    __table_args__ = (
        CheckConstraint("status IN ('active','stale')", name="ck_node_summaries_status"),
        Index("ix_node_summaries_node", "node_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    # 生成时对应的版本；版本被滚动清理后这里可能指向已删的行，故不加外键。
    revision_id: Mapped[Optional[str]] = mapped_column(Text)
    # 正文内容 hash：判断「同一份正文」与「正文已变」的唯一依据。
    source_hash: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    source_refs_json: Mapped[Optional[str]] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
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
    # 写入顺序：`created_at` 只精确到秒，同一秒内的多次保存无法靠时间排序，
    # 而 id 是随机 UUID；没有这个序号时「新的在前」在快照/连续保存时会错乱。
    seq: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    node: Mapped[Node] = relationship(back_populates="revisions")


class OutlineItem(Base):
    """大纲条目（设计说明 12.14）：一句话一段、按顺序排列；一条由多个节点完成。

    节点通过 `nodes.outline_item_id` 指向这里；删除条目时节点自动变为未归属。
    """

    __tablename__ = "outline_items"
    __table_args__ = (
        CheckConstraint("source IN ('ai','human')", name="ck_outline_items_source"),
        Index("ix_outline_items_project", "project_id", "order_index"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    order_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=ZERO_DEFAULT_SQL
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(
        Text, nullable=False, default="human", server_default=HUMAN_SOURCE_SQL
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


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
    # 12.15：连戏锁词表。跨镜一致性靠「锁定词原样粘贴」，不靠「保持一致」这种空话。
    # [{"id":"LOCK-LINMO-COAT","label":"林默·藏青呢大衣",
    #   "words":"navy wool overcoat, dark grey scarf","controls":["服装","体态"]}]
    lock_words_json: Mapped[Optional[str]] = mapped_column(Text)
    tags_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_edit_revision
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
    # 12.15：分镜结构化字段。全部可空，旧数据不受影响。
    scene_no: Mapped[Optional[int]] = mapped_column(Integer)
    beat: Mapped[Optional[str]] = mapped_column(Text)
    camera_motion: Mapped[Optional[str]] = mapped_column(Text)
    focal_length: Mapped[Optional[str]] = mapped_column(Text)
    start_state: Mapped[Optional[str]] = mapped_column(Text)
    end_state: Mapped[Optional[str]] = mapped_column(Text)
    prompt_blocks_json: Mapped[Optional[str]] = mapped_column(Text)
    checks_json: Mapped[Optional[str]] = mapped_column(Text)
    reference_bindings_json: Mapped[Optional[str]] = mapped_column(Text)
    approved_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_edit_revision
    )


class ShotPlanJob(Base):
    """后台分批拆镜任务（总方案 §7.1）。

    为什么必须后台跑：5 节点/批最坏 5400 tok、单次 67.5s，超过
    `llm_timeout_seconds=60`；同步接口会直接超时。3 节点/批最坏 3240 tok、
    单次约 45s，留有余量。

    `completed_batches` 是断点续跑的唯一依据：进程重启后从这一批之后补跑，
    已落库的批次不重做，避免重复镜头。
    """

    __tablename__ = "shot_plan_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','running','succeeded','failed','partial','cancelled')",
            name="ck_plan_jobs_status",
        ),
        Index("ix_plan_jobs_project", "project_id", "status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    # 进度：批次是唯一可续跑的粒度。
    total_batches: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    completed_batches: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    total_shots: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # 批次路径快照：节点 id 列表。任务期间路径改了 → 结果作废，不写库。
    path_json: Mapped[Optional[str]] = mapped_column(Text)
    # replace=true 会先删旧镜头；false 追加。
    replace_existing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="handoff", server_default=text("'handoff'")
    )
    instruction: Mapped[Optional[str]] = mapped_column(Text)
    # token 预算与轮次用尽后的 partial 标记。
    token_budget: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60000, server_default=text("60000")
    )
    tokens_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error_code: Mapped[Optional[str]] = mapped_column(Text)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[Optional[str]] = mapped_column(Text)
    heartbeat_at: Mapped[Optional[str]] = mapped_column(Text)
    # 需要人工确认的镜头数（多轮修复后仍有 ERROR）。
    needs_review: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    result_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    finished_at: Mapped[Optional[str]] = mapped_column(Text)


class LLMCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="SET NULL")
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    # Agent 归因列保留 nullable，旧调用日志不受影响。
    # SQLite cannot add a FK constraint via ALTER TABLE ADD COLUMN reliably.
    # Keep legacy attribution as nullable scalar IDs; new databases get the
    # Agent tables through create_all, existing DBs get the columns in init_db.
    run_id: Mapped[Optional[str]] = mapped_column(Text)
    step_id: Mapped[Optional[str]] = mapped_column(Text)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    completion_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    cost_estimate: Mapped[Optional[float]] = mapped_column(REAL)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class AgentConversation(Base):
    """项目级 Agent 对话容器；项目删除时级联清除。"""

    __tablename__ = "agent_conversations"
    __table_args__ = (
        Index("ix_agent_conversations_project", "project_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(
        Text, nullable=False, default="新的创作任务"
    )
    created_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso
    )
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


class AgentRun(Base):
    """一次可由 UI 轮询、取消和恢复的 Agent 执行。"""

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','waiting_for_user','completed','partial','failed','cancelled')",
            name="ck_agent_runs_status",
        ),
        Index("ix_agent_runs_conversation", "conversation_id", "created_at"),
        Index("ix_agent_runs_project", "project_id", "status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("agent_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    user_goal: Mapped[str] = mapped_column(Text, nullable=False)
    target_node_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="queued", server_default=text("'queued'")
    )
    plan_json: Mapped[Optional[str]] = mapped_column(Text)
    current_step: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    cancel_requested: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    authorized_tools_json: Mapped[Optional[str]] = mapped_column(Text)
    write_scope_json: Mapped[Optional[str]] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_hash: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    max_tool_calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=16, server_default=text("16")
    )
    # 预算默认值按真实纵切校准，不再用方案 §4.7 的初始估值。
    #
    # 方案原文：「每个 Run 最多 8 轮 Agent 决策……每轮初始预算上限
    # 45,000 aggregate tokens；阶段 0 用现有 llm_calls 和一次真实纵切
    # 记录校准 P95，再决定是否调整。」这里是那次校准的结果。
    #
    # 校准过程（2026-12-05，真实 DeepSeek，`--fixture xiangyang`）：
    #   第一轮（8 轮 / 45k / 10 工具）：9 例里 8 例报 AGENT_TOOL_BUDGET，
    #     且工具序列**恰好停在 10**、决策只用了 11 轮——说明卡住的是工具
    #     数，不是轮次。完整流程本身要 8 步：快照 → 读源 → state →
    #     generate → check → review → revise → check，建提案是第 9 步，
    #     10 的上限只剩 1 步余量。
    #   第二轮（14 轮 / 120k / 16 工具）：工具不再是最先触顶的那一项。
    # 三个数必须一起放宽：只放宽其中一项，瓶颈会原样转移到另一项上。
    max_agent_decisions: Mapped[int] = mapped_column(
        Integer, nullable=False, default=14, server_default=text("14")
    )
    max_provider_calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=20, server_default=text("20")
    )
    # 120,000 是 45,000 的 2.7 倍，对应决策轮次 8→14 的同比例放宽；
    # 取整后仍远低于一次真实纵切中触顶组的 3 倍标准差外沿。
    max_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=120000, server_default=text("120000")
    )
    tool_calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    agent_decisions: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    provider_calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    prompt_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    deadline_at: Mapped[Optional[str]] = mapped_column(Text)
    resume_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    waiting_reason: Mapped[Optional[str]] = mapped_column(Text)
    # `final` 结束方式的答复正文。
    #
    # 为什么不复用 waiting_reason：两者语义相反。waiting_reason 是「我在等
    # 你回答」，final_answer 是「我说完了」。共用一列会让前端无法区分该弹
    # 输入框还是该展示结论文本，而且在 `final` 时把 waiting_reason 写成正文
    # 会让「是否在等待用户」这个判断依赖文本内容而不是状态。
    #
    # 为什么必须单独存：修复前 `final` 分支只把状态置为 completed，什么都没
    # 保存——用户点完发送后界面上看不到任何回答，只有一个「已完成」。这是
    # 真实用户会直接撞上的功能缺陷。
    final_answer: Mapped[Optional[str]] = mapped_column(Text)
    # 跨 Run 交接摘要（方案 §4.4 第 10 步 / C3）。存 JSON：目标、已确认、
    # 未决、已拒绝、下一步、来源 hash 与生成方式。
    #
    # 为什么存列而不是新表：一条 Run 只有一份「交接」，作者改完覆盖即可；
    # 开表会多一套 CRUD，却换不来任何查询能力。旧库由 init_db 补列。
    handoff_json: Mapped[Optional[str]] = mapped_column(Text)
    error_code: Mapped[Optional[str]] = mapped_column(Text)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[Optional[str]] = mapped_column(Text)
    heartbeat_at: Mapped[Optional[str]] = mapped_column(Text)
    finished_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso
    )
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


class AgentMessage(Base):
    """provider 协议消息原文；恢复时按 sequence 重放。"""

    __tablename__ = "agent_messages"
    __table_args__ = (
        Index("ix_agent_messages_run", "run_id", "sequence"),
        Index("ix_agent_messages_conversation", "conversation_id", "sequence"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey("agent_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("agent_runs.id", ondelete="CASCADE")
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    provider_message_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso
    )


class AgentDraft(Base):
    """Run 内的临时草稿与检查结果；确认提案前不进入 Node.content。"""

    __tablename__ = "agent_drafts"
    __table_args__ = (
        Index("ix_agent_drafts_run", "run_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        Text, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    base_content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_json: Mapped[Optional[str]] = mapped_column(Text)
    source_refs_json: Mapped[Optional[str]] = mapped_column(Text)
    checks_json: Mapped[Optional[str]] = mapped_column(Text)
    review_json: Mapped[Optional[str]] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso
    )


class AgentRunStep(Base):
    """给 UI 展示的时间线；不用于重建模型上下文。"""

    __tablename__ = "agent_run_steps"
    __table_args__ = (
        Index("ix_agent_run_steps_run", "run_id", "sequence"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        Text, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    tool_name: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    arguments_json: Mapped[Optional[str]] = mapped_column(Text)
    result_summary: Mapped[Optional[str]] = mapped_column(Text)
    source_refs_json: Mapped[Optional[str]] = mapped_column(Text)
    error_code: Mapped[Optional[str]] = mapped_column(Text)
    model: Mapped[Optional[str]] = mapped_column(Text)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    completion_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer)
    started_at: Mapped[Optional[str]] = mapped_column(Text)
    finished_at: Mapped[Optional[str]] = mapped_column(Text)


class AgentProposal(Base):
    """正式作品状态的待确认变更；确认前不写 Node.content。"""

    __tablename__ = "agent_proposals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('proposed','rejected','applied','stale')",
            name="ck_agent_proposals_status",
        ),
        Index("ix_agent_proposals_run", "run_id", "created_at"),
        Index("ix_agent_proposals_project", "project_id", "status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        Text, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="node_content"
    )
    target_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(
        Text, nullable=False, default="replace_content"
    )
    base_revision_id: Mapped[Optional[str]] = mapped_column(Text)
    base_content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    context_fingerprint: Mapped[Optional[str]] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    source_refs_json: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="proposed", server_default=text("'proposed'")
    )
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso
    )
    applied_at: Mapped[Optional[str]] = mapped_column(Text)


class AgentContextSnapshot(Base):
    """一次草稿生成的上下文快照（方案 C1）。

    只追加、不更新：同一 Run 里重复生成会留下多条，用于对比"两次生成看到
    的上下文差在哪"。`manifest_json` 与草稿共用同一套清单格式（v2），
    因此可以直接比对 `content_hash` 与 `reason`，不需要再引入第二种结构。
    """

    __tablename__ = "agent_context_snapshots"
    __table_args__ = (
        Index("ix_agent_context_snapshots_run", "run_id", "created_at"),
        Index("ix_agent_context_snapshots_project", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        Text, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    # 与 AgentProposal.context_fingerprint 同一个值，用于判定快照是否仍有效。
    context_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, nullable=False)
    # 装配策略：预算、模式、是否降级、excludes；排查"为什么这章被删"用。
    policy_json: Mapped[Optional[str]] = mapped_column(Text)
    # 来源摘录副本（方案 §4.6 / §9.2）：快照独有，不写进 manifest_json。
    # 放进独立列是为了保住「快照与草稿共用同一份清单」这条审计不变式：
    # manifest 记录的是"当时按什么规则装配"，摘录是"当时看到了什么原文"，
    # 两者的保留期不同（摘录 90 天后降为 hash-only，manifest 不删）。
    excerpt_json: Mapped[Optional[str]] = mapped_column(Text)
    # full / incomplete / purged：purged 表示已过保留窗口，只剩 hash 引用。
    excerpt_state: Mapped[str] = mapped_column(
        Text, nullable=False, default="full", server_default="full"
    )
    excerpt_purged_at: Mapped[Optional[str]] = mapped_column(Text)
    trigger: Mapped[str] = mapped_column(
        Text, nullable=False, default="generate_content_draft"
    )
    created_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso
    )




class User(Base):
    """账号（V2 多用户）：管理员 / 普通用户 / 游客。

    - 密码用标准库 scrypt 加盐散列，不存明文、不引第三方依赖；
    - role 只有三种：admin（管理全部账号与站点）、member（注册用户）、
      guest（一键游客，没有密码，可被管理员清理）；
    - status 为 disabled 时登录与既有会话都立即失效（resolve_session 校验）。
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('admin','member','guest')", name="ck_users_role"
        ),
        CheckConstraint(
            "status IN ('active','disabled')", name="ck_users_status"
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    display_name: Mapped[Optional[str]] = mapped_column(Text)
    # 游客没有密码：存空串而不是 NULL，登录校验时统一按「永远不匹配」处理。
    password_hash: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    role: Mapped[str] = mapped_column(
        Text, nullable=False, default="member", server_default=text("'member'")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    last_login_at: Mapped[Optional[str]] = mapped_column(Text)


class UserSession(Base):
    """登录会话：Cookie 里放随机 token，库里只存它的 SHA-256。

    这样即使数据库被读走，也拿不到可直接使用的 token；
    同时保留服务端踢人能力（删会话行即失效），比纯 JWT 更适合本项目。
    """

    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user", "user_id"),
        Index("ix_user_sessions_expires", "expires_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    last_seen_at: Mapped[Optional[str]] = mapped_column(Text)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)


class AppConfig(Base):
    __tablename__ = "app_config"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


# --- v0.2 叙事台账（设计说明第 4 节 / 12.3） ---
# 三张表都是「确认正文的派生数据」：确认后自动写入，无待确认/待裁决队列。
# 版本化靠 status=superseded + valid_to_node，而不是删除旧条目。


class NarrativeFact(Base):
    __tablename__ = "narrative_facts"
    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('character','scene','prop','world')",
            name="ck_facts_subject_type",
        ),
        CheckConstraint(
            "status IN ('active','superseded')", name="ck_facts_status"
        ),
        CheckConstraint(
            "confidence IN ('fact','inferred')", name="ck_facts_confidence"
        ),
        CheckConstraint(
            "source IN ('confirmed_text','model_declared','author')",
            name="ck_facts_source",
        ),
        Index("ix_facts_project", "project_id", "status"),
        Index("ix_facts_subject", "project_id", "subject_name"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    subject_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_id: Mapped[Optional[str]] = mapped_column(Text)
    subject_name: Mapped[str] = mapped_column(Text, nullable=False)
    predicate: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    valid_from_node: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    valid_to_node: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    confidence: Mapped[str] = mapped_column(
        Text, nullable=False, default="fact", server_default=text("'fact'")
    )
    evidence: Mapped[Optional[str]] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


class CharacterRelation(Base):
    __tablename__ = "character_relations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active','superseded')", name="ck_relations_status"
        ),
        Index("ix_relations_project", "project_id", "status"),
        Index("ix_relations_pair", "project_id", "a_name", "b_name"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    a_name: Mapped[str] = mapped_column(Text, nullable=False)
    b_name: Mapped[str] = mapped_column(Text, nullable=False)
    surface: Mapped[Optional[str]] = mapped_column(Text)
    true_relation: Mapped[Optional[str]] = mapped_column(Text)
    known_by_json: Mapped[Optional[str]] = mapped_column(Text)
    facade: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    evidence: Mapped[Optional[str]] = mapped_column(Text)
    valid_from_node: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    valid_to_node: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


class AiSlot(Base):
    """AI 并发槽位（多 worker）。

    固定 `size` 行，谁把某行的 holder 从 NULL 改成自己谁就能调用模型；
    expires_at 是崩溃兜底，过期后别人可以接手。
    """

    __tablename__ = "ai_slots"

    slot: Mapped[int] = mapped_column(Integer, primary_key=True)
    holder: Mapped[Optional[str]] = mapped_column(Text)
    expires_at: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class AiCancelFlag(Base):
    """跨进程取消标记（多 worker）。

    只在 lifespan 里 configure 了 session_factory 时写入；测试默认纯内存，
    行为与旧版一致。request_id 是前端每次生成带的请求 id，过期即失效。
    """

    __tablename__ = "ai_cancel_flags"
    __table_args__ = (Index("ix_ai_cancel_expires", "expires_at"),)

    request_id: Mapped[str] = mapped_column(Text, primary_key=True)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class LedgerSyncJob(Base):
    """正文保存后的台账同步任务（设计说明 12.12）。

    `pending/running` 任务在启动时补跑；同一章新保存会把旧任务标 `cancelled`。
    任务完成前校验节点当前正文 hash，不一致则丢弃，避免过期结果写库。
    """

    __tablename__ = "ledger_sync_jobs"
    content_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    claim_token: Mapped[Optional[str]] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint("mode IN ('gate','background')", name="ck_sync_jobs_mode"),
        CheckConstraint(
            "status IN ('pending','running','succeeded','failed','partial','cancelled')",
            name="ck_sync_jobs_status",
        ),
        Index("ix_sync_jobs_project", "project_id", "status"),
        Index("ix_sync_jobs_node", "node_id"),
        Index(
            "ux_sync_jobs_idempotency",
            "node_id",
            "idempotency_key",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    # 保存前旧正文的版本快照 id；新正文本身要到下一次保存才成为 revision。
    revision_id: Mapped[Optional[str]] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    # 本次保存携带的补丁指纹；stale/cancelled 完成时只清自己的 marker。
    patch_hash: Mapped[Optional[str]] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(
        Text, nullable=False, default="background", server_default=text("'background'")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error_code: Mapped[Optional[str]] = mapped_column(Text)
    last_error_message: Mapped[Optional[str]] = mapped_column(Text)
    next_retry_at: Mapped[Optional[str]] = mapped_column(Text)
    # 看门狗：进入 running 的时间与最近一次心跳；卡死任务据此判失败。
    started_at: Mapped[Optional[str]] = mapped_column(Text)
    heartbeat_at: Mapped[Optional[str]] = mapped_column(Text)
    # 幂等键不进入设计说明字段表，但「重复请求返回已有结果」需要可查询的落点。
    idempotency_key: Mapped[Optional[str]] = mapped_column(Text)
    # 部分成功：跳过条目数 + 计数快照，供台账页展示。
    skipped: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    result_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    finished_at: Mapped[Optional[str]] = mapped_column(Text)


class NarrativeEvent(Base):
    __tablename__ = "narrative_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('foreshadow','twist','reveal','payoff')",
            name="ck_events_kind",
        ),
        CheckConstraint(
            "state IN ('planned','planted','recovered')",
            name="ck_events_state",
        ),
        Index("ix_events_project", "project_id", "state"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    keywords_json: Mapped[Optional[str]] = mapped_column(Text)
    related_json: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[str] = mapped_column(
        Text, nullable=False, default="planned", server_default=text("'planned'")
    )
    planted_node: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    planned_reveal_node: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    recovered_node: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="SET NULL")
    )
    review_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_reviewed_at: Mapped[Optional[str]] = mapped_column(Text)
    defer_reason: Mapped[Optional[str]] = mapped_column(Text)
    evidence: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso
    )


# --- 3.7 作者批量替换（方案 §3.7） ---
#
# 为什么需要单独的表：方案要求「逐节点保存 + batch_id + 显式部分成功报告 +
# 一键撤销」。只靠 NodeRevision 无法表达「这一次替换涉及哪几章、每章替换
# 了几处、哪几章失败了、是否已撤销」——这些是**批次**的状态，不是单章的状态。
#
# 撤销不删历史，而是再写一次正文（走同一条 content_save），因此撤销本身也
# 会生成新 revision，可以再被撤销。表中 `reverted_at` 只用来防止重复撤销。


class BatchReplaceItem(Base):
    __tablename__ = "batch_replace_items"
    __table_args__ = (
        CheckConstraint(
            "status IN ('succeeded','failed','skipped')",
            name="ck_batch_items_status",
        ),
        Index("ix_batch_items_batch", "batch_id"),
        Index("ix_batch_items_node", "node_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(Text, nullable=False)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    node_title: Mapped[str] = mapped_column(Text, nullable=False)
    # 这一章替换了几处；0 表示"匹配数为 0，跳过"。
    replaced_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # 替换前的正文 hash，用于撤销时校验"这章之后没被别人改过"。
    before_hash: Mapped[str] = mapped_column(Text, nullable=False)
    after_hash: Mapped[Optional[str]] = mapped_column(Text)
    before_content: Mapped[str] = mapped_column(Text, nullable=False)
    after_content: Mapped[Optional[str]] = mapped_column(Text)
    # 保存后产生的 revision id：界面靠它跳转到版本历史。
    revision_id: Mapped[Optional[str]] = mapped_column(Text)
    ledger_job_id: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="succeeded", server_default=text("'succeeded'")
    )
    error_code: Mapped[Optional[str]] = mapped_column(Text)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    # 撤销时写下的新 revision（撤销也是"再写一次"，不是删除）。
    revert_revision_id: Mapped[Optional[str]] = mapped_column(Text)
    reverted_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class RevisionPin(Base):
    """被引用的正文版本，禁止滚动清理（评审 B1 的另一半）。

    `MAX_REVISIONS=10` 的裁剪原本只按时间删最旧的。问题在于：提案的
    `base_revision_id`、批次替换的 `revision_id`、快照引用的版本，都可能
    恰好被删掉，于是「提案 diff 对不上」「撤销点不到」这类问题在几天后
    才出现，且无法复现。

    做法不是提高上限（治不了根），而是**显式登记引用**：谁引用了某个
    revision 就写一行，裁剪时跳过有引用的行。引用释放（如提案被拒绝）
    时删掉对应行，让版本重新可被回收。

    `reason` 用短码而不是外键：引用方可能来自不同表（提案、批次、快照），
    统一外键会让删表顺序变成难题；短码 + `ref_id` 足够定位，且不阻塞
    业务表删除。
    """

    __tablename__ = "revision_pins"
    __table_args__ = (
        Index("ix_revision_pins_revision", "revision_id"),
        Index("ix_revision_pins_ref", "reason", "ref_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True, default=new_id)
    revision_id: Mapped[str] = mapped_column(
        Text, ForeignKey("node_revisions.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(
        Text, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False
    )
    # proposal / batch_replace / snapshot / manual
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    ref_id: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class LedgerStateChange(Base):
    """Append-only, branch-scoped versions of existing ledger identities.

    IDs of chapter scopes deliberately are not nullable foreign keys: a deleted
    chapter must not silently turn an old local version into a global one.
    """
    __tablename__ = "ledger_state_changes"
    __table_args__ = (Index("ix_ledger_state_project_entry", "project_id", "kind", "entry_id"),)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    entry_id: Mapped[str] = mapped_column(Text, nullable=False)
    scope_node: Mapped[Optional[str]] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    generation: Mapped[Optional[int]] = mapped_column(Integer)
    content_hash: Mapped[Optional[str]] = mapped_column(Text)
    evidence_start: Mapped[Optional[int]] = mapped_column(Integer)
    evidence_end: Mapped[Optional[int]] = mapped_column(Integer)
    invalidated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    quarantine_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
