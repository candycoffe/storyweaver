import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useTakeGenerationSettings } from '@/lib/generation-settings'

import { apiFetch } from './http'
import { treeQueryKey } from './tree'
import type {
  GenerationSettings,
  NodeSave,
  OutlineGenerate,
  OutlineItemInput,
  OutlineList,
} from './types'

export const outlineQueryKey = (projectId: string) =>
  ['projects', projectId, 'outline'] as const

/** 大纲列表 + 每条下引用的节点（设计说明 12.14）。 */
export function useOutline(projectId: string) {
  return useQuery({
    queryKey: outlineQueryKey(projectId),
    queryFn: () => apiFetch<OutlineList>(`/projects/${projectId}/outline`),
    retry: false,
  })
}

/** 整体保存：带 id 更新、不带 id 新增、缺席删除。 */
export function useSaveOutline(projectId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ items, baseVersion }: {items: OutlineItemInput[]; baseVersion?: string | null}) =>
      apiFetch<OutlineList>(`/projects/${projectId}/outline`, {
        method: 'PUT',
        body: JSON.stringify({ items, base_version: baseVersion ?? null }),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(outlineQueryKey(projectId), data)
      // 节点归属变了，故事树里的标记与进度要跟着刷新。
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) }),
        queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'storyline'] }),
        queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'export-preview'] }),
        queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'export-check'] }),
      ])
    },
  })
}

interface GenerateOutlineVariables {
  projectId: string
  settings?: GenerationSettings | null
}

/** AI 生成整部故事的大纲；只是预览，由大纲页「应用所选」后再保存。 */
export function useGenerateOutline() {
  const takeSettings = useTakeGenerationSettings()

  return useMutation({
    mutationFn: ({ projectId, settings }: GenerateOutlineVariables) =>
      apiFetch<OutlineGenerate>(`/projects/${projectId}/outline:generate`, {
        method: 'POST',
        body: JSON.stringify({
          settings: settings === undefined ? takeSettings() : (takeSettings(), settings),
        }),
      }),
  })
}

interface SetNodeOutlineVariables {
  nodeId: string
  outlineItemId: string | null
}

/** 手动改节点属于第几条大纲；只改这一个字段，不触发台账同步。 */
export function useSetNodeOutline(projectId: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ nodeId, outlineItemId }: SetNodeOutlineVariables) =>
      apiFetch<NodeSave>(`/nodes/${nodeId}`, {
        method: 'PATCH',
        body: JSON.stringify({ outline_item_id: outlineItemId }),
      }),
    onSuccess: async () => {
      void queryClient.invalidateQueries(
        { queryKey: outlineQueryKey(projectId) },
        { cancelRefetch: false },
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) }),
        queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'storyline'] }),
        queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'export-preview'] }),
        queryClient.invalidateQueries({ queryKey: ['projects', projectId, 'export-check'] }),
      ])
    },
  })
}
