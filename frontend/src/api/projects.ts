import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import type { Project, ProjectCreate, ProjectList, ProjectUpdate } from './types'

// 用独立子键，避免失效项目列表时把 ['projects', id, ...] 的树/详情一起打中。
export const projectListQueryKey = ['projects', 'list'] as const
export const projectQueryKey = (projectId: string) => ['projects', projectId] as const

/** 项目列表，带节点数与镜头数统计。 */
export function useProjectList() {
  return useQuery({
    queryKey: projectListQueryKey,
    queryFn: () => apiFetch<ProjectList>('/projects'),
  })
}

/** 读取单个项目；供壳层显示项目名与保存状态。 */
export function useProject(projectId: string) {
  return useQuery({
    queryKey: projectQueryKey(projectId),
    queryFn: () => apiFetch<Project>(`/projects/${projectId}`),
    retry: false,
  })
}

export function useCreateProject() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (payload: ProjectCreate) =>
      apiFetch<Project>('/projects', {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: projectListQueryKey })
    },
  })
}

interface UpdateProjectVariables {
  projectId: string
  payload: ProjectUpdate
}

export function useUpdateProject() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ projectId, payload }: UpdateProjectVariables) =>
      apiFetch<Project>(`/projects/${projectId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: (project) => {
      queryClient.setQueryData(projectQueryKey(project.id), project)
      void queryClient.invalidateQueries({ queryKey: projectListQueryKey })
    },
  })
}

export function useDeleteProject() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (projectId: string) =>
      apiFetch<void>(`/projects/${projectId}`, { method: 'DELETE' }),
    onSuccess: (_data, projectId) => {
      queryClient.removeQueries({ queryKey: projectQueryKey(projectId) })
      void queryClient.invalidateQueries({ queryKey: projectListQueryKey })
    },
  })
}
