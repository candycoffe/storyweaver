import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import type { BeatCard, BeatList, BeatStatus } from './types'

export const beatsQueryKey = (projectId: string, nodeId: string) =>
  ['projects', projectId, 'nodes', nodeId, 'beats'] as const

/** 某节点的节拍卡列表（方案 §3.3）。 */
export function useBeats(projectId: string, nodeId: string | undefined) {
  return useQuery({
    queryKey: beatsQueryKey(projectId, nodeId ?? ''),
    queryFn: () => apiFetch<BeatList>(`/projects/${projectId}/nodes/${nodeId}/beats`),
    enabled: Boolean(nodeId),
  })
}

/** 新建一张节拍卡，追加到末尾。 */
export function useCreateBeat(projectId: string, nodeId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: { title: string; kind: string; detail?: string }) =>
      apiFetch<BeatCard>(`/projects/${projectId}/nodes/${nodeId}/beats`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: beatsQueryKey(projectId, nodeId),
      })
    },
  })
}

/** 改一张节拍卡（标题 / 类型 / 状态）。 */
export function useUpdateBeat(projectId: string, nodeId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: {
      beatId: string
      title?: string
      kind?: string
      status?: BeatStatus
    }) =>
      apiFetch<BeatCard>(`/projects/${projectId}/beats/${payload.beatId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          ...(payload.title === undefined ? {} : { title: payload.title }),
          ...(payload.kind === undefined ? {} : { kind: payload.kind }),
          ...(payload.status === undefined ? {} : { status: payload.status }),
        }),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: beatsQueryKey(projectId, nodeId),
      })
    },
  })
}

/** 删一张节拍卡。 */
export function useDeleteBeat(projectId: string, nodeId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (beatId: string) =>
      apiFetch<void>(`/projects/${projectId}/beats/${beatId}`, {
        method: 'DELETE',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: beatsQueryKey(projectId, nodeId),
      })
    },
  })
}
