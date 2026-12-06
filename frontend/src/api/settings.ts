import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useGenerationSettingsOverride } from '@/lib/generation-settings'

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
}

export function useUpdateSettingItem(projectId: string) {
  const invalidate = useInvalidateSettings(projectId)
  return useMutation({
    mutationFn: ({ itemId, payload }: UpdateVariables) =>
      apiFetch<SettingItem>(`/setting-items/${itemId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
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

interface GenerateVariables {
  itemId: string
  instruction?: string
}

export function useGenerateSettingItem(projectId: string) {
  const invalidate = useInvalidateSettings(projectId)
  const settings = useGenerationSettingsOverride()
  return useMutation({
    mutationFn: ({ itemId, instruction }: GenerateVariables) =>
      apiFetch<SettingGenerate>(`/setting-items/${itemId}/generate`, {
        method: 'POST',
        body: JSON.stringify({
          instruction: instruction?.trim() || null,
          settings,
        }),
      }),
    onSuccess: invalidate,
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
export function useSettingCandidates(projectId: string, enabled = true) {
  return useQuery({
    queryKey: settingCandidatesQueryKey(projectId),
    queryFn: () =>
      apiFetch<SettingCandidateList>(
        `/projects/${projectId}/setting-items:derive`,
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