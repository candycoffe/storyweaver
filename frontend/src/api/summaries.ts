import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import { storylineQueryKey } from './storyline'
import type { NodeSummary } from './types'

export const nodeSummaryQueryKey = (nodeId: string) =>
  ['nodes', nodeId, 'summary'] as const

/** 读某节点的最新摘要（含 stale）；没有返回 null，界面据此显示「未生成」。 */
export function useNodeSummary(nodeId: string | undefined) {
  return useQuery({
    queryKey: nodeSummaryQueryKey(nodeId ?? ''),
    queryFn: () => apiFetch<NodeSummary | null>(`/nodes/${nodeId}/summary`),
    enabled: Boolean(nodeId),
    // 摘要是派生内容，随时可能被正文变更标成 stale，不做长缓存。
    staleTime: 0,
  })
}

/** 生成摘要；同一份正文已生成过会直接复用（reused=true，不调模型）。 */
export function useGenerateSummary(projectId: string, nodeId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      apiFetch<{ summary: NodeSummary; reused: boolean; warnings: string[] }>(
        `/nodes/${nodeId}/summary`,
        { method: 'POST' },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: nodeSummaryQueryKey(nodeId) })
      // 故事线页也显示摘要状态，一起失效。
      void queryClient.invalidateQueries({ queryKey: storylineQueryKey(projectId) })
    },
  })
}
