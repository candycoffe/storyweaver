import type { components, operations } from './schema'

export type Project = components['schemas']['ProjectRead']
export type ProjectListItem = components['schemas']['ProjectListItem']
export type ProjectList = components['schemas']['ProjectList']
export type ProjectCreate = components['schemas']['ProjectCreate']
export type ProjectUpdate = components['schemas']['ProjectUpdate']
// 3.10：作品库状态。后端是 Literal，openapi-typescript 会展开成联合类型，
// 这里取出来单独命名，好让前端的状态标签映射能对着它做穷尽检查。
// 注意取 `ProjectRead['status']`（必填非空）而不是 `ProjectUpdate['status']`
// （可选、可 null）——后者会把 null 混进联合类型，逼着每个 Switch 都处理它。
export type ProjectStatus = NonNullable<components['schemas']['ProjectRead']['status']>
export type ProjectSort = NonNullable<
  NonNullable<
    operations['list_projects_api_v1_projects_get']['parameters']['query']
  >['sort']
>
export type GenerationSettings = components['schemas']['GenerationSettings']
export type GenerationSettingsPreview = components['schemas']['GenerationSettingsPreviewRead']
export type TextAudit = components['schemas']['TextAuditRead']
export type AuditIssue = components['schemas']['AuditIssueRead']
export type StyleOptions = components['schemas']['StyleOptionsRead']
export type StyleOptionBoard = components['schemas']['StyleOptionBoardRead']
export type StyleConflict = components['schemas']['StyleConflictRead']
export type StyleProfileMatch = components['schemas']['StyleProfileMatchRead']
export type StyleMatchBoard = components['schemas']['StyleMatchBoardRead']
export type StyleProfileMatchRequest = components['schemas']['StyleProfileMatchRequest']

export type StoryNode = components['schemas']['NodeRead']
export type StoryTree = components['schemas']['StoryTreeRead']
export type NodeCreate = components['schemas']['NodeCreate']
export type NodeUpdate = components['schemas']['NodeUpdate']
export type NodeSave = components['schemas']['NodeSaveRead']
export type SelectNodeResult = components['schemas']['SelectNodeResult']
export type CandidateGenerate = components['schemas']['CandidateGenerateRequest']
export type CandidateList = components['schemas']['CandidateListRead']
export type StoryBibleGenerate = components['schemas']['StoryBibleGenerateRead']
export type StoryBibleSync = components['schemas']['StoryBibleSyncRead']
export type StoryBibleAudit = components['schemas']['StoryBibleAuditRead']
export type StoryBibleAuditField = components['schemas']['StoryBibleAuditFieldRead']
export type StoryBibleVerdict = StoryBibleAuditField['verdict']
export type StoryBibleMetaUpdate = components['schemas']['StoryBibleMetaUpdate']
export type OutlineList = components['schemas']['OutlineList']
export type OutlineItem = components['schemas']['OutlineItemRead']
export type OutlineNodeRef = components['schemas']['OutlineNodeRef']
export type OutlineItemInput = components['schemas']['OutlineItemInput']
export type OutlineGenerate = components['schemas']['OutlineGenerateRead']
export type OutlineGeneratedItem = components['schemas']['OutlineGeneratedItem']
export type StyleCardsGenerate = components['schemas']['StyleCardsGenerateRead']
export type StyleCardContext = components['schemas']['StyleCardContext']
export type ContentGenerate = components['schemas']['ContentGenerateRequest']
export type NodeContent = components['schemas']['NodeContentRead']
export type ContentBrief = components['schemas']['ContentBriefRead']
export type NodeRevision = components['schemas']['NodeRevisionRead']
export type NodeRevisionList = components['schemas']['NodeRevisionList']
export type SettingItem = components['schemas']['SettingItemRead']
export type SettingItemList = components['schemas']['SettingItemList']
export type SettingItemCreate = components['schemas']['SettingItemCreate']
export type SettingItemUpdate = components['schemas']['SettingItemUpdate']
export type SettingGenerate = components['schemas']['SettingGenerateRead']
export type SettingCandidate = components['schemas']['SettingCandidate']
export type SettingCandidateList = components['schemas']['SettingCandidateList']
export type SettingCandidateStats = components['schemas']['SettingCandidateStats']
export type SettingBulkItem = components['schemas']['SettingBulkItem']
export type SettingBulkResult = components['schemas']['SettingBulkResult']
export type ReferenceImage = components['schemas']['ReferenceImage']
export type ReferenceDeleteResult = components['schemas']['ReferenceDeleteRead']
export type AttachmentFile = components['schemas']['AttachmentFileRead']
export type AttachmentOrphanPreview = components['schemas']['AttachmentOrphanPreviewRead']
export type AttachmentCleanupResult = components['schemas']['AttachmentCleanupRead']
export type Shot = components['schemas']['ShotRead']
export type ShotList = components['schemas']['ShotList']
export type ShotCreate = components['schemas']['ShotCreate']
export type ShotUpdate = components['schemas']['ShotUpdate']
export type ShotGenerate = components['schemas']['ShotGenerateRead']
export type ShotSlot = components['schemas']['ShotSlotRead']
export type ShotChecks = components['schemas']['ShotChecks']
export type ShotIssue = components['schemas']['ShotIssue']
export type ShotChecksResult = components['schemas']['ShotChecksRead']
export type ShotPlanJob = components['schemas']['ShotPlanJobRead']
export type ShotPlanRequest = components['schemas']['ShotPlanRequest']
export type ShotLockResult = components['schemas']['ShotLockResult']
export type ExportCheck = components['schemas']['ExportCheckRead']
export type Conflict = components['schemas']['ConflictRead']
export type QualityReport = components['schemas']['QualityReportRead']
export type SemanticFinding = components['schemas']['SemanticFindingRead']
export type ContextBlock = components['schemas']['ContextBlockRead']
export type ContentAudit = components['schemas']['ContentAuditRead']
export type LedgerPatch = components['schemas']['LedgerPatch']
export type LedgerPatchOperation = NonNullable<LedgerPatch['operations']>[number]
export type LedgerPatchDiff = components['schemas']['LedgerPatchDiffRead']
export type DirectionPatch = components['schemas']['DirectionPatchRead']
export type LedgerKind = 'fact' | 'relation' | 'event'
export type LedgerFact = components['schemas']['LedgerFactRead']
export type LedgerRelation = components['schemas']['LedgerRelationRead']
export type LedgerEvent = components['schemas']['LedgerEventRead']
export type Ledger = components['schemas']['LedgerRead']
export type LedgerExtract = components['schemas']['LedgerExtractRead']
export type LedgerExtractRequest = components['schemas']['LedgerExtractRequest']
export type LedgerUpdateRequest = components['schemas']['LedgerUpdateRequest']
export type LedgerResolveRequest = components['schemas']['LedgerResolveRequest']
export type LedgerSyncJob = components['schemas']['LedgerSyncJobRead']
export type LedgerSyncJobList = components['schemas']['LedgerSyncJobList']
export type LedgerSyncStatus = LedgerSyncJob['status']
export type LedgerSyncWarning = components['schemas']['LedgerSyncWarningRead']
export type AgentConversation = components['schemas']['ConversationRead']
export type AgentConversationList = components['schemas']['ConversationListRead']
export type AgentConversationDetail = components['schemas']['ConversationDetailRead']
export type AgentMessage = components['schemas']['MessageRead']
export type AgentRun = components['schemas']['RunRead']
export type AgentStep = components['schemas']['StepRead']
export type AgentProposal = components['schemas']['ProposalRead']
export type AgentProposalApply = components['schemas']['ProposalApplyRead']
/** 待确认提案列表：节点详情据此显示「这一章有没有等我确认的稿」。 */
export type AgentProposalList = { items: AgentProposal[] }
export type AgentTurn = components['schemas']['TurnRead']
/** C1：一次草稿生成的上下文快照；blocks 与正文预览的清单同结构。 */
export type AgentContextSnapshot = components['schemas']['ContextSnapshotRead']
export type AgentContextSnapshotList = components['schemas']['ContextSnapshotList']
/** C3：两次快照的块级差异（新增 / 删除 / 变化 / 未变 / 判不出）。 */
export type AgentSnapshotDiff = components['schemas']['SnapshotDiffRead']
export type AgentSnapshotBlockDiff = components['schemas']['SnapshotBlockDiffRead']
export type AgentSnapshotRef = components['schemas']['SnapshotRefRead']
/** C3：跨 Run 交接摘要；saved=false 是预览，stale 表示来源正文已变。 */
export type AgentHandoff = components['schemas']['AgentHandoffRead']
export type AgentHandoffSource = components['schemas']['HandoffSourceRead']
export type AgentHandoffSave = components['schemas']['AgentHandoffSave']
/** 交接列表项：只给「引用上一轮交接」下拉用。 */
/** 导入纳入台账的排队结果：排了几章、预计几次调用、哪些没排及原因。 */
export interface ImportLedgerResult {
  queued: number
  calls: number
  skipped: { node_id: string; title: string; reason: string }[]
}

export interface AgentHandoffSummary {
  run_id: string
  goal: string
  saved_at?: string | null
  /** true=来源已变，false=仍有效，null=无法判定。 */
  stale?: boolean | null
}
export type AgentHandoffList = { items: AgentHandoffSummary[] }

/** 12.11 收尾：补丁事件未落到正文时，后端返回的可读事件。 */
export interface UnappliedPatchEvent {
  operation_index?: number
  kind?: string
  description: string
  related: string[]
  keywords: string[]
}

export type PatchNotAppliedAction = 'register' | 'discard' | 'cancel'


// --- 3.7 作者全文搜索与安全替换 ---

export type TextSearchHit = components['schemas']['TextSearchHit']
export type TextSearchResult = components['schemas']['TextSearchRead']
export type ReplacePreviewResult = components['schemas']['ReplacePreviewRead']
export type ReplacePreviewItem = components['schemas']['ReplacePreviewItem']
export type ReplaceApplyResult = components['schemas']['ReplaceApplyRead']
export type ReplaceItemResult = components['schemas']['ReplaceItemResult']
export type ReplaceBatch = components['schemas']['ReplaceBatchRead']

// --- 3.3 节拍卡 ---

export type BeatCard = components['schemas']['BeatCardRead']
export type BeatList = components['schemas']['BeatList']
export type BeatKind = 'scene' | 'beat' | 'info' | 'turn' | 'conflict' | 'hook'
export type BeatStatus = 'planned' | 'done' | 'skipped'
export type BeatGeneratedItem = components['schemas']['BeatGeneratedItem']

// --- 3.2 灵感花园 ---

export type InspirationCard = components['schemas']['InspirationRead']
export type InspirationList = components['schemas']['InspirationList']
export type InspirationKind = 'seed' | 'what_if' | 'combo'
export type ComboResult = components['schemas']['ComboResult']
export type PremiseDraft = components['schemas']['PremiseDraft']
export type PremiseGenerateRead = components['schemas']['PremiseGenerateRead']
export type PremiseDraftRead = components['schemas']['PremiseDraftRead']

// --- C2 章节摘要 ---

export type NodeSummary = components['schemas']['SummaryRead']

// --- 3.11 外部稿件导入 ---

export type ImportChapter = components['schemas']['ImportChapterRead']
export type ImportPreview = components['schemas']['ImportPreviewRead']
export type ImportApplyResult = components['schemas']['ImportApplyRead']

// --- 3.4 长篇故事线（只读） ---

export type Storyline = components['schemas']['StorylineRead']
export type StorylineNode = components['schemas']['StorylineNodeRead']
export type StorylineOutline = components['schemas']['StorylineOutlineRead']
export type StorylineFact = components['schemas']['StorylineFactRead']
export type StorylineRelation = components['schemas']['StorylineRelationRead']
export type StorylineEvent = components['schemas']['StorylineEventRead']
export type BeatGenerateRead = components['schemas']['BeatGenerateRead']
