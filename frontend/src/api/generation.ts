import { useMutation } from '@tanstack/react-query'

import { useTakeGenerationSettings } from '@/lib/generation-settings'

import { apiFetch } from './http'
import type {
  GenerationSettings,
  GenerationSettingsPreview,
  StoryBibleAudit,
  StoryBibleGenerate,
  StoryBibleSync,
  StyleCardContext,
  StyleCardsGenerate,
} from './types'

interface StoryBibleVariables {
  projectId: string
  instruction?: string
  settings?: GenerationSettings | null
}

/** 无正文时重新规划故事事实；只是预览，由设置页确认后写入表单并保存。 */
export function useGenerateStoryBible() {
  const takeSettings = useTakeGenerationSettings()

  return useMutation({
    mutationFn: ({ projectId, instruction, settings }: StoryBibleVariables) =>
      apiFetch<StoryBibleGenerate>(`/projects/${projectId}/story-bible:generate`, {
        method: 'POST',
        body: JSON.stringify({
          mode: 'plan',
          instruction: instruction?.trim() || null,
          settings: settings === undefined ? takeSettings() : (takeSettings(), settings),
        }),
      }),
  })
}

/** 有正文时只从当前路径增补故事事实；结果仍只进预览。 */
export function useSyncStoryBible() {
  return useMutation({
    mutationFn: (projectId: string) =>
      apiFetch<StoryBibleSync>(`/projects/${projectId}/story-bible:sync`, {
        method: 'POST',
      }),
  })
}

interface StoryBibleAuditVariables {
  projectId: string
  changedFields: Record<string, string>
  oldStoryBible?: Record<string, string>
}

/** 保存前只审计改动字段；有冲突时由设置页弹四选一。 */
export function useAuditStoryBible() {
  return useMutation({
    mutationFn: ({
      projectId,
      changedFields,
      oldStoryBible,
    }: StoryBibleAuditVariables) =>
      apiFetch<StoryBibleAudit>(`/projects/${projectId}/story-bible:audit`, {
        method: 'POST',
        body: JSON.stringify({
          changed_fields: changedFields,
          old_story_bible: oldStoryBible ?? null,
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
  const takeSettings = useTakeGenerationSettings()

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
          settings: settings === undefined ? takeSettings() : (takeSettings(), settings),
        }),
      }),
  })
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

