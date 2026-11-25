import { useEffect, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Loader2, Save, Sparkles } from 'lucide-react'
import { useBlocker, useNavigate, useParams } from 'react-router-dom'
import { z } from 'zod'

import { useGenerateStoryBible, useGenerateStyleCards } from '@/api/generation'
import { useProject, useUpdateProject } from '@/api/projects'
import type { GenerationSettings, Project, ProjectUpdate } from '@/api/types'
import { StyleCardGenerateDialog } from '@/components/generation/style-card-generate-dialog'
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
  writingDescription: z.string(),
  writingSample: z.string(),
  writingCard: z.unknown().optional(),
  visualPresets: z.array(z.string()),
  visualCustomPresets: z.array(z.string()),
  visualDescription: z.string(),
  visualCard: z.unknown().optional(),
  bibleLogline: z.string(),
  bibleCharacters: z.string(),
  bibleWorld: z.string(),
  bibleTone: z.string(),
  bibleRules: z.string(),
  bibleEndingDirection: z.string(),
})

type SetupFormValues = z.infer<typeof setupSchema>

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
    writingDescription: textValue(writing.description),
    writingSample: textValue(writing.sample),
    writingCard: writing.card,
    visualPresets,
    visualCustomPresets: mergeLegacyCustomPresets(
      visualPresets,
      stringArrayValue(visual.custom_presets),
      VISUAL_STYLE_PRESETS,
    ),
    visualDescription: textValue(visual.description),
    visualCard: visual.card,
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

function buildUpdatePayload(project: Project, values: SetupFormValues): ProjectUpdate {
  const originalWriting = project.writing_style ?? {}
  const originalVisual = project.visual_style ?? {}
  const originalBible = project.story_bible ?? {}

  return {
    title: values.title.trim(),
    inspiration: values.inspiration.trim() || null,
    theme: values.theme.trim() || null,
    writing_style: {
      ...originalWriting,
      presets: values.writingPresets,
      custom_presets: values.writingCustomPresets,
      description: values.writingDescription,
      sample: values.writingSample,
      card: values.writingCard ?? originalWriting.card,
    },
    visual_style: {
      // 参考图上传在 W3 接入，这里保留已有 reference_images。
      ...originalVisual,
      presets: values.visualPresets,
      custom_presets: values.visualCustomPresets,
      description: values.visualDescription,
      card: values.visualCard ?? originalVisual.card,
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

  async function handleGenerateBible() {
    setGenerationError(null)
    try {
      const result = await generateBible.mutateAsync({ projectId: project.id })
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
          description: values.writingDescription,
          sample: values.writingSample,
        },
        visual: {
          presets: values.visualPresets,
          custom_presets: values.visualCustomPresets,
          description: values.visualDescription,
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
      const replacedFields = kind === 'writing' ? '描述与样例' : '描述'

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
            setValue('writingDescription', textValue(card.description), {
              shouldDirty: true,
            })
            setValue('writingSample', textValue(card.sample), { shouldDirty: true })
            setValue('writingCard', card.card ?? card, { shouldDirty: true })
          } else {
            setValue('visualPresets', merged.presets, { shouldDirty: true })
            setValue('visualCustomPresets', merged.customPresets, {
              shouldDirty: true,
            })
            setValue('visualDescription', textValue(card.description), {
              shouldDirty: true,
            })
            setValue('visualCard', card.card ?? card, { shouldDirty: true })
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
                <CardDescription>预设可多选；描述与样例会注入后续生成。</CardDescription>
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

            <div className="space-y-2">
              <Label htmlFor="setup-writing-description">描述</Label>
              <Textarea
                id="setup-writing-description"
                placeholder="例如：短句为主，克制，画面感强"
                {...register('writingDescription')}
              />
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

            <div className="space-y-2">
              <Label htmlFor="setup-visual-description">描述</Label>
              <Textarea
                id="setup-visual-description"
                placeholder="例如：低饱和，雨夜霓虹，35mm 胶片颗粒"
                {...register('visualDescription')}
              />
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
              onClick={() => void handleGenerateBible()}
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
        <StyleCardGenerateDialog
          key={styleDialogKind}
          open={true}
          onOpenChange={(nextOpen) => {
            if (!nextOpen) {
              setStyleDialogKind(null)
            }
          }}
          kind={styleDialogKind}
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
