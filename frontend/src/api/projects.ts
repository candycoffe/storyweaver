import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import {useStorageScope} from './auth'
import {clearConfirmedProjectDrafts} from '@/lib/draft-store'
import type { Project, ProjectCreate, ProjectList, ProjectUpdate } from './types'

// 用独立子键，避免失效项目列表时把 ['projects', id, ...] 的树/详情一起打中。
// 3.10：筛选条件进 key，否则切换状态筛选不会触发请求（TanStack Query 会
// 直接命中上一份缓存，界面看起来「点了没反应」）。
export const projectListQueryKey = ['projects', 'list'] as const

export function projectListFilteredQueryKey(filter: ProjectListFilter) {
  return [...projectListQueryKey, filter] as const
}

export const projectQueryKey = (projectId: string) => ['projects', projectId] as const

/** 3.10：作品库筛选条件。全部可选，空对象就是「默认视图」。 */
export interface ProjectListFilter {
  /** 精确筛某个状态；不传表示「除归档外全部」。 */
  status?: string
  /** 单标签精确匹配（大小写不敏感）。 */
  tag?: string
  /** 标题 / 灵感 / 主旨关键词。 */
  q?: string
  sort?: string
  /** 显式要求连归档一起看。 */
  includeArchived?: boolean
}

function buildProjectListQuery(filter: ProjectListFilter): string {
  const params = new URLSearchParams()
  if (filter.status) params.set('status', filter.status)
  if (filter.tag) params.set('tag', filter.tag)
  if (filter.q?.trim()) params.set('q', filter.q.trim())
  if (filter.sort) params.set('sort', filter.sort)
  if (filter.includeArchived) params.set('include_archived', 'true')
  const query = params.toString()
  return query ? `/projects?${query}` : '/projects'
}

/** 项目列表，带节点数、镜头数、字数与筛选统计。 */
export function useProjectList(filter: ProjectListFilter = {}) {
  return useQuery({
    queryKey: projectListFilteredQueryKey(filter),
    queryFn: ({ signal }) => apiFetch<ProjectList>(buildProjectListQuery(filter), { signal }),
    // 切换筛选时保留上一份数据，避免整页闪成骨架屏。
    placeholderData: (previous) => previous,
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
  expectedRevision?: string
}

export function useUpdateProject() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ projectId, payload, expectedRevision }: UpdateProjectVariables) =>
      apiFetch<Project>(`/projects/${projectId}${expectedRevision ? `?expected_revision=${encodeURIComponent(expectedRevision)}` : ''}`, {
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
  const scope=useStorageScope()
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (projectId: string) =>
      apiFetch<void>(`/projects/${projectId}`, { method: 'DELETE' }),
    onSuccess: async (_data, projectId) => {
      await clearConfirmedProjectDrafts(scope,projectId)
      queryClient.removeQueries({ queryKey: projectQueryKey(projectId) })
      void queryClient.invalidateQueries({ queryKey: projectListQueryKey })
    },
  })
}