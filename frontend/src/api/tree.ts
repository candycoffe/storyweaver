import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useGenerationSettingsOverride } from '@/lib/generation-settings'

import { apiFetch } from './http'
import { projectListQueryKey, projectQueryKey } from './projects'
import type {
  CandidateGenerate,
  CandidateList,
  ContentBrief,
  GenerationSettings,
  NodeContent,
  NodeCreate,
  NodeRevisionList,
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
    void queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) })
    void queryClient.invalidateQueries({ queryKey: projectQueryKey(projectId) })
    void queryClient.invalidateQueries({ queryKey: projectListQueryKey })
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
}

export function useUpdateNode(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)

  return useMutation({
    mutationFn: ({ nodeId, payload }: UpdateNodeVariables) =>
      apiFetch<StoryNode>(`/nodes/${nodeId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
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

type ContentWritingMode = 'ai' | 'human' | 'polish'

interface ContentVariables {
  nodeId: string
  instruction?: string
  writingMode?: ContentWritingMode
  direction?: string
  relaxedRuleIds?: string[]
}

function contentBody(
  instruction?: string,
  writingMode?: ContentWritingMode,
  preview = false,
  settings: GenerationSettings | null = null,
  direction?: string,
  relaxedRuleIds?: string[],
): string {
  return JSON.stringify({
    instruction: instruction?.trim() || null,
    writing_mode: writingMode ?? null,
    direction: direction?.trim() || null,
    relaxed_rule_ids: relaxedRuleIds ?? [],
    ...(preview ? { preview: true } : {}),
    settings,
  })
}

/** AI 起草正文；后端会写回节点并记录旧版本。 */
export function useGenerateNodeContent(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)
  const settings = useGenerationSettingsOverride()

  return useMutation({
    mutationFn: ({
      nodeId,
      instruction,
      writingMode,
      direction,
      relaxedRuleIds,
    }: ContentVariables) =>
      apiFetch<NodeContent>(`/nodes/${nodeId}/content:generate`, {
        method: 'POST',
        body: contentBody(
          instruction,
          writingMode,
          false,
          settings,
          direction,
          relaxedRuleIds,
        ),
      }),
    onSuccess: invalidate,
  })
}

/** AI 润色已有正文；正文为空时后端会返回 CONTENT_REQUIRED。 */
export function usePolishNodeContent(projectId: string) {
  const invalidate = useInvalidateStoryTree(projectId)
  const settings = useGenerationSettingsOverride()

  return useMutation({
    mutationFn: ({
      nodeId,
      instruction,
      writingMode,
      direction,
      relaxedRuleIds,
    }: ContentVariables) =>
      apiFetch<NodeContent>(`/nodes/${nodeId}/content:polish`, {
        method: 'POST',
        body: contentBody(
          instruction,
          writingMode,
          false,
          settings,
          direction,
          relaxedRuleIds,
        ),
      }),
    onSuccess: invalidate,
  })
}

export type ContentPreviewMode = 'generate' | 'polish'

interface ContentPreviewVariables {
  nodeId: string
  mode: ContentPreviewMode
  instruction?: string
  direction?: string
  relaxedRuleIds?: string[]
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
    }: ContentPreviewVariables) =>
      apiFetch<NodeContent>(`/nodes/${nodeId}/content:${mode}`, {
        method: 'POST',
        body: contentBody(
          instruction,
          undefined,
          true,
          settings,
          direction,
          relaxedRuleIds,
        ),
      }),
  })
}

interface ContentBriefVariables {
  nodeId: string
  useAi?: boolean
  mode?: 'generate' | 'polish'
  direction?: string
}

/** 生成前「写作方向」页：静态/AI 建议 + 冲突检查。 */
export function useContentBrief() {
  return useMutation({
    mutationFn: ({ nodeId, useAi, mode, direction }: ContentBriefVariables) =>
      apiFetch<ContentBrief>(`/nodes/${nodeId}/content:brief`, {
        method: 'POST',
        body: JSON.stringify({
          use_ai: useAi ?? false,
          mode: mode ?? 'generate',
          direction: direction?.trim() || null,
        }),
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