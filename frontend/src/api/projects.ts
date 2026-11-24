import { useQuery } from '@tanstack/react-query'

import { apiFetch } from './http'
import type { Project } from './types'

export const projectQueryKey = (projectId: string) => ['projects', projectId] as const

/** 读取单个项目；供壳层显示项目名与保存状态。 */
export function useProject(projectId: string) {
  return useQuery({
    queryKey: projectQueryKey(projectId),
    queryFn: () => apiFetch<Project>(`/projects/${projectId}`),
    retry: false,
  })
}