import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useTakeGenerationSettings } from '@/lib/generation-settings'

import { ApiError, apiFetch, apiStream, type StreamEvent } from './http'
import { projectListQueryKey, projectQueryKey } from './projects'
import type {
  CandidateGenerate,
  CandidateList,
  ContentBrief,
  DirectionPatch,
  GenerationSettings,
  LedgerPatch,
  NodeContent,
  NodeCreate,
  NodeRevisionList,
  NodeSave,
  NodeUpdate,
  SelectNodeResult,
  StoryNode,
  StoryTree,
} from './types'

export const treeQueryKey = (projectId: string) =>
  ['projects', projectId, 'tree'] as const

/** 树、节点、路径变化都会影响项目详情与列表统计，统一失效。 */
function useInvalidateStoryTree(projectId: string) {
  const queryClient = useQueryClient()

  return () => {
    void queryClient.invalidateQueries(
      { queryKey: treeQueryKey(projectId) },
      { cancelRefetch: false },
    )
    void queryClient.invalidateQueries(
      { queryKey: projectQueryKey(projectId) },
      { cancelRefetch: false },
    )
    void queryClient.invalidateQueries(
      { queryKey: projectListQueryKey },
      { cancelRefetch: false },
    )
    // 12.14：节点增删/选中会改变每条大纲的进度。
    void queryClient.invalidateQueries(
      { queryKey: ['projects', projectId, 'outline'] },
      { cancelRefetch: false },
    )
  }
}

/** 目录和画布只加载结构。正文与设置页需要完整内容，两种结果分开缓存。 */
export function useStoryTree(projectId: string, compact = false) {
  return useQuery({
    queryKey: [...treeQueryKey(projectId), compact ? 'compact' : 'full'],
    queryFn: () => apiFetch<StoryTree>(
      `/projects/${projectId}/tree${compact ? '?include_content=false' : ''}`,
    ),
    retry: false,
  })
}

export function useNodeDetail(projectId: string, nodeId?: string) {
  return useQuery({
    queryKey: [...treeQueryKey(projectId), 'node', nodeId],
    queryFn: () => apiFetch<StoryNode>(`/nodes/${nodeId}`),
    enabled: Boolean(nodeId),
    staleTime: 0,
    retry: false,
  })
}

export function useCreateNode(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)

  return useMutation({
    mutationFn: (payload: NodeCreate) =>
      apiFetch<StoryNode>(`/projects/${projectId}/nodes`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

interface UpdateNodeVariables {
  nodeId: string
  payload: NodeUpdate
  signal?: AbortSignal
}

export function useUpdateNode(projectId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ nodeId, payload, signal }: UpdateNodeVariables) =>
      apiFetch<NodeSave>(`/nodes/${nodeId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
        signal,
      }),
    onSuccess: async (saved) => {
      // 先更新正在编辑的节点。全书缓存直接替换这一章，避免保存又下载整本书。
      const prefix = treeQueryKey(projectId)
      const fullKey = [...prefix, 'full']
      const detailKey = [...prefix, 'node', saved.id]
      await Promise.all([fullKey, detailKey].map((queryKey) => queryClient.cancelQueries({ queryKey })))
      queryClient.setQueryData(detailKey, saved)
      queryClient.setQueryData<StoryTree>(fullKey, (old) => old && ({
        ...old,
        nodes: old.nodes.map((node) => node.id === saved.id ? saved : node),
        opening_candidates: old.opening_candidates?.map((node) => node.id === saved.id ? saved : node),
      }))
      // 回到作品库时立即取最新字数和末章标题，无需在编辑页重取列表。
      void queryClient.invalidateQueries({ queryKey: projectListQueryKey, refetchType: 'none' })
      void queryClient.invalidateQueries({ queryKey: [...prefix, 'compact'] })
      void queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'storyline'] })
      void queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'search'] })
      void queryClient.invalidateQueries({ queryKey: ['nodes', saved.id, 'revisions'] })
      void queryClient.invalidateQueries(
        { queryKey: projectQueryKey(projectId) },
        { cancelRefetch: false },
      )
      void queryClient.invalidateQueries(
        { queryKey: ['projects', projectId, 'ledger-sync-jobs'] },
        { cancelRefetch: false },
      )
      void queryClient.invalidateQueries(
        { queryKey: ['projects', projectId, 'outline'] },
        { cancelRefetch: false },
      )
    },
  })
}

export function useDeleteNode(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)

  return useMutation({
    mutationFn: (nodeId: string) =>
      apiFetch<void>(`/nodes/${nodeId}`, { method: 'DELETE' }),
    onSuccess: invalidate,
  })
}

export function useSelectNode(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)

  return useMutation({
    mutationFn: (nodeId: string) =>
      apiFetch<SelectNodeResult>(`/nodes/${nodeId}/select`, { method: 'POST' }),
    onSuccess: invalidate,
  })
}

interface EndingVariables {
  nodeId: string
  isEnding: boolean
}

export function useSetEnding(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)

  return useMutation({
    mutationFn: ({ nodeId, isEnding }: EndingVariables) =>
      apiFetch<StoryNode>(`/nodes/${nodeId}/ending`, {
        method: 'POST',
        body: JSON.stringify({ is_ending: isEnding }),
      }),
    onSuccess: invalidate,
  })
}

interface GenerateCandidatesVariables {
  nodeId: string
  payload: CandidateGenerate
}

/** W1 由后端 mock provider 返回假候选（决策 D1）；W2 换成真实模型。 */
export function useGenerateCandidates(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)
  const takeSettings = useTakeGenerationSettings()

  return useMutation({
    mutationFn: ({ nodeId, payload }: GenerateCandidatesVariables) =>
      apiFetch<CandidateList>(`/nodes/${nodeId}/candidates:generate`, {
        method: 'POST',
        body: JSON.stringify({ ...payload, settings: takeSettings() ?? payload.settings ?? null }),
      }),
    onSuccess: invalidate,
  })
}

/** 空树 AI 开篇：生成/换一批 3–5 个开篇候选，挂在隐藏的临时根下。 */
export function useGenerateOpeningCandidates(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)
  const takeSettings = useTakeGenerationSettings()

  return useMutation({
    mutationFn: (payload: CandidateGenerate) =>
      apiFetch<CandidateList>(
        `/projects/${projectId}/opening:candidates:generate`,
        {
          method: 'POST',
          body: JSON.stringify({ ...payload, settings: takeSettings() ?? payload.settings ?? null }),
        },
      ),
    onSuccess: invalidate,
  })
}

/** 一键起草只生成一项，选中前后都不能替换已有分支或正文。 */
export function usePrepareChapter(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)
  const takeSettings = useTakeGenerationSettings()

  return useMutation({
    mutationFn: async ({ parent, candidateId, signal, roundSettings }: { parent: StoryNode | null; candidateId?: string; signal: AbortSignal; roundSettings?: GenerationSettings | null }) => {
      const settings=roundSettings===undefined?takeSettings('writing'):roundSettings
      const project = `/projects/${projectId}`
      const tree = await apiFetch<StoryTree>(`${project}/tree?include_content=false`, { signal })
      const current = tree.nodes.find((item) => item.id === tree.active_node_id)
      const choices = parent ? tree.nodes.filter(n => n.parent_id === parent.id) : (tree.opening_candidates ?? [])
      const existing = candidateId ? choices.find(n => n.id === candidateId) : undefined
      const validExisting = existing && choices.length === 1 && existing.source === 'ai' && existing.status === 'candidate' && !existing.content?.trim()
      if ((candidateId && !validExisting) || (parent
        ? !current || current.id !== parent.id || current.is_ending ||
          current.content_hash !== parent.content_hash || (!candidateId && choices.length > 0)
        : tree.nodes.length || (!candidateId && tree.opening_placeholder_id)
      )) {
        throw new ApiError('已有章节或候选变化，请回到故事树查看。', 'CHAPTER_CHANGED', 409)
      }
      const start = parent ? `/nodes/${parent.id}/candidates:generate` : `${project}/opening:candidates:generate`
      const candidates = existing ? [existing] : (await apiFetch<CandidateList>(start, {
        method: 'POST',
        body: JSON.stringify({ count: 1, settings }),
        signal,
      })).candidates
      if (candidates.length !== 1) throw new ApiError('请到故事树选择一个方向。', 'CHAPTER_CHANGED', 409)
      const select = parent ? 'select' : 'opening:select'
      const selected = await apiFetch<SelectNodeResult>(
        `/nodes/${candidates[0].id}/${select}?only_candidate=true`,
        { method: 'POST', signal },
      )
      const node = await apiFetch<StoryNode>(`/nodes/${selected.active_node_id}`, { signal })
      if (node.content || node.parent_id !== (parent?.id ?? null)) {
        throw new ApiError('本章已变化，请在故事树中查看。', 'CHAPTER_CHANGED', 409)
      }
      return node
    },
    // 关闭弹窗或选中失败时，服务端可能已建好候选。
    onSettled: invalidate,
  })
}

/** 选中开篇候选：内容并入正式根，临时根与其余候选删除。 */
export function useSelectOpeningCandidate(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)

  return useMutation({
    mutationFn: (nodeId: string) =>
      apiFetch<SelectNodeResult>(`/nodes/${nodeId}/opening:select`, {
        method: 'POST',
      }),
    onSuccess: invalidate,
  })
}

/** 放弃开篇候选：删除临时根及其所有候选。 */
export function useDiscardOpening(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)

  return useMutation({
    mutationFn: () =>
      apiFetch<void>(`/projects/${projectId}/opening`, { method: 'DELETE' }),
    onSuccess: invalidate,
  })
}

function contentBody(
  instruction?: string,
  preview = false,
  settings: GenerationSettings | null = null,
  direction?: string,
  relaxedRuleIds?: string[],
  ledgerPatch?: LedgerPatch | null,
  requestId?: string,
  authorExcludes?: string[],
): string {
  return JSON.stringify({
    instruction: instruction?.trim() || null,
    direction: direction?.trim() || null,
    relaxed_rule_ids: relaxedRuleIds ?? [],
    ...(preview ? { preview: true } : {}),
    settings,
    ...(ledgerPatch ? { ledger_patch: ledgerPatch } : {}),
    ...(requestId ? { request_id: requestId } : {}),
    // F1：作者在预览里排除的块；空数组不发，保持旧请求体不变。
    ...(authorExcludes?.length ? { author_excludes: authorExcludes } : {}),
  })
}

export type ContentPreviewMode = 'generate' | 'polish'

interface ContentPreviewVariables {
  nodeId: string
  mode: ContentPreviewMode
  instruction?: string
  direction?: string
  relaxedRuleIds?: string[]
  ledgerPatch?: LedgerPatch | null
  requestId?: string
  /** F1：本次预览要排除的上下文块 id；只在用户显式排除时传。 */
  authorExcludes?: string[]
  signal?: AbortSignal
  roundSettings?: GenerationSettings | null
}

/**
 * 正文生成/润色预览：只返回模型结果，不写回节点、不新增版本。
 * 正文页确认替换后，再通过 PATCH 手动保存。
 */
export function usePreviewNodeContent() {
  const takeSettings = useTakeGenerationSettings()

  return useMutation({
    mutationFn: ({
      nodeId,
      mode,
      instruction,
      direction,
      relaxedRuleIds,
      ledgerPatch,
      requestId,
      authorExcludes,
      signal,
      roundSettings,
    }: ContentPreviewVariables) =>
      apiFetch<NodeContent>(`/nodes/${nodeId}/content:${mode}`, {
        method: 'POST',
        body: contentBody(
          instruction,
          true,
          roundSettings===undefined?takeSettings('writing'):roundSettings,
          direction,
          relaxedRuleIds,
          ledgerPatch,
          requestId,
          authorExcludes,
        ),
        signal,
      }),
  })
}

/**
 * 流式正文起草：边生成边回调 delta，结束由 done 事件给出完整结果。
 *
 * 目前只有起草端点；润色仍在非流式路径上。
 */
export function useStreamNodeContent() {
  const takeSettings = useTakeGenerationSettings()

  return async function streamNodeContent(
    {
      nodeId,
      mode,
      instruction,
      direction,
      relaxedRuleIds,
      ledgerPatch,
      requestId,
      authorExcludes,
      signal,
      roundSettings,
    }: ContentPreviewVariables,
    onEvent: (event: StreamEvent) => void,
  ): Promise<void> {
    await apiStream(
      `/nodes/${nodeId}/content:${mode}:stream`,
      {
        method: 'POST',
        body: contentBody(
          instruction,
          true,
          roundSettings===undefined?takeSettings('writing'):roundSettings,
          direction,
          relaxedRuleIds,
          ledgerPatch,
          requestId,
          authorExcludes,
        ),
        signal,
      },
      onEvent,
    )
  }
}

/** 局部 AI 编辑（方案 §3.9）：选中一段，只改这一段。 */
export type LocalEditIntent = 'polish' | 'tighten' | 'expand' | 'dialogue' | 'rhythm' | 'continuity'

export const LOCAL_EDIT_INTENTS: {
  value: LocalEditIntent
  label: string
  /** 改写模式下的意图说明。 */
  hint: string
  /** 诊断模式下的「看什么」：同一组意图，另一种用法。 */
  hintDiagnose: string
}[] = [
  { value: 'continuity', label: '衔接前文', hint: '只修正与前章改动相关的表述', hintDiagnose: '核对前后文' },
  { value: 'polish', label: '润色', hint: '改善语言与节奏，不动情节', hintDiagnose: '挑拖沓的句子、别扭的语序' },
  { value: 'tighten', label: '精简', hint: '删重复与赘词，保留信息', hintDiagnose: '找重复、赘词与说了两遍的信息' },
  { value: 'expand', label: '展开', hint: '把概述写成具体场景', hintDiagnose: '指出只剩概述、缺细节的地方' },
  { value: 'dialogue', label: '对白', hint: '让人物说话更像本人', hintDiagnose: '挑不像人物本人说的话' },
  { value: 'rhythm', label: '节奏', hint: '调整句长与段落切分', hintDiagnose: '看句长分布与段落切分' },
]

/** 后端字段是 snake_case；在这里一次转好，组件只认 camelCase。 */
export interface LocalEditSegment {
  index: number
  original: string
  suggestion: string
}

export interface LocalEditResult {
  content: string
  suggestion: string
  selectionStart: number
  selectionEnd: number
  baseContentHash: string
  echoedContext: boolean
  /** 逐段采纳用；空数组表示只能整段替换（段数不一致或原文空行不规范）。 */
  segments: LocalEditSegment[]
}

interface LocalEditVariables {
  baseContentHash: string
  nodeId: string
  selectionStart: number
  selectionEnd: number
  intent: LocalEditIntent
  instruction?: string
  /** 默认 true：只拿建议稿。采纳由调用方另发一次 `preview: false`。 */
  preview?: boolean
  signal?: AbortSignal
}

/**
 * 局部改写。
 *
 * 选区用字符偏移传，后端据此切段并校验「选区外不许变」。失败时后端返回
 * `LOCAL_EDIT_OUT_OF_SELECTION` 并说明原因（空的、被截断的、扩写过头），
 * 这里不吞掉——作者需要知道为什么这次没给结果。
 */
export function useLocalEdit() {
  return useMutation({
    mutationFn: async ({
      nodeId,
      baseContentHash,
      selectionStart,
      selectionEnd,
      intent,
      instruction,
      preview = true,
      signal,
    }: LocalEditVariables): Promise<LocalEditResult> => {
      const raw = await apiFetch<LocalEditResultRaw>(
        `/nodes/${nodeId}/content:local-edit`,
        {
          method: 'POST',
          body: JSON.stringify({
            base_content_hash: baseContentHash,
            selection_start: selectionStart,
            selection_end: selectionEnd,
            intent,
            instruction: instruction?.trim() || null,
            preview,
          }),
          signal,
        },
      )
      return {
        content: raw.content,
        suggestion: raw.suggestion,
        selectionStart: raw.selection_start,
        selectionEnd: raw.selection_end,
        baseContentHash: raw.base_content_hash,
        echoedContext: raw.echoed_context,
        segments: raw.segments ?? [],
      }
    },
  })
}

/** 诊断模式（方案 §3.9）：只给意见，不改正文。 */
export interface LocalDiagnoseIssue {
  kind: string
  quote: string
  comment: string
  fix: string
  /** false 表示引用的句子没在原文里找到（模型改写过的引用）。 */
  quoteMatched: boolean
}

export interface LocalDiagnoseResult {
  summary: string
  issues: LocalDiagnoseIssue[]
  selectionStart: number
  selectionEnd: number
  baseContentHash: string
  /** 引用对不上原文而被丢弃的意见条数。 */
  droppedIssues: number
}

interface DiagnoseVariables {
  baseContentHash: string
  nodeId: string
  selectionStart: number
  selectionEnd: number
  intent: LocalEditIntent
  instruction?: string
  signal?: AbortSignal
}

/**
 * 诊断选中的一段。
 *
 * 与改写分开成两个端点：那条能在 preview=false 时保存正文，诊断永远不写库。
 * 这里只负责取意见，采纳/保存都不经过它。
 */
export function useDiagnose() {
  return useMutation({
    mutationFn: async ({
      nodeId,
      baseContentHash,
      selectionStart,
      selectionEnd,
      intent,
      instruction,
      signal,
    }: DiagnoseVariables): Promise<LocalDiagnoseResult> => {
      const raw = await apiFetch<LocalDiagnoseResultRaw>(
        `/nodes/${nodeId}/content:diagnose`,
        {
          method: "POST",
          body: JSON.stringify({
            base_content_hash: baseContentHash,
            selection_start: selectionStart,
            selection_end: selectionEnd,
            intent,
            instruction: instruction?.trim() || null,
          }),
          signal,
        },
      )
      return {
        summary: raw.summary,
        // 后端是 snake_case，组件只认 camelCase：这里逐个字段转，别整体强转。
        // 漏掉 quote_matched 会让每条意见都被标成「引用没对上原文」。
        issues: (raw.issues ?? []).map((item) => ({
          kind: item.kind,
          quote: item.quote,
          comment: item.comment,
          fix: item.fix ?? '',
          quoteMatched: item.quote_matched !== false,
        })),
        selectionStart: raw.selection_start,
        selectionEnd: raw.selection_end,
        baseContentHash: raw.base_content_hash,
        droppedIssues: raw.dropped_issues ?? 0,
      }
    },
  })
}

interface LocalDiagnoseIssueRaw {
  kind: string
  quote: string
  comment: string
  fix?: string
  quote_matched?: boolean
}

type LocalDiagnoseResultRaw = {
  summary: string
  issues?: LocalDiagnoseIssueRaw[]
  selection_start: number
  selection_end: number
  base_content_hash: string
  dropped_issues?: number
}

type LocalEditResultRaw = {
  content: string
  suggestion: string
  selection_start: number
  selection_end: number
  base_content_hash: string
  echoed_context: boolean
  segments?: LocalEditSegment[]
}

interface DirectionPatchVariables {
  nodeId: string
  direction: string
  reason: string
}

/** 方向与台账冲突后，把用户理由翻译成一次性台账补丁。 */
export function useDirectionPatch() {
  return useMutation({
    mutationFn: ({ nodeId, direction, reason }: DirectionPatchVariables) =>
      apiFetch<DirectionPatch>(`/nodes/${nodeId}/content:direction:patch`, {
        method: 'POST',
        body: JSON.stringify({
          direction: direction.trim(),
          reason: reason.trim(),
        }),
      }),
  })
}

interface ContentBriefVariables {
  nodeId: string
  useAi?: boolean
  mode?: 'generate' | 'polish'
  direction?: string
  requestId?: string
  signal?: AbortSignal
}

/** 生成前「写作方向」页：静态/AI 建议 + 冲突检查。 */
export function useContentBrief() {
  return useMutation({
    mutationFn: ({
      nodeId,
      useAi,
      mode,
      direction,
      requestId,
      signal,
    }: ContentBriefVariables) =>
      apiFetch<ContentBrief>(`/nodes/${nodeId}/content:brief`, {
        method: 'POST',
        body: JSON.stringify({
          use_ai: useAi ?? false,
          mode: mode ?? 'generate',
          direction: direction?.trim() || null,
          ...(requestId ? { request_id: requestId } : {}),
        }),
        signal,
      }),
  })
}

/** 最近 10 个正文版本；详情面板按需展开时再拉取。 */
export function useNodeRevisions(nodeId: string, enabled = true) {
  return useQuery({
    queryKey: ['nodes', nodeId, 'revisions'] as const,
    queryFn: () => apiFetch<NodeRevisionList>(`/nodes/${nodeId}/revisions`),
    enabled: Boolean(nodeId) && enabled,
    retry: false,
  })
}

interface RestoreRevisionVariables {
  baseContentHash: string
  nodeId: string
  revisionId: string
  idempotencyKey?: string
}

/**
 * 把历史版本恢复为新版本。
 *
 * 服务端是「再写一次」而不是「回滚」：旧版本仍在列表里，当前正文变成新
 * 版本，所以恢复本身可以再次撤销。这里只负责失效缓存，不做本地内容改写。
 */
export function useRestoreRevision(projectId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ nodeId, revisionId, idempotencyKey, baseContentHash }: RestoreRevisionVariables) =>
      apiFetch<NodeSave>(`/nodes/${nodeId}/revisions/${revisionId}:restore`, {
        method: 'POST',
        body: JSON.stringify({
          base_content_hash: baseContentHash,
          idempotency_key: idempotencyKey ?? null,
        }),
      }),
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries(
        { queryKey: treeQueryKey(projectId) },
        { cancelRefetch: false },
      )
      void queryClient.invalidateQueries(
        { queryKey: projectQueryKey(projectId) },
        { cancelRefetch: false },
      )
      void queryClient.invalidateQueries(
        { queryKey: ['nodes', variables.nodeId, 'revisions'] },
        { cancelRefetch: false },
      )
      void queryClient.invalidateQueries(
        { queryKey: ['projects', projectId, 'ledger-sync-jobs'] },
        { cancelRefetch: false },
      )
    },
  })
}
