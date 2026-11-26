import { useEffect, useMemo, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Loader2, Save, Sparkles } from 'lucide-react'
import { useBlocker, useNavigate, useParams } from 'react-router-dom'
import { z } from 'zod'

import {
  useAuditStyleCard,
  useGenerateStoryBible,
  useGenerateStyleCards,
} from '@/api/generation'
import { useProject, useUpdateProject } from '@/api/projects'
import type {
  GenerationSettings,
  Project,
  ProjectUpdate,
  StyleAudit,
  StyleCardContext,
} from '@/api/types'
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

const DEFAULT_BANS = ['形容词堆叠', '连续比喻', '成段内心戏']
const MAX_SAMPLE_CHARS = 500

const setupSchema = z.object({
  title: z.string().trim().min(1, '请输入项目标题').max(200, '标题最多 200 字'),
  inspiration: z.string(),
  theme: z.string(),
  // 第一屏 6 个输入：标题、灵感、主题、主风格、语感样例、3 条绝对不要
  primaryStyle: z.string(),
  writingSample: z.string().max(MAX_SAMPLE_CHARS, `语感样例最多 ${MAX_SAMPLE_CHARS} 字`),
  writingBans: z.string(),
  // 高级：叙述粒度、辅风格、细分文笔字段、画风卡、故事圣经 tone/rules
  writingGranularity: z.enum(['summary', 'scene', 'mixed']),
  writingAccents: z.array(z.string()),
  writingCustomPresets: z.array(z.string()),
  writingStyleVoice: z.string(),
  writingStyleSyntax: z.string(),
  writingStyleDiction: z.string(),
  writingStyleDialogue: z.string(),
  writingStyleParagraph: z.string(),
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
    placeholder: '视角、时态、叙述距离、语气；例如：第三人称限知，语气克制。',
  },
  {
    name: 'writingStyleSyntax',
    label: '句法与节奏',
    placeholder: '句长、停顿、标点习惯；例如：短句为主，一句一件事。',
  },
  {
    name: 'writingStyleDiction',
    label: '用词与意象',
    placeholder: '词汇范围、比喻来源；例如：日常物件，不用宏大比喻。',
  },
  {
    name: 'writingStyleDialogue',
    label: '对白',
    placeholder: '比例、打断、潜台词；例如：对白少，允许答非所问。',
  },
  {
    name: 'writingStyleParagraph',
    label: '段落开头/收束',
    placeholder: '段落怎么起、怎么落；例如：收在一个动作或物件上。',
  },
]

const VISUAL_STYLE_FIELDS: {
  name: keyof SetupFormValues
  label: string
  placeholder: string
}[] = [
  { name: 'visualStyleMedium', label: '媒介/技法', placeholder: '例如：35mm 胶片、水彩、像素。' },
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

function splitBans(raw: string): string[] {
  return raw
    .split(/[；;\n]+/)
    .map((item) => item.trim())
    .filter(Boolean)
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
  const writingStyle = (
    writing.style && typeof writing.style === 'object' ? writing.style : {}
  ) as Record<string, unknown>
  const writingPresets = stringArrayValue(writing.presets)
  const visualPresets = stringArrayValue(visual.presets)
  const primary =
    typeof writingStyle.primary === 'string' && writingStyle.primary.trim()
      ? writingStyle.primary
      : (writingPresets[0] ?? '')
  const rawBans = splitBans(styleFieldValue(writing.style, 'prohibitions'))
  const granularity = styleFieldValue(writing.style, 'granularity')

  return {
    title: project.title,
    inspiration: project.inspiration ?? '',
    theme: project.theme ?? '',
    primaryStyle: primary,
    writingSample: textValue(writing.sample).slice(0, MAX_SAMPLE_CHARS),
    writingBans: (rawBans.length ? rawBans : DEFAULT_BANS).join('\n'),
    writingGranularity:
      granularity === 'scene' || granularity === 'mixed' ? granularity : 'summary',
    writingAccents: writingPresets.filter((item) => item !== primary),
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

function buildWritingStyle(values: SetupFormValues): Record<string, unknown> {
  const primary = values.primaryStyle.trim()
  const accents = Array.from(
    new Set(values.writingAccents.map((item) => item.trim()).filter(Boolean)),
  ).filter((item) => item !== primary)
  const bans = splitBans(values.writingBans).join('；')
  return {
    presets: Array.from(new Set([primary, ...accents].filter(Boolean))),
    custom_presets: values.writingCustomPresets,
    style: {
      primary,
      accent: accents[0] ?? '',
      narrative_voice: values.writingStyleVoice,
      syntax: values.writingStyleSyntax,
      diction: values.writingStyleDiction,
      dialogue: values.writingStyleDialogue,
      paragraph: values.writingStyleParagraph,
      prohibitions: bans,
      granularity: values.writingGranularity,
    },
    sample: values.writingSample,
  }
}

function buildVisualStyle(
  project: Project,
  values: SetupFormValues,
): Record<string, unknown> {
  return {
    ...(project.visual_style ?? {}),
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
  }
}

function buildStoryBible(
  project: Project,
  values: SetupFormValues,
): Record<string, unknown> {
  const original = project.story_bible ?? {}
  return {
    ...original,
    logline: mergeEdited(original.logline, values.bibleLogline),
    characters: mergeEdited(original.characters, values.bibleCharacters),
    world: mergeEdited(original.world, values.bibleWorld),
    tone: mergeEdited(original.tone, values.bibleTone),
    rules: mergeEdited(original.rules, values.bibleRules),
    ending_direction: mergeEdited(
      original.ending_direction,
      values.bibleEndingDirection,
    ),
  }
}

function buildUpdatePayload(
  project: Project,
  values: SetupFormValues,
): ProjectUpdate {
  return {
    title: values.title.trim(),
    inspiration: values.inspiration.trim() || null,
    theme: values.theme.trim() || null,
    // 保留旧版 description/card，不静默删除；它们不再参与生成。
    writing_style: {
      ...(project.writing_style ?? {}),
      ...buildWritingStyle(values),
    },
    visual_style: buildVisualStyle(project, values),
    story_bible: buildStoryBible(project, values),
  }
}

function writingContext(values: SetupFormValues): StyleCardContext {
  return {
    presets: Array.from(
      new Set([values.primaryStyle.trim(), ...values.writingAccents].filter(Boolean)),
    ),
    custom_presets: values.writingCustomPresets,
    style: {
      narrative_voice: values.writingStyleVoice,
      syntax: values.writingStyleSyntax,
      diction: values.writingStyleDiction,
      dialogue: values.writingStyleDialogue,
      paragraph: values.writingStyleParagraph,
      prohibitions: splitBans(values.writingBans).join('；'),
      granularity: values.writingGranularity,
    },
    sample: values.writingSample,
  }
}

function visualContext(values: SetupFormValues): StyleCardContext {
  return {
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
  const auditStyle = useAuditStyleCard()
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saveMessage, setSaveMessage] = useState<string | null>(null)
  const [generationError, setGenerationError] = useState<string | null>(null)
  const [preview, setPreview] = useState<GenerationPreview | null>(null)
  const [styleDialogKind, setStyleDialogKind] = useState<'writing' | 'visual' | null>(
    null,
  )
  const [bibleDialogOpen, setBibleDialogOpen] = useState(false)
  const [shouldNavigate, setShouldNavigate] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [storyFactsOpen, setStoryFactsOpen] = useState(false)
  const [auditResult, setAuditResult] = useState<StyleAudit | null>(null)
  const [auditError, setAuditError] = useState<string | null>(null)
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

  const primaryStyle = useWatch({ control, name: 'primaryStyle' })
  const writingSample = useWatch({ control, name: 'writingSample' })
  const writingBans = useWatch({ control, name: 'writingBans' })
  const writingGranularity = useWatch({ control, name: 'writingGranularity' })
  const writingAccents = useWatch({ control, name: 'writingAccents' })
  const writingCustomPresets = useWatch({ control, name: 'writingCustomPresets' })
  const visualPresets = useWatch({ control, name: 'visualPresets' })
  const visualCustomPresets = useWatch({ control, name: 'visualCustomPresets' })

  const primaryOptions = useMemo(
    () =>
      Array.from(
        new Set(
          [...WRITING_STYLE_PRESETS, ...writingCustomPresets, primaryStyle].filter(
            Boolean,
          ),
        ),
      ),
    [primaryStyle, writingCustomPresets],
  )
  const writingPresetOptions = Array.from(
    new Set([...WRITING_STYLE_PRESETS, ...writingCustomPresets]),
  )
  const visualPresetOptions = Array.from(
    new Set([...VISUAL_STYLE_PRESETS, ...visualCustomPresets]),
  )
  const banList = splitBans(writingBans)
  const granularityLabel =
    writingGranularity === 'summary'
      ? '概述式'
      : writingGranularity === 'scene'
        ? '场景式'
        : '混合'
  const legacyFields = ['description', 'card'].filter(
    (key) => typeof (project.writing_style ?? {})[key] === 'string',
  )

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

  const saveOnly = handleSubmit(async (values) => {
    setSaveError(null)
    setSaveMessage(null)
    try {
      const updated = await updateProject.mutateAsync({
        projectId: project.id,
        payload: buildUpdatePayload(project, values),
      })
      reset(toFormValues(updated))
      setSaveMessage('已保存')
    } catch (error) {
      setSaveError(readableError(error, '保存失败，请稍后重试'))
    }
  })

  const saveAndGo = handleSubmit(async (values) => {
    setSaveError(null)
    setSaveMessage(null)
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
      // 故事事实用当前表单值：先保存，再生成，避免“屏幕上是新值、库里是旧值”。
      const values = getValues()
      const updated = await updateProject.mutateAsync({
        projectId: project.id,
        payload: buildUpdatePayload(project, values),
      })
      reset(toFormValues(updated))
      const result = await generateBible.mutateAsync({
        projectId: project.id,
        ...(settings ? { settings } : {}),
      })
      const bible = result.story_bible as Record<string, unknown>
      setPreview({
        title: '生成故事事实',
        description:
          '预览生成结果。点击“应用到表单”会覆盖故事事实字段；保存前仍可修改。',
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
          setStoryFactsOpen(true)
          setPreview(null)
        },
      })
    } catch (error) {
      setGenerationError(readableError(error, '生成故事事实失败，请稍后重试'))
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
        writing: writingContext(values),
        visual: visualContext(values),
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
        kind === 'writing'
          ? [values.primaryStyle, ...values.writingAccents]
          : values.visualPresets
      const currentCustom =
        kind === 'writing' ? values.writingCustomPresets : values.visualCustomPresets
      const merged = mergePresetState(
        options,
        currentPresets,
        currentCustom,
        generatedPresets,
      )
      const generatedStyle =
        card.style && typeof card.style === 'object'
          ? (card.style as Record<string, unknown>)
          : {}
      const setIfText = (field: keyof SetupFormValues, value: unknown) => {
        if (typeof value === 'string' && value.trim()) {
          setValue(field, value, { shouldDirty: true })
        }
      }

      setPreview({
        title: kind === 'writing' ? '生成文风卡' : '生成画风卡',
        description:
          kind === 'writing'
            ? '预览生成结果。应用后只覆盖 AI 实际返回的细分字段；你的主风格、3 条绝对不要和已有样例不会被清空。'
            : '预览生成结果。应用后只覆盖 AI 实际返回的视觉字段；已有参考图与预设保留。',
        data: card,
        onApply: () => {
          if (kind === 'writing') {
            const primary = values.primaryStyle.trim()
            setValue(
              'writingAccents',
              merged.presets.filter((item) => item !== primary),
              { shouldDirty: true },
            )
            setValue('writingCustomPresets', merged.customPresets, {
              shouldDirty: true,
            })
            setIfText('writingStyleVoice', generatedStyle.narrative_voice)
            setIfText('writingStyleSyntax', generatedStyle.syntax)
            setIfText('writingStyleDiction', generatedStyle.diction)
            setIfText('writingStyleDialogue', generatedStyle.dialogue)
            setIfText('writingStyleParagraph', generatedStyle.paragraph)
            // 只在用户还没有样例时填入；绝不覆盖手写禁令。
            if (!values.writingSample.trim()) {
              setIfText('writingSample', card.sample)
            }
          } else {
            setValue('visualPresets', merged.presets, { shouldDirty: true })
            setValue('visualCustomPresets', merged.customPresets, {
              shouldDirty: true,
            })
            setIfText('visualStyleMedium', generatedStyle.medium)
            setIfText('visualStyleLighting', generatedStyle.lighting)
            setIfText('visualStylePalette', generatedStyle.palette)
            setIfText('visualStyleComposition', generatedStyle.composition)
            setIfText('visualStyleTexture', generatedStyle.texture)
            setIfText('visualStyleProhibitions', generatedStyle.visual_prohibitions)
          }
          setPreview(null)
        },
      })
    } catch (error) {
      setGenerationError(readableError(error, '生成风格卡失败，请稍后重试'))
    }
  }

  async function handleAudit() {
    setAuditError(null)
    try {
      const values = getValues()
      const result = await auditStyle.mutateAsync({
        projectId: project.id,
        writingStyle: buildWritingStyle(values),
        storyBible: buildStoryBible(project, values),
      })
      setAuditResult(result)
    } catch (error) {
      setAuditError(readableError(error, '检查文风卡失败，请稍后重试'))
    }
  }

  const saveStatus = isSubmitting
    ? '保存中…'
    : saveMessage
      ? saveMessage
      : isDirty
        ? '有未保存修改'
        : '已保存'
  const saveStatusVariant = isDirty || isSubmitting ? 'secondary' : 'outline'
  const generationDefaults =
    generationSettingsOverride ?? project.generation_settings ?? null

  return (
    <form className="space-y-4" onSubmit={saveAndGo} noValidate>
      <div className="flex flex-wrap items-start gap-3">
        <div className="mr-auto">
          <h2 className="text-xl font-semibold">项目设置</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            一页写完故事与文风；模型实际只使用下方「文风合同」与「故事事实」。
          </p>
        </div>
        <Badge variant={saveStatusVariant}>{saveStatus}</Badge>
        <Button
          type="button"
          variant="outline"
          disabled={isSubmitting}
          onClick={() => void saveOnly()}
        >
          {isSubmitting ? (
            <Loader2 aria-hidden="true" className="animate-spin" />
          ) : (
            <Save aria-hidden="true" />
          )}
          保存
        </Button>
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

      <Card>
        <CardHeader>
          <CardTitle>故事</CardTitle>
          <CardDescription>
            先写故事；故事事实由 AI 生成后可折叠编辑，不用一次填完。
          </CardDescription>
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

          <div className="grid gap-4 md:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="setup-inspiration">灵感 / 一句话故事</Label>
              <Textarea id="setup-inspiration" rows={3} {...register('inspiration')} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="setup-theme">主题（可选）</Label>
              <Textarea
                id="setup-theme"
                rows={3}
                placeholder="例如：被当成流程处理的异常，如何变成日常。"
                {...register('theme')}
              />
            </div>
          </div>

          <div className="rounded-md border bg-muted/20 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-sm font-medium">故事事实</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  故事梗概 / 人物 / 世界 / 结局方向；情绪基调与世界规则在高级里。
                </p>
              </div>
              <div className="flex gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setStoryFactsOpen((open) => !open)}
                >
                  {storyFactsOpen ? '收起' : '展开编辑'}
                </Button>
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
                  {generateBible.isPending ? '生成中…' : '生成故事事实'}
                </Button>
              </div>
            </div>

            {storyFactsOpen ? (
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <div className="space-y-2 md:col-span-2">
                  <Label htmlFor="setup-bible-logline">故事梗概</Label>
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
                  <Textarea
                    id="setup-bible-world"
                    className="min-h-24"
                    {...register('bibleWorld')}
                  />
                </div>
                <div className="space-y-2 md:col-span-2">
                  <Label htmlFor="setup-bible-ending">结局方向</Label>
                  <Textarea
                    id="setup-bible-ending"
                    className="min-h-20"
                    {...register('bibleEndingDirection')}
                  />
                </div>
              </div>
            ) : (
              <p className="mt-3 line-clamp-2 text-xs text-muted-foreground">
                {textValue((project.story_bible ?? {}).logline) || '还没有故事事实；点右侧生成。'}
              </p>
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>文风合同</CardTitle>
          <CardDescription>
            模型实际只会用这一份：1 个主风格 + 1 段语感样例 + 3 条绝对不要。细分字段在高级里。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 md:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="setup-primary-style">主风格</Label>
              <select
                id="setup-primary-style"
                className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
                {...register('primaryStyle')}
              >
                <option value="">（未选择）</option>
                {primaryOptions.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
              <p className="text-xs text-muted-foreground">
                只选 1 个；辅风格与自定义库在高级里。
              </p>
            </div>
            <div className="space-y-2">
              <Label>叙述粒度</Label>
              <div className="rounded-md border bg-muted/20 px-3 py-2 text-sm">
                {writingGranularity === 'summary'
                  ? '概述式：一个节点 2–5 句，按事件链推进'
                  : writingGranularity === 'scene'
                    ? '场景式：一个节点写一个完整场景'
                    : '混合：按节点标记概述/场景'}
              </div>
              <p className="text-xs text-muted-foreground">在高级里可切换。</p>
            </div>
          </div>

          <div className="space-y-2">
            <Label htmlFor="setup-writing-sample">语感样例</Label>
            <Textarea
              id="setup-writing-sample"
              className="min-h-28"
              maxLength={MAX_SAMPLE_CHARS}
              placeholder="贴一段与目标正文同量级的文字，不是故事梗概。例如：他今早起来，发现长了两颗尖牙……"
              {...register('writingSample')}
            />
            <div className="flex justify-between text-xs text-muted-foreground">
              <span>只模仿粒度、句长与语气；不要贴整篇故事梗概。</span>
              <span>
                {writingSample.length}/{MAX_SAMPLE_CHARS} 字
              </span>
            </div>
            {errors.writingSample ? (
              <p className="text-xs text-destructive">{errors.writingSample.message}</p>
            ) : null}
          </div>

          <div className="space-y-2">
            <Label htmlFor="setup-writing-bans">绝对不要（建议 3 条）</Label>
            <Textarea
              id="setup-writing-bans"
              rows={3}
              placeholder={'形容词堆叠\n连续比喻\n成段内心戏'}
              {...register('writingBans')}
            />
            <p className="text-xs text-muted-foreground">
              一行一条；单个比喻、单句心理判断是允许的。建议 3–5 条；当前 {banList.length} 条，过多会互相稀释。
            </p>
          </div>

          <div className="rounded-md border bg-muted/20 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-sm font-medium">合同摘要</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  主风格：{primaryStyle || '未选择'} · 粒度：{granularityLabel} ·
                  硬规则：{banList.length} 条
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={auditStyle.isPending}
                onClick={() => void handleAudit()}
              >
                {auditStyle.isPending ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : null}
                检查文风卡
              </Button>
            </div>
            {auditError ? (
              <p className="mt-2 text-xs text-destructive">{auditError}</p>
            ) : null}
            {auditResult ? (
              <div className="mt-3 space-y-2 text-xs">
                <p className="text-muted-foreground">
                  规则 {auditResult.rules.length} 条 · 样例{' '}
                  {textValue(auditResult.sample_stats.chars)} 字
                </p>
                {auditResult.warnings.length ? (
                  <ul className="list-disc space-y-1 pl-4 text-amber-700">
                    {auditResult.warnings.map((warning) => (
                      <li key={warning}>{warning}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-emerald-700">未发现明显冲突。</p>
                )}
              </div>
            ) : null}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>高级</CardTitle>
              <CardDescription>
                细分文笔字段、辅风格、画风卡、故事圣经的情绪基调/世界规则、旧版字段。
              </CardDescription>
            </div>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setAdvancedOpen((open) => !open)}
            >
              {advancedOpen ? '收起高级' : '展开高级'}
            </Button>
          </div>
        </CardHeader>
        {advancedOpen ? (
          <CardContent className="space-y-6">
            {legacyFields.length ? (
              <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                检测到旧版 {legacyFields.join('/')} 字段；已保留但不再参与生成。需要清理时手动删除即可。
              </p>
            ) : null}

            <section className="space-y-3">
              <div>
                <p className="text-sm font-medium">叙述粒度</p>
                <select
                  className="mt-1 h-9 w-full rounded-md border bg-transparent px-3 text-sm"
                  {...register('writingGranularity')}
                >
                  <option value="summary">概述式（2–5 句/节点）</option>
                  <option value="scene">场景式（一个完整场景）</option>
                  <option value="mixed">混合（按节点标记）</option>
                </select>
              </div>

              <div className="space-y-2">
                <Label>辅风格 / 自定义预设</Label>
                <PresetChips
                  label="文风"
                  options={WRITING_STYLE_PRESETS}
                  selected={writingAccents}
                  customPresets={writingCustomPresets}
                  onChange={(next) =>
                    setValue('writingAccents', next, {
                      shouldDirty: true,
                      shouldValidate: true,
                    })
                  }
                  onCustomPresetsChange={(next) =>
                    setValue('writingCustomPresets', next, {
                      shouldDirty: true,
                      shouldValidate: true,
                    })
                  }
                />
              </div>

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
            </section>

            <section className="space-y-3 border-t pt-4">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium">画风卡</p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    只用于分镜/设定提示词，不进正文。
                  </p>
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
                  生成画风卡
                </Button>
              </div>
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
              <p className="text-xs text-muted-foreground">
                参考图上传仍按节点/设定卡在 W3 的入口处理。
              </p>
            </section>

            <section className="space-y-3 border-t pt-4">
              <div>
                <p className="text-sm font-medium">故事圣经的 tone / rules</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  tone 只写情绪基调；rules 只写世界规则。视角/句法/用词/标点请写在文风合同。
                </p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="setup-bible-tone">情绪基调（≤30 字）</Label>
                  <Textarea id="setup-bible-tone" rows={3} {...register('bibleTone')} />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="setup-bible-rules">世界规则</Label>
                  <Textarea id="setup-bible-rules" rows={3} {...register('bibleRules')} />
                </div>
              </div>
            </section>

            <section className="space-y-3 border-t pt-4">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium">生成文风卡（高级）</p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    AI 只会补细分字段；不会覆盖主风格、3 条绝对不要或已有样例。
                  </p>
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
                  生成文风卡
                </Button>
              </div>
            </section>
          </CardContent>
        ) : null}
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
            styleDialogKind === 'writing'
              ? [primaryStyle, ...writingAccents].filter(Boolean)
              : visualPresets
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
          title="生成故事事实"
          presetOptions={writingPresetOptions}
          initialPresets={[primaryStyle, ...writingAccents].filter(Boolean)}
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

/** 项目设置页（设计说明 2.1）：故事 + 文风合同一页；高级折叠。 */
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