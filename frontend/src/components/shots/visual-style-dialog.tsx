import { useState } from 'react'
import { Loader2, Save, Sparkles } from 'lucide-react'

import { useGenerateStyleCards } from '@/api/generation'
import { useUpdateProject } from '@/api/projects'
import type { Project } from '@/api/types'
import { GenerationBriefDialog } from '@/components/generation/generation-brief-dialog'
import { PresetChips } from '@/components/setup/preset-chips'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { useGenerationSettingsOverride } from '@/lib/generation-settings'
import { VISUAL_STYLE_PRESETS, mergePresetState } from '@/lib/style-presets'

const VISUAL_STYLE_FIELDS: {
  key: string
  label: string
  placeholder: string
}[] = [
  { key: 'medium', label: '媒介/技法', placeholder: '例如：35mm 胶片、水彩、像素。' },
  { key: 'lighting', label: '光线/曝光', placeholder: '例如：低照度，窗缝硬光。' },
  { key: 'palette', label: '色彩/色调', placeholder: '例如：低饱和，冷绿与脏黄。' },
  {
    key: 'composition',
    label: '构图/镜头/景别',
    placeholder: '例如：中近景，留白偏右，平视。',
  },
  { key: 'texture', label: '质感/后期', placeholder: '例如：颗粒、轻微过曝。' },
  {
    key: 'visual_prohibitions',
    label: '禁止的视觉习惯',
    placeholder: '例如：霓虹赛博、夸张广角。',
  },
]

function textValue(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function stringArray(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : []
}

function styleField(visual: Record<string, unknown>, key: string): string {
  const style =
    visual.style && typeof visual.style === 'object'
      ? (visual.style as Record<string, unknown>)
      : {}
  return textValue(style[key])
}

interface VisualStyleDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectId: string
  project: Project
}

/** 分镜页的画风编辑：项目级 visual_style 的唯一编辑入口。 */
export function VisualStyleDialog({
  open,
  onOpenChange,
  projectId,
  project,
}: VisualStyleDialogProps) {
  const updateProject = useUpdateProject()
  const generateCards = useGenerateStyleCards()
  const override = useGenerationSettingsOverride()
  const [initialVisual] = useState((project.visual_style ?? {}) as Record<string, unknown>)
  const [baseRevision] = useState(project.revision ?? undefined)

  const [presets, setPresets] = useState<string[]>(
    stringArray(initialVisual.presets),
  )
  const [customPresets, setCustomPresets] = useState<string[]>(
    stringArray(initialVisual.custom_presets),
  )
  const [fields, setFields] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      VISUAL_STYLE_FIELDS.map((field) => [field.key, styleField(initialVisual, field.key)]),
    ),
  )
  const [briefOpen, setBriefOpen] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const presetOptions = Array.from(
    new Set([...VISUAL_STYLE_PRESETS, ...customPresets]),
  )

  function buildVisualStyle(): Record<string, unknown> {
    return {
      ...initialVisual,
      presets,
      custom_presets: customPresets,
      style: {
        ...(initialVisual.style && typeof initialVisual.style === 'object'
          ? (initialVisual.style as Record<string, unknown>)
          : {}),
        ...fields,
      },
    }
  }

  async function handleSave() {
    setError(null)
    setMessage(null)
    try {
      await updateProject.mutateAsync({
        projectId,
        expectedRevision: baseRevision,
        payload: { visual_style: buildVisualStyle() },
      })
      setMessage('已保存画风')
      onOpenChange(false)
    } catch (caught) {
      setError(readableError(caught, '保存画风失败，请重试'))
    }
  }

  async function handleGenerate(
    settings: Parameters<typeof generateCards.mutateAsync>[0]['settings'],
  ) {
    setError(null)
    setMessage(null)
    setBriefOpen(false)
    try {
      const result = await generateCards.mutateAsync({
        projectId,
        kind: 'visual',
        settings,
        visual: {
          presets,
          custom_presets: customPresets,
          style: fields,
        },
      })
      const card = (result.cards as Record<string, unknown>).visual as
        | Record<string, unknown>
        | undefined
      if (!card) {
        setError('模型没有返回画风卡')
        return
      }
      const generatedPresets = stringArray(card.presets)
      const merged = mergePresetState(
        VISUAL_STYLE_PRESETS,
        presets,
        customPresets,
        generatedPresets,
      )
      setPresets(merged.presets)
      setCustomPresets(merged.customPresets)
      const style =
        card.style && typeof card.style === 'object'
          ? (card.style as Record<string, unknown>)
          : {}
      setFields((current) => {
        const next = { ...current }
        for (const field of VISUAL_STYLE_FIELDS) {
          const value = style[field.key]
          if (typeof value === 'string' && value.trim()) {
            next[field.key] = value
          }
        }
        return next
      })
      setBriefOpen(false)
      setMessage('已应用生成结果；保存后生效')
    } catch (caught) {
      setError(readableError(caught, '生成画风卡失败，请重试'))
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="画风"
      description="项目级视觉语言；分镜、设定与提示词都会读取这里。"
      className="max-w-2xl"
    >
      <div className="space-y-5">
        <section className="space-y-2">
          <Label>画风预设</Label>
          <PresetChips
            label="画风"
            options={VISUAL_STYLE_PRESETS}
            selected={presets}
            customPresets={customPresets}
            onChange={setPresets}
            onCustomPresetsChange={setCustomPresets}
          />
        </section>

        <section className="grid gap-3 sm:grid-cols-2">
          {VISUAL_STYLE_FIELDS.map((field) => (
            <div key={field.key} className="space-y-2">
              <Label htmlFor={`visual-${field.key}`}>{field.label}</Label>
              <Textarea
                id={`visual-${field.key}`}
                rows={3}
                placeholder={field.placeholder}
                value={fields[field.key] ?? ''}
                onChange={(event) =>
                  setFields((current) => ({
                    ...current,
                    [field.key]: event.target.value,
                  }))
                }
              />
            </div>
          ))}
        </section>

        {error ? <p className="text-sm text-destructive">{error}</p> : null}
        {message ? <p className="text-sm text-success-foreground">{message}</p> : null}

        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={generateCards.isPending}
            onClick={() => setBriefOpen(true)}
          >
            {generateCards.isPending ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            AI 生成画风卡
          </Button>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button
            type="button"
            disabled={updateProject.isPending}
            onClick={() => void handleSave()}
          >
            {updateProject.isPending ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Save aria-hidden="true" />
            )}
            保存画风
          </Button>
        </div>

        {briefOpen ? (
          <GenerationBriefDialog
            key="visual-brief"
            open={true}
            onOpenChange={(nextOpen) => {
              if (!nextOpen) setBriefOpen(false)
            }}
            title="生成画风卡"
            presetOptions={presetOptions}
            initialPresets={presets}
            defaults={override ?? project.generation_settings ?? null}
            isGenerating={generateCards.isPending}
            onGenerate={(settings) => void handleGenerate(settings)}
          />
        ) : null}
      </div>
    </Dialog>
  )
}

/** 分镜页入口用：是否已经填过至少一个视觉字段或预设。 */
export function hasVisualStyle(project: Project | undefined): boolean {
  const visual = (project?.visual_style ?? {}) as Record<string, unknown>
  const style =
    visual.style && typeof visual.style === 'object'
      ? (visual.style as Record<string, unknown>)
      : {}
  const hasField = Object.values(style).some(
    (value) => typeof value === 'string' && value.trim(),
  )
  return hasField || stringArray(visual.presets).length > 0
}