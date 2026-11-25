import { useMutation } from '@tanstack/react-query'

import { apiFetch } from './http'
import type { StoryBibleGenerate, StyleCardsGenerate } from './types'

interface StoryBibleVariables {
  projectId: string
  instruction?: string
}

/** 故事圣经只是预览；由设置页确认后写入表单并保存（设计说明 2.1）。 */
export function useGenerateStoryBible() {
  return useMutation({
    mutationFn: ({ projectId, instruction }: StoryBibleVariables) =>
      apiFetch<StoryBibleGenerate>(`/projects/${projectId}/story-bible:generate`, {
        method: 'POST',
        body: JSON.stringify({ instruction: instruction?.trim() || null }),
      }),
  })
}

interface StyleCardsVariables {
  projectId: string
  kind: 'writing' | 'visual' | 'both'
  instruction?: string
}

/** 文风卡/画风卡只是预览；由设置页确认后写入表单并保存。 */
export function useGenerateStyleCards() {
  return useMutation({
    mutationFn: ({ projectId, kind, instruction }: StyleCardsVariables) =>
      apiFetch<StyleCardsGenerate>(`/projects/${projectId}/style-cards:generate`, {
        method: 'POST',
        body: JSON.stringify({
          kind,
          instruction: instruction?.trim() || null,
        }),
      }),
  })
}