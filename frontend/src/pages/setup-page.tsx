import { useEffect, useMemo, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Loader2, RefreshCw, Save, Sparkles } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { useUnsavedNavigationGuard } from '@/lib/unsaved-navigation'
import { z } from 'zod'

import {
  useAuditStoryBible,
  useGenerateStoryBible,
  useSyncStoryBible,
} from '@/api/generation'
import { ApiError } from '@/api/http'
import { useProject, useUpdateProject } from '@/api/projects'
import { useStyleOptions } from '@/api/style'
import { useStoryTree } from '@/api/tree'
import type {
  GenerationSettings,
  Project,
  ProjectUpdate,
  StoryBibleAuditField,
  StoryBibleMetaUpdate,
  StoryNode,
} from '@/api/types'
import { GenerationBriefDialog } from '@/components/generation/generation-brief-dialog'
import { HelpButton } from '@/components/help/help-button'
import { GenerationPreviewDialog } from '@/components/setup/generation-preview-dialog'
import { StartGuide } from '@/components/setup/start-guide'
import {
  StoryBibleConflictDialog,
  type StoryBibleConflictAction,
} from '@/components/setup/story-bible-conflict-dialog'
import { StyleProfileCard } from '@/components/setup/style-profile-card'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PageHeader } from '@/components/ui/page-header'
import { InspirationGarden } from '@/components/setup/inspiration-garden'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { useGenerationSettingsOverride,useTakeGenerationSettings } from '@/lib/generation-settings'
import {
  STORY_BIBLE_FIELD_KEYS,
  type StoryBibleFieldKey,
} from '@/lib/story-bible'
import { DEFAULT_PROHIBITIONS, conflictMessages } from '@/lib/style-profile'
import { GUIDANCES, WORK_TYPES, workTypeMeta } from '@/lib/work-type'
import { countCharacters } from '@/lib/word-count'

const setupSchema = z.object({
  title: z.string().trim().min(1, '请输入项目标题').max(200, '标题最多 200 字'),
  inspiration: z.string().trim(),
  theme: z.string(),
  // 3.1：起步方式。空串 = 未表态（可跳过），不是「默认短篇」。
  workType: z.string(),
  guidance: z.string(),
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

const BIBLE_FORM_KEYS = {
  logline: 'bibleLogline',
  characters: 'bibleCharacters',
  world: 'bibleWorld',
  tone: 'bibleTone',
  rules: 'bibleRules',
  ending_direction: 'bibleEndingDirection',
} as const satisfies Record<StoryBibleFieldKey, keyof SetupFormValues>

// 订阅用：顺序与 STORY_BIBLE_FIELD_KEYS 一致，useWatch 返回同序数组。
// 放模块级是为了让引用稳定——每次渲染新建数组会让 useWatch 的 name 变来变去。
const BIBLE_WATCH_NAMES = STORY_BIBLE_FIELD_KEYS.map(
  (field) => BIBLE_FORM_KEYS[field],
)

function bibleFromProject(project: Project): Record<string, string> {
  const bible = project.story_bible ?? {}
  return Object.fromEntries(
    STORY_BIBLE_FIELD_KEYS.map((field) => [field, textValue(bible[field])]),
  )
}

function bibleFromValues(values: SetupFormValues): Record<string, string> {
  return Object.fromEntries(
    STORY_BIBLE_FIELD_KEYS.map((field) => [
      field,
      textValue(values[BIBLE_FORM_KEYS[field]]),
    ]),
  )
}

function changedBibleFields(
  project: Project,
  values: SetupFormValues,
): Record<string, string> {
  const oldBible = bibleFromProject(project)
  const newBible = bibleFromValues(values)
  return Object.fromEntries(
    STORY_BIBLE_FIELD_KEYS.filter(
      (field) => oldBible[field].trim() !== newBible[field].trim(),
    ).map((field) => [field, newBible[field]]),
  )
}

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
    workType: project.work_type ?? '',
    guidance: project.guidance ?? '',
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
    // 3.1：设置页也能随时改「作品类型」；空串表示回到未表态，
    // 所以这里不做 `|| null`——那会被后端当成「不改」。
    work_type: values.workType,
    guidance: values.guidance,
    writing_style: buildWritingStyle(values),
    story_bible: buildStoryBible(project, values),
  }
}

interface GenerationPreview {
  title: string
  data: Record<string, unknown>
  oldData?: Record<string, string>
  evidence?: Record<string, string>
  onApply: (edited: Record<string, unknown>) => void
  baseProject: Project
  /** 就地重跑同一个生成；结果只替换弹窗内容，不写库。 */
  onRegenerate?: () => Promise<void>
}

type AfterSave = false | 'outline' | 'opening'
interface BibleSaveIntent { base: Project; adoption?: boolean; rawRestore?: Project['story_bible'] }
function projectRevision(project: Project): string | undefined { return (project as Project & {revision?: string | null}).revision ?? undefined }

interface PendingConflict {
  fields: StoryBibleAuditField[]
  values: SetupFormValues
  navigateAfter: AfterSave
  auditedAt: string | null
  intent?: BibleSaveIntent
}

function SetupForm({ project }: { project: Project }) {
  const navigate = useNavigate()
  const updateProject = useUpdateProject()
  const generateBible = useGenerateStoryBible()
  const syncBible = useSyncStoryBible()
  const auditBible = useAuditStoryBible()
  const styleOptionsQuery = useStyleOptions()
  const treeQuery = useStoryTree(project.id)
  const generationSettingsOverride = useGenerationSettingsOverride()
  const takeGenerationSettings = useTakeGenerationSettings()

  const [saveError, setSaveError] = useState<string | null>(null)
  const [formBase, setFormBase] = useState(project)
  const latestProject = useProject(project.id)
  const [generationError, setGenerationError] = useState<string | null>(null)
  const [generationMessage, setGenerationMessage] = useState<string | null>(
    null,
  )
  const [preview, setPreview] = useState<GenerationPreview | null>(null)
  const [bibleUndo, setBibleUndo] = useState<{before: Project; afterVersion: string | undefined} | null>(null)
  // 预览弹窗里「重新生成」的状态；与页面级 generationError 分开，弹窗打开时仍可见。
  const [regenerateError, setRegenerateError] = useState<string | null>(null)
  // 每重新生成一次 +1，用作弹窗 key，让编辑值与勾选重置为默认。
  const [previewVersion, setPreviewVersion] = useState(0)
  const [bibleDialogOpen, setBibleDialogOpen] = useState(false)
  const [conflict, setConflict] = useState<PendingConflict | null>(null)
  const [destination, setDestination] = useState<AfterSave>(false)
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
  const title = useWatch({ control, name: 'title' }) ?? ''
  const inspiration = useWatch({ control, name: 'inspiration' }) ?? ''
  const workType = useWatch({ control, name: 'workType' }) ?? ''
  const guidance = useWatch({ control, name: 'guidance' }) ?? ''
  // 故事事实六字段：getValues() 不订阅变化，直接读会拿到旧值——
  // 而灵感花园的「展开成故事事实」要拿它当预览的左列（旧值）。
  const watchedBible = useWatch({ control, name: BIBLE_WATCH_NAMES })
  const currentBible = useMemo(
    () =>
      Object.fromEntries(
        STORY_BIBLE_FIELD_KEYS.map((field, index) => [
          field,
          String(watchedBible?.[index] ?? ''),
        ]),
      ),
    [watchedBible],
  )
  const selectedWorkType = workTypeMeta(workType)

  const pathNodes = useMemo(() => {
    const tree = treeQuery.data
    if (!tree) {
      return []
    }
    const nodeMap = new Map(tree.nodes.map((node) => [node.id, node]))
    return tree.active_path
      .map((nodeId) => nodeMap.get(nodeId))
      .filter((node): node is StoryNode => Boolean(node))
  }, [treeQuery.data])
  const contentNodes = useMemo(
    () => pathNodes.filter((node) => Boolean(node.content?.trim())),
    [pathNodes],
  )
  const contentChars = useMemo(
    () =>
      contentNodes.reduce(
        (total, node) => total + countCharacters(node.content),
        0,
      ),
    [contentNodes],
  )
  const hasContent = contentNodes.length > 0
  const canPlan = Boolean(title.trim() && inspiration.trim())
  const treeReady = !treeQuery.isPending && !treeQuery.isError
  const canStartOpening =
    treeReady && treeQuery.data?.node_count === 0 && !treeQuery.data.opening_candidates?.length
  const generationBusy =
    generateBible.isPending || syncBible.isPending || auditBible.isPending

  useUnsavedNavigationGuard(isDirty, isSubmitting || updateProject.isPending || auditBible.isPending, '项目设置')
  const staleForm = projectRevision(formBase) !== projectRevision(project)
  useEffect(() => {
    if (isDirty || isSubmitting || updateProject.isPending || !staleForm) return
    reset(toFormValues(project))
    setFormBase(project)
  }, [isDirty, isSubmitting, updateProject.isPending, staleForm, project, reset])

  async function reloadSettings() {
    if (!window.confirm('放弃未保存修改，从服务器重新加载当前设置？')) return
    const result = await latestProject.refetch()
    if (result.data) {
      reset(toFormValues(result.data))
      setFormBase(result.data)
      setSaveError(null)
      setConflict(null)
    }
  }

  useEffect(() => {
    if (!destination || isDirty || isSubmitting || updateProject.isPending) return
    if (destination === 'opening') {
      navigate(`/projects/${project.id}/tree?start=opening`, { state: { startOpening: true } })
    } else {
      navigate(`/projects/${project.id}/outline`)
    }
  }, [destination, isDirty, isSubmitting, updateProject.isPending, navigate, project.id])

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

  function applyBibleSelection(edited: Record<string, unknown>) {
    for (const field of STORY_BIBLE_FIELD_KEYS) {
      if (!(field in edited)) {
        continue
      }
      setValue(BIBLE_FORM_KEYS[field], textValue(edited[field]), {
        shouldDirty: true,
        shouldValidate: true,
      })
    }
    setStoryFactsOpen(true)
    setPreview(null)
  }

  function adoptBibleSelection(edited: Record<string, unknown>) {
    if (!preview || isDirty || updateProject.isPending || auditBible.isPending) return
    const revision = projectRevision(preview.baseProject)
    if (!revision || revision !== projectRevision(project)) {
      setRegenerateError('项目已发生变化，取消后重新生成或同步，避免覆盖别处的修改。')
      return
    }
    const intent = {base: preview.baseProject, adoption:true}
    applyBibleSelection(edited)
    void handleSave(getValues(), false, intent)
  }

  function undoBibleAdoption() {
    if (!bibleUndo || isDirty || updateProject.isPending || auditBible.isPending) return
    if (!bibleUndo.afterVersion || bibleUndo.afterVersion !== projectRevision(project)) {
      setGenerationError('项目已有更新，不能直接覆盖；请重新核对故事事实。')
      return
    }
    const previous = bibleFromProject(bibleUndo.before)
    applyBibleSelection(previous)
    // 已有正文时撤回仍须经过正文冲突审核；空项目则精确恢复原 JSON。
    const intent: BibleSaveIntent = hasContent ? {base:project} : {base:project,rawRestore:bibleUndo.before.story_bible}
    void handleSave(getValues(), false, intent)
  }

  async function performSave(
    values: SetupFormValues,
    navigateAfter: AfterSave,
    meta?: StoryBibleMetaUpdate,
    intent?: BibleSaveIntent,
  ) {
    const payload: ProjectUpdate = buildUpdatePayload(intent?.base ?? formBase, values)
    if (intent && 'rawRestore' in intent) payload.story_bible = intent.rawRestore
    if (meta) {
      payload.story_bible_meta = meta
    }
    const updated = await updateProject.mutateAsync({
      projectId: project.id,
      payload,
      expectedRevision: projectRevision(intent?.base ?? formBase),
    })
    reset(toFormValues(updated))
      setFormBase(updated)
    setBibleUndo(intent?.adoption ? {before:intent.base,afterVersion:projectRevision(updated)} : null)
    if (intent?.adoption) setGenerationMessage('故事事实已采用并保存')
    else if (intent) setGenerationMessage('已恢复采用前的故事事实')
    setPreview(null)
    setConflict(null)
    if (navigateAfter) {
      setDestination(navigateAfter)
    }
  }

  async function handleSave(
    values: SetupFormValues,
    navigateAfter: AfterSave,
    intent?: BibleSaveIntent,
  ) {
    if (!validateStyle(values)) {
      return
    }
    const changedFields = changedBibleFields(intent?.base ?? formBase, values)
    if (!hasContent || Object.keys(changedFields).length === 0) {
      try {
        await performSave(values, navigateAfter, undefined, intent)
      } catch (error) {
        setSaveError(readableError(error, '保存失败，请稍后重试'))
      }
      return
    }

    try {
      const audit = await auditBible.mutateAsync({
        projectId: project.id,
        changedFields,
        oldStoryBible: bibleFromProject(intent?.base ?? formBase),
      })
      const conflictFields = (audit.fields ?? []).filter(
        (field) => field.verdict !== 'no_conflict',
      )
      if (conflictFields.length > 0) {
        setConflict({
          fields: conflictFields,
          values,
          navigateAfter,
          auditedAt: audit.audited_at ?? null,
          intent,
        })
        return
      }
      await performSave(values, navigateAfter, {
        planned_fields: [],
        retcon_fields: [],
        last_audited_at: audit.audited_at ?? null,
      }, intent)
    } catch (error) {
      // 审计依赖模型；模型不可用时允许直接保存，避免故事事实完全存不进去。
      const modelUnavailable =
        error instanceof ApiError &&
        (error.code.startsWith('LLM_') || error.status >= 500)
      if (modelUnavailable) {
        try {
          await performSave(values, navigateAfter, {
            planned_fields: [],
            retcon_fields: [],
            last_audited_at: null,
          }, intent)
          setSaveError(null)
          setGenerationMessage(
            '审计服务暂不可用，已直接保存；本次未完成冲突审计。',
          )
        } catch (saveFailure) {
          setSaveError(readableError(saveFailure, '保存失败，请稍后重试'))
        }
        return
      }
      setSaveError(readableError(error, '保存前审计失败，请稍后重试'))
    }
  }

  const saveOnly = handleSubmit((values) => handleSave(values, false))
  const saveAndGo = handleSubmit((values) => handleSave(values, 'outline'))
  const saveAndWrite = handleSubmit((values) => {
    if (!canStartOpening || !canPlan) return
    if (!isDirty) {
      setDestination('opening')
      return
    }
    return handleSave(values, 'opening')
  })

  async function handleConflictChoice(action: StoryBibleConflictAction) {
    if (!conflict) {
      return
    }
    setSaveError(null)
    try {
      if (action === 'edit_text') {
        const target = conflict.fields.find((field) => field.evidence_node_id)
        setConflict(null)
        navigate(
          target
            ? `/projects/${project.id}/manuscript?node=${target.evidence_node_id}`
            : `/projects/${project.id}/manuscript`,
        )
        return
      }
      if (action === 'text_wins') {
        const nextValues = { ...conflict.values }
        for (const field of conflict.fields) {
          if (field.suggested_value != null) {
            nextValues[BIBLE_FORM_KEYS[field.field]] = field.suggested_value
          }
        }
        await performSave(nextValues, conflict.navigateAfter, {
          planned_fields: [],
          retcon_fields: [],
          last_audited_at: conflict.auditedAt,
        }, conflict.intent)
        return
      }

      const fields = conflict.fields.map((field) => field.field)
      await performSave(conflict.values, conflict.navigateAfter, {
        planned_fields: action === 'plan' ? fields : [],
        retcon_fields: action === 'retcon' ? fields : [],
        last_audited_at: conflict.auditedAt,
      }, conflict.intent)
    } catch (error) {
      setSaveError(readableError(error, '保存失败，请稍后重试'))
    }
  }

  async function handleGenerateBible(settings?: GenerationSettings) {
    setGenerationError(null)
    setGenerationMessage(null)
    const values = getValues()
    if (!values.title.trim() || !values.inspiration.trim()) {
      setGenerationError('请先填写标题和灵感 / 一句话故事')
      return
    }
    if (!validateStyle(values)) {
      return
    }
    // 生成前的故事事实快照：弹窗里只读展示，用来和新内容对比。
    const oldBible = bibleFromValues(values)
    try {
      // 先保存当前标题/灵感/内容边界，再按这些值重新规划。
      const updated = await updateProject.mutateAsync({
        projectId: project.id,
        payload: buildUpdatePayload(formBase, values),
        expectedRevision: projectRevision(formBase),
      })
      reset(toFormValues(updated))
      setFormBase(updated)
      setBibleUndo(null)
      const pending=takeGenerationSettings()
      const roundSettings=settings===undefined?pending:settings
      const result = await generateBible.mutateAsync({
        projectId: project.id,
        settings: roundSettings,
      })
      setPreview({
        title: '生成故事事实',
        data: result.story_bible as Record<string, unknown>,
        oldData: oldBible,
        baseProject: updated,
        onApply: applyBibleSelection,
        onRegenerate: () => handleRegenerateBible(roundSettings),
      })
    } catch (error) {
      setGenerationError(readableError(error, '生成故事事实失败，请稍后重试'))
    }
  }

  async function handleSyncBible() {
    setGenerationError(null)
    setGenerationMessage(null)
    try {
      const result = await syncBible.mutateAsync(project.id)
      const additions = result.additions ?? {}
      if (result.no_changes || Object.keys(additions).length === 0) {
        setGenerationMessage('没有可补充的新事实')
        return
      }
      setPreview({
        title: '同步正文',
        data: additions as Record<string, unknown>,
        oldData: bibleFromValues(getValues()),
        baseProject: project,
        evidence: result.evidence as Record<string, string>,
        onApply: applyBibleSelection,
        onRegenerate: handleRegenerateSync,
      })
    } catch (error) {
      setGenerationError(readableError(error, '同步正文失败，请稍后重试'))
    }
  }

  /**
   * 预览弹窗里的「重新生成」：结果只替换弹窗内容，不碰表单。
   * 失败留在弹窗内提示，不退出，避免辛苦写的内容被一次网络抖动赶走。
   */
  async function handleRegenerateBible(settings: GenerationSettings | null) {
    setRegenerateError(null)
    try {
      // 重新生成前不再保存表单：用户可能已经在预览里改了值，
      // 这里只按已保存的故事事实重跑，避免弹窗内容与保存值互相打架。
      const result = await generateBible.mutateAsync({ projectId: project.id, settings })
      setPreview((current) =>
        current
          ? {
              ...current,
              data: result.story_bible as Record<string, unknown>,
              evidence: undefined,
            }
          : current,
      )
      setPreviewVersion((version) => version + 1)
    } catch (error) {
      setRegenerateError(
        readableError(error, '重新生成失败，请稍后重试'),
      )
    }
  }

  /** 同步正文的重新生成：重新提取一次，仍然只进预览。 */
  async function handleRegenerateSync() {
    setRegenerateError(null)
    try {
      const result = await syncBible.mutateAsync(project.id)
      const additions = result.additions ?? {}
      if (result.no_changes || Object.keys(additions).length === 0) {
        setRegenerateError('这次没有提出可补充的新事实；可以取消后手动修改。')
        return
      }
      setPreview((current) =>
        current
          ? {
              ...current,
              data: additions as Record<string, unknown>,
              evidence: result.evidence as Record<string, string>,
            }
          : current,
      )
      setPreviewVersion((version) => version + 1)
    } catch (error) {
      setRegenerateError(readableError(error, '重新生成失败，请稍后重试'))
    }
  }

  const generationDefaults =
    generationSettingsOverride ?? project.generation_settings ?? null

  return (
    <form
      className="mx-auto max-w-[1080px] space-y-4"
      onSubmit={saveAndGo}
      onKeyDown={(event) => {
        if (
          event.key === 'Enter' &&
          (event.target as HTMLElement).tagName === 'INPUT'
        ) {
          event.preventDefault()
        }
      }}
      noValidate
    >
      <PageHeader
        title="项目设置"
        className="sticky top-14 z-10 items-center bg-background/95 py-2 backdrop-blur md:top-24 max-sm:[&>div:last-child]:w-auto max-[24rem]:[&>div:last-child]:w-full"
        actions={
          <>
            <Button
              type="button"
              variant="outline"
              disabled={isSubmitting || generationBusy || updateProject.isPending}
              onClick={() => void saveOnly()}
            >
              {isSubmitting ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : (
                <Save aria-hidden="true" />
              )}
              保存
            </Button>
            <Button
              type="submit"
              variant={canStartOpening ? 'outline' : 'default'}
              disabled={isSubmitting || generationBusy || updateProject.isPending}
            >
              {isSubmitting ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : (
                <Save aria-hidden="true" />
              )}
              保存并进入大纲
            </Button>
          </>
        }
      />

      {saveError ? <Callout tone="danger">{saveError}</Callout> : null}
      {(staleForm && isDirty) || saveError ? <Button variant="outline" size="sm" disabled={isSubmitting || updateProject.isPending || latestProject.isFetching} onClick={() => void reloadSettings()}>重新加载最新设置（放弃本地修改）</Button> : null}
      {generationError ? <Callout tone="danger">{generationError}</Callout> : null}
      {generationMessage ? <Callout>{generationMessage}</Callout> : null}

      {/* 3.1：只在明确选了「带我走一遍」时出现；有正文后自动退场。 */}
      <StartGuide workType={workType} guidance={guidance} hasContent={hasContent} />

      <Card>
        <CardHeader>
          <CardTitle>故事</CardTitle>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="space-y-1.5">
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

          <div className="space-y-1.5">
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

          {canStartOpening ? (
            <Button
              type="button"
              className="w-full sm:w-auto"
              disabled={isSubmitting || generationBusy || updateProject.isPending || !canPlan}
              onClick={() => void saveAndWrite()}
            >
              <Sparkles aria-hidden="true" />
              {isDirty ? '保存并写开篇' : '直接写开篇'}
            </Button>
          ) : null}

          <details>
            <summary className="cursor-pointer py-1 text-sm font-medium">灵感花园</summary>
            <div className="mt-2">
              <InspirationGarden
                projectId={project.id}
                currentInspiration={inspiration}
                currentBible={currentBible}
                workType={workType}
                onUseAsInspiration={(text) =>
                  setValue('inspiration', text, { shouldDirty: true })
                }
                // 与「生成故事事实」走同一个写回函数：两套语义迟早会不一致。
                onApplyBible={applyBibleSelection}
              />
            </div>
          </details>

          <details>
            <summary className="cursor-pointer py-1 text-sm font-medium">
              <span>篇幅与引导</span>
              <span className="ml-2 text-xs font-normal text-muted-foreground">
                {[selectedWorkType?.label, GUIDANCES.find((item) => item.value === guidance)?.label].filter(Boolean).join(' · ')}
              </span>
            </summary>
            <div className="grid gap-4 rounded-lg border bg-muted/30 p-3.5 md:grid-cols-2 md:gap-8">
              <div className="space-y-2">
                <div className="flex items-baseline justify-between gap-2">
                  <p className="text-xs font-medium">这是多长的故事？</p>
                  <span className="text-[11px] text-muted-foreground">可跳过</span>
                </div>
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="作品类型">
                  {WORK_TYPES.map((meta) => (
                    <Button
                      key={meta.value}
                      type="button"
                      size="sm"
                      variant={workType === meta.value ? 'default' : 'outline'}
                      aria-pressed={workType === meta.value}
                      title={meta.hint}
                      onClick={() =>
                        setValue('workType', workType === meta.value ? '' : meta.value, {
                          shouldDirty: true,
                        })
                      }
                    >
                      {meta.label}
                    </Button>
                  ))}
                </div>
                {selectedWorkType ? (
                  <p className="text-[11px] leading-relaxed text-muted-foreground">
                    {selectedWorkType.hint}
                  </p>
                ) : null}
              </div>

              <div className="space-y-2">
                <div className="flex items-baseline justify-between gap-2">
                  <p className="text-xs font-medium">需要我提示下一步吗？</p>
                  <span className="text-[11px] text-muted-foreground">可跳过</span>
                </div>
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="创作经验">
                  {GUIDANCES.map((meta) => (
                    <Button
                      key={meta.value}
                      type="button"
                      size="sm"
                      variant={guidance === meta.value ? 'default' : 'outline'}
                      aria-pressed={guidance === meta.value}
                      title={meta.hint}
                      onClick={() =>
                        setValue(
                          'guidance',
                          guidance === meta.value ? '' : meta.value,
                          { shouldDirty: true },
                        )
                      }
                    >
                      {meta.label}
                    </Button>
                  ))}
                </div>
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  {GUIDANCES.find((meta) => meta.value === guidance)?.hint ??
                    '不选就不提示。改完记得保存。'}
                </p>
              </div>
            </div>
          </details>

          <div className="rounded-lg border bg-muted/30 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <p className="text-sm font-medium">故事事实</p>
                <HelpButton section="setup" block="story-facts" label="故事事实" />
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setStoryFactsOpen((open) => !open)}
                >
                  {storyFactsOpen ? '收起' : '展开编辑'}
                </Button>
                {bibleUndo ? <Button type="button" variant="ghost" size="sm" disabled={isDirty || updateProject.isPending || auditBible.isPending} onClick={undoBibleAdoption}>撤销上次故事事实采用</Button> : null}
                {!hasContent ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={generationBusy || updateProject.isPending || !treeReady || !canPlan}
                    onClick={() => setBibleDialogOpen(true)}
                  >
                    补充要求
                  </Button>
                ) : null}
                {hasContent ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={syncBible.isPending || updateProject.isPending || !treeReady}
                    onClick={() => void handleSyncBible()}
                  >
                    {syncBible.isPending ? (
                      <Loader2 className="animate-spin" aria-hidden="true" />
                    ) : (
                      <RefreshCw aria-hidden="true" />
                    )}
                    {syncBible.isPending ? '同步中…' : '同步正文'}
                  </Button>
                ) : (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={
                      generateBible.isPending ||
                      updateProject.isPending ||
                      !treeReady ||
                      !canPlan
                    }
                    title={!canPlan ? '请先填写标题和灵感' : undefined}
                    onClick={() => void handleGenerateBible()}
                  >
                    {generateBible.isPending ? (
                      <Loader2 className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Sparkles aria-hidden="true" />
                    )}
                    {generateBible.isPending ? '生成中…' : '生成故事事实'}
                  </Button>
                )}
              </div>
            </div>

            {hasContent ? (
              <p className="mt-2 text-xs text-muted-foreground">
                从当前路径的 {contentNodes.length} 章（{contentChars} 字）补充新事实，先预览再采用。
              </p>
            ) : null}
            {storyFactsOpen ? (
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <div className="space-y-1.5 md:col-span-2">
                  <Label htmlFor="setup-theme">主题（可选）</Label>
                  <Input id="setup-theme" {...register('theme')} />
                </div>
                <div className="space-y-1.5 md:col-span-2">
                  <Label htmlFor="setup-bible-logline">故事梗概</Label>
                  <Input id="setup-bible-logline" {...register('bibleLogline')} />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="setup-bible-characters">人物</Label>
                  <Textarea
                    id="setup-bible-characters"
                    className="min-h-24"
                    {...register('bibleCharacters')}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="setup-bible-world">世界</Label>
                  <Textarea
                    id="setup-bible-world"
                    className="min-h-24"
                    {...register('bibleWorld')}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="setup-bible-tone">情绪基调（≤30 字）</Label>
                  <Textarea
                    id="setup-bible-tone"
                    className="min-h-20"
                    {...register('bibleTone')}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="setup-bible-rules">世界规则</Label>
                  <Textarea
                    id="setup-bible-rules"
                    className="min-h-20"
                    {...register('bibleRules')}
                  />
                </div>
                <div className="space-y-1.5 md:col-span-2">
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
                {currentBible.logline || '可直接写作，稍后从正文补充。'}
              </p>
            )}
          </div>
        </CardContent>
      </Card>

      <StyleProfileCard
        project={project}
        lastChapter={contentNodes.at(-1)?.content}
        options={styleOptionsQuery.data}
        optionsError={
          styleOptionsQuery.isError
            ? '文风选项接口未就绪。请重启本地服务（8000）后再点“重试”。'
            : null
        }
        onOptionsRetry={() => void styleOptionsQuery.refetch()}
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

      {preview ? (
        <GenerationPreviewDialog
          // 每次新结果换一个 key：重新生成后编辑值与勾选回到默认，不会残留上一批。
          key={`preview-${previewVersion}`}
          open={true}
          onOpenChange={(open) => {
            if (!open) {
              setPreview(null)
              setRegenerateError(null)
            }
          }}
          title={preview.title}
          data={preview.data}
          oldData={preview.oldData}
          evidence={preview.evidence}
          onApply={preview.onApply}
          onAdopt={!isDirty ? adoptBibleSelection : undefined}
          onRegenerate={preview.onRegenerate}
          isRegenerating={generateBible.isPending || syncBible.isPending}
          regenerateError={regenerateError}
        />
      ) : null}

      <StoryBibleConflictDialog
        open={Boolean(conflict)}
        onOpenChange={(open) => {
          if (!open) {
            setConflict(null)
          }
        }}
        fields={conflict?.fields ?? []}
        pending={updateProject.isPending || auditBible.isPending}
        onChoose={(action) => void handleConflictChoice(action)}
      />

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
          compact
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
