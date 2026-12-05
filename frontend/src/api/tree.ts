import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useGenerationSettingsOverride } from '@/lib/generation-settings'

import { apiFetch } from './http'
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

/** 整棵树 + 当前路径（设计说明 5.2）。 */
export function useStoryTree(projectId: string) {
  return useQuery({
    queryKey: treeQueryKey(projectId),
    queryFn: () => apiFetch<StoryTree>(`/projects/${projectId}/tree`),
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
    onSuccess: () => {
      // 正文保存只影响树/项目详情/同步状态；不整批失效项目列表。
      void queryClient.invalidateQueries(
        { queryKey: treeQueryKey(projectId) },
        { cancelRefetch: false },
      )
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
  const settings = useGenerationSettingsOverride()

  return useMutation({
    mutationFn: ({ nodeId, payload }: GenerateCandidatesVariables) =>
      apiFetch<CandidateList>(`/nodes/${nodeId}/candidates:generate`, {
        method: 'POST',
        body: JSON.stringify({ ...payload, settings }),
      }),
    onSuccess: invalidate,
  })
}

/** 空树 AI 开篇：生成/换一批 3–5 个开篇候选，挂在隐藏的临时根下。 */
export function useGenerateOpeningCandidates(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)
  const settings = useGenerationSettingsOverride()

  return useMutation({
    mutationFn: (payload: CandidateGenerate) =>
      apiFetch<CandidateList>(
        `/projects/${projectId}/opening:candidates:generate`,
        {
          method: 'POST',
          body: JSON.stringify({ ...payload, settings }),
        },
      ),
    onSuccess: invalidate,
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
): string {
  return JSON.stringify({
    instruction: instruction?.trim() || null,
    direction: direction?.trim() || null,
    relaxed_rule_ids: relaxedRuleIds ?? [],
    ...(preview ? { preview: true } : {}),
    settings,
    ...(ledgerPatch ? { ledger_patch: ledgerPatch } : {}),
    ...(requestId ? { request_id: requestId } : {}),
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
  signal?: AbortSignal
}

/**
 * 正文生成/润色预览：只返回模型结果，不写回节点、不新增版本。
 * 正文页确认替换后，再通过 PATCH 手动保存。
 */
export function usePreviewNodeContent() {
  const settings = useGenerationSettingsOverride()

  return useMutation({
    mutationFn: ({
      nodeId,
      mode,
      instruction,
      direction,
      relaxedRuleIds,
      ledgerPatch,
      requestId,
      signal,
    }: ContentPreviewVariables) =>
      apiFetch<NodeContent>(`/nodes/${nodeId}/content:${mode}`, {
        method: 'POST',
        body: contentBody(
          instruction,
          true,
          settings,
          direction,
          relaxedRuleIds,
          ledgerPatch,
          requestId,
        ),
        signal,
      }),
  })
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
    mutationFn: ({ nodeId, revisionId, idempotencyKey }: RestoreRevisionVariables) =>
      apiFetch<NodeSave>(`/nodes/${nodeId}/revisions/${revisionId}:restore`, {
        method: 'POST',
        body: JSON.stringify({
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