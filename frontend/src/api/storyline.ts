import { useQuery } from '@tanstack/react-query'

import { apiFetch } from './http'
import type { Storyline } from './types'

export const storylineQueryKey = (projectId: string) =>
  ['projects', projectId, 'storyline'] as const

/**
 * 长篇故事线（方案 §3.4）：只读，一次拿全。
 *
 * 不做分页与增量：一次是一个项目的当前分支，量级在几百条以内；
 * 分页只会让「这个分支写到哪了」这个问题更难回答。
 */
export function useStoryline(projectId: string) {
  return useQuery({
    queryKey: storylineQueryKey(projectId),
    queryFn: () => apiFetch<Storyline>(`/projects/${projectId}/storyline`),
    enabled: Boolean(projectId),
  })
}
