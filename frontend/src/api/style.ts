import { useMutation, useQuery } from '@tanstack/react-query'

import { apiFetch } from './http'
import type { StyleOptions, StyleProfileMatch, StyleProfileMatchRequest } from './types'

export const styleOptionsQueryKey = ['style-options'] as const

/** 文风板块与标签；静态字典，整个会话复用。 */
export function useStyleOptions() {
  return useQuery({
    queryKey: styleOptionsQueryKey,
    queryFn: () => apiFetch<StyleOptions>('/style-options'),
    staleTime: Infinity,
  })
}

interface MatchStyleProfileVariables {
  projectId: string
  payload: StyleProfileMatchRequest
}

/** AI 匹配只返回推荐，不写项目；结果由设置页逐板块确认。 */
export function useMatchStyleProfile() {
  return useMutation({
    mutationFn: ({ projectId, payload }: MatchStyleProfileVariables) =>
      apiFetch<StyleProfileMatch>(`/projects/${projectId}/style-profile:match`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
  })
}