"""项目与故事树请求/响应模型。

JSON 列（文风卡、画风卡、故事圣经）在数据库里存 TEXT；API 层暴露为对象，
避免前端自行解析字符串。节点的 `is_ending` 在库里是 0/1，API 层暴露为布尔值。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import (
    CharacterRelation,
    LedgerSyncJob,
    NarrativeEvent,
    NarrativeFact,
    Node,
    NodeRevision,
    OutlineItem,
    Project,
    SettingItem,
    Shot,
)
from app.services.ledger_patch import LedgerPatch
from app.knowledge import KnowledgeState, knowledge_dict

WritingMode = Literal["ai", "human", "polish"]
NodeStatus = Literal["candidate", "selected", "branch"]
NodeSource = Literal["ai", "human"]
SettingType = Literal["character", "scene", "prop"]
ShotMode = Literal["prompt", "handoff", "api"]
ShotGenerateMode = Literal["prompt", "handoff"]
# 3.10：作品库状态。归档是「从主列表收起来」，不是删数据；
# 永久删除仍走 DELETE。
ProjectStatus = Literal["writing", "paused", "done", "archived"]
ProjectSort = Literal["updated_desc", "created_desc", "title_asc", "words_desc"]
PROJECT_STATUSES: tuple[str, ...] = ("writing", "paused", "done", "archived")
# 标签规格：单条最长 24 字、最多 20 个。标签是辅助分类，不是数据模型，
# 上限的存在只为避免「一行几百个标签」把卡片撑爆。
# 3.1：起步入口的两个可选分流。
#
# `work_type` 决定首次进入提示什么（短篇：核心人物/核心冲突/变化或结尾；
# 长篇：主线/阶段目标/支线），**不改变数据模型**——两者共用一套节点与大纲。
# `guidance` 只决定「要不要走引导」，'direct' 就是「熟练作者直接开始」。
# 空串是合法值，表示还没表态。
WorkType = Literal["short", "long"]
Guidance = Literal["guided", "direct"]

MAX_TAG_LENGTH = 24
MAX_TAGS = 20
StoryBibleField = Literal[
    "logline",
    "characters",
    "world",
    "tone",
    "rules",
    "ending_direction",
]
StoryBibleVerdict = Literal[
    "no_conflict", "text_wins", "retcon", "plan", "uncertain"
]


class GenerationSettings(BaseModel):
    """可选的 AI 写作设置；空项不进入提示词。"""

    presets: list[str] = Field(default_factory=list)
    # 新版只写 constraints；rules/limits 保留给旧项目与旧客户端。
    constraints: str | None = Field(default=None, max_length=4000)
    rules: str | None = Field(default=None, max_length=2000)
    limits: str | None = Field(default=None, max_length=2000)
    reference_text: str | None = Field(default=None, max_length=4000)
    reference_node_ids: list[str] = Field(default_factory=list)
    # 12.15：`reference_setting_ids` 已删除。设定卡只讲「长什么样」，属于分镜层；
    # 正文已由故事事实 + 叙事台账双 P0 注入，再塞一份设定卡描述会形成第三份
    # 无同步的人物设定。旧项目 JSON 里残留该键时按 extra="ignore" 静默丢弃。
    # 正文叙述粒度：概述式短稿 / 场景式长稿 / 混合。默认场景式。
    # v1.21 起它表示「相对前文体量的倍率」，不再是一组绝对字数。
    granularity: Literal["summary", "scene", "mixed"] = "scene"
    # 目标字数：auto = 前几章中位数 × 倍率；fixed = 用 target_chars。
    length_mode: Literal["auto", "fixed"] = "auto"
    target_chars: int | None = Field(default=None, ge=200, le=20000)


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


class ShotSlotRead(BaseModel):
    """分镜受控槽位（景别/角度/运镜/焦段/光线/构图/节拍）。"""

    id: str
    label: str
    options: list[str]
    note: str = ""


class StyleOptionsRead(BaseModel):
    boards: list[StyleOptionBoardRead]
    prohibitions: list[str]
    default_prohibitions: list[str]
    conflicts: list[StyleConflictRead]
    # 12.15：分镜下拉直接消费，避免前后端各写一份枚举。
    shot_slots: list[ShotSlotRead] = Field(default_factory=list)
    negative_baseline: list[str] = Field(default_factory=list)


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
    # 3.10：新建时可以直接给状态与标签；不给就走默认「写作中」+ 空标签。
    status: ProjectStatus = "writing"
    tags: list[str] = Field(default_factory=list)
    # 3.1：作品类型与创作经验；都可跳过（`None` 或空串即未表态）。
    work_type: str | None = None
    guidance: str | None = None

    @field_validator("work_type")
    @classmethod
    def _check_work_type(cls, value: str | None) -> str | None:
        if value in (None, ""):
            return value
        if value not in ("short", "long"):
            raise ValueError("作品类型只能是 short 或 long")
        return value

    @field_validator("guidance")
    @classmethod
    def _check_guidance(cls, value: str | None) -> str | None:
        if value in (None, ""):
            return value
        if value not in ("guided", "direct"):
            raise ValueError("创作经验只能是 guided 或 direct")
        return value

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("标题不能为空")
        return value

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: list[str]) -> list[str]:
        return normalize_tags(value)


class StoryBibleMetaUpdate(BaseModel):
    """保存故事事实时附带的审计结果（12.13）。

    - `planned_fields`：用户选择「这是计划」的字段，生成时按计划渲染；
    - `retcon_fields`：用户选择「只影响后续」的字段，后端写台账版本；
    - `last_audited_at`：最近一次审计时间，由审计接口返回后原样回传。
    """

    planned_fields: list[str] = Field(default_factory=list)
    retcon_fields: list[str] = Field(default_factory=list)
    last_audited_at: str | None = Field(default=None, max_length=64)


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    inspiration: str | None = None
    theme: str | None = None
    writing_style: dict[str, Any] | None = None
    visual_style: dict[str, Any] | None = None
    story_bible: dict[str, Any] | None = None
    story_bible_meta: StoryBibleMetaUpdate | None = None
    generation_settings: GenerationSettings | None = None
    # 3.10：状态与标签。`None` 表示「不改」，空列表表示「清空标签」。
    status: ProjectStatus | None = None
    tags: list[str] | None = None
    # 3.1：`None` = 不改；`''` = 清空（回到未表态）。
    #
    # 这里用 `str | None` 而不是 `WorkType | None`：Literal 会拒绝空串，
    # 而「清空选择」是有意义的操作（用户选了短篇又想回到未表态）。
    # 取值校验放在下面的 validator 里，合法集合仍是 WorkType 那三个。
    work_type: str | None = None
    guidance: str | None = None

    @field_validator("work_type")
    @classmethod
    def _check_work_type(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        if value not in ("short", "long"):
            raise ValueError("作品类型只能是 short 或 long")
        return value

    @field_validator("guidance")
    @classmethod
    def _check_guidance(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        if value not in ("guided", "direct"):
            raise ValueError("创作经验只能是 guided 或 direct")
        return value

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("标题不能为空")
        return value

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else normalize_tags(value)


class ProjectRead(BaseModel):
    id: str
    title: str
    inspiration: str | None
    theme: str | None
    writing_style: dict[str, Any] | None
    visual_style: dict[str, Any] | None
    story_bible: dict[str, Any] | None
    story_bible_meta: dict[str, Any] | None
    generation_settings: GenerationSettings | None
    active_node_id: str | None
    # 3.10：老库迁移后一定非空（默认 writing）；这里仍给默认值，
    # 好让「忘了补迁移」表现成「全是写作中」而不是启动报错。
    status: ProjectStatus = "writing"
    tags: list[str] = Field(default_factory=list)
    # 3.1：空串表示「还没选」。用 str 而不是 `WorkType | None`，
    # 是因为前端渲染时少一层 null 判断，且老库补出来的就是空串。
    work_type: str = ""
    guidance: str = ""
    created_at: str
    updated_at: str
    revision: str | None = None


class ProjectListItem(ProjectRead):
    node_count: int
    shot_count: int
    # 3.10：作品库卡片要「继续上次创作」和「最近编辑章节」。
    # `last_node_id` / `last_node_title` 是当前路径末端（正在写的那章），
    # `word_count` 是当前路径正文总字数——三者一起构成「继续写作」的落点。
    word_count: int = 0
    last_node_id: str | None = None
    last_node_title: str | None = None


class ProjectList(BaseModel):
    items: list[ProjectListItem]
    total: int
    # 3.10：筛选后的分状态计数。前端筛选条上的「全部 12 / 写作中 3」用它，
    # 而不是在客户端对一页数据做统计——分页后客户端统计算不出来。
    status_counts: dict[str, int] = Field(default_factory=dict)
    # 全库出现过的标签，按出现次数降序；供筛选条选值。
    tags: list[str] = Field(default_factory=list)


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
    # 12.11 方向补丁：只对本次生成生效；预览/保存由前端原样回传。
    ledger_patch: LedgerPatch | None = None
    # 3a：前端生成请求 id；取消时调用 /ai-cancel/{request_id}。
    request_id: str | None = Field(default=None, max_length=64)
    # F1：本次生成可显式收窄上下文来源。不传 = 全来源，行为与旧版一致。
    # 值必须是 context_manifest.ALL_SOURCES 里的类别；非法值会被策略校验拒绝。
    included_sources: list[str] | None = None
    excluded_sources: list[str] | None = None
    # 按块 id 排除（如 "adjacent_chapters"）；排除优先于固定。
    author_excludes: list[str] | None = None


class ContentAuditRequest(BaseModel):
    """对预览里手动编辑后的草稿重新做冲突 + lint 检查，不写库。"""

    content: str = Field(min_length=1, max_length=20000)
    # 手改后复检仍要按本次补丁放行已解释的冲突，否则会误判 blocked。
    ledger_patch: LedgerPatch | None = None
    request_id: str | None = Field(default=None, max_length=64)
    # Replay the author input of this draft, not a client assertion of
    # authorization, facts or audit status. Explicit [] is distinct from absent.
    included_sources: list[str] | None = None
    excluded_sources: list[str] | None = None
    author_excludes: list[str] | None = None
    instruction: str | None = Field(default=None, max_length=500)
    direction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None
    relaxed_rule_ids: list[str] = Field(default_factory=list)


class ContentAuditRead(BaseModel):
    """手动编辑后的复检结果；`quality.blocked=false` 才允许替换。"""

    content: str
    audit: TextAuditRead
    conflicts: list[ConflictRead] = Field(default_factory=list)
    quality: QualityReportRead


class StoryBibleGenerateRequest(BaseModel):
    # 12.13：无正文时只做「重新规划」，不读取主题/旧故事事实/正文。
    mode: Literal["plan"] = "plan"
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class StoryBibleGenerateRead(BaseModel):
    """生成结果只作为预览返回，不自动保存（设计说明 2.1）。"""

    story_bible: dict[str, Any]
    meta: GenerationMeta


class StoryBibleSyncRead(BaseModel):
    """同步正文：只返回有增补的字段；`additions` 已是合并后的新值。"""

    additions: dict[str, str] = Field(default_factory=dict)
    evidence: dict[str, str] = Field(default_factory=dict)
    no_changes: bool = False
    chapter_count: int = 0
    content_chars: int = 0
    meta: GenerationMeta


class StoryBibleAuditRequest(BaseModel):
    """保存前只审计改动过的字段；未改字段不送模型。"""

    changed_fields: dict[str, str] = Field(default_factory=dict)
    old_story_bible: dict[str, Any] | None = None


class StoryBibleAuditFieldRead(BaseModel):
    field: StoryBibleField
    old_value: str
    new_value: str
    verdict: StoryBibleVerdict
    reason: str | None = None
    evidence: str | None = None
    evidence_node_id: str | None = None
    evidence_node_title: str | None = None
    suggested_value: str | None = None


class StoryBibleAuditRead(BaseModel):
    """逐字段冲突审计；`has_conflict=false` 时可直接保存。"""

    fields: list[StoryBibleAuditFieldRead] = Field(default_factory=list)
    has_conflict: bool = False
    audited_at: str | None = None
    meta: GenerationMeta | None = None


# --- 大纲（设计说明 12.14）---

OutlineSource = Literal["ai", "human"]

# 一条大纲最多 200 字：只写「发生什么」，不展开细节。
OUTLINE_ITEM_MAX_CHARS = 200


class OutlineGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None
    # 前端生成请求 id；取消时调用 /ai-cancel/{request_id}，补全调用不再发起。
    request_id: str | None = Field(default=None, max_length=64)


class OutlineGeneratedItem(BaseModel):
    """AI 生成的一条大纲：正文 + 模型分配的已有节点。只做预览，不落库。"""

    text: str
    node_ids: list[str] = Field(default_factory=list)
    node_titles: list[str] = Field(default_factory=list)


class OutlineGenerateRead(BaseModel):
    """大纲生成结果只作为预览返回，由前端应用所选后手动保存。"""

    items: list[OutlineGeneratedItem]
    warnings: list[str] = Field(default_factory=list)
    meta: GenerationMeta


class OutlineItemInput(BaseModel):
    """保存时的一条：带 id 更新，不带 id 新增；`node_ids` 列出的节点归属到这一条。"""

    id: str | None = Field(default=None, max_length=64)
    text: str = Field(min_length=1, max_length=OUTLINE_ITEM_MAX_CHARS)
    node_ids: list[str] = Field(default_factory=list, max_length=500)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("大纲内容不能为空")
        return cleaned


class OutlineSaveRequest(BaseModel):
    items: list[OutlineItemInput] = Field(max_length=60)
    base_version: str | None = Field(default=None, max_length=64)


class OutlineNodeRef(BaseModel):
    """引用某条大纲的节点；`on_active_path` 表示它是否在当前路径上。"""

    id: str
    title: str
    status: NodeStatus
    on_active_path: bool = False


class OutlineItemRead(BaseModel):
    id: str
    project_id: str
    order_index: int
    text: str
    source: OutlineSource
    nodes: list[OutlineNodeRef] = Field(default_factory=list)
    created_at: str
    updated_at: str


class OutlineList(BaseModel):
    items: list[OutlineItemRead]
    total: int
    active_path: list[str] = Field(default_factory=list)
    revision: str | None = None










# --- C2 章节状态摘要 ------------------------------------------------------

class SummaryRead(BaseModel):
    """一条章节摘要。status=stale 表示正文已变、这条只是上一版。"""

    id: str
    node_id: str
    summary: str
    status: str
    source_hash: str
    revision_id: str | None = None
    source_refs: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str


class SummaryGenerateRead(BaseModel):
    """生成结果：摘要 + 是否复用了同 hash 的旧摘要（复用不调模型）。"""

    summary: SummaryRead
    reused: bool = False
    warnings: list[str] = Field(default_factory=list)
    meta: GenerationMeta | None = None


# --- 3.11 外部稿件导入（TXT / Markdown）------------------------------------

IMPORT_MAX_BYTES = 2 * 1024 * 1024


class ImportChapterRead(BaseModel):
    """解析出来的一章：预览用，未落库。

    带完整 `content`：`apply` 接收的是作者确认后的 `{title, content}`，
    而前端不保存原始文件——不带全文就没法提交。`preview` 只是给人看的摘要。
    文件本身有 2 MB 上限，所以响应体积可控。
    """

    index: int
    title: str
    chars: int
    preview: str
    content: str
    truncated: bool = False


class ImportPreviewRead(BaseModel):
    """预览结果。`detected` 说明用哪条规则切出来的，作者据此判断映射对不对。"""

    chapters: list[ImportChapterRead] = Field(default_factory=list)
    detected: str
    warnings: list[str] = Field(default_factory=list)
    total_chars: int = 0


class ImportChapterInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20000)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        # 空白标题在界面上看起来「有一条」，实际树上读不出是哪一章。
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("章节标题不能为空")
        return cleaned


class ImportApplyRequest(BaseModel):
    """作者确认后的章节与挂载方式。`mode=append` 接当前路径，`branch` 另起旁支。"""

    chapters: list[ImportChapterInput] = Field(min_length=1, max_length=100)
    mode: Literal["append", "branch"] = "append"


class ImportLedgerRequest(BaseModel):
    """把导入的章节纳入台账（方案 §3.11 的最后一块）。

    必须显式触发：导入是初始状态，自动提取会在一本书第一次导入时花掉
    几十次模型调用。
    """

    node_ids: list[str] = Field(min_length=1, max_length=200)


class ImportLedgerSkippedRead(BaseModel):
    node_id: str
    title: str
    reason: str


class ImportLedgerRead(BaseModel):
    queued: int = 0
    # 预计的模型调用数（每章一次；实际含重试）
    calls: int = 0
    skipped: list[ImportLedgerSkippedRead] = Field(default_factory=list)


class ImportApplyRead(BaseModel):
    node_ids: list[str] = Field(default_factory=list)
    active_path: list[str] = Field(default_factory=list)
    mode: str = "append"
    # 导入不写版本、不排台账同步：这两句必须回给作者，别以为已经「保存过」。
    revisions_created: int = 0
    ledger_sync_queued: int = 0


# --- 3.4 长篇故事线（只读）------------------------------------------------


class StorylineNodeRead(BaseModel):
    """路径上的一个节点：序号、是否有正文、归属哪条大纲。"""

    id: str
    index: int
    title: str
    summary: str
    has_content: bool
    outline_index: int | None = None
    outline_text: str | None = None
    # C2：章节摘要状态。none=未生成，active=可用，stale=正文已变需重生成。
    # 注意与上面的 `summary`（节点的一句话事件）区分：那是作者写的，这是 AI 派生。
    summary_status: str = "none"
    chapter_summary: str | None = None


class StorylineOutlineRead(BaseModel):
    """一条大纲 + 覆盖了几个节点。`covered=False` 说明这一条还没写到。"""

    id: str
    index: int
    text: str
    node_count: int
    covered: bool


class StorylineFactRead(BaseModel):
    """一条有效事实。`confidence` 区分已确认与推断——推断必须让作者看见。"""

    id: str
    subject_name: str
    predicate: str
    value: str
    confidence: str
    valid_from_node: str | None = None
    valid_from_index: int | None = None
    evidence: str = ""
    source: str = ""
    # 来源是否在当前路径上。为 False 时前端默认不显示——
    # 但**不删除**：`ledger.valid_at_node` 故意让跨分支的旧事实继续有效，
    # 视图要做的是标出来而不是替它判断失效。
    on_path: bool = True


class StorylineRelationRead(BaseModel):
    id: str
    a_name: str
    b_name: str
    surface: str = ""
    true_relation: str = ""
    facade: bool = False
    known_by: dict[str, KnowledgeState] = Field(default_factory=dict)
    valid_from_node: str | None = None
    valid_from_index: int | None = None
    on_path: bool = True


class StorylineEventRead(BaseModel):
    """一条未回收伏笔。`state` 是 planned / planted，`due` 表示已到计划回收点。"""

    id: str
    kind: str
    state: str
    description: str
    keywords: list[str] = Field(default_factory=list)
    # 关联人物名：按角色筛选伏笔时用（关键词不一定写人名）。
    related: list[str] = Field(default_factory=list)
    planted_node: str | None = None
    planted_index: int | None = None
    planned_reveal_node: str | None = None
    planned_reveal_index: int | None = None
    review_count: int = 0
    due: bool = False
    on_path: bool = True


class StorylineCountsRead(BaseModel):
    nodes: int = 0
    nodes_without_content: int = 0
    outline_items: int = 0
    uncovered_outline_items: int = 0
    facts: int = 0
    inferred_facts: int = 0
    off_path_facts: int = 0
    relations: int = 0
    open_events: int = 0
    due_events: int = 0
    off_path_events: int = 0


class StorylineRead(BaseModel):
    """长篇故事线（方案 §3.4）：只读，全部来自现有大纲/树/台账。

    这里**不推断任何时间轴**：每条事实与伏笔都带着它自己记录的来源节点；
    没有来源的就不编，宁可空着。方案把「自动推断时间线造成错误确定性」
    列为这一节的主要风险。
    """

    path: list[StorylineNodeRead] = Field(default_factory=list)
    # 当前路径上出现过的角色名（事实主体 + 关系两端），供「按角色筛选」。
    characters: list[str] = Field(default_factory=list)
    outline: list[StorylineOutlineRead] = Field(default_factory=list)
    facts: list[StorylineFactRead] = Field(default_factory=list)
    relations: list[StorylineRelationRead] = Field(default_factory=list)
    events: list[StorylineEventRead] = Field(default_factory=list)
    counts: StorylineCountsRead = Field(default_factory=StorylineCountsRead)


# --- 灵感花园（方案 §3.2）------------------------------------------------

# 一张卡只放一个念头：短句、碎片都行，但别在里面写整段故事。
INSPIRATION_MAX_CHARS = 300
INSPIRATION_NOTE_MAX_CHARS = 200
INSPIRATION_KINDS = ("seed", "what_if", "combo")
InspirationKind = Literal["seed", "what_if", "combo"]
InspirationStatus = Literal["active", "archived"]
InspirationSource = Literal["ai", "human"]


class InspirationCreate(BaseModel):
    """新建一张灵感卡。只写原文，不做任何改写。"""

    kind: InspirationKind = "seed"
    content: str = Field(min_length=1, max_length=INSPIRATION_MAX_CHARS)
    note: str = Field(default="", max_length=INSPIRATION_NOTE_MAX_CHARS)

    @field_validator("content")
    @classmethod
    def _content_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("灵感内容不能为空")
        return cleaned

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str) -> str:
        return value.strip()


# 一次最多存 10 条：向导一轮 5–7 个问题，留一点余量。
INSPIRATION_BATCH_MAX = 10


class InspirationBatchRequest(BaseModel):
    """一次存多条（向导问答用）：要么全成，要么全不成。"""

    items: list[InspirationCreate] = Field(
        min_length=1, max_length=INSPIRATION_BATCH_MAX
    )


class InspirationUpdate(BaseModel):
    """改一张卡；只传要改的字段。`source` 不能改。"""

    kind: InspirationKind | None = None
    content: str | None = Field(default=None, max_length=INSPIRATION_MAX_CHARS)
    note: str | None = Field(default=None, max_length=INSPIRATION_NOTE_MAX_CHARS)
    status: InspirationStatus | None = None

    @field_validator("content", "note")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class InspirationRead(BaseModel):
    id: str
    project_id: str
    kind: InspirationKind
    content: str
    note: str
    derived_from: list[str] = Field(default_factory=list)
    source: InspirationSource
    status: InspirationStatus
    created_at: str
    updated_at: str


class InspirationList(BaseModel):
    items: list[InspirationRead]
    total: int
    archived: int = 0


class ComboResult(BaseModel):
    """随机组合出来的提示：只展示，不落库——要不要留下由作者决定。"""

    content: str
    derived_from: list[str] = Field(default_factory=list)
    titles: list[str] = Field(default_factory=list)


class PremiseDraft(BaseModel):
    """AI 给的一个故事前提方向：只做候选，进故事事实要作者另行确认。"""

    premise: str
    goal: str = ""
    obstacle: str = ""
    cost: str = ""
    uses: list[str] = Field(default_factory=list)


class PremiseGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    request_id: str | None = Field(default=None, max_length=64)
    # 局部重生成：传已给过的方向（要换掉的那条 + 其余候选），只要 1 条新的。
    # 上限 10 条是防前端把整段正文塞进来。
    avoid: list[str] = Field(default_factory=list, max_length=10)


class PremiseGenerateRead(BaseModel):
    items: list[PremiseDraft]
    warnings: list[str] = Field(default_factory=list)
    meta: GenerationMeta


class PremiseDraftRequest(BaseModel):
    """把作者选中的一条前提展开成六字段草稿；只返回草稿，不写库。"""

    premise: str = Field(min_length=1, max_length=500)

    @field_validator("premise", "goal", "obstacle", "cost")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("premise")
    @classmethod
    def _premise_not_blank(cls, value: str) -> str:
        if not value:
            raise ValueError("前提不能为空")
        return value
    goal: str = Field(default="", max_length=300)
    obstacle: str = Field(default="", max_length=300)
    cost: str = Field(default="", max_length=300)
    request_id: str | None = Field(default=None, max_length=64)


class PremiseDraftRead(BaseModel):
    """六字段草稿：结构与故事事实一致，直接喂现有的逐字段预览。"""

    draft: dict[str, str]
    meta: GenerationMeta


# --- 节拍卡（方案 §3.3）---------------------------------------------------

# 一张卡只写「这一段要发生什么」：标题短、补充更短，别把它当正文写。
BEAT_TITLE_MAX_CHARS = 60
BEAT_DETAIL_MAX_CHARS = 300
BEAT_KINDS = ("scene", "beat", "info", "turn", "conflict", "hook")
BEAT_STATUSES = ("planned", "done", "skipped")
BeatKind = Literal["scene", "beat", "info", "turn", "conflict", "hook"]
BeatStatus = Literal["planned", "done", "skipped"]
BeatSource = Literal["ai", "human"]


class BeatCardCreate(BaseModel):
    """新建一张节拍卡。`kind` / `status` 有默认值，作者只写标题就能建。"""

    kind: BeatKind = "beat"
    title: str = Field(min_length=1, max_length=BEAT_TITLE_MAX_CHARS)
    detail: str = Field(default="", max_length=BEAT_DETAIL_MAX_CHARS)
    status: BeatStatus = "planned"

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("节拍标题不能为空")
        return cleaned

    @field_validator("detail")
    @classmethod
    def _strip_detail(cls, value: str) -> str:
        return value.strip()


class BeatCardUpdate(BaseModel):
    """改一张节拍卡；只传要改的字段。"""

    kind: BeatKind | None = None
    title: str | None = Field(default=None, max_length=BEAT_TITLE_MAX_CHARS)
    detail: str | None = Field(default=None, max_length=BEAT_DETAIL_MAX_CHARS)
    status: BeatStatus | None = None

    @field_validator("title", "detail")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class BeatCardRead(BaseModel):
    id: str
    project_id: str
    node_id: str
    order_index: int
    kind: BeatKind
    title: str
    detail: str
    status: BeatStatus
    source: BeatSource
    created_at: str
    updated_at: str


class BeatList(BaseModel):
    items: list[BeatCardRead]
    total: int


# 一次最多落多少张节拍卡：8 张已经超过「一章规划清单」的合理密度。
BEAT_ITEMS_MAX_COUNT = 8
# 节拍的类型取值；模型返回别的类型时按「节拍」处理并记一条提示。
BEAT_KINDS = ("scene", "beat", "info", "turn", "conflict", "hook")


class BeatGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    # 前端生成请求 id；取消时调用 /ai-cancel/{request_id}。
    request_id: str | None = Field(default=None, max_length=64)


class BeatGeneratedItem(BaseModel):
    """AI 生成的一张节拍卡：只做预览，不落库。"""

    kind: BeatKind
    title: str
    detail: str = ""


class BeatGenerateRead(BaseModel):
    """节拍生成结果只作为预览返回，由前端勾选后应用。"""

    items: list[BeatGeneratedItem]
    warnings: list[str] = Field(default_factory=list)
    meta: GenerationMeta


class BeatApplyItem(BaseModel):
    kind: BeatKind = "beat"
    title: str = Field(min_length=1, max_length=BEAT_TITLE_MAX_CHARS)
    detail: str = Field(default="", max_length=BEAT_DETAIL_MAX_CHARS)


class BeatApplyRequest(BaseModel):
    """把预览里勾选的条目落库；来源由服务端写死为 ai。"""

    items: list[BeatApplyItem] = Field(min_length=1, max_length=BEAT_ITEMS_MAX_COUNT)


class BeatReorderRequest(BaseModel):
    """整份重排：必须恰好是这个节点当前的全部卡 id，一个不多一个不少。

    传「整份顺序」而不是「把第 N 条上移」：前者幂等、可重试，也不怕
    两端对当前顺序的理解不一致——后端只认这一份，最终状态由它决定。

    **刻意不设上限**：单卡创建端点没有「每个节点最多几张」的限制，这里若
    写死一个数，超过它之后重排会永远 422——而那个数本身没有产品依据。
    正确性由「集合必须与库中一致」这条校验保证，不靠长度上限。
    """

    ids: list[str] = Field(min_length=1)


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
    request_id: str | None = Field(default=None, max_length=64)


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
    # 12.11：方向与叙事台账的确定性冲突；无方向或无疑义时为空。
    ledger_conflicts: list[ConflictRead] = Field(default_factory=list)
    # 12.12：当前路径上未同步台账的章节；前端只提示，不阻塞生成。
    unsynced_chapters: list[LedgerSyncWarningRead] = Field(default_factory=list)


class DirectionPatchRequest(BaseModel):
    """方向与台账冲突后，用户补充理由，由模型翻译成一次性补丁。"""

    direction: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=200)


class LedgerPatchDiffRead(BaseModel):
    """补丁 diff；由后端确定性拼接，不用模型写说明。"""

    added_events: list[str] = Field(default_factory=list)
    added_facts: list[str] = Field(default_factory=list)
    superseded_facts: list[str] = Field(default_factory=list)
    known_by_updates: list[str] = Field(default_factory=list)
    allowed_conflicts: list[str] = Field(default_factory=list)
    prompt_note: str | None = None
    summary: str | None = None


class DirectionPatchRead(BaseModel):
    """`ok` 时返回补丁；`needs_fix` 时返回原因，仍可改方向或去台账页。"""

    status: Literal["ok", "needs_fix"]
    patch: LedgerPatch | None = None
    patch_hash: str | None = None
    diff: LedgerPatchDiffRead | None = None
    reason: str | None = None
    conflicts: list[ConflictRead] = Field(default_factory=list)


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


class LockWord(BaseModel):
    """连戏锁：跨镜一致性的唯一凭据。

    `words` 必须原样出现在提示词主体/环境块里，模型不许改写；
    `controls` 声明这条锁负责哪几个视觉维度（用于参考图绑定与控制职责标注）。
    """

    id: str | None = Field(default=None, max_length=64)
    label: str | None = Field(default=None, max_length=120)
    words: str = Field(min_length=1, max_length=300)
    controls: list[str] = Field(default_factory=list)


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
    # 参考图随卡一起建：分两步（先建卡再传图）会让「建完发现图没上去」
    # 变成常态，而参考图是参考图绑定的唯一来源。
    reference_images: list[ReferenceImage] | None = None
    # 12.15：连戏锁词表；跨镜一致性靠锁定词原样粘贴。
    lock_words: list[LockWord] | None = None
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
    reference_images: list[ReferenceImage] | None = None
    lock_words: list[LockWord] | None = None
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
    lock_words: list["LockWord"]
    tags: list[str]
    created_at: str
    updated_at: str
    revision: str | None = None


class SettingItemList(BaseModel):
    items: list[SettingItemRead]
    total: int


class ReferenceShotRef(BaseModel):
    """引用了这张参考图的镜头（用于「删图会动到哪些镜头」的提示）。"""

    id: str
    order_index: int


class ReferenceDeleteRead(BaseModel):
    """删掉一张参考图的结果。

    `removed_file` 为假只有两种情况：这张图不是本站上传的（外部 URL），
    或磁盘上本来就没有那个文件——两种都不该报错，数据库引用已经清掉了。
    """

    item: SettingItemRead
    removed_file: bool
    unbound_shots: list[ReferenceShotRef] = Field(default_factory=list)


class AttachmentFileRead(BaseModel):
    """一个项目内的附件文件；`path` 是相对 `uploads/<project_id>/` 的路径。"""

    path: str
    bytes: int
    modified_at: str


class AttachmentOrphanPreviewRead(BaseModel):
    """孤儿附件预览（只读，不删任何东西）。

    `missing` 是「数据库引用还在、磁盘文件没了」——那是数据缺口，不是
    垃圾，清理流程不会碰它，但必须让人看见。
    """

    files: int
    referenced: int
    referenced_bytes: int
    orphans: list[AttachmentFileRead] = Field(default_factory=list)
    orphan_bytes: int = 0
    missing: list[str] = Field(default_factory=list)


class AttachmentCleanupRequest(BaseModel):
    """确认清理入参：`confirm` 是「先预览、再确认执行」的硬门槛。"""

    paths: list[str] = Field(default_factory=list, max_length=500)
    confirm: bool = False


class AttachmentCleanupSkipped(BaseModel):
    path: str
    reason: str


class AttachmentCleanupRead(BaseModel):
    deleted: list[str] = Field(default_factory=list)
    skipped: list[AttachmentCleanupSkipped] = Field(default_factory=list)
    freed_bytes: int = 0


class SettingGenerateRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None
    preview: bool = False


class SettingGenerateRead(BaseModel):
    item: SettingItemRead
    meta: GenerationMeta
    preview: bool = False
    base_item: SettingItemRead | None = None
    base_fingerprint: str | None = None


class SettingAIFields(BaseModel):
    description: str | None = None
    appearance: str | None = None
    outfit: str | None = None
    three_view_prompt: str | None = None
    traits: dict[str, Any] | None = None
    view_prompts: dict[str, Any] | None = None
    tags: list[str] | None = None


class SettingApplyRequest(BaseModel):
    base_fingerprint: str = Field(min_length=64, max_length=64)
    fields: SettingAIFields
    undo: bool = False


class SettingApplyRead(BaseModel):
    item: SettingItemRead
    fingerprint: str
    previous_fields: SettingAIFields


class SettingCandidateSources(BaseModel):
    """候选的「为什么推荐它」证据，供人判断。"""

    facts: int = 0
    relations: int = 0
    events: int = 0
    first_node_title: str | None = None
    example_facts: list[str] = Field(default_factory=list)


class SettingCandidateExisting(BaseModel):
    """命中的已有卡；`matched_by` 区分命中名字还是别名。"""

    item_id: str
    name: str
    matched_by: Literal["name", "alias"]


class SettingCandidateConflict(BaseModel):
    """名字包含关系提示；不合并、不拦截。"""

    name: str
    item_id: str | None = None


class SettingCandidate(BaseModel):
    """一条建卡候选。全部字段只读，落库时只用 name + type。"""

    key: str
    name: str
    variants: list[str] = Field(default_factory=list)
    suggested_type: SettingType | None = None
    type_conflict: bool = False
    score: int = 0
    tier: Literal["hot", "warm", "cold"] = "cold"
    default_checked: bool = False
    existing: SettingCandidateExisting | None = None
    conflicts: list[SettingCandidateConflict] = Field(default_factory=list)
    sources: SettingCandidateSources = Field(default_factory=SettingCandidateSources)


class SettingCandidateStats(BaseModel):
    total_entities: int = 0
    already_exists: int = 0
    world_skipped: int = 0
    type_unknown: int = 0
    default_selected: int = 0


class SettingCandidateList(BaseModel):
    items: list[SettingCandidate] = Field(default_factory=list)
    stats: SettingCandidateStats = Field(default_factory=SettingCandidateStats)


class SettingBulkItem(BaseModel):
    """批量建卡只接受 type + name。

    `extra="forbid"` 是刻意的：如果客户端多传了 description 或 lock_words，
    静默丢弃会让人以为写进去了；直接 422 才能让边界被发现。
    """

    model_config = ConfigDict(extra="forbid")

    type: SettingType
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        cleaned = _clean_required(value)
        assert cleaned is not None
        return cleaned


class SettingBulkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 上限 100：一次勾错建出上千张卡的清理成本远超功能收益。
    items: list[SettingBulkItem] = Field(min_length=1, max_length=100)


class SettingBulkSkipped(BaseModel):
    name: str
    reason: Literal["DUPLICATE_EXISTING", "DUPLICATE_IN_REQUEST"]


class SettingBulkResult(BaseModel):
    created: list[SettingItemRead] = Field(default_factory=list)
    skipped: list[SettingBulkSkipped] = Field(default_factory=list)


class ReferenceBinding(BaseModel):
    """一镜对一张参考图的绑定：图和它负责控制什么。

    `source` 区分「按引用推导出来的」和「人工加上去的」：
    重装配时只覆盖 `derived` 的条目，`manual` 的保留——
    否则用户每调一次绑定，一装配就被悄悄改回去。
    """

    setting_item_id: str
    image: str
    role: str = "reference"
    controls: list[str] = Field(default_factory=list)
    order: int = 1
    source: Literal["derived", "manual"] = "derived"


class ShotIssue(BaseModel):
    level: Literal["error", "warning"]
    code: str
    shot_id: str | None = None
    shot_index: int | None = None
    field: str | None = None
    message: str
    fix_hint: str | None = None


class ShotChecks(BaseModel):
    """一镜最近一次门禁结果；`needs_review` 为真表示多轮修复后仍有 ERROR。"""

    needs_review: bool = False
    errors: int = 0
    warnings: int = 0
    issues: list[ShotIssue] = Field(default_factory=list)
    checked_at: str | None = None
    revision: str | None = None


class ShotChecksRead(BaseModel):
    """一个项目的全部分镜检查结果。"""

    checks: ShotChecks
    shots: dict[str, ShotChecks] = Field(default_factory=dict)
    path_covered: int = 0
    path_total: int = 0


class ShotPlanRequest(BaseModel):
    """后台拆镜入参。"""

    replace_existing: bool = True
    preview: bool = False
    mode: ShotGenerateMode = "handoff"
    instruction: str | None = Field(default=None, max_length=500)
    # 给默认值，前端不必关心这个数字；只在特殊场景（如小批量试跑）才传。
    token_budget: int = Field(default=60_000, ge=1000, le=500_000)


class ShotPlanJobRead(BaseModel):
    """拆镜任务进度；前端轮询这个。"""

    id: str
    project_id: str
    status: str
    total_batches: int
    completed_batches: int
    total_shots: int
    tokens_used: int
    token_budget: int
    needs_review: int
    last_error_code: str | None = None
    last_error_message: str | None = None
    started_at: str | None = None
    heartbeat_at: str | None = None
    created_at: str
    finished_at: str | None = None
    preview_state: str | None = None
    preview_shots: list[dict[str, Any]] = Field(default_factory=list)
    replace_existing: bool = True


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
    # 12.15：结构化分镜字段。
    scene_no: int | None = None
    beat: str | None = None
    camera_motion: str | None = None
    focal_length: str | None = None
    start_state: str | None = None
    end_state: str | None = None
    prompt_blocks: dict[str, Any] | None = None
    checks: ShotChecks | None = None
    reference_bindings: list[ReferenceBinding] = Field(default_factory=list)
    approved_at: str | None = None
    narration_revision: str | None = None
    created_at: str
    updated_at: str
    revision: str | None = None
    prompt_stale: bool = False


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
    # 12.15：结构化分镜字段，手工建镜时也要能填。
    scene_no: int | None = None
    beat: str | None = None
    camera_motion: str | None = None
    focal_length: str | None = None
    start_state: str | None = None
    end_state: str | None = None

    @field_validator("beat")
    @classmethod
    def _valid_beat(cls, value: str | None) -> str | None:
        from app.llm.shot_options import BEATS
        if value is not None and value not in BEATS:
            raise ValueError("节拍必须为受控词表中的合法值")
        return value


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
    # 12.15：结构化分镜字段。prompt_blocks/checks/reference_bindings/
    # approved_at 不在此处——它们由装配、门禁与锁定流程独占写入，
    # 允许前端 PATCH 会让「锁定后不可改」形同虚设。
    scene_no: int | None = None
    beat: str | None = None
    camera_motion: str | None = None
    focal_length: str | None = None
    start_state: str | None = None
    end_state: str | None = None

    @field_validator("beat")
    @classmethod
    def _valid_beat(cls, value: str | None) -> str | None:
        from app.llm.shot_options import BEATS
        if value is not None and value not in BEATS:
            raise ValueError("节拍必须为受控词表中的合法值")
        return value


class ShotGenerateRequest(BaseModel):
    mode: ShotGenerateMode = "handoff"
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None
    # False = 追加到现有镜头之后；True/缺省 = 替换全部（兼容旧客户端）。
    replace_existing: bool = True


class ShotGenerateRead(BaseModel):
    shots: list[ShotRead]
    meta: GenerationMeta
    # 重生成时跳过的已锁镜头 id。不返回的话，人只会发现「镜数变少了」。
    skipped_locked: list[str] = Field(default_factory=list)


class NarrationRewriteRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None
    preview: bool = False


class NarrationApplyRequest(BaseModel):
    base_revision: str = Field(min_length=64,max_length=64)
    narration: str | None = Field(default=None,max_length=12000)


class ShotPromptRequest(BaseModel):
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class ShotLockRequest(BaseModel):
    """锁定/解锁一镜。

    `confirm` 是解锁时的二次确认标记：已锁镜头可能已经出过图，
    误点解锁会让后续重生成覆盖人工审过的内容。
    """

    confirm: bool = False


class ShotLockResult(BaseModel):
    """批量锁定/解锁的结果。

    锁定是有副作用的过滤操作（部分镜可能因门禁未过而被跳过），
    所以不能只返回列表——前端要能告诉人「为什么少了几个」。
    """

    shots: list[ShotRead] = Field(default_factory=list)
    locked: int = 0
    skipped: list[str] = Field(default_factory=list)


class ShotBindingAdd(BaseModel):
    """手工给一镜加一张参考图。加进来的记为 `manual`，装配不会覆盖。"""

    setting_item_id: str
    image: str = Field(min_length=1)
    role: str = "reference"
    controls: list[str] = Field(default_factory=list)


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
    # 12.15：三项确定性阻断（覆盖 / 块齐全 / 引用存在）；非空即拒绝导出。
    blocking_errors: list[str] = Field(default_factory=list)
    blocking_codes: list[str] = Field(default_factory=list)
    path_covered: int = 0
    path_total: int = 0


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


def normalize_tags(raw: list[str] | None) -> list[str]:
    """清洗用户标签：去空白、去空串、去重（保序）、截长度、限个数。

    为什么去重但不排序：用户输入的先后顺序本身是信息（「先定的主标签」），
    排序会让每次保存后卡片顺序跳变。

    不做「非法字符」过滤——标签只进卡片与筛选条，渲染由 React 转义；
    与其列一份黑名单，不如只限制长度与数量。
    """
    if not raw:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        tag = item.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            tag = tag[:MAX_TAG_LENGTH]
        # 大小写不敏感去重，但保留用户第一次写的大小写。
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(tag)
        if len(result) >= MAX_TAGS:
            break
    return result


def project_tags(project: Project) -> list[str]:
    """读取项目标签：脏数据/缺失都返回空数组，不让列表接口 500。"""
    raw = load_json_value(project.tags_json)
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str)]


def dump_json_value(value: Any) -> str | None:
    """任意值序列化为 TEXT 列。"""
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def row_revision(row: Any) -> str:
    """Full-row fingerprint, rather than a seconds-resolution timestamp."""
    values = {col.name: getattr(row, col.name) for col in row.__table__.columns}
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def project_revision(project: Project) -> str:
    return row_revision(project)


def project_to_read(project: Project) -> ProjectRead:
    return ProjectRead(
        id=project.id,
        title=project.title,
        inspiration=project.inspiration,
        theme=project.theme,
        writing_style=load_json(project.writing_style_json),
        visual_style=load_json(project.visual_style_json),
        story_bible=load_json(project.story_bible_json),
        story_bible_meta=load_json(project.story_bible_meta_json),
        generation_settings=load_json(project.generation_settings_json),
        active_node_id=project.active_node_id,
        status=project.status or "writing",
        tags=project_tags(project),
        work_type=project.work_type or "",
        guidance=project.guidance or "",
        created_at=project.created_at,
        updated_at=project.updated_at,
        revision=project_revision(project),
    )


def project_to_list_item(
    project: Project,
    node_count: int,
    shot_count: int,
    *,
    word_count: int = 0,
    last_node_id: str | None = None,
    last_node_title: str | None = None,
) -> ProjectListItem:
    base = project_to_read(project)
    return ProjectListItem(
        **base.model_dump(),
        node_count=node_count,
        shot_count=shot_count,
        word_count=word_count,
        last_node_id=last_node_id,
        last_node_title=last_node_title,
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
    # 12.14：手动指定属于大纲第几条；不传时子节点继承父节点、根节点取第一条。
    outline_item_id: str | None = Field(default=None, max_length=64)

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
    # 3a：前端基于加载时正文计算的 hash；不一致说明正文已被其他操作修改。
    base_content_hash: str | None = Field(default=None, max_length=64)
    writing_mode: WritingMode | None = None
    order_index: int | None = Field(default=None, ge=0)
    position_x: float | None = None
    position_y: float | None = None
    # 12.11：确认保存时随正文一起提交；无 patch 时行为与旧版一致。
    ledger_patch: LedgerPatch | None = None
    patch_hash: str | None = Field(default=None, max_length=64)
    # 12.12：gate = AI 稿先提取成功才落库；background（默认）= 先存后同步。
    ledger_sync: Literal["gate", "background"] | None = None
    # Legacy gate requests keep strict evidence rejection. Normal product UI
    # explicitly opts in to isolating invalid model-generated candidates.
    ledger_candidate_policy: Literal["strict", "safe_partial"] | None = Field(
        default=None, description="缺省 strict 保留旧门禁；显式 safe_partial 仅隔离服务器提取的无效候选，不改变原文、分支、事务和作者证据校验。",
    )
    idempotency_key: str | None = Field(default=None, max_length=100)
    # 长正文空提取需作者确认后，再带 allow_empty=true 重试保存。
    allow_empty: bool | None = None
    # 12.11 收尾：补丁的 add_event 未落到正文时的作者选择。
    # register = 仍然登记；discard = 丢弃补丁只保存正文；cancel = 不保存。
    patch_not_applied_action: Literal["register", "discard", "cancel"] | None = None
    # 12.14：节点属于大纲第几条；显式传 null 表示改为未归属。
    outline_item_id: str | None = Field(default=None, max_length=64)

    @field_validator("title", "summary")
    @classmethod
    def _optional_not_blank(cls, value: str | None) -> str | None:
        return _clean_required(value)


LedgerSyncMode = Literal["gate", "background"]
LedgerSyncStatus = Literal[
    "pending", "running", "succeeded", "failed", "partial", "cancelled"
]


class LedgerSyncJobRead(BaseModel):
    """一次台账同步任务的可见状态（设计说明 12.12）。"""

    id: str
    project_id: str
    node_id: str
    node_title: str | None = None
    revision_id: str | None
    content_hash: str
    mode: LedgerSyncMode
    status: LedgerSyncStatus
    attempts: int
    skipped: int = 0
    last_error_code: str | None = None
    last_error_message: str | None = None
    next_retry_at: str | None = None
    created_at: str
    finished_at: str | None = None
    result: dict[str, Any] | None = None


class LedgerSyncJobList(BaseModel):
    jobs: list[LedgerSyncJobRead] = Field(default_factory=list)


class LedgerSyncWarningRead(BaseModel):
    """AI 生成前的未同步章节提示。"""

    node_id: str
    node_title: str
    chapter_index: int | None = None
    status: LedgerSyncStatus
    attempts: int
    last_error_code: str | None = None
    last_error_message: str | None = None


class NodeEndingUpdate(BaseModel):
    is_ending: bool


class CandidateGenerateRequest(BaseModel):
    """1 为无覆盖的直接创作，3–5 为手动选择候选。"""

    count: Literal[1, 3, 4, 5] = 3
    instruction: str | None = Field(default=None, max_length=500)
    settings: GenerationSettings | None = None


class CandidateDraft(BaseModel):
    """模型返回的单个候选；`purpose` 可选。

    `outline_step`（12.14）是候选对自己大纲归属的报数：`stay` 还在当前条、
    `advance` 进入下一条；非法值由服务端按 `stay` 处理并计入 warnings。
    """

    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    core: str | None = None
    purpose: str | None = None
    outline_step: str | None = None


class CandidateListRead(BaseModel):
    """候选生成结果；候选已落库为 `candidate` 节点，可直接编辑/选中。"""

    candidates: list[NodeRead]
    replaced: int = 0
    kept_with_children: int = 0
    # 部分成功：模型返回但被跳过的非法/重复候选数。
    skipped: int = 0
    # 12.14：大纲归属的回退说明（例如最后一条不能再往后走）；只提示不阻断。
    warnings: list[str] = Field(default_factory=list)


class NodeRead(BaseModel):
    id: str
    project_id: str
    parent_id: str | None
    selected_child_id: str | None
    title: str
    summary: str
    core: str | None
    content: str | None
    # 3b：前端保存正文时回传 base_content_hash，后端用于拒绝过期写入。
    content_hash: str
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
    # 12.14：属于大纲第几条；未归属为 null。
    outline_item_id: str | None = None


class NodeSaveRead(NodeRead):
    """保存响应：节点字段保持原样，额外返回本次触发的同步任务。"""

    ledger_sync: LedgerSyncJobRead | None = None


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


class ConflictRead(BaseModel):
    """草稿与台账的一条冲突；`excerpt` 是草稿句子，`ledger_entry` 是台账证据。"""

    rule_id: str
    label: str
    severity: Literal["error", "warning", "info"]
    start: int
    end: int
    excerpt: str
    ledger_entry: str
    suggestion: str
    # 台账侧实体；方向补丁按「rule_id + entity」放行冲突。
    entity: str = ""


class SemanticFindingRead(BaseModel):
    """语义体检的一条问题；FAIL 会触发重写，WARN 只提示。"""

    rule_id: str
    label: str
    severity: Literal["FAIL", "WARN"]
    excerpt: str
    reason: str
    suggestion: str


class QualityReportRead(BaseModel):
    """门禁报告：先冲突、后 lint、再语义；`blocked` 时禁止替换/确认。"""

    passed: bool
    blocked: bool
    errors: int
    warnings: int
    infos: int
    conflict_count: int
    conflict_rounds: int
    lint_rounds: int
    rewrite_rounds: int
    semantic: str = "skipped"
    semantic_failures: int = 0
    semantic_findings: list[SemanticFindingRead] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    degraded: bool = False
    degraded_reason: str | None = None
    # Optional extension: old snapshots and non-writing modes have no values.
    history_partial: bool | None = None
    review_complete: bool | None = None
    window_verified: bool | None = None
    comparison_chars: int | None = None


class ContextBlockRead(BaseModel):
    """上下文清单的一条（方案 §4.3 统一契约）。

    旧字段 `dropped / source / revision` 保持原样，前端既有读取逻辑不用改；
    新增字段用于上下文检查面板展示「为什么进/为什么没进」。
    """

    id: str
    priority: int
    label: str
    chars: int
    source: str
    revision: str | None = None
    dropped: bool = False
    temporary: bool = False
    # --- 统一契约新增字段；缺省值保证旧清单/旧快照仍能反序列化 ---
    kind: str = "canon"
    source_type: str | None = None
    source_id: str | None = None
    included: bool = True
    truncated: bool = False
    # 稳定 reason code（included / dropped_by_budget / excluded_by_author ...），
    # 中文文案由前端按 code 映射，不把展示语写进审计数据。
    reason: str = "included"
    estimated_tokens: int = 0
    content_hash: str | None = None
    path_id: str | None = None
    validity_from: str | None = None
    validity_to: str | None = None
    source_refs: list[dict[str, Any]] = Field(default_factory=list)
    # 仅在快照类清单里出现：块正文摘录（受 64 KiB 约束）。
    excerpt: str | None = None


class LocalEditRequest(BaseModel):
    """局部 AI 编辑（方案 §3.9）。

    偏移量对应 textarea 的 `selectionStart` / `selectionEnd`，单位是字符
    而不是行号——行号在软换行和 CRLF 下会漂移。后端用它切出片段，并把
    「选区外一个字都不能变」作为采纳前提。
    """

    base_content_hash: str | None = Field(default=None, max_length=64)
    selection_start: int = Field(ge=0)
    selection_end: int = Field(gt=0)
    # polish / tighten / expand / dialogue / rhythm / continuity；未知值按 polish 处理。
    intent: str = Field(default="polish", max_length=32)
    instruction: str | None = Field(default=None, max_length=500)
    # 预览只回建议稿，不写正文；即便 preview=false，也只在通过选区校验后才保存。
    preview: bool = True
    request_id: str | None = Field(default=None, max_length=64)


class LocalEditSegmentRead(BaseModel):
    """一段原文与它对应的建议；逐段采纳时按 `index` 取。"""

    index: int
    original: str
    suggestion: str


class LocalEditRead(BaseModel):
    """局部改写结果。

    `content` 是拼回选区后的完整正文，`suggestion` 只是那一段；前端双栏
    对照用后者，保存用前者。
    """

    content: str
    suggestion: str
    selection_start: int
    selection_end: int
    base_content_hash: str
    meta: GenerationMeta
    # 模型把上下文一起返回了，已自动剥掉；界面提示一句免得作者以为被截断。
    echoed_context: bool = False
    # 逐段采纳：原文与建议按空行分段且段数相同时给出配对；
    # 空数组表示只能整段替换（段数不一致或原文空行结构不规则）。
    segments: list[LocalEditSegmentRead] = Field(default_factory=list)
    node: NodeRead | None = None


class LocalDiagnoseRequest(BaseModel):
    """诊断一段正文（方案 §3.9「先让作者选诊断/改写」）。

    与 LocalEditRequest 同一套选区语义，但不接受 preview：诊断永远不写正文。
    """

    base_content_hash: str | None = Field(default=None, max_length=64)
    selection_start: int = Field(ge=0)
    selection_end: int = Field(gt=0)
    intent: str = Field(default="polish", max_length=32)
    instruction: str | None = Field(default=None, max_length=500)
    request_id: str | None = Field(default=None, max_length=64)


class LocalDiagnoseIssueRead(BaseModel):
    """一条诊断意见；quote 是它指回的原文。"""

    kind: str
    quote: str
    comment: str
    fix: str = ""
    # False 表示引用的句子没在原文里找到（模型改写过的引用）。
    # 这类意见保留但标出来，作者据此判断可信度。
    quote_matched: bool = True


class LocalDiagnoseRead(BaseModel):
    summary: str
    issues: list[LocalDiagnoseIssueRead] = Field(default_factory=list)
    selection_start: int
    selection_end: int
    base_content_hash: str
    meta: GenerationMeta
    # 引用对不上原文而被丢弃的意见条数（全丢会直接报错，不会走到这里）。
    dropped_issues: int = 0


class NodeContentRead(BaseModel):
    """正文生成/润色结果；默认写回节点，`preview` 时节点保持不变。"""

    content: str
    node: NodeRead
    meta: GenerationMeta
    audit: TextAuditRead | None = None
    # v0.2：先台账冲突、后 lint；冲突未清零时 blocked=true。
    conflicts: list[ConflictRead] = Field(default_factory=list)
    quality: QualityReportRead | None = None
    context_manifest: list[ContextBlockRead] | None = None
    # 12.11：回显本次使用的补丁与确定性「方向应用说明」。
    ledger_patch: LedgerPatch | None = None
    patch_hash: str | None = None
    direction_note: str | None = None


class NodeRevisionRead(BaseModel):
    id: str
    node_id: str
    title: str | None
    summary: str | None
    core: str | None
    content: str | None
    # 写入序号：`created_at` 只到秒，同一秒内多次保存要靠它区分先后。
    seq: int = 0
    created_at: str


class NodeRevisionList(BaseModel):
    revisions: list[NodeRevisionRead]


class RevisionRestore(BaseModel):
    """恢复历史版本的请求体；幂等键避免重复点击产生多条同内容版本。"""

    idempotency_key: str | None = Field(default=None, max_length=128)
    base_content_hash: str | None = Field(default=None, max_length=64)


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
        seq=revision.seq,
        created_at=revision.created_at,
    )


def shot_to_read(shot: Shot) -> ShotRead:
    character_ids = load_json_value(shot.character_ids_json)
    blocks = load_json_value(getattr(shot, "prompt_blocks_json", None))
    checks = load_json_value(getattr(shot, "checks_json", None))
    bindings = load_json_value(getattr(shot, "reference_bindings_json", None))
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
        scene_no=shot.scene_no,
        beat=shot.beat,
        camera_motion=shot.camera_motion,
        focal_length=shot.focal_length,
        start_state=shot.start_state,
        end_state=shot.end_state,
        prompt_blocks=blocks if isinstance(blocks, dict) else None,
        checks=checks if isinstance(checks, dict) else None,
        reference_bindings=[
            ReferenceBinding.model_validate(value)
            for value in bindings
            if isinstance(value, dict)
        ]
        if isinstance(bindings, list)
        else [],
        approved_at=shot.approved_at,
        created_at=shot.created_at,
        updated_at=shot.updated_at,
        revision=row_revision(shot),
        prompt_stale=bool(isinstance(blocks,dict) and blocks.get("_stale") is True),
    )


def setting_item_to_read(item: SettingItem) -> SettingItemRead:
    traits = load_json_value(item.traits_json)
    view_prompts = load_json_value(item.view_prompts_json)
    reference_images = load_json_value(item.reference_images_json)
    lock_words = load_json_value(getattr(item, "lock_words_json", None))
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
        lock_words=[
            LockWord.model_validate(value)
            for value in lock_words
            if isinstance(value, dict)
        ]
        if isinstance(lock_words, list)
        else [],
        tags=[value for value in tags if isinstance(value, str)]
        if isinstance(tags, list)
        else [],
        created_at=item.created_at,
        updated_at=item.updated_at,
        revision=row_revision(item),
    )


def node_to_read(node: Node, *, include_content: bool = True) -> NodeRead:
    return NodeRead(
        id=node.id,
        project_id=node.project_id,
        parent_id=node.parent_id,
        selected_child_id=node.selected_child_id,
        title=node.title,
        summary=node.summary,
        core=node.core,
        content=node.content if include_content else None,
        content_hash=hashlib.sha256(
            (node.content or "").encode("utf-8")
        ).hexdigest(),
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
        outline_item_id=node.outline_item_id,
    )


def outline_item_to_read(
    item: OutlineItem, nodes: list[Node], active_path_ids: set[str]
) -> OutlineItemRead:
    """大纲条目 ORM → API 读模型；`nodes` 是引用该条的全部节点。"""
    return OutlineItemRead(
        id=item.id,
        project_id=item.project_id,
        order_index=int(item.order_index or 0),
        text=item.text,
        source=item.source,
        nodes=[
            OutlineNodeRef(
                id=node.id,
                title=node.title,
                status=node.status,
                on_active_path=node.id in active_path_ids,
            )
            for node in nodes
        ],
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def outline_to_list(
    items: list[OutlineItem],
    nodes: list[Node],
    active_path: list[Node],
) -> OutlineList:
    """按顺序输出大纲，并把节点归到各自的条目下。"""
    active_path_ids = {node.id for node in active_path}
    by_item: dict[str, list[Node]] = {}
    for node in sorted(nodes, key=lambda item: (item.created_at, item.id)):
        if node.outline_item_id:
            by_item.setdefault(node.outline_item_id, []).append(node)
    return OutlineList(
        items=[
            outline_item_to_read(item, by_item.get(item.id, []), active_path_ids)
            for item in items
        ],
        total=len(items),
        active_path=[node.id for node in active_path],
    )


# --- v0.2 叙事台账（设计说明 2.2.2 / 12.3） ---

LedgerKind = Literal["fact", "relation", "event"]


class LedgerFactRead(BaseModel):
    id: str
    project_id: str
    subject_type: str
    subject_id: str | None
    subject_name: str
    predicate: str
    value: str
    valid_from_node: str | None
    valid_to_node: str | None
    status: Literal["active", "superseded"]
    confidence: Literal["fact", "inferred"]
    evidence: str | None
    source: str
    created_at: str
    updated_at: str
    valid_at_node: bool = True


class LedgerRelationRead(BaseModel):
    id: str
    project_id: str
    a_name: str
    b_name: str
    surface: str | None
    true_relation: str | None
    known_by: dict[str, KnowledgeState]
    facade: bool
    evidence: str | None
    valid_from_node: str | None
    valid_to_node: str | None
    status: Literal["active", "superseded"]
    created_at: str
    updated_at: str
    valid_at_node: bool = True


class LedgerEventRead(BaseModel):
    id: str
    project_id: str
    kind: Literal["foreshadow", "twist", "reveal", "payoff"]
    description: str
    keywords: list[str]
    related: list[str]
    state: Literal["planned", "planted", "recovered"]
    planted_node: str | None
    planned_reveal_node: str | None
    recovered_node: str | None
    review_count: int
    last_reviewed_at: str | None
    defer_reason: str | None
    evidence: str | None
    created_at: str
    updated_at: str


class LedgerPendingReviewRead(BaseModel):
    id: str
    kind: LedgerKind
    reason: str
    summary: str
    can_confirm: bool


class LedgerRead(BaseModel):
    node_id: str | None = None
    facts: list[LedgerFactRead] = Field(default_factory=list)
    relations: list[LedgerRelationRead] = Field(default_factory=list)
    events: list[LedgerEventRead] = Field(default_factory=list)
    pending_review: list[LedgerPendingReviewRead] = Field(default_factory=list)


class LedgerExtractRequest(BaseModel):
    node_id: str
    # 不传时用节点当前正文；允许前端把预览里编辑后的稿子传进来。
    text: str | None = Field(default=None, max_length=20000)
    source: Literal["confirmed_text", "model_declared"] = "confirmed_text"
    ledger_candidate_policy: Literal["strict", "safe_partial"] | None = Field(
        default=None, description="缺省 strict 保留旧门禁；显式 safe_partial 仅隔离服务器提取的无效候选，不改变原文、分支、事务和作者证据校验。",
    )
    # 12.11：可显式带补丁；不带时后端读保存时写入的「已提交」标记。
    ledger_patch: LedgerPatch | None = None


class LedgerExtractRead(BaseModel):
    counts: dict[str, dict[str, int]]
    status: Literal["succeeded", "partial"] = "succeeded"
    uncertain_skipped: dict[str, int] = Field(default_factory=dict)
    invalid_evidence_skipped: dict[str, int] = Field(default_factory=dict)
    invalid_evidence_reasons: dict[str, int] = Field(default_factory=dict)
    # 本章计划回收但未回收的伏笔数（review_count 已递增）
    deferred_count: int = 0
    conflicts: list[ConflictRead] = Field(default_factory=list)
    facts: list[LedgerFactRead] = Field(default_factory=list)
    relations: list[LedgerRelationRead] = Field(default_factory=list)
    events: list[LedgerEventRead] = Field(default_factory=list)


class LedgerUpdateRequest(BaseModel):
    kind: LedgerKind
    # 不传 id 表示手动新增；传 id 表示编辑。
    id: str | None = None
    node_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class LedgerResolveRequest(BaseModel):
    kind: LedgerKind
    id: str
    action: str
    node_id: str | None = None
    reason: str | None = Field(default=None, max_length=500)


def _bool_dict(raw: str | None) -> dict[str, KnowledgeState]:
    return knowledge_dict(raw)


def _string_list(raw: str | None) -> list[str]:
    value = load_json_value(raw)
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def fact_to_read(fact: NarrativeFact, valid: bool = True) -> LedgerFactRead:
    return LedgerFactRead(
        id=fact.id,
        project_id=fact.project_id,
        subject_type=fact.subject_type,
        subject_id=fact.subject_id,
        subject_name=fact.subject_name,
        predicate=fact.predicate,
        value=fact.value,
        valid_from_node=fact.valid_from_node,
        valid_to_node=fact.valid_to_node,
        status=fact.status,
        confidence=fact.confidence,
        evidence=fact.evidence,
        source=fact.source,
        created_at=fact.created_at,
        updated_at=fact.updated_at,
        valid_at_node=valid,
    )


def relation_to_read(
    relation: CharacterRelation, valid: bool = True
) -> LedgerRelationRead:
    return LedgerRelationRead(
        id=relation.id,
        project_id=relation.project_id,
        a_name=relation.a_name,
        b_name=relation.b_name,
        surface=relation.surface,
        true_relation=relation.true_relation,
        known_by=_bool_dict(relation.known_by_json),
        facade=bool(relation.facade),
        evidence=relation.evidence,
        valid_from_node=relation.valid_from_node,
        valid_to_node=relation.valid_to_node,
        status=relation.status,
        created_at=relation.created_at,
        updated_at=relation.updated_at,
        valid_at_node=valid,
    )


def event_to_read(event: NarrativeEvent) -> LedgerEventRead:
    return LedgerEventRead(
        id=event.id,
        project_id=event.project_id,
        kind=event.kind,
        description=event.description,
        keywords=_string_list(event.keywords_json),
        related=_string_list(event.related_json),
        state=event.state,
        planted_node=event.planted_node,
        planned_reveal_node=event.planned_reveal_node,
        recovered_node=event.recovered_node,
        review_count=event.review_count,
        last_reviewed_at=event.last_reviewed_at,
        defer_reason=event.defer_reason,
        evidence=event.evidence,
        created_at=event.created_at,
        updated_at=event.updated_at,
    )


def ledger_sync_job_to_read(
    job: LedgerSyncJob, *, node_title: str | None = None
) -> LedgerSyncJobRead:
    """任务 ORM → API 读模型；result_json 解成对象供前端展示跳过数。"""
    raw_result = load_json_value(job.result_json)
    return LedgerSyncJobRead(
        id=job.id,
        project_id=job.project_id,
        node_id=job.node_id,
        node_title=node_title,
        revision_id=job.revision_id,
        content_hash=job.content_hash,
        mode=job.mode,
        status=job.status,
        attempts=int(job.attempts or 0),
        skipped=int(job.skipped or 0),
        last_error_code=job.last_error_code,
        last_error_message=job.last_error_message,
        next_retry_at=job.next_retry_at,
        created_at=job.created_at,
        finished_at=job.finished_at,
        result=raw_result if isinstance(raw_result, dict) else None,
    )

# --- 3.7 作者全文搜索与安全替换（方案 §3.7） ---


class TextSearchHit(BaseModel):
    """一处命中的可点击信息。

    `start/end` 是正文内偏移（用于高亮）；标题命中时为 -1，`source_kind`
    为 `title`。
    """

    node_id: str
    node_title: str
    revision_id: str | None = None
    source_kind: str
    start: int
    end: int
    matched: str
    excerpt: str
    order_index: int


class TextSearchRead(BaseModel):
    query: str
    terms: list[str]
    scope: str
    hits: list[TextSearchHit]
    total: int
    truncated: bool
    scanned_nodes: int


class ReplacePreviewItem(BaseModel):
    node_id: str
    node_title: str
    hits: int
    before_hash: str
    sample_before: str
    sample_after: str
    content_before: str
    content_after: str


class ReplacePreviewRead(BaseModel):
    find: str
    replace: str
    items: list[ReplacePreviewItem]
    total_hits: int


class ReplacePreviewRequest(BaseModel):
    find: str
    replace: str
    node_ids: list[str]


class ReplaceItemRequest(BaseModel):
    """应用时逐项带回预览得到的 hash 与命中数，用于检测"预览后又被改"。"""

    node_id: str
    before_hash: str | None = None
    expected_hits: int | None = None


class ReplaceApplyRequest(BaseModel):
    find: str
    replace: str
    items: list[ReplaceItemRequest]


class ReplaceItemResult(BaseModel):
    node_id: str
    node_title: str
    replaced: int
    status: str
    revision_id: str | None = None
    ledger_job_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class ReplaceApplyRead(BaseModel):
    batch_id: str
    items: list[ReplaceItemResult]
    stopped_at: str | None = None
    reverted: bool = False


class ReplaceBatchItemRead(BaseModel):
    node_id: str
    node_title: str
    replaced: int
    status: str
    revision_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    reverted_at: str | None = None


class ReplaceBatchRead(BaseModel):
    batch_id: str
    created_at: str
    items: list[ReplaceBatchItemRead]
    succeeded: int
    failed: int
    reverted: int


# --- 3.11 完整项目备份与恢复（方案 §3.11） ---
#
# 与「交接包」不同：交接包是给人读的交付文档，这里是能原样恢复的数据包。
# 两个接口因此分成两类字段：`compatible` 决定能不能恢复，
# `issues` 决定「为什么不能」或「恢复后会补什么」。


class ArchiveIssueRead(BaseModel):
    level: str
    code: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)


class ArchiveTableRead(BaseModel):
    name: str
    rows: int


class ArchiveAttachmentStatsRead(BaseModel):
    count: int
    bytes: int


class ArchiveInspectRead(BaseModel):
    """备份包预览：不改库，只回答「这是什么、能不能恢复、会补什么」。"""

    format: str | None
    archive_version: str | None
    schema_version: int | None
    current_schema_version: int
    app_version: str | None
    exported_at: str | None
    project_title: str | None
    project_id: str | None
    compatible: bool
    tables: list[ArchiveTableRead]
    omitted_tables: dict[str, str] = Field(default_factory=dict)
    attachments: ArchiveAttachmentStatsRead
    issues: list[ArchiveIssueRead] = Field(default_factory=list)


class ArchiveRestoreAttachmentRead(BaseModel):
    restored: int
    declared: int


class ArchiveQueueResetRead(BaseModel):
    """一条「执行队列没有恢复运行态」的记录（方案 §9.3）。

    字段名用 `from_status` / `to_status` 而不是 `from` / `to`：后者是
    Python 关键字，加别名只会让前后端两边各记一套名字。
    """

    table: str
    id: str | None = None
    from_status: str
    to_status: str


class ArchiveAutoBackupRead(BaseModel):
    """覆盖式恢复前自动写下的备份（方案 §9.3 要求「先自动备份」）。"""

    path: str
    bytes: int
    note: str


class ArchiveRestoreRead(BaseModel):
    project_id: str
    mode: str
    title: str
    tables: dict[str, int]
    total_rows: int
    attachments: ArchiveRestoreAttachmentRead
    exported_at: str | None
    source_schema_version: int | None
    warnings: list[ArchiveIssueRead] = Field(default_factory=list)
    # 执行队列（台账同步、拆镜、Agent Run）导入后不恢复运行态，这里如实列出
    # 被改成终态的那些行，避免用户以为「恢复后任务还在跑」。
    queue_resets: list[ArchiveQueueResetRead] = Field(default_factory=list)
    auto_backup: ArchiveAutoBackupRead | None = None
