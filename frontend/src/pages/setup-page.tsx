import { useEffect, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import {
  ChevronDown,
  ChevronRight,
  Loader2,
  Save,
  Settings2,
  Sparkles,
} from 'lucide-react'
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
import { HelpButton } from '@/components/help/help-button'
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
import { WRITING_STYLE_PRESETS, mergePresetState } from '@/lib/style-presets'

const DEFAULT_BANS = [
  '形容词堆叠',
  '连续比喻',
  '成段内心戏',
  '二元对照句式',
  '段末升华',
]
const MAX_SAMPLE_CHARS = 500

const setupSchema = z.object({
  title: z.string().trim().min(1, '请输入项目标题').max(200, '标题最多 200 字'),
  inspiration: z.string(),
  theme: z.string(),
  // 第一屏 6 个输入：标题、灵感、主题、主风格、语感样例、3 条绝对不要
  primaryStyle: z.string(),
  writingSample: z.string().max(MAX_SAMPLE_CHARS, `语感样例最多 ${MAX_SAMPLE_CHARS} 字`),
  writingBans: z.string(),
  // 高级：叙述粒度、辅风格、细分文笔字段、故事圣经 tone/rules
  writingGranularity: z.enum(['summary', 'scene', 'mixed']),
  writingAccents: z.array(z.string()),
  writingCustomPresets: z.array(z.string()),
  writingStyleVoice: z.string(),
  writingStyleSyntax: z.string(),
  writingStyleDiction: z.string(),
  writingStyleDialogue: z.string(),
  writingStyleParagraph: z.string(),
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
  const bible = project.story_bible ?? {}
  const writingStyle = (
    writing.style && typeof writing.style === 'object' ? writing.style : {}
  ) as Record<string, unknown>
  const writingPresets = stringArrayValue(writing.presets)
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
  const [styleDialogKind, setStyleDialogKind] = useState<'writing' | null>(null)
  const [bibleDialogOpen, setBibleDialogOpen] = useState(false)
  const [shouldNavigate, setShouldNavigate] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [storyFactsOpen, setStoryFactsOpen] = useState(false)
  const [sampleOpen, setSampleOpen] = useState(
    !textValue((project.writing_style ?? {}).sample),
  )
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
  const writingAccents = useWatch({ control, name: 'writingAccents' })
  const writingCustomPresets = useWatch({ control, name: 'writingCustomPresets' })

  const writingPresetOptions = Array.from(
    new Set([...WRITING_STYLE_PRESETS, ...writingCustomPresets]),
  )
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

  async function handleGenerateWritingStyle(settings?: GenerationSettings) {
    setGenerationError(null)
    try {
      const values = getValues()
      const result = await generateStyles.mutateAsync({
        projectId: project.id,
        kind: 'writing',
        ...(settings ? { settings } : {}),
        writing: writingContext(values),
      })
      const card = (result.cards as Record<string, unknown>).writing as
        | Record<string, unknown>
        | undefined
      if (!card) {
        setGenerationError('模型没有返回文风卡')
        return
      }
      const generatedPresets = Array.isArray(card.presets)
        ? card.presets.filter((item): item is string => typeof item === 'string')
        : []
      const merged = mergePresetState(
        WRITING_STYLE_PRESETS,
        [values.primaryStyle, ...values.writingAccents].filter(Boolean),
        values.writingCustomPresets,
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
        title: '生成文风卡',
        description:
          '应用后只覆盖 AI 实际返回的细分字段；你的主风格、绝对不要和已有样例不会被清空。',
        data: card,
        onApply: () => {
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
            setSampleOpen(true)
          }
          setPreview(null)
        },
      })
    } catch (error) {
      setGenerationError(readableError(error, '生成文风卡失败，请稍后重试'))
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
            <Label htmlFor="setup-inspiration">灵感 / 一句话故事</Label>
            <Textarea id="setup-inspiration" rows={3} {...register('inspiration')} />
          </div>

          <div className="rounded-md border bg-muted/20 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <p className="text-sm font-medium">故事事实</p>
                <HelpButton section="setup" block="story-facts" label="故事事实" />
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
                  <Label htmlFor="setup-theme">主题（可选）</Label>
                  <Input
                    id="setup-theme"
                    placeholder="例如：被当成流程处理的异常，如何变成日常。"
                    {...register('theme')}
                  />
                </div>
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
                <div className="space-y-2">
                  <Label htmlFor="setup-bible-tone">情绪基调（≤30 字）</Label>
                  <Textarea
                    id="setup-bible-tone"
                    className="min-h-20"
                    {...register('bibleTone')}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="setup-bible-rules">世界规则</Label>
                  <Textarea
                    id="setup-bible-rules"
                    className="min-h-20"
                    {...register('bibleRules')}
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
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <CardTitle>正文怎么写</CardTitle>
              <HelpButton section="setup" block="style-contract" label="文风合同" />
            </div>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setAdvancedOpen(true)}
            >
              <Settings2 aria-hidden="true" />
              高级文风设置
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-2">
            <Label>主风格</Label>
            <PresetChips
              label="主风格"
              mode="single"
              options={WRITING_STYLE_PRESETS}
              selected={primaryStyle ? [primaryStyle] : []}
              customPresets={writingCustomPresets}
              onChange={(next) =>
                setValue('primaryStyle', next[0] ?? '', {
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

          <div className="space-y-2">
            <button
              type="button"
              className="flex w-full items-center justify-between rounded-md border bg-muted/20 px-3 py-2 text-sm"
              aria-expanded={sampleOpen}
              onClick={() => setSampleOpen((open) => !open)}
            >
              <span className="flex items-center gap-2">
                {sampleOpen ? (
                  <ChevronDown className="size-4" aria-hidden="true" />
                ) : (
                  <ChevronRight className="size-4" aria-hidden="true" />
                )}
                语感样例
                <span className="text-xs font-normal text-muted-foreground">
                  可留空
                </span>
                {(project.writing_style ?? {}).sample_source === 'ai' ? (
                  <Badge variant="outline">AI 原稿</Badge>
                ) : null}
              </span>
              <span className="text-xs text-muted-foreground">
                {writingSample.length}/{MAX_SAMPLE_CHARS} 字
              </span>
            </button>
            {sampleOpen ? (
              <>
                <Textarea
                  id="setup-writing-sample"
                  className="min-h-28"
                  maxLength={MAX_SAMPLE_CHARS}
                  placeholder="贴一段与目标正文同量级的文字，不是故事梗概。例如：他今早起来，发现长了两颗尖牙……"
                  {...register('writingSample')}
                />
                {errors.writingSample ? (
                  <p className="text-xs text-destructive">
                    {errors.writingSample.message}
                  </p>
                ) : null}
              </>
            ) : null}
          </div>

          <div className="space-y-2">
            <Label>绝对不要</Label>
            <PresetChips
              label="绝对不要"
              options={DEFAULT_BANS}
              selected={splitBans(writingBans)}
              customPresets={splitBans(writingBans).filter(
                (item) => !DEFAULT_BANS.includes(item),
              )}
              onChange={(next) =>
                setValue('writingBans', next.join('；'), {
                  shouldDirty: true,
                  shouldValidate: true,
                })
              }
              onCustomPresetsChange={() => {}}
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              disabled={generateStyles.isPending}
              onClick={() => setStyleDialogKind('writing')}
            >
              <Sparkles aria-hidden="true" />
              AI 生成文风卡
            </Button>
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

          <div className="rounded-md border bg-muted/20 p-3">
            <p className="text-sm font-medium">文风卡检查</p>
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

      <Dialog
        open={advancedOpen}
        onOpenChange={setAdvancedOpen}
        title="高级文风设置"
        description="细分文笔字段；留空则只用主风格与样例。"
        className="max-w-2xl"
      >
        <div className="space-y-6">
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

                      <div className="flex justify-end border-t pt-4">
            <Button type="button" onClick={() => setAdvancedOpen(false)}>
              完成
            </Button>
          </div>
        </div>
      </Dialog>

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
          key="writing"
          open={true}
          onOpenChange={(nextOpen) => {
            if (!nextOpen) {
              setStyleDialogKind(null)
            }
          }}
          title="生成文风卡"
          presetOptions={writingPresetOptions}
          initialPresets={[primaryStyle, ...writingAccents].filter(Boolean)}
          defaults={generationDefaults}
          isGenerating={generateStyles.isPending}
          onGenerate={(settings) => {
            setStyleDialogKind(null)
            void handleGenerateWritingStyle(settings)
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
          showPresets={false}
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