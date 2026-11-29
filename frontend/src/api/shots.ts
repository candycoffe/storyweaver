import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useGenerationSettingsOverride } from '@/lib/generation-settings'

import { apiFetch } from './http'
import type {
  Shot,
  ShotCreate,
  ShotGenerate,
  ShotList,
  ShotUpdate,
} from './types'

export const shotsQueryKey = (projectId: string) =>
  ['projects', projectId, 'shots'] as const

function useInvalidateShots(projectId: string) {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: shotsQueryKey(projectId) })
    void queryClient.invalidateQueries({ queryKey: ['projects', projectId] })
  }
}

export function useShots(projectId: string) {
  return useQuery({
    queryKey: shotsQueryKey(projectId),
    queryFn: () => apiFetch<ShotList>(`/projects/${projectId}/shots`),
    retry: false,
  })
}

export function useCreateShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (payload: ShotCreate) =>
      apiFetch<Shot>(`/projects/${projectId}/shots`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

interface UpdateVariables {
  shotId: string
  payload: ShotUpdate
}

export function useUpdateShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: ({ shotId, payload }: UpdateVariables) =>
      apiFetch<Shot>(`/shots/${shotId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

export function useDeleteShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (shotId: string) =>
      apiFetch<void>(`/shots/${shotId}`, { method: 'DELETE' }),
    onSuccess: invalidate,
  })
}

interface GenerateVariables {
  mode: 'prompt' | 'handoff'
  instruction?: string
  replaceExisting?: boolean
}

export function useGenerateShots(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  const settings = useGenerationSettingsOverride()
  return useMutation({
    mutationFn: ({ mode, instruction, replaceExisting }: GenerateVariables) =>
      apiFetch<ShotGenerate>(`/projects/${projectId}/shots:generate`, {
        method: 'POST',
        body: JSON.stringify({
          mode,
          instruction: instruction?.trim() || null,
          settings,
          replace_existing: replaceExisting ?? true,
        }),
      }),
    onSuccess: invalidate,
  })
}

export function useReorderShots(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (order: string[]) =>
      apiFetch<ShotList>(`/projects/${projectId}/shots/reorder`, {
        method: 'POST',
        body: JSON.stringify({ order }),
      }),
    onSuccess: invalidate,
  })
}

export function useRewriteNarration(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  const settings = useGenerationSettingsOverride()
  return useMutation({
    mutationFn: ({
      shotId,
      instruction,
    }: {
      shotId: string
      instruction?: string
    }) =>
      apiFetch<Shot>(`/shots/${shotId}/narration:rewrite`, {
        method: 'POST',
        body: JSON.stringify({
          instruction: instruction?.trim() || null,
          settings,
        }),
      }),
    onSuccess: invalidate,
  })
}

export function useGenerateShotPrompt(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  const settings = useGenerationSettingsOverride()
  return useMutation({
    mutationFn: ({
      shotId,
      instruction,
    }: {
      shotId: string
      instruction?: string
    }) =>
      apiFetch<Shot>(`/shots/${shotId}/prompt:generate`, {
        method: 'POST',
        body: JSON.stringify({
          instruction: instruction?.trim() || null,
          settings,
        }),
      }),
    onSuccess: invalidate,
  })
}

export function useSplitShot(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: ({
      shotId,
      narration,
      visualDescription,
    }: {
      shotId: string
      narration?: string
      visualDescription?: string
    }) =>
      apiFetch<{ shots: Shot[] }>(`/shots/${shotId}/split`, {
        method: 'POST',
        body: JSON.stringify({
          narration: narration ?? null,
          visual_description: visualDescription ?? null,
        }),
      }),
    onSuccess: invalidate,
  })
}

export function useMergeShots(projectId: string) {
  const invalidate = useInvalidateShots(projectId)
  return useMutation({
    mutationFn: (shotIds: string[]) =>
      apiFetch<Shot>('/shots:merge', {
        method: 'POST',
        body: JSON.stringify({ shot_ids: shotIds }),
      }),
    onSuccess: invalidate,
  })
}