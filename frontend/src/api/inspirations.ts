import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import type {
  InspirationCard,
  InspirationKind,
  InspirationList,
  PremiseDraftRead,
  PremiseGenerateRead,
  ComboResult,
} from './types'

export const inspirationsQueryKey = (projectId: string) =>
  ['projects', projectId, 'inspirations'] as const

/** 灵感卡列表（方案 §3.2）；归档默认不返回，但总数照报。 */
export function useInspirations(projectId: string) {
  return useQuery({
    queryKey: inspirationsQueryKey(projectId),
    queryFn: () =>
      apiFetch<InspirationList>(`/projects/${projectId}/inspirations`),
    enabled: Boolean(projectId),
  })
}

/** 新建一张灵感卡：保存即落库，界面中途离开也不丢。 */
export function useCreateInspiration(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: {
      content: string
      kind?: InspirationKind
      note?: string
    }) =>
      apiFetch<InspirationCard>(`/projects/${projectId}/inspirations`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: inspirationsQueryKey(projectId),
      })
    },
  })
}

/** 改一张卡：改内容 / 归档 / 恢复都走这里。 */
export function useUpdateInspiration(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: {
      id: string
      content?: string
      note?: string
      kind?: InspirationKind
      status?: 'active' | 'archived'
    }) => {
      const { id, ...rest } = payload
      return apiFetch<InspirationCard>(`/projects/${projectId}/inspirations/${id}`, {
        method: 'PATCH',
        body: JSON.stringify(rest),
      })
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: inspirationsQueryKey(projectId),
      })
    },
  })
}

/** 随机组合两张卡；不调模型、不写库，作者觉得有用再自己存。 */
export function useCombineInspirations(projectId: string) {
  return useMutation({
    mutationFn: () =>
      apiFetch<ComboResult>(`/projects/${projectId}/inspirations:combo`, {
        method: 'POST',
      }),
  })
}

/** 把选中的前提展开成故事事实六字段草稿；只返回草稿，不写库。 */
export function useDraftFromPremise(projectId: string) {
  return useMutation({
    mutationFn: (payload: {
      premise: string
      goal?: string
      obstacle?: string
      cost?: string
    }) =>
      apiFetch<PremiseDraftRead>(
        `/projects/${projectId}/inspirations:premise:draft`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
      ),
  })
}

/** 一次存多条（向导问答用）：同一事务，要么全成要么全不成。 */
export function useBatchCreateInspirations(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (
      items: { content: string; kind?: InspirationKind; note?: string }[],
    ) =>
      apiFetch<InspirationList>(`/projects/${projectId}/inspirations:batch`, {
        method: 'POST',
        body: JSON.stringify({ items }),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: inspirationsQueryKey(projectId),
      })
    },
  })
}

/**
 * AI 给出几个方向不同的故事前提；只返回候选，不写库。
 *
 * 传 `avoid` 就是「只换这一条」：后端只返回 1 条新的。
 */
export function useGeneratePremises(projectId: string) {
  return useMutation({
    mutationFn: (payload: { instruction?: string; avoid?: string[] } = {}) =>
      apiFetch<PremiseGenerateRead>(
        `/projects/${projectId}/inspirations:premises`,
        {
          method: 'POST',
          body: JSON.stringify(payload),
        },
      ),
  })
}
