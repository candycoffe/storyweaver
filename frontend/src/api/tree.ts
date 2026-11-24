import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import { projectListQueryKey, projectQueryKey } from './projects'
import type {
  CandidateGenerate,
  CandidateList,
  NodeCreate,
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

  return useMutation({
    mutationFn: ({ nodeId, payload }: GenerateCandidatesVariables) =>
      apiFetch<CandidateList>(`/nodes/${nodeId}/candidates:generate`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}