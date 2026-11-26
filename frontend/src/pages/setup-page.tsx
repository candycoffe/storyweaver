import { useEffect, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Loader2, Save, Sparkles } from 'lucide-react'
import { useBlocker, useNavigate, useParams } from 'react-router-dom'
import { z } from 'zod'

import { useGenerateStoryBible } from '@/api/generation'
import { useProject, useUpdateProject } from '@/api/projects'
import { useStyleOptions } from '@/api/style'
import type {
  GenerationSettings,
  Project,
  ProjectUpdate,
} from '@/api/types'
import { GenerationBriefDialog } from '@/components/generation/generation-brief-dialog'
import { HelpButton } from '@/components/help/help-button'
import { StyleProfileCard } from '@/components/setup/style-profile-card'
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
import { DEFAULT_PROHIBITIONS, conflictMessages } from '@/lib/style-profile'

const setupSchema = z.object({
  title: z.string().trim().min(1, '请输入项目标题').max(200, '标题最多 200 字'),
  inspiration: z.string().trim().min(1, '请输入灵感 / 一句话故事'),
  theme: z.string(),
  bibleLogline: z.string(),
  bibleCharacters: z.string(),
  bibleWorld: z.string(),
  bibleTone: z.string(),
  bibleRules: z.string(),
  bibleEndingDirection: z.string(),
  styleProfile: z.record(z.string(), z.string()),
  styleCustom: z.record(z.string(), z.array(z.string())),
  styleReference: z.string().max(3000, '参考片段最多 3000 字'),
  styleSample: z.string().max(500, '语感样例最多 500 字'),
  styleSampleSource: z.enum(['human', 'ai']).nullable(),
  styleProhibitions: z.array(z.string()),
})

type SetupFormValues = z.infer<typeof setupSchema>

function textValue(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function recordValue(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return {}
  }
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter(([, item]) => typeof item === 'string' && item.trim())
      .map(([key, item]) => [key, (item as string).trim()]),
  )
}

function customValue(value: unknown): Record<string, string[]> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return {}
  }
  const result: Record<string, string[]> = {}
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    if (!Array.isArray(item)) {
      continue
    }
    const labels = item
      .filter((label): label is string => typeof label === 'string' && Boolean(label.trim()))
      .map((label) => label.trim())
    if (labels.length > 0) {
      result[key] = labels
    }
  }
  return result
}

function arrayValue(value: unknown): string[] {
  return Array.isArray(value)
    ? value
        .filter((item): item is string => typeof item === 'string' && Boolean(item.trim()))
        .map((item) => item.trim())
    : []
}

function toFormValues(project: Project): SetupFormValues {
  const writing = project.writing_style ?? {}
  const bible = project.story_bible ?? {}
  const profile = recordValue(writing.profile)
  const custom = customValue(writing.custom)
  const isV2 = writing.version === 2
  const sample = textValue(writing.sample)
  const source =
    writing.sample_source === 'ai'
      ? ('ai' as const)
      : writing.sample_source === 'human'
        ? ('human' as const)
        : null

  return {
    title: project.title,
    inspiration: project.inspiration ?? '',
    theme: project.theme ?? '',
    bibleLogline: textValue(bible.logline),
    bibleCharacters: textValue(bible.characters),
    bibleWorld: textValue(bible.world),
    bibleTone: textValue(bible.tone),
    bibleRules: textValue(bible.rules),
    bibleEndingDirection: textValue(bible.ending_direction),
    styleProfile: profile,
    styleCustom: custom,
    styleReference: textValue(writing.reference).slice(0, 3000),
    styleSample: sample.slice(0, 500),
    styleSampleSource: source,
    styleProhibitions: isV2
      ? arrayValue(writing.prohibitions)
      : [...DEFAULT_PROHIBITIONS],
  }
}

function mergeEdited(original: unknown, edited: string): unknown {
  return edited === textValue(original) ? original : edited
}

function buildWritingStyle(values: SetupFormValues): Record<string, unknown> {
  return {
    version: 2,
    profile: Object.fromEntries(
      Object.entries(values.styleProfile).filter(([, label]) => Boolean(label)),
    ),
    custom: Object.fromEntries(
      Object.entries(values.styleCustom).filter(([, labels]) => labels.length > 0),
    ),
    reference: values.styleReference.trim(),
    sample: values.styleSample.trim(),
    sample_source: values.styleSampleSource,
    prohibitions: values.styleProhibitions,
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
    writing_style: buildWritingStyle(values),
    story_bible: buildStoryBible(project, values),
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
  const styleOptionsQuery = useStyleOptions()
  const generationSettingsOverride = useGenerationSettingsOverride()

  const [saveError, setSaveError] = useState<string | null>(null)
  const [saveMessage, setSaveMessage] = useState<string | null>(null)
  const [generationError, setGenerationError] = useState<string | null>(null)
  const [preview, setPreview] = useState<GenerationPreview | null>(null)
  const [bibleDialogOpen, setBibleDialogOpen] = useState(false)
  const [shouldNavigate, setShouldNavigate] = useState(false)
  const [storyFactsOpen, setStoryFactsOpen] = useState(false)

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

  const styleProfile = useWatch({ control, name: 'styleProfile' }) ?? {}
  const styleCustom = useWatch({ control, name: 'styleCustom' }) ?? {}
  const styleReference = useWatch({ control, name: 'styleReference' }) ?? ''
  const styleSample = useWatch({ control, name: 'styleSample' }) ?? ''
  const styleSampleSource =
    useWatch({ control, name: 'styleSampleSource' }) ?? null
  const styleProhibitions =
    useWatch({ control, name: 'styleProhibitions' }) ?? []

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

  function validateStyle(values: SetupFormValues): boolean {
    const options = styleOptionsQuery.data
    if (!options) {
      setSaveError('文风选项还没加载好，请稍后重试')
      return false
    }
    const messages = conflictMessages(values.styleProfile, options.conflicts)
    if (messages.length > 0) {
      setSaveError(`${messages.join('；')}；请改掉其中一个再保存。`)
      return false
    }
    setSaveError(null)
    return true
  }

  const saveOnly = handleSubmit(async (values) => {
    setSaveMessage(null)
    if (!validateStyle(values)) {
      return
    }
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
    setSaveMessage(null)
    if (!validateStyle(values)) {
      return
    }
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
    const values = getValues()
    if (!values.inspiration.trim()) {
      setGenerationError('请先填写灵感 / 一句话故事')
      return
    }
    if (!validateStyle(values)) {
      return
    }
    try {
      // 故事事实用当前表单值：先保存，再生成，避免“屏幕上是新值、库里是旧值”。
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
          setValue('bibleCharacters', textValue(bible.characters), {
            shouldDirty: true,
          })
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
            <Textarea
              id="setup-inspiration"
              rows={3}
              aria-invalid={errors.inspiration ? true : undefined}
              {...register('inspiration')}
            />
            {errors.inspiration ? (
              <p className="text-xs text-destructive">
                {errors.inspiration.message}
              </p>
            ) : null}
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
                {textValue((project.story_bible ?? {}).logline) ||
                  '还没有故事事实；点右侧生成。'}
              </p>
            )}
          </div>
        </CardContent>
      </Card>

      <StyleProfileCard
        project={project}
        options={styleOptionsQuery.data}
        optionsError={
          styleOptionsQuery.isError
            ? readableError(styleOptionsQuery.error, '加载文风选项失败')
            : null
        }
        profile={styleProfile}
        custom={styleCustom}
        reference={styleReference}
        sample={styleSample}
        sampleSource={styleSampleSource}
        prohibitions={styleProhibitions}
        onProfileChange={(next) =>
          setValue('styleProfile', next, {
            shouldDirty: true,
            shouldValidate: true,
          })
        }
        onCustomChange={(next) =>
          setValue('styleCustom', next, {
            shouldDirty: true,
            shouldValidate: true,
          })
        }
        onReferenceChange={(next) =>
          setValue('styleReference', next, {
            shouldDirty: true,
            shouldValidate: true,
          })
        }
        onSampleChange={(next, source) => {
          setValue('styleSample', next, {
            shouldDirty: true,
            shouldValidate: true,
          })
          setValue('styleSampleSource', source, { shouldDirty: true })
        }}
        onProhibitionsChange={(next) =>
          setValue('styleProhibitions', next, {
            shouldDirty: true,
            shouldValidate: true,
          })
        }
      />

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
          presetOptions={[]}
          initialPresets={[]}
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

/** 项目设置页（设计说明 2.1）：故事 + 文风卡；文风默认折叠。 */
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