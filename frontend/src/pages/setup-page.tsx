import { useEffect, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Loader2, Save, Sparkles } from 'lucide-react'
import { useBlocker, useNavigate, useParams } from 'react-router-dom'
import { z } from 'zod'

import { useGenerateStoryBible, useGenerateStyleCards } from '@/api/generation'
import { useProject, useUpdateProject } from '@/api/projects'
import type { GenerationSettings, Project, ProjectUpdate } from '@/api/types'
import { GenerationBriefDialog } from '@/components/generation/generation-brief-dialog'
import { PresetChips } from '@/components/setup/preset-chips'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { useGenerationSettingsOverride } from '@/lib/generation-settings'
import {
  VISUAL_STYLE_PRESETS,
  WRITING_STYLE_PRESETS,
  mergePresetState,
} from '@/lib/style-presets'

const setupSchema = z.object({
  title: z.string().trim().min(1, '请输入项目标题').max(200, '标题最多 200 字'),
  inspiration: z.string(),
  theme: z.string(),
  writingPresets: z.array(z.string()),
  writingCustomPresets: z.array(z.string()),
  writingStyleVoice: z.string(),
  writingStyleSyntax: z.string(),
  writingStyleDiction: z.string(),
  writingStyleDialogue: z.string(),
  writingStyleParagraph: z.string(),
  writingStyleProhibitions: z.string(),
  writingSample: z.string(),
  visualPresets: z.array(z.string()),
  visualCustomPresets: z.array(z.string()),
  visualStyleMedium: z.string(),
  visualStyleLighting: z.string(),
  visualStylePalette: z.string(),
  visualStyleComposition: z.string(),
  visualStyleTexture: z.string(),
  visualStyleProhibitions: z.string(),
  bibleLogline: z.string(),
  bibleCharacters: z.string(),
  bibleWorld: z.string(),
  bibleTone: z.string(),
  bibleRules: z.string(),
  bibleEndingDirection: z.string(),
})

type SetupFormValues = z.infer<typeof setupSchema>

const WRITING_STYLE_FIELDS: {
  name: keyof SetupFormValues
  label: string
  placeholder: string
}[] = [
  {
    name: 'writingStyleVoice',
    label: '叙述声音',
    placeholder: '视角、时态、叙述距离、语气；例如：第一人称限知，过去时，冷静自嘲。',
  },
  {
    name: 'writingStyleSyntax',
    label: '句法与节奏',
    placeholder: '句长、停顿、标点习惯；例如：中长句为骨，短句收尾。',
  },
  {
    name: 'writingStyleDiction',
    label: '用词与意象',
    placeholder: '词汇范围、比喻来源；例如：家电、账单、牙齿，不用宏大比喻。',
  },
  {
    name: 'writingStyleDialogue',
    label: '对白',
    placeholder: '比例、打断、潜台词；例如：对白占比 ≥30%，允许答非所问。',
  },
  {
    name: 'writingStyleParagraph',
    label: '段落开头/收束',
    placeholder: '段落怎么起、怎么落；例如：收在一个动作或物件上，不总结。',
  },
  {
    name: 'writingStyleProhibitions',
    label: '禁止的文笔习惯',
    placeholder: '例如：不喊口号、不贴情绪标签、不用“不是 X 而是 Y”。',
  },
]

const VISUAL_STYLE_FIELDS: {
  name: keyof SetupFormValues
  label: string
  placeholder: string
}[] = [
  {
    name: 'visualStyleMedium',
    label: '媒介/技法',
    placeholder: '例如：35mm 胶片、水彩、像素。',
  },
  { name: 'visualStyleLighting', label: '光线/曝光', placeholder: '例如：低照度，窗缝硬光。' },
  { name: 'visualStylePalette', label: '色彩/色调', placeholder: '例如：低饱和，冷绿与脏黄。' },
  {
    name: 'visualStyleComposition',
    label: '构图/镜头/景别',
    placeholder: '例如：中近景，留白偏右，平视。',
  },
  { name: 'visualStyleTexture', label: '质感/后期', placeholder: '例如：颗粒、轻微过曝。' },
  {
    name: 'visualStyleProhibitions',
    label: '禁止的视觉习惯',
    placeholder: '例如：霓虹赛博、夸张广角。',
  },
]

function styleFieldValue(style: unknown, key: string): string {
  if (!style || typeof style !== 'object') {
    return ''
  }
  return textValue((style as Record<string, unknown>)[key])
}

function textValue(value: unknown): string {
  if (typeof value === 'string') {
    return value
  }
  if (value === null || value === undefined) {
    return ''
  }
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function stringArrayValue(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : []
}

/** 旧数据可能把自定义值直接放在 presets 里；加载时迁入 custom_presets 以便复用/删除。 */
function mergeLegacyCustomPresets(
  selected: string[],
  customPresets: string[],
  options: readonly string[],
): string[] {
  const known = new Set<string>(options)
  return Array.from(
    new Set([
      ...customPresets,
      ...selected.filter((value) => !known.has(value)),
    ]),
  )
}

function toFormValues(project: Project): SetupFormValues {
  const writing = project.writing_style ?? {}
  const visual = project.visual_style ?? {}
  const bible = project.story_bible ?? {}
  const writingPresets = stringArrayValue(writing.presets)
  const visualPresets = stringArrayValue(visual.presets)

  return {
    title: project.title,
    inspiration: project.inspiration ?? '',
    theme: project.theme ?? '',
    writingPresets,
    writingCustomPresets: mergeLegacyCustomPresets(
      writingPresets,
      stringArrayValue(writing.custom_presets),
      WRITING_STYLE_PRESETS,
    ),
    writingStyleVoice: styleFieldValue(writing.style, 'narrative_voice'),
    writingStyleSyntax: styleFieldValue(writing.style, 'syntax'),
    writingStyleDiction: styleFieldValue(writing.style, 'diction'),
    writingStyleDialogue: styleFieldValue(writing.style, 'dialogue'),
    writingStyleParagraph: styleFieldValue(writing.style, 'paragraph'),
    writingStyleProhibitions: styleFieldValue(writing.style, 'prohibitions'),
    writingSample: textValue(writing.sample),
    visualPresets,
    visualCustomPresets: mergeLegacyCustomPresets(
      visualPresets,
      stringArrayValue(visual.custom_presets),
      VISUAL_STYLE_PRESETS,
    ),
    visualStyleMedium: styleFieldValue(visual.style, 'medium'),
    visualStyleLighting: styleFieldValue(visual.style, 'lighting'),
    visualStylePalette: styleFieldValue(visual.style, 'palette'),
    visualStyleComposition: styleFieldValue(visual.style, 'composition'),
    visualStyleTexture: styleFieldValue(visual.style, 'texture'),
    visualStyleProhibitions: styleFieldValue(visual.style, 'visual_prohibitions'),
    bibleLogline: textValue(bible.logline),
    bibleCharacters: textValue(bible.characters),
    bibleWorld: textValue(bible.world),
    bibleTone: textValue(bible.tone),
    bibleRules: textValue(bible.rules),
    bibleEndingDirection: textValue(bible.ending_direction),
  }
}

/** 只写用户真正改过的字段：未改动的结构化 JSON（如 W2 生成的 card）原样保留。 */
function mergeEdited(original: unknown, edited: string): unknown {
  return edited === textValue(original) ? original : edited
}

/** 保存新分区风格卡时，移除旧版混合描述与旧 card。 */
function withoutLegacyStyleFields(
  source: Record<string, unknown>,
): Record<string, unknown> {
  const next = { ...source }
  delete next.description
  delete next.card
  return next
}

function LegacyStyleNotice({
  kindLabel,
  description,
  hasCard,
}: {
  kindLabel: string
  description: string
  hasCard: boolean
}) {
  if (!description && !hasCard) {
    return null
  }
  return (
    <details className="rounded-md border border-amber-500/40 bg-amber-500/5 px-3 py-2 text-xs">
      <summary className="cursor-pointer font-medium text-amber-700">
        检测到旧版混合内容；保存项目后会删除旧描述和旧 card（点击查看/复制）
      </summary>
      <p className="mt-2 text-muted-foreground">
        请先把{kindLabel}里的人物、剧情、世界观复制到故事圣经；把生成约束复制到 AI 写作设置。
      </p>
      {description ? (
        <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap rounded bg-background/70 p-2 text-xs">
          {description}
        </pre>
      ) : null}
      {hasCard ? (
        <p className="mt-2 text-muted-foreground">旧 card 也会在保存时清空。</p>
      ) : null}
    </details>
  )
}

function buildUpdatePayload(project: Project, values: SetupFormValues): ProjectUpdate {
  const originalWriting = project.writing_style ?? {}
  const originalVisual = project.visual_style ?? {}
  const originalBible = project.story_bible ?? {}

  return {
    title: values.title.trim(),
    inspiration: values.inspiration.trim() || null,
    theme: values.theme.trim() || null,
    writing_style: {
      // 旧版混合描述/卡片字段在保存时移除；新的纯文笔字段写入 style。
      ...withoutLegacyStyleFields(originalWriting),
      presets: values.writingPresets,
      custom_presets: values.writingCustomPresets,
      style: {
        narrative_voice: values.writingStyleVoice,
        syntax: values.writingStyleSyntax,
        diction: values.writingStyleDiction,
        dialogue: values.writingStyleDialogue,
        paragraph: values.writingStyleParagraph,
        prohibitions: values.writingStyleProhibitions,
      },
      sample: values.writingSample,
    },
    visual_style: {
      // 参考图上传在 W3 接入，这里保留已有 reference_images。
      ...withoutLegacyStyleFields(originalVisual),
      presets: values.visualPresets,
      custom_presets: values.visualCustomPresets,
      style: {
        medium: values.visualStyleMedium,
        lighting: values.visualStyleLighting,
        palette: values.visualStylePalette,
        composition: values.visualStyleComposition,
        texture: values.visualStyleTexture,
        visual_prohibitions: values.visualStyleProhibitions,
      },
    },
    story_bible: {
      ...originalBible,
      logline: mergeEdited(originalBible.logline, values.bibleLogline),
      characters: mergeEdited(originalBible.characters, values.bibleCharacters),
      world: mergeEdited(originalBible.world, values.bibleWorld),
      tone: mergeEdited(originalBible.tone, values.bibleTone),
      rules: mergeEdited(originalBible.rules, values.bibleRules),
      ending_direction: mergeEdited(
        originalBible.ending_direction,
        values.bibleEndingDirection,
      ),
    },
  }
}



interface GenerationPreview {
  title: string
  description: string
  data: Record<string, unknown>
  onApply: () => void
}

function SetupForm({ project }: { project: Project }) {
  const navigate = useNavigate()
  const updateProject = useUpdateProject()
  const generateBible = useGenerateStoryBible()
  const generateStyles = useGenerateStyleCards()
  const [saveError, setSaveError] = useState<string | null>(null)
  const [generationError, setGenerationError] = useState<string | null>(null)
  const [preview, setPreview] = useState<GenerationPreview | null>(null)
  const [styleDialogKind, setStyleDialogKind] = useState<'writing' | 'visual' | null>(
    null,
  )
  const [bibleDialogOpen, setBibleDialogOpen] = useState(false)
  const [shouldNavigate, setShouldNavigate] = useState(false)
  const generationSettingsOverride = useGenerationSettingsOverride()

  const {
    control,
    register,
    handleSubmit,
    getValues,
    setValue,
    reset,
    formState: { errors, isDirty, isSubmitting },
  } = useForm<SetupFormValues>({
    resolver: zodResolver(setupSchema),
    defaultValues: toFormValues(project),
  })

  const writingPresets = useWatch({ control, name: 'writingPresets' })
  const writingCustomPresets = useWatch({ control, name: 'writingCustomPresets' })
  const visualPresets = useWatch({ control, name: 'visualPresets' })
  const visualCustomPresets = useWatch({ control, name: 'visualCustomPresets' })
  const writingSample = useWatch({ control, name: 'writingSample' })

  // 未保存离开时提示（设计说明 2.1）；保存成功后 isDirty 归零再导航，不会误触。
  const blocker = useBlocker(isDirty)
  useEffect(() => {
    if (blocker.state !== 'blocked') {
      return
    }
    if (window.confirm('有未保存的修改，确定离开项目设置吗？')) {
      blocker.proceed()
    } else {
      blocker.reset()
    }
  }, [blocker])

  useEffect(() => {
    if (!isDirty) {
      return
    }
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [isDirty])

  useEffect(() => {
    if (shouldNavigate && !isDirty) {
      navigate(`/projects/${project.id}/tree`)
    }
  }, [shouldNavigate, isDirty, navigate, project.id])

  const onSubmit = handleSubmit(async (values) => {
    setSaveError(null)
    try {
      const updated = await updateProject.mutateAsync({
        projectId: project.id,
        payload: buildUpdatePayload(project, values),
      })
      reset(toFormValues(updated))
      setShouldNavigate(true)
    } catch (error) {
      setSaveError(readableError(error, '保存失败，请稍后重试'))
    }
  })

  async function handleGenerateBible(settings?: GenerationSettings) {
    setGenerationError(null)
    try {
      const result = await generateBible.mutateAsync({
        projectId: project.id,
        ...(settings ? { settings } : {}),
      })
      const bible = result.story_bible as Record<string, unknown>
      setPreview({
        title: '生成故事圣经',
        description: '预览生成结果。点击“应用到表单”会覆盖当前字段，保存前仍可修改。',
        data: bible,
        onApply: () => {
          setValue('bibleLogline', textValue(bible.logline), {
            shouldDirty: true,
            shouldValidate: true,
          })
          setValue('bibleCharacters', textValue(bible.characters), { shouldDirty: true })
          setValue('bibleWorld', textValue(bible.world), { shouldDirty: true })
          setValue('bibleTone', textValue(bible.tone), { shouldDirty: true })
          setValue('bibleRules', textValue(bible.rules), { shouldDirty: true })
          setValue('bibleEndingDirection', textValue(bible.ending_direction), {
            shouldDirty: true,
          })
          setPreview(null)
        },
      })
    } catch (error) {
      setGenerationError(readableError(error, '生成故事圣经失败，请稍后重试'))
    }
  }

  async function handleGenerateStyle(
    kind: 'writing' | 'visual',
    settings?: GenerationSettings,
  ) {
    setGenerationError(null)
    try {
      const values = getValues()
      const result = await generateStyles.mutateAsync({
        projectId: project.id,
        kind,
        ...(settings ? { settings } : {}),
        // 生成使用当前未保存的表单内容，而不是数据库里的旧卡片。
        writing: {
          presets: values.writingPresets,
          custom_presets: values.writingCustomPresets,
          style: {
            narrative_voice: values.writingStyleVoice,
            syntax: values.writingStyleSyntax,
            diction: values.writingStyleDiction,
            dialogue: values.writingStyleDialogue,
            paragraph: values.writingStyleParagraph,
            prohibitions: values.writingStyleProhibitions,
          },
          sample: values.writingSample,
        },
        visual: {
          presets: values.visualPresets,
          custom_presets: values.visualCustomPresets,
          style: {
            medium: values.visualStyleMedium,
            lighting: values.visualStyleLighting,
            palette: values.visualStylePalette,
            composition: values.visualStyleComposition,
            texture: values.visualStyleTexture,
            visual_prohibitions: values.visualStyleProhibitions,
          },
        },
      })
      const cards = result.cards as Record<string, unknown>
      const card = cards[kind] as Record<string, unknown> | undefined
      if (!card) {
        setGenerationError('模型没有返回这张风格卡')
        return
      }
      const generatedPresets = Array.isArray(card.presets)
        ? card.presets.filter((item): item is string => typeof item === 'string')
        : []
      const options =
        kind === 'writing' ? WRITING_STYLE_PRESETS : VISUAL_STYLE_PRESETS
      const currentPresets =
        kind === 'writing' ? values.writingPresets : values.visualPresets
      const currentCustom =
        kind === 'writing' ? values.writingCustomPresets : values.visualCustomPresets
      const merged = mergePresetState(
        options,
        currentPresets,
        currentCustom,
        generatedPresets,
      )
      const replacedFields = kind === 'writing' ? '文笔字段与样例' : '视觉字段'
      const generatedStyle =
        card.style && typeof card.style === 'object'
          ? (card.style as Record<string, unknown>)
          : {}

      setPreview({
        title: kind === 'writing' ? '生成文风卡' : '生成画风卡',
        description: `预览生成结果。应用后保留你已选/自定义的预设并合并 AI 追加项，${replacedFields}用新稿替换；保存前仍可修改。`,
        data: card,
        onApply: () => {
          if (kind === 'writing') {
            setValue('writingPresets', merged.presets, { shouldDirty: true })
            setValue('writingCustomPresets', merged.customPresets, {
              shouldDirty: true,
            })
            setValue('writingStyleVoice', textValue(generatedStyle.narrative_voice), {
              shouldDirty: true,
            })
            setValue('writingStyleSyntax', textValue(generatedStyle.syntax), {
              shouldDirty: true,
            })
            setValue('writingStyleDiction', textValue(generatedStyle.diction), {
              shouldDirty: true,
            })
            setValue('writingStyleDialogue', textValue(generatedStyle.dialogue), {
              shouldDirty: true,
            })
            setValue('writingStyleParagraph', textValue(generatedStyle.paragraph), {
              shouldDirty: true,
            })
            setValue('writingStyleProhibitions', textValue(generatedStyle.prohibitions), {
              shouldDirty: true,
            })
            setValue('writingSample', textValue(card.sample), { shouldDirty: true })
          } else {
            setValue('visualPresets', merged.presets, { shouldDirty: true })
            setValue('visualCustomPresets', merged.customPresets, {
              shouldDirty: true,
            })
            setValue('visualStyleMedium', textValue(generatedStyle.medium), {
              shouldDirty: true,
            })
            setValue('visualStyleLighting', textValue(generatedStyle.lighting), {
              shouldDirty: true,
            })
            setValue('visualStylePalette', textValue(generatedStyle.palette), {
              shouldDirty: true,
            })
            setValue('visualStyleComposition', textValue(generatedStyle.composition), {
              shouldDirty: true,
            })
            setValue('visualStyleTexture', textValue(generatedStyle.texture), {
              shouldDirty: true,
            })
            setValue(
              'visualStyleProhibitions',
              textValue(generatedStyle.visual_prohibitions),
              { shouldDirty: true },
            )
          }
          setPreview(null)
        },
      })
    } catch (error) {
      setGenerationError(readableError(error, '生成风格卡失败，请稍后重试'))
    }
  }

  const saveStatus = isSubmitting ? '保存中…' : isDirty ? '有未保存修改' : '已保存'
  const saveStatusVariant = isDirty || isSubmitting ? 'secondary' : 'outline'
  const generationDefaults =
    generationSettingsOverride ?? project.generation_settings ?? null
  const writingPresetOptions = Array.from(
    new Set([...WRITING_STYLE_PRESETS, ...writingCustomPresets]),
  )
  const visualPresetOptions = Array.from(
    new Set([...VISUAL_STYLE_PRESETS, ...visualCustomPresets]),
  )
  const legacyWriting = (project.writing_style ?? {}) as Record<string, unknown>
  const legacyVisual = (project.visual_style ?? {}) as Record<string, unknown>
  const legacyWritingDescription = legacyWriting.description
    ? textValue(legacyWriting.description)
    : ''
  const legacyVisualDescription = legacyVisual.description
    ? textValue(legacyVisual.description)
    : ''

  return (
    <form className="space-y-4" onSubmit={onSubmit} noValidate>
      <div className="flex flex-wrap items-start gap-3">
        <div className="mr-auto">
          <h2 className="text-xl font-semibold">项目设置</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            标题、灵感、主旨、文风卡、画风卡与故事圣经。
          </p>
        </div>
        <Badge variant={saveStatusVariant}>{saveStatus}</Badge>
        <Button type="submit" disabled={isSubmitting}>
          {isSubmitting ? (
            <Loader2 aria-hidden="true" className="animate-spin" />
          ) : (
            <Save aria-hidden="true" />
          )}
          保存并进入故事树
        </Button>
      </div>

      {saveError ? <p className="text-sm text-destructive">{saveError}</p> : null}
      {generationError ? (
        <p className="text-sm text-destructive">{generationError}</p>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle>基本信息</CardTitle>
            <CardDescription>标题必填；灵感与主旨可以随时补充。</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="setup-title">标题</Label>
              <Input
                id="setup-title"
                aria-invalid={errors.title ? true : undefined}
                {...register('title')}
              />
              {errors.title ? (
                <p className="text-xs text-destructive">{errors.title.message}</p>
              ) : null}
            </div>

            <div className="space-y-2">
              <Label htmlFor="setup-inspiration">灵感</Label>
              <Textarea id="setup-inspiration" {...register('inspiration')} />
            </div>

            <div className="space-y-2">
              <Label htmlFor="setup-theme">主旨</Label>
              <Textarea id="setup-theme" {...register('theme')} />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle>文风卡</CardTitle>
                <CardDescription>预设可多选；只写文笔，不写人物、剧情或世界观。</CardDescription>
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={generateStyles.isPending}
                onClick={() => setStyleDialogKind('writing')}
              >
                {generateStyles.isPending ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <Sparkles aria-hidden="true" />
                )}
                {generateStyles.isPending ? '生成中…' : '生成文风卡'}
              </Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>预设</Label>
              <PresetChips
                label="文风"
                options={WRITING_STYLE_PRESETS}
                selected={writingPresets}
                customPresets={writingCustomPresets}
                onChange={(next) =>
                  setValue('writingPresets', next, { shouldDirty: true, shouldValidate: true })
                }
                onCustomPresetsChange={(next) =>
                  setValue('writingCustomPresets', next, {
                    shouldDirty: true,
                    shouldValidate: true,
                  })
                }
              />
            </div>

            <LegacyStyleNotice
              kindLabel="文风卡"
              description={legacyWritingDescription}
              hasCard={legacyWriting.card != null}
            />

            <p className="text-xs text-muted-foreground">
              这里只写“怎么写”：文笔与叙述方式；人物、剧情、世界观请写在故事圣经。
            </p>

            <div className="grid gap-3 sm:grid-cols-2">
              {WRITING_STYLE_FIELDS.map((field) => (
                <div key={field.name} className="space-y-2">
                  <Label htmlFor={field.name}>{field.label}</Label>
                  <Textarea
                    id={field.name}
                    rows={3}
                    placeholder={field.placeholder}
                    {...register(field.name)}
                  />
                </div>
              ))}
            </div>

            <div className="space-y-2">
              <Label htmlFor="setup-writing-sample">样例（可选，200–500 字）</Label>
              <Textarea
                id="setup-writing-sample"
                className="min-h-24"
                placeholder="贴一段想要的文字感觉"
                {...register('writingSample')}
              />
              <p className="text-xs text-muted-foreground">{writingSample.length} 字</p>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle>画风卡</CardTitle>
                <CardDescription>预设可多选；参考图槽位在 W3 接入上传。</CardDescription>
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={generateStyles.isPending}
                onClick={() => setStyleDialogKind('visual')}
              >
                {generateStyles.isPending ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <Sparkles aria-hidden="true" />
                )}
                {generateStyles.isPending ? '生成中…' : '生成画风卡'}
              </Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>预设</Label>
              <PresetChips
                label="画风"
                options={VISUAL_STYLE_PRESETS}
                selected={visualPresets}
                customPresets={visualCustomPresets}
                onChange={(next) =>
                  setValue('visualPresets', next, { shouldDirty: true, shouldValidate: true })
                }
                onCustomPresetsChange={(next) =>
                  setValue('visualCustomPresets', next, {
                    shouldDirty: true,
                    shouldValidate: true,
                  })
                }
              />
            </div>

            <LegacyStyleNotice
              kindLabel="画风卡"
              description={legacyVisualDescription}
              hasCard={legacyVisual.card != null}
            />

            <p className="text-xs text-muted-foreground">
              这里只写“怎么画”：媒介、光线、色彩、构图与质感；剧情与人物关系不写在这里。
            </p>

            <div className="grid gap-3 sm:grid-cols-2">
              {VISUAL_STYLE_FIELDS.map((field) => (
                <div key={field.name} className="space-y-2">
                  <Label htmlFor={field.name}>{field.label}</Label>
                  <Textarea
                    id={field.name}
                    rows={3}
                    placeholder={field.placeholder}
                    {...register(field.name)}
                  />
                </div>
              ))}
            </div>

            <div className="space-y-2">
              <Label>参考图</Label>
              <div className="rounded-md border border-dashed p-4 text-xs text-muted-foreground">
                参考图上传（1–3 张）将在 W3 接入；当前先保存文字设定。
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>故事圣经</CardTitle>
              <CardDescription>
                AI 生成已接入；生成结果先预览，应用后保存才写入项目。
              </CardDescription>
            </div>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={generateBible.isPending}
              onClick={() => setBibleDialogOpen(true)}
            >
              {generateBible.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <Sparkles aria-hidden="true" />
              )}
              {generateBible.isPending ? '生成中…' : '生成故事圣经'}
            </Button>
          </div>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2 md:col-span-2">
            <Label htmlFor="setup-bible-logline">Logline</Label>
            <Input
              id="setup-bible-logline"
              placeholder="一句话概括故事"
              {...register('bibleLogline')}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="setup-bible-characters">人物</Label>
            <Textarea
              id="setup-bible-characters"
              className="min-h-24"
              {...register('bibleCharacters')}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="setup-bible-world">世界</Label>
            <Textarea id="setup-bible-world" className="min-h-24" {...register('bibleWorld')} />
          </div>

          <div className="space-y-2">
            <Label htmlFor="setup-bible-tone">基调</Label>
            <Textarea id="setup-bible-tone" className="min-h-20" {...register('bibleTone')} />
          </div>

          <div className="space-y-2">
            <Label htmlFor="setup-bible-rules">规则</Label>
            <Textarea id="setup-bible-rules" className="min-h-20" {...register('bibleRules')} />
          </div>

          <div className="space-y-2 md:col-span-2">
            <Label htmlFor="setup-bible-ending">结局方向</Label>
            <Textarea
              id="setup-bible-ending"
              className="min-h-20"
              {...register('bibleEndingDirection')}
            />
          </div>
        </CardContent>
      </Card>

      <Dialog
        open={preview !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPreview(null)
          }
        }}
        title={preview?.title ?? '生成预览'}
        description={preview?.description}
      >
        {preview ? (
          <div className="space-y-3">
            <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 text-xs">
              {JSON.stringify(preview.data, null, 2)}
            </pre>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setPreview(null)}>
                取消
              </Button>
              <Button type="button" onClick={preview.onApply}>
                应用到表单
              </Button>
            </div>
          </div>
        ) : null}
      </Dialog>

      {styleDialogKind ? (
        <GenerationBriefDialog
          key={styleDialogKind}
          open={true}
          onOpenChange={(nextOpen) => {
            if (!nextOpen) {
              setStyleDialogKind(null)
            }
          }}
          title={styleDialogKind === 'writing' ? '生成文风卡' : '生成画风卡'}
          presetOptions={
            styleDialogKind === 'writing' ? writingPresetOptions : visualPresetOptions
          }
          initialPresets={
            styleDialogKind === 'writing' ? writingPresets : visualPresets
          }
          defaults={generationDefaults}
          isGenerating={generateStyles.isPending}
          onGenerate={(settings) => {
            const kind = styleDialogKind
            setStyleDialogKind(null)
            void handleGenerateStyle(kind, settings)
          }}
        />
      ) : null}

      {bibleDialogOpen ? (
        <GenerationBriefDialog
          key="story-bible"
          open={true}
          onOpenChange={(nextOpen) => {
            if (!nextOpen) {
              setBibleDialogOpen(false)
            }
          }}
          title="生成故事圣经"
          presetOptions={writingPresetOptions}
          initialPresets={writingPresets}
          defaults={generationDefaults}
          isGenerating={generateBible.isPending}
          onGenerate={(settings) => {
            setBibleDialogOpen(false)
            void handleGenerateBible(settings)
          }}
        />
      ) : null}
    </form>
  )
}

/** 项目设置页（设计说明 2.1）：基本信息 + 文风卡 + 画风卡 + 故事圣经。 */
export function SetupPage() {
  const { projectId = '' } = useParams()
  const { data: project, isPending, isError, error, refetch } = useProject(projectId)

  if (isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        加载项目设置…
      </div>
    )
  }

  if (isError || !project) {
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle>项目设置加载失败</CardTitle>
          <CardDescription>{readableError(error, '项目可能已被删除')}</CardDescription>
        </CardHeader>
        <CardContent>
          <Button variant="outline" onClick={() => void refetch()}>
            重试
          </Button>
        </CardContent>
      </Card>
    )
  }

  return <SetupForm key={project.id} project={project} />
}
