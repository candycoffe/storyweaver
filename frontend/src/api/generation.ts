import { useMutation } from '@tanstack/react-query'

import { useGenerationSettingsOverride } from '@/lib/generation-settings'

import { apiFetch } from './http'
import type {
  GenerationSettings,
  GenerationSettingsPreview,
  StoryBibleGenerate,
  StyleAudit,
  StyleCardContext,
  StyleCardsGenerate,
} from './types'

interface StoryBibleVariables {
  projectId: string
  instruction?: string
  settings?: GenerationSettings | null
}

/** 故事圣经只是预览；由设置页确认后写入表单并保存（设计说明 2.1）。 */
export function useGenerateStoryBible() {
  const override = useGenerationSettingsOverride()

  return useMutation({
    mutationFn: ({ projectId, instruction, settings }: StoryBibleVariables) =>
      apiFetch<StoryBibleGenerate>(`/projects/${projectId}/story-bible:generate`, {
        method: 'POST',
        body: JSON.stringify({
          instruction: instruction?.trim() || null,
          settings: settings === undefined ? override : settings,
        }),
      }),
  })
}

interface StyleCardsVariables {
  projectId: string
  kind: 'writing' | 'visual' | 'both'
  instruction?: string
  writing?: StyleCardContext
  visual?: StyleCardContext
  settings?: GenerationSettings | null
}

/** 文风卡/画风卡只是预览；由设置页确认后写入表单并保存。 */
export function useGenerateStyleCards() {
  const override = useGenerationSettingsOverride()

  return useMutation({
    mutationFn: ({
      projectId,
      kind,
      instruction,
      writing,
      visual,
      settings,
    }: StyleCardsVariables) =>
      apiFetch<StyleCardsGenerate>(`/projects/${projectId}/style-cards:generate`, {
        method: 'POST',
        body: JSON.stringify({
          kind,
          instruction: instruction?.trim() || null,
          writing: writing ?? null,
          visual: visual ?? null,
          settings: settings === undefined ? override : settings,
        }),
      }),
  })
}

interface StyleAuditVariables {
  projectId: string
  writingStyle?: Record<string, unknown>
  storyBible?: Record<string, unknown>
}

/** 只读预览：返回真正会拼进 prompt 的设置块，不写库。 */
export function usePreviewGenerationSettings() {
  return useMutation({
    mutationFn: ({
      projectId,
      settings,
    }: {
      projectId: string
      settings: GenerationSettings
    }) =>
      apiFetch<GenerationSettingsPreview>(
        `/projects/${projectId}/generation-settings:preview`,
        {
          method: 'POST',
          body: JSON.stringify(settings),
        },
      ),
  })
}

/** 设置页只读体检：用当前表单值检查冲突，不写库。 */
export function useAuditStyleCard() {
  return useMutation({
    mutationFn: ({ projectId, writingStyle, storyBible }: StyleAuditVariables) =>
      apiFetch<StyleAudit>(`/projects/${projectId}/style-card:audit`, {
        method: 'POST',
        body: JSON.stringify({
          writing_style: writingStyle ?? null,
          story_bible: storyBible ?? null,
        }),
      }),
  })
}