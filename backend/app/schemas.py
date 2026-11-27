"""项目与故事树请求/响应模型。

JSON 列（文风卡、画风卡、故事圣经）在数据库里存 TEXT；API 层暴露为对象，
避免前端自行解析字符串。节点的 `is_ending` 在库里是 0/1，API 层暴露为布尔值。
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.models import Node, NodeRevision, Project, SettingItem, Shot

WritingMode = Literal["ai", "human", "polish"]
NodeStatus = Literal["candidate", "selected", "branch"]
NodeSource = Literal["ai", "human"]
SettingType = Literal["character", "scene", "prop"]
ShotMode = Literal["prompt", "handoff", "api"]
ShotGenerateMode = Literal["prompt", "handoff"]


class GenerationSettings(BaseModel):
    """可选的 AI 写作设置；空项不进入提示词。"""

    presets: list[str] = Field(default_factory=list)
    # 新版只写 constraints；rules/limits 保留给旧项目与旧客户端。
    constraints: str | None = Field(default=None, max_length=4000)
    rules: str | None = Field(default=None, max_length=2000)
    limits: str | None = Field(default=None, max_length=2000)
    reference_text: str | None = Field(default=None, max_length=4000)
    reference_node_ids: list[str] = Field(default_factory=list)
    reference_setting_ids: list[str] = Field(default_factory=list)


class GenerationSettingsPreviewRead(BaseModel):
    """设置预览：返回真正会拼进 prompt 的文本块与计数。"""

    block: str
    counts: dict[str, int]


class StyleOptionBoardRead(BaseModel):
    id: str
    label: str
    kind: Literal["hard", "soft"]
    common_count: int
    options: list[str]


class StyleConflictRead(BaseModel):
    a: str
    b: str
    reason: str


class StyleOptionsRead(BaseModel):
    boards: list[StyleOptionBoardRead]
    prohibitions: list[str]
    default_prohibitions: list[str]
    conflicts: list[StyleConflictRead]


class StyleProfileMatchRequest(BaseModel):
    """AI 匹配的入参：允许带上未保存的参考片段与当前选择。"""

    reference: str = Field(min_length=1, max_length=3000)
    profile: dict[str, str] = Field(default_factory=dict)
    custom: dict[str, list[str]] = Field(default_factory=dict)
    prohibitions: list[str] = Field(default_factory=list)
    instruction: str | None = Field(default=None, max_length=500)


class StyleMatchBoardRead(BaseModel):
    board_id: str
    board_label: str
    kind: Literal["hard", "soft"]
    current: str | None = None
    recommended: str | None = None
    reason: str | None = None
    custom_nomination: str | None = None


class StyleProfileMatchRead(BaseModel):
    boards: list[StyleMatchBoardRead]
    prohibitions_add: list[str]
    sample: str | None = None
    meta: GenerationMeta


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    inspiration: str | None = None
    theme: str | None = None
    generation_settings: GenerationSettings | None = None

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
    generation_settings: GenerationSettings | None = None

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
    generation_settings: GenerationSettings | None
    active_node_id: str | None
    created_at: str
    updated_at: str


class ProjectListItem(ProjectRead):
    node_count: int
    shot_count: int


class ProjectList(BaseModel):
    items: list[ProjectListItem]
    total: int


class GenerationMeta(BaseModel):
    """一次生成调用的非敏感元信息，便于前端显示与排查。"""

    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    # 本次实际使用的文风卡指纹与采样参数；用于对照“生成用的是哪版卡”。
    style_hash: str | None = None
    temperature: float | None = None
    thinking: bool | None = None


class ContentGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    writing_mode: WritingMode | None = None
    # 生成前「写作方向」页选中的方向；只影响本次生成。
    direction: str | None = Field(default=None, max_length=500)
    # 用户在方向页明确选择「本次放宽」的规则 ID；只影响本次生成。
    relaxed_rule_ids: list[str] = Field(default_factory=list)
    # 预览模式只返回文本，不写回节点、不新增正文版本（正文页确认替换后手动保存）。
    preview: bool = False
    settings: GenerationSettings | None = None


class StoryBibleGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class StoryBibleGenerateRead(BaseModel):
    """生成结果只作为预览返回，不自动保存（设计说明 2.1）。"""

    story_bible: dict[str, Any]
    meta: GenerationMeta


class StyleCardContext(BaseModel):
    """用户正在编辑、尚未保存的风格卡；生成时作为主要依据。"""

    presets: list[str] = Field(default_factory=list)
    custom_presets: list[str] = Field(default_factory=list)
    style: dict[str, str] | None = None
    description: str | None = None
    sample: str | None = None


class StyleCardsGenerateRequest(BaseModel):
    kind: Literal["writing", "visual", "both"] = "both"
    instruction: str | None = Field(default=None, max_length=500)
    writing: StyleCardContext | None = None
    visual: StyleCardContext | None = None
    settings: GenerationSettings | None = None


class StyleCardsGenerateRead(BaseModel):
    """生成结果只作为预览返回，由前端确认后 PATCH 保存。"""

    cards: dict[str, Any]
    meta: GenerationMeta


class StyleAuditRequest(BaseModel):
    """设置页只读体检：用当前表单值，不写库。"""

    writing_style: dict[str, Any] | None = None
    story_bible: dict[str, Any] | None = None


class StyleRuleRead(BaseModel):
    id: str
    label: str
    original: str
    positive: str
    check: str


class ContentBriefRequest(BaseModel):
    """生成前「写作方向」页：static/AI 建议 + 方向冲突检查。"""

    use_ai: bool = False
    mode: Literal["generate", "polish"] = "generate"
    direction: str | None = Field(default=None, max_length=500)


class DirectionSuggestionRead(BaseModel):
    text: str
    reason: str | None = None
    source: Literal["static", "ai"] = "static"


class DirectionConflictRead(BaseModel):
    rule_id: str
    label: str
    positive: str
    reason: str


class ContentBriefRead(BaseModel):
    directions: list[DirectionSuggestionRead]
    conflicts: list[DirectionConflictRead]
    contract_rules: list[StyleRuleRead]
    has_content: bool
    meta: GenerationMeta | None = None


class StyleAuditRead(BaseModel):
    primary: str
    accent: str | None
    granularity: str
    rules: list[StyleRuleRead]
    warnings: list[str]
    sample_stats: dict[str, Any]


class ReferenceImage(BaseModel):
    path: str
    name: str
    uploaded_at: str


class SettingItemCreate(BaseModel):
    type: SettingType
    name: str = Field(min_length=1, max_length=100)
    role: str | None = None
    description: str | None = None
    appearance: str | None = None
    outfit: str | None = None
    traits: dict[str, Any] | None = None
    three_view_prompt: str | None = None
    view_prompts: dict[str, Any] | None = None
    tags: list[str] | None = None

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        cleaned = _clean_required(value)
        assert cleaned is not None
        return cleaned


class SettingItemUpdate(BaseModel):
    type: SettingType | None = None
    name: str | None = Field(default=None, max_length=100)
    role: str | None = None
    description: str | None = None
    appearance: str | None = None
    outfit: str | None = None
    traits: dict[str, Any] | None = None
    three_view_prompt: str | None = None
    view_prompts: dict[str, Any] | None = None
    tags: list[str] | None = None

    @field_validator("name")
    @classmethod
    def _optional_name_not_blank(cls, value: str | None) -> str | None:
        return _clean_required(value)


class SettingItemRead(BaseModel):
    id: str
    project_id: str
    type: SettingType
    name: str
    role: str | None
    description: str | None
    appearance: str | None
    outfit: str | None
    traits: dict[str, Any] | None
    three_view_prompt: str | None
    view_prompts: dict[str, Any] | None
    reference_images: list[ReferenceImage]
    tags: list[str]
    created_at: str
    updated_at: str


class SettingItemList(BaseModel):
    items: list[SettingItemRead]
    total: int


class SettingGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class SettingGenerateRead(BaseModel):
    item: SettingItemRead
    meta: GenerationMeta


class ShotRead(BaseModel):
    id: str
    project_id: str
    node_id: str | None
    order_index: int
    narration: str | None
    visual_description: str | None
    shot_type: str | None
    angle: str | None
    composition: str | None
    lighting: str | None
    mood: str | None
    character_ids: list[str]
    scene_id: str | None
    positive_prompt: str | None
    negative_prompt: str | None
    mode: ShotMode
    continuity_note: str | None
    created_at: str
    updated_at: str


class ShotList(BaseModel):
    items: list[ShotRead]
    total: int


class ShotCreate(BaseModel):
    node_id: str | None = None
    narration: str | None = None
    visual_description: str | None = None
    shot_type: str | None = None
    angle: str | None = None
    composition: str | None = None
    lighting: str | None = None
    mood: str | None = None
    character_ids: list[str] | None = None
    scene_id: str | None = None
    positive_prompt: str | None = None
    negative_prompt: str | None = None
    mode: ShotMode = "prompt"
    continuity_note: str | None = None


class ShotUpdate(BaseModel):
    node_id: str | None = None
    narration: str | None = None
    visual_description: str | None = None
    shot_type: str | None = None
    angle: str | None = None
    composition: str | None = None
    lighting: str | None = None
    mood: str | None = None
    character_ids: list[str] | None = None
    scene_id: str | None = None
    positive_prompt: str | None = None
    negative_prompt: str | None = None
    mode: ShotMode | None = None
    continuity_note: str | None = None


class ShotGenerateRequest(BaseModel):
    mode: ShotGenerateMode = "handoff"
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class ShotGenerateRead(BaseModel):
    shots: list[ShotRead]
    meta: GenerationMeta


class NarrationRewriteRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class ShotPromptRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class ShotReorderRequest(BaseModel):
    order: list[str] = Field(min_length=1)


class ShotSplitRequest(BaseModel):
    narration: str | None = None
    visual_description: str | None = None


class ShotMergeRequest(BaseModel):
    shot_ids: list[str] = Field(min_length=2, max_length=2)


class ShotPairRead(BaseModel):
    shots: list[ShotRead]


class ExportCheckRead(BaseModel):
    story_bible: bool
    setting_counts: dict[str, int]
    shot_count: int
    missing_content_nodes: list[str]
    missing_prompt_shots: list[int]
    warnings: list[str]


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


def load_json_value(raw: str | None) -> Any:
    """任意 JSON 列解析（设定集 tags / reference_images 可能是数组）。"""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def dump_json_value(value: Any) -> str | None:
    """任意值序列化为 TEXT 列。"""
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
        generation_settings=load_json(project.generation_settings_json),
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


# --- 故事树（设计说明 2.2 / 3.1 / 5.2） ---


def _clean_required(value: str | None) -> str | None:
    """必填文本：去掉首尾空白；空串视为非法。"""
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("内容不能为空")
    return value


class NodeCreate(BaseModel):
    """新建节点：`parent_id` 为空即根节点（每项目唯一）。"""

    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    core: str | None = None
    content: str | None = None
    parent_id: str | None = None
    writing_mode: WritingMode = "ai"
    order_index: int | None = Field(default=None, ge=0)
    position_x: float | None = None
    position_y: float | None = None

    @field_validator("title", "summary")
    @classmethod
    def _required_not_blank(cls, value: str) -> str:
        cleaned = _clean_required(value)
        assert cleaned is not None
        return cleaned


class NodeUpdate(BaseModel):
    title: str | None = None
    summary: str | None = None
    core: str | None = None
    content: str | None = None
    writing_mode: WritingMode | None = None
    order_index: int | None = Field(default=None, ge=0)
    position_x: float | None = None
    position_y: float | None = None

    @field_validator("title", "summary")
    @classmethod
    def _optional_not_blank(cls, value: str | None) -> str | None:
        return _clean_required(value)


class NodeEndingUpdate(BaseModel):
    is_ending: bool


class CandidateGenerateRequest(BaseModel):
    """生成候选分支（设计说明 3.2 / 5.6）：一次 3–5 个。"""

    count: int = Field(default=3, ge=3, le=5)
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class CandidateDraft(BaseModel):
    """模型返回的单个候选；`purpose` 可选。"""

    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    core: str | None = None
    purpose: str | None = None


class CandidateListRead(BaseModel):
    """候选生成结果；候选已落库为 `candidate` 节点，可直接编辑/选中。"""

    candidates: list[NodeRead]
    replaced: int = 0
    kept_with_children: int = 0


class NodeRead(BaseModel):
    id: str
    project_id: str
    parent_id: str | None
    selected_child_id: str | None
    title: str
    summary: str
    core: str | None
    content: str | None
    writing_mode: WritingMode
    status: NodeStatus
    source: NodeSource
    generation_batch: int | None
    is_ending: bool
    order_index: int
    position_x: float | None
    position_y: float | None
    created_at: str
    updated_at: str
    is_placeholder: bool = False


class AuditIssueRead(BaseModel):
    """一条生成后体检问题；start/end 是原文坐标，聚合问题用 0/0。"""

    rule_id: str
    label: str
    severity: Literal["error", "warning", "info"]
    start: int
    end: int
    excerpt: str
    suggestion: str


class TextAuditRead(BaseModel):
    """确定性体检结果：问题清单 + 可观察统计；不产生“AI 味总分”。"""

    issues: list[AuditIssueRead]
    stats: dict[str, Any]
    counts: dict[str, int]


class NodeContentRead(BaseModel):
    """正文生成/润色结果；默认写回节点，`preview` 时节点保持不变。"""

    content: str
    node: NodeRead
    meta: GenerationMeta
    audit: TextAuditRead | None = None


class NodeRevisionRead(BaseModel):
    id: str
    node_id: str
    title: str | None
    summary: str | None
    core: str | None
    content: str | None
    created_at: str


class NodeRevisionList(BaseModel):
    revisions: list[NodeRevisionRead]


class SelectNodeResult(BaseModel):
    """选中节点后的路径切换结果（设计说明 5.6）。"""

    active_node_id: str
    active_path: list[str]
    switched_from: list[str]
    removed_candidates: int = 0


class StoryTreeRead(BaseModel):
    """整棵树 + 当前路径（设计说明 5.2 `GET /projects/{id}/tree`）。"""

    nodes: list[NodeRead]
    active_node_id: str | None
    active_path: list[str]
    node_count: int
    # 空树 AI 开篇：临时根不进入 nodes/计数/路径，候选单独返回给空态区。
    opening_placeholder_id: str | None = None
    opening_candidates: list[NodeRead] = Field(default_factory=list)


def revision_to_read(revision: NodeRevision) -> NodeRevisionRead:
    return NodeRevisionRead(
        id=revision.id,
        node_id=revision.node_id,
        title=revision.title,
        summary=revision.summary,
        core=revision.core,
        content=revision.content,
        created_at=revision.created_at,
    )


def shot_to_read(shot: Shot) -> ShotRead:
    character_ids = load_json_value(shot.character_ids_json)
    return ShotRead(
        id=shot.id,
        project_id=shot.project_id,
        node_id=shot.node_id,
        order_index=shot.order_index,
        narration=shot.narration,
        visual_description=shot.visual_description,
        shot_type=shot.shot_type,
        angle=shot.angle,
        composition=shot.composition,
        lighting=shot.lighting,
        mood=shot.mood,
        character_ids=[value for value in character_ids if isinstance(value, str)]
        if isinstance(character_ids, list)
        else [],
        scene_id=shot.scene_id,
        positive_prompt=shot.positive_prompt,
        negative_prompt=shot.negative_prompt,
        mode=shot.mode,
        continuity_note=shot.continuity_note,
        created_at=shot.created_at,
        updated_at=shot.updated_at,
    )


def setting_item_to_read(item: SettingItem) -> SettingItemRead:
    traits = load_json_value(item.traits_json)
    view_prompts = load_json_value(item.view_prompts_json)
    reference_images = load_json_value(item.reference_images_json)
    tags = load_json_value(item.tags_json)
    return SettingItemRead(
        id=item.id,
        project_id=item.project_id,
        type=item.type,
        name=item.name,
        role=item.role,
        description=item.description,
        appearance=item.appearance,
        outfit=item.outfit,
        traits=traits if isinstance(traits, dict) else None,
        three_view_prompt=item.three_view_prompt,
        view_prompts=view_prompts if isinstance(view_prompts, dict) else None,
        reference_images=[
            ReferenceImage.model_validate(value)
            for value in reference_images
            if isinstance(value, dict)
        ]
        if isinstance(reference_images, list)
        else [],
        tags=[value for value in tags if isinstance(value, str)]
        if isinstance(tags, list)
        else [],
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def node_to_read(node: Node) -> NodeRead:
    return NodeRead(
        id=node.id,
        project_id=node.project_id,
        parent_id=node.parent_id,
        selected_child_id=node.selected_child_id,
        title=node.title,
        summary=node.summary,
        core=node.core,
        content=node.content,
        writing_mode=node.writing_mode,
        status=node.status,
        source=node.source,
        generation_batch=node.generation_batch,
        is_ending=bool(node.is_ending),
        order_index=node.order_index,
        position_x=node.position_x,
        position_y=node.position_y,
        created_at=node.created_at,
        updated_at=node.updated_at,
        is_placeholder=bool(node.is_placeholder),
    )