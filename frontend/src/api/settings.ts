import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useGenerationSettingsOverride } from '@/lib/generation-settings'

import { apiFetch } from './http'
import type {
  SettingGenerate,
  SettingItem,
  SettingItemCreate,
  SettingItemList,
  SettingItemUpdate,
} from './types'

export const settingsQueryKey = (projectId: string) =>
  ['projects', projectId, 'settings'] as const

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