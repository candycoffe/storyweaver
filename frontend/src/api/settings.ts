import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useTakeGenerationSettings } from '@/lib/generation-settings'

import { apiFetch } from './http'
import { shotChecksQueryKey, shotsQueryKey } from './shots'
import type {
  ReferenceDeleteResult,
  SettingBulkItem,
  SettingBulkResult,
  SettingCandidateList,
  SettingGenerate,
  SettingItem,
  SettingItemCreate,
  SettingItemList,
  SettingItemUpdate,
} from './types'

export const settingsQueryKey = (projectId: string) =>
  ['projects', projectId, 'settings'] as const

export const settingCandidatesQueryKey = (projectId: string) =>
  ['projects', projectId, 'settings', 'candidates'] as const

function useInvalidateSettings(projectId: string) {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: settingsQueryKey(projectId) })
  }
}

export function useSettingItems(projectId: string) {
  return useQuery({
    queryKey: settingsQueryKey(projectId),
    queryFn: () => apiFetch<SettingItemList>(`/projects/${projectId}/setting-items`),
    retry: false,
  })
}

export function useCreateSettingItem(projectId: string) {
  const invalidate = useInvalidateSettings(projectId)
  return useMutation({
    mutationFn: (payload: SettingItemCreate) =>
      apiFetch<SettingItem>(`/projects/${projectId}/setting-items`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

interface UpdateVariables {
  itemId: string
  payload: SettingItemUpdate
  expectedRevision?: string
}

export function useUpdateSettingItem(projectId: string) {
  const queryClient = useQueryClient()
  const invalidate = useInvalidateSettings(projectId)
  return useMutation({
    mutationFn: ({ itemId, payload, expectedRevision }: UpdateVariables) =>
      apiFetch<SettingItem>(`/setting-items/${itemId}${expectedRevision ? `?expected_revision=${encodeURIComponent(expectedRevision)}` : ''}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: (item) => {
      queryClient.setQueryData<SettingItemList>(settingsQueryKey(projectId), (old) =>
        old ? { ...old, items: old.items.map((current) => current.id === item.id ? item : current) } : old)
      invalidate()
    },
  })
}

export function useDeleteSettingItem(projectId: string) {
  const invalidate = useInvalidateSettings(projectId)
  return useMutation({
    mutationFn: (itemId: string) =>
      apiFetch<void>(`/setting-items/${itemId}`, { method: 'DELETE' }),
    onSuccess: invalidate,
  })
}

interface DeleteReferenceVariables {
  itemId: string
  filename: string
  /** 被镜头引用时由用户二次确认后带上；后端会同时解除这些绑定 */
  force?: boolean
}

/** 删掉设定卡上的一张参考图（数据库引用 + 磁盘文件）。
 *
 * 文件名必须 `encodeURIComponent`：后端按路径段匹配，路径分隔符会让请求
 * 落到别的路由上去。
 */
export function useDeleteSettingReference(projectId: string) {
  const queryClient = useQueryClient()
  const invalidate = useInvalidateSettings(projectId)
  return useMutation({
    mutationFn: ({ itemId, filename, force }: DeleteReferenceVariables) =>
      apiFetch<ReferenceDeleteResult>(
        `/setting-items/${itemId}/references/${encodeURIComponent(filename)}` +
          (force ? '?force=true' : ''),
        { method: 'DELETE' },
      ),
    onSuccess: () => {
      invalidate()
      // `force` 会解除镜头绑定：分镜页不能还显示一张已经不存在的图。
      void queryClient.invalidateQueries({ queryKey: shotsQueryKey(projectId) })
      void queryClient.invalidateQueries({
        queryKey: shotChecksQueryKey(projectId),
      })
    },
  })
}

export type SettingAIField = 'description' | 'appearance' | 'outfit' | 'three_view_prompt' | 'traits' | 'view_prompts' | 'tags'
export type SettingAIFields = Partial<Pick<SettingItem, SettingAIField>>

export type SettingPreview = SettingGenerate & {
  preview: true
  base_item: SettingItem
  base_fingerprint: string
}
export interface SettingApplyResult {
  item: SettingItem
  fingerprint: string
  previous_fields: SettingAIFields
}

interface GenerateVariables {
  itemId: string
  instruction?: string
}

export function useGenerateSettingItem(_projectId: string) {
  const takeSettings = useTakeGenerationSettings()
  return useMutation({
    mutationFn: ({ itemId, instruction }: GenerateVariables) =>
      apiFetch<SettingPreview>(`/setting-items/${itemId}/generate`, {
        method: 'POST',
        body: JSON.stringify({
          instruction: instruction?.trim() || null,
          preview: true,
          settings: takeSettings(),
        }),
      }),
  })
}

export function useApplySettingPreview(projectId: string) {
  const queryClient = useQueryClient()
  const invalidate = useInvalidateSettings(projectId)
  return useMutation({
    mutationFn: ({ itemId, fingerprint, fields, undo = false }: {
      itemId: string; fingerprint: string; fields: SettingAIFields; undo?: boolean
    }) => apiFetch<SettingApplyResult>(`/setting-items/${itemId}/apply-preview`, {
      method: 'POST',
      body: JSON.stringify({ base_fingerprint: fingerprint, fields, undo }),
    }),
    onSuccess: (result) => {
      queryClient.setQueryData<SettingItemList>(settingsQueryKey(projectId), (old) =>
        old ? { ...old, items: old.items.map((item) => item.id === result.item.id ? result.item : item) } : old)
      invalidate()
    },
  })
}

interface UploadVariables {
  itemId: string
  file: File
}

export function useUploadSettingReference(projectId: string) {
  const invalidate = useInvalidateSettings(projectId)
  return useMutation({
    mutationFn: ({ itemId, file }: UploadVariables) => {
      const form = new FormData()
      form.append('file', file)
      return apiFetch<SettingItem>(`/setting-items/${itemId}/references`, {
        method: 'POST',
        body: form,
      })
    },
    onSuccess: invalidate,
  })
}

/** 从台账推导建卡候选（只读，不写库）。
 *
 * `staleTime: 0`：候选是台账的投影，每次打开都该看到最新状态，
 * 而不是上次打开时的残留。
 */
export function useSettingCandidates(projectId: string, enabled = true, activePathOnly = false) {
  return useQuery({
    queryKey: [...settingCandidatesQueryKey(projectId), activePathOnly ? 'active' : 'all'],
    queryFn: () =>
      apiFetch<SettingCandidateList>(
        `/projects/${projectId}/setting-items:derive${activePathOnly ? '?active_path_only=true' : ''}`,
      ),
    enabled,
    retry: false,
    staleTime: 0,
  })
}

export function useBulkCreateSettingItems(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (items: SettingBulkItem[]) =>
      apiFetch<SettingBulkResult>(
        `/projects/${projectId}/setting-items:bulk`,
        {
          method: 'POST',
          body: JSON.stringify({ items }),
        },
      ),
    onSuccess: () => {
      // 建完卡后列表与候选都要重算：刚建的卡现在应显示为「已存在」。
      void queryClient.invalidateQueries({ queryKey: settingsQueryKey(projectId) })
      void queryClient.invalidateQueries({
        queryKey: settingCandidatesQueryKey(projectId),
      })
    },
  })
}