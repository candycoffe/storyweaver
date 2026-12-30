import { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/api/http'
import { useUnsavedNavigationGuard } from '@/lib/unsaved-navigation'
import {
  Clapperboard,
  GripVertical,
  Loader2,
  Lock,
  Merge,
  Plus,
  RefreshCw,
  Scissors,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { useParams } from 'react-router-dom'

import { useProject } from '@/api/projects'
import { useBulkCreateSettingItems, useSettingCandidates, useSettingItems } from '@/api/settings'
import {
  shotsQueryKey,
  useAddBinding,
  useAssemblePrompt,
  useCreateShot,
  useDeleteShot,
  useLockAllShots,
  useLockShot,
  useMergeShots,
  usePlanJob,
  usePlanJobs,
  usePlanShots,
  usePlanPreviewAction,
  useCancelPlan,
  useRemoveBinding,
  useReorderShots,
  useRewriteNarration,
  useApplyNarration,
  useShots,
  useShotChecks,
  useShotActivePath,
  useSplitShot,
  useUnlockShot,
  useUpdateShot,
} from '@/api/shots'
import type { Shot, ShotList } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { PromptBindingsPanel } from '@/components/shots/prompt-bindings-panel'
import { PromptBlocksPanel } from '@/components/shots/prompt-blocks-panel'
import { ShotChecksPanel } from '@/components/shots/shot-checks-panel'
import { ShotLockBar } from '@/components/shots/shot-lock-bar'
import { ShotPlanProgress } from '@/components/shots/shot-plan-progress'
import { ShotSlotSelect, useShotSlots, slotAccepts } from '@/components/shots/shot-slot-select'
import {
  VisualStyleDialog,
  hasVisualStyle,
} from '@/components/shots/visual-style-dialog'
import { Badge } from '@/components/ui/badge'
import { PageHeader } from '@/components/ui/page-header'
import { Button } from '@/components/ui/button'
import { Callout, EmptyState } from '@/components/ui/callout'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'

const SHOT_MODES = [
  { value: 'prompt', label: '模式 2 · 提示词' },
  { value: 'handoff', label: '模式 3 · 交接文档' },
  { value: 'api', label: '模式 1 · API（V1 占位）' },
] as const

interface ShotDraft {
  narration: string
  visualDescription: string
  shotType: string
  angle: string
  composition: string
  cameraMotion: string
  focalLength: string
  lighting: string
  mood: string
  beat: string
  sceneNo: string
  startState: string
  endState: string
  characterIds: string[]
  sceneId: string
  positivePrompt: string
  negativePrompt: string
  mode: 'prompt' | 'handoff' | 'api'
  continuityNote: string
}

function toDraft(shot: Shot): ShotDraft {
  return {
    narration: shot.narration ?? '',
    visualDescription: shot.visual_description ?? '',
    shotType: shot.shot_type ?? '',
    angle: shot.angle ?? '',
    composition: shot.composition ?? '',
    cameraMotion: shot.camera_motion ?? '',
    focalLength: shot.focal_length ?? '',
    lighting: shot.lighting ?? '',
    mood: shot.mood ?? '',
    beat: shot.beat ?? '',
    sceneNo: shot.scene_no == null ? '' : String(shot.scene_no),
    startState: shot.start_state ?? '',
    endState: shot.end_state ?? '',
    characterIds: [...shot.character_ids],
    sceneId: shot.scene_id ?? '',
    positivePrompt: shot.positive_prompt ?? '',
    negativePrompt: shot.negative_prompt ?? '',
    mode: shot.mode,
    continuityNote: shot.continuity_note ?? '',
  }
}

/** 分镜页：镜头表 + 排序 + 详情（设计说明 2.4）。 */
export function ShotsPage() {
  const { projectId = '' } = useParams()
  const projectQuery = useProject(projectId)
  const queryClient = useQueryClient()
  const project = projectQuery.data
  // Bind the visible editor to a freshly observed actual path, not mutable
  // project.active_node_id. Keep it until the author explicitly refreshes;
  // an external selection must not reinterpret clicks or discard a draft.
  const pathQuery = useShotActivePath(projectId)
  const [boundPath,setBoundPath] = useState<{projectId:string;leaf:string}|null>(null)
  const pathKey = boundPath?.projectId === projectId ? boundPath.leaf : null
  const observedLeaf = pathQuery.data ? pathQuery.data.active_path.at(-1) ?? '' : null
  useEffect(() => {
    if (pathKey === null && observedLeaf !== null && pathQuery.isFetchedAfterMount && pathQuery.isSuccess && !pathQuery.isFetching) {
      setBoundPath({projectId,leaf:observedLeaf})
    }
  }, [projectId,pathKey,observedLeaf,pathQuery.isFetchedAfterMount,pathQuery.isSuccess,pathQuery.isFetching])
  const shotsQuery = useShots(projectId, pathKey)
  const settingsQuery = useSettingItems(projectId)
  const settingCandidates = useSettingCandidates(projectId, true, true)
  const bulkCreateSettings = useBulkCreateSettingItems(projectId)
  const [autoSettings, setAutoSettings] = useState(false)
  const createShot = useCreateShot(projectId)
  const updateShot = useUpdateShot(projectId)
  const deleteShot = useDeleteShot(projectId, pathKey)
  const planShots = usePlanShots(projectId, pathKey)
  const [activeJob, setActiveJob] = useState<{id:string;pathKey:string|null} | null>(null)
  const activeJobId = activeJob?.pathKey === pathKey ? activeJob?.id ?? null : null
  const jobs = usePlanJobs(projectId, pathKey)
  const recoveredJobId = (jobs.data?.find(job => job.status === 'pending' || job.status === 'running' || job.preview_state === 'ready' || job.preview_state === 'incomplete') ?? jobs.data?.find(job=>job.preview_state==='applied'))?.id ?? null
  const [dismissedJobId, setDismissedJobId] = useState<string | null>(null)
  const planJobId = activeJobId ?? (recoveredJobId !== dismissedJobId ? recoveredJobId : null)
  const planJob = usePlanJob(projectId, planJobId)
  useEffect(() => {
    if (!activeJobId && recoveredJobId && recoveredJobId !== dismissedJobId) setActiveJob({id:recoveredJobId,pathKey})
  }, [activeJobId,recoveredJobId,dismissedJobId,pathKey])
  const cancelPlan = useCancelPlan(projectId)
  const previewAction = usePlanPreviewAction(projectId, pathKey)
  const previewState = planJob.data?.preview_state
  const needsPreviewDecision = previewState === 'ready' || previewState === 'incomplete'
  const reorderShots = useReorderShots(projectId, pathKey)
  const rewriteNarration = useRewriteNarration(projectId)
  const applyNarration = useApplyNarration(projectId)
  const [narrationPreview,setNarrationPreview]=useState<{shotId:string;before:string|null;text:string;revision:string}|null>(null)
  const [narrationUndo,setNarrationUndo]=useState<{shotId:string;before:string|null;revision:string}|null>(null)
  const assemblePrompt = useAssemblePrompt(projectId)
  const splitShot = useSplitShot(projectId)
  const mergeShots = useMergeShots(projectId)
  const lockShot = useLockShot(projectId)
  const unlockShot = useUnlockShot(projectId)
  const lockAllShots = useLockAllShots(projectId, pathKey)
  const addBinding = useAddBinding(projectId)
  const removeBinding = useRemoveBinding(projectId)
  const shotSlots = useShotSlots()
  // 没镜头时没必要打检查接口：E01 必然报「没有生成任何镜头」，纯噪音。
  const checksQuery = useShotChecks(projectId, pathKey, (shotsQuery.data?.total ?? 0) > 0)

  const shots = shotsQuery.data?.items ?? []
  const settings = settingsQuery.data?.items ?? []
  const characters = settings.filter((item) => item.type === 'character')
  const scenes = settings.filter((item) => item.type === 'scene')
  const characterName = useMemo(
    () => new Map(characters.map((item) => [item.id, item.name])),
    [characters],
  )
  const sceneName = useMemo(
    () => new Map(scenes.map((item) => [item.id, item.name])),
    [scenes],
  )

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const selected = shots.find((shot) => shot.id === selectedId) ?? shots[0] ?? null
  const [draft, setDraft] = useState<ShotDraft | null>(null)
  const [baseline, setBaseline] = useState<{ id: string; revision?: string; draft: ShotDraft } | null>(null)
  const draftDirty = Boolean(baseline && draft && JSON.stringify(draft) !== JSON.stringify(baseline.draft))
  const shotBusy = updateShot.isPending || createShot.isPending || deleteShot.isPending ||
    reorderShots.isPending || assemblePrompt.isPending || splitShot.isPending || mergeShots.isPending ||
    lockShot.isPending || unlockShot.isPending || lockAllShots.isPending || addBinding.isPending ||
    removeBinding.isPending || applyNarration.isPending || previewAction.isPending
  useUnsavedNavigationGuard(draftDirty, shotBusy, '分镜')
  const [mergeSelection, setMergeSelection] = useState<string[]>([])
  const [draggingId, setDraggingId] = useState<string | null>(null)
  const [generateMode, setGenerateMode] = useState<'prompt' | 'handoff'>('handoff')
  const [generateChoiceOpen, setGenerateChoiceOpen] = useState(false)
  const [visualOpen, setVisualOpen] = useState(false)
  const [bindingPickerOpen, setBindingPickerOpen] = useState(false)
  const hasVisual = hasVisualStyle(project)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const pathConflict = (pathKey !== null && observedLeaf !== null && pathKey !== observedLeaf) ||
    [shotsQuery.error, checksQuery.error, jobs.error].some(e => e instanceof ApiError && e.code === 'PLAN_PATH_CHANGED') ||
    Boolean(error && /活动路径已变化|所选镜头不属于当前路径/.test(error))

  async function refreshPath() {
    if (shotBusy || draftDirty) {
      setError('本地修改仍保留；请先保存或复制并放弃修改，再刷新并核对当前路径。')
      return
    }
    const result = await pathQuery.refetch()
    if (!result.data || result.isError) {
      setError('无法刷新活动路径，旧页面和草稿均保留。')
      return
    }
    setBoundPath({projectId, leaf:result.data.active_path.at(-1) ?? ''})
    setActiveJob(null)
    setDismissedJobId(null)
    setSelectedId(null)
    setMergeSelection([])
    setDraggingId(null)
    setNarrationPreview(null)
    setNarrationUndo(null)
    setGenerateChoiceOpen(false)
    setDraft(null)
    setBaseline(null)
    setError(null)
    setMessage(null)
    if (result.data.active_path.at(-1) === (pathKey || undefined)) {
      void shotsQuery.refetch()
      void jobs.refetch()
      void checksQuery.refetch()
    }
  }

  function adoptDraft(shot: Shot) {
    const next = toDraft(shot)
    setBaseline({ id: shot.id, draft: next, revision: shot.revision })
    setDraft(next)
    queryClient.setQueryData<ShotList>(shotsQueryKey(projectId, pathKey), (old) =>
      old ? { ...old, items: old.items.map((item) => item.id === shot.id ? shot : item) } : old)
  }

  useEffect(() => {
    if (draftDirty || shotBusy) return
    if (!selected) {
      setBaseline(null)
      setDraft(null)
      return
    }
    if (baseline?.id === selected.id && baseline.revision === selected.revision) return
    setBaseline({ id: selected.id, draft: toDraft(selected), revision: selected.revision })
    setDraft(toDraft(selected))
  }, [selected, baseline, draftDirty, shotBusy])

  function requireCleanShot() {
    if (shotBusy) { setError('镜头操作尚未完成，请等待。'); return false }
    if (draftDirty) { setError('当前镜头有未保存修改，请先保存或放弃。'); return false }
    if (pathConflict) { setError('活动路径已变化，当前操作未执行；请刷新并核对当前路径。'); return false }
    return true
  }

  function focusShot(id: string) {
    if (id === selected?.id) return
    if (!requireCleanShot()) return
    setSelectedId(id)
  }

  // 拆镜任务完成/中断时刷新镜头表：后台任务改了库，前端不知道。
  const jobStatus = planJob.data?.status
  const shotsRefetch = shotsQuery.refetch
  useEffect(() => {
    if (
      jobStatus === 'succeeded' ||
      jobStatus === 'partial' ||
      jobStatus === 'failed'
    ) {
      void shotsRefetch()
    }
  }, [jobStatus, shotsRefetch])

  function updateDraft<K extends keyof ShotDraft>(key: K, value: ShotDraft[K]) {
    setDraft((current) => (current ? { ...current, [key]: value } : current))
  }

  async function handleCreate() {
    if (!requireCleanShot()) return
    setError(null)
    try {
      const shot = await createShot.mutateAsync({ narration: '新镜头', mode: 'prompt' })
      setSelectedId(shot.id)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '新增镜头失败')
    }
  }

  async function runGenerate(replaceExisting: boolean) {
    if (pathConflict) {setError('活动路径已变化，当前操作未执行；请刷新并核对当前路径。');return}
    setGenerateChoiceOpen(false)
    setError(null)
    setMessage(null)
    try {
      // 12.15：拆镜改后台任务。3 节点/批约 45s，长路径同步接口必然超时，
      // 所以这里只创建任务，进度靠轮询。
      let autoCreated = 0
      if (autoSettings) {
        const current = await settingCandidates.refetch()
        if (current.isError) throw new Error('无法自动读取视觉设定，可取消自动补全后重新生成。')
        const candidates = (current.data?.items ?? []).flatMap(item =>
          item.default_checked && !item.existing && !item.type_conflict && !item.conflicts?.length && item.suggested_type
            ? [{ name: item.name, type: item.suggested_type }] : [],
        ).slice(0, 100)
        if (candidates.length) autoCreated = (await bulkCreateSettings.mutateAsync(candidates)).created.length
      }
      const job = await planShots.mutateAsync({
        mode: generateMode,
        replace_existing: replaceExisting,
        preview: true,
      })
      setActiveJob({id:job.id,pathKey})
      setMessage(
        (autoCreated ? `已补全 ${autoCreated} 张视觉设定卡，` : '') + (replaceExisting
          ? '已开始拆镜；生成后预览，由你决定是否替换当前路径未锁定的旧镜头'
          : '已开始拆镜；生成后预览，由你决定是否追加'),
      )
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '创建拆镜任务失败')
    }
  }

  function handleGenerate() {
    if (pathConflict) {setError('活动路径已变化，当前操作未执行；请刷新并核对当前路径。');return}
    if (needsPreviewDecision || planJob.data?.status === 'running' || planJob.data?.status === 'pending' || planShots.isPending) return
    if (draftDirty) {
      setError('请先保存当前镜头的手工修改，再重新拆镜。')
      return
    }
    if (shots.length === 0) {
      void runGenerate(true)
      return
    }
    setGenerateChoiceOpen(true)
  }

  async function decidePlan(action:'apply'|'discard'|'undo') {
    if (!planJobId || previewAction.isPending) return
    if (action !== 'discard' && draftDirty) {setError('先保存当前镜头的手工修改；不会覆盖草稿。');return}
    if (action !== 'discard' && pathConflict) {setError('活动路径已变化，当前操作未执行；请刷新并核对当前路径。');return}
    setError(null)
    try {
      await previewAction.mutateAsync({jobId:planJobId,action})
      setMessage(action==='apply'?'已采用并保存整组分镜，可撤销本次采用':action==='undo'?'已恢复采用前的镜头':'已丢弃未采用的分镜预览')
      if (action!=='apply'){setDismissedJobId(planJobId);setActiveJob(null)}
    } catch(caught) {setError(caught instanceof Error?caught.message:'分镜操作失败，原有正式镜头保留')}
  }

  async function handleSave() {
    if (!selected || !draft || !baseline || shotBusy) return
    if (selected.id !== baseline.id) { setError('当前镜头已变化，本地修改仍保留，请先复制核对或放弃。'); return }
    if (!slotAccepts('beat', draft.beat, shotSlots)) { setError('节拍不在受控词表内，请重新选择。'); return }
    setError(null)
    setMessage(null)
    try {
      const shot = await updateShot.mutateAsync({
        shotId: selected.id,
        expectedRevision: baseline.revision,
        payload: {
          narration: draft.narration.trim() || null,
          visual_description: draft.visualDescription.trim() || null,
          shot_type: draft.shotType.trim() || null,
          angle: draft.angle.trim() || null,
          composition: draft.composition.trim() || null,
          lighting: draft.lighting.trim() || null,
          mood: draft.mood.trim() || null,
          character_ids: draft.characterIds,
          scene_id: draft.sceneId || null,
          positive_prompt: draft.positivePrompt.trim() || null,
          negative_prompt: draft.negativePrompt.trim() || null,
          mode: draft.mode,
          continuity_note: draft.continuityNote.trim() || null,
          camera_motion: draft.cameraMotion || null,
          focal_length: draft.focalLength || null,
          beat: draft.beat || null,
          // 集数留空表示未定；填了必须是整数，否则后端会回 422。
          scene_no: draft.sceneNo.trim() === '' ? null : Number(draft.sceneNo),
          start_state: draft.startState.trim() || null,
          end_state: draft.endState.trim() || null,
        },
      })
      adoptDraft(shot)
      setMessage('已保存')
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === 'SHOT_STALE') {
        setError('该镜头已被其他操作更新。本地修改已保留，请复制需保留的文字，再放弃本地修改并核对最新镜头。')
        void shotsQuery.refetch()
      } else setError(caught instanceof Error ? caught.message : '保存镜头失败')
    }
  }

  async function handleRewriteNarration() {
    if (!selected) return
    if (draftDirty) {
      setError('请先保存当前手工修改，再改写本镜旁白。')
      return
    }
    setError(null)
    try {
      const shot = await rewriteNarration.mutateAsync({ shotId: selected.id, preview:true })
      const revision=(shot as Shot & {narration_revision?:string|null}).narration_revision
      if (!revision) throw new Error('缺少预览版本，未采用')
      setNarrationPreview({shotId:selected.id,before:selected.narration,text:shot.narration??'',revision})
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '旁白改写失败')
    }
  }

  async function adoptNarration(undo=false) {
    const proposal=undo?narrationUndo:narrationPreview
    if (!proposal || proposal.shotId!==selected?.id || draftDirty || applyNarration.isPending) return
    setError(null)
    try {
      const shot=await applyNarration.mutateAsync({shotId:proposal.shotId,revision:proposal.revision,narration:undo?proposal.before:narrationPreview!.text})
      const revision=(shot as Shot & {narration_revision?:string|null}).narration_revision
      adoptDraft(shot);setNarrationPreview(null)
      setNarrationUndo(!undo&&revision?{shotId:proposal.shotId,before:proposal.before,revision}:null)
      setMessage(undo?'已撤销旁白采用':'旁白已采用并保存，可以撤销')
    } catch(caught) {setError(caught instanceof Error?caught.message:'采用失败，原旁白保留')}
  }

  async function handleAssemble(block: string) {
    if (!selected) return
    if (draftDirty) {
      setError('请先保存当前手工修改，再装配本镜提示词。')
      return
    }
    setError(null)
    try {
      const shot = await assemblePrompt.mutateAsync({
        shotId: selected.id,
        block: block || undefined,
      })
      adoptDraft(shot)
      setMessage(block ? `已重生成「${block}」块` : '已装配 8 块')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '装配失败')
    }
  }

  async function handleSplit() {
    if (!selected || !requireCleanShot()) return
    setError(null)
    try {
      const result = await splitShot.mutateAsync({ shotId: selected.id })
      setSelectedId(result.shots[1]?.id ?? selected.id)
      setMessage('已拆分为两个镜头')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '拆分失败')
    }
  }

  async function handleMerge() {
    if (mergeSelection.length !== 2 || !requireCleanShot()) return
    setError(null)
    try {
      const shot = await mergeShots.mutateAsync(mergeSelection)
      setSelectedId(shot.id)
      setMergeSelection([])
      setMessage('已合并两个镜头')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '合并失败')
    }
  }

  async function handleDelete() {
    if (!selected || !requireCleanShot()) return
    if (!window.confirm(`删除镜头 ${selected.order_index}？`)) return
    setError(null)
    try {
      await deleteShot.mutateAsync(selected.id)
      setSelectedId(null)
      setDraft(null)
      setBaseline(null)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '删除失败')
    }
  }

  async function handleLock() {
    if (!selected || !requireCleanShot()) return
    setError(null)
    try {
      const shot = await lockShot.mutateAsync(selected.id)
      adoptDraft(shot)
      setMessage(`镜头 ${shot.order_index} 已锁定`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '锁定失败')
    }
  }

  async function handleUnlock() {
    if (!selected || !requireCleanShot()) return
    // 解锁是有代价的操作：这一镜可能已经出过图，解锁后重生成会覆盖它。
    const ok = window.confirm(
      `解锁镜头 ${selected.order_index}？解锁后重生成与装配会覆盖你看过的内容。`,
    )
    if (!ok) return
    setError(null)
    try {
      const shot = await unlockShot.mutateAsync(selected.id)
      adoptDraft(shot)
      setMessage(`镜头 ${shot.order_index} 已解锁`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '解锁失败')
    }
  }

  async function handleLockAll() {
    if (!requireCleanShot()) return
    setError(null)
    try {
      const result = await lockAllShots.mutateAsync()
      // 跳过数是关键信息：带阻断错误的镜头故意不锁，别让人以为全锁上了。
      const skipped =
        result.skipped.length > 0
          ? `，跳过 ${result.skipped.length} 镜（缺旁白或门禁未过）`
          : ''
      setMessage(`已锁定 ${result.locked} 镜${skipped}`)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '批量锁定失败')
    }
  }

  /** 加参考图：先选卡，再从该卡的参考图里挑一张。 */
  async function handleAddBinding(settingItemId: string, image: string) {
    if (!selected || !requireCleanShot()) return
    setError(null)
    try {
      const shot = await addBinding.mutateAsync({
        shotId: selected.id,
        settingItemId,
        image,
      })
      adoptDraft(shot)
      setMessage('已加入参考图')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '加入参考图失败')
    }
  }

  async function handleRemoveBinding(index: number) {
    if (!selected || !requireCleanShot()) return
    setError(null)
    try {
      const shot = await removeBinding.mutateAsync({
        shotId: selected.id,
        index,
      })
      adoptDraft(shot)
      setMessage('已移除参考图')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '移除参考图失败')
    }
  }

  function handleDrop(targetId: string) {
    if (!draggingId || draggingId === targetId || !requireCleanShot()) return
    const ids = shots.map((shot) => shot.id)
    const from = ids.indexOf(draggingId)
    const to = ids.indexOf(targetId)
    if (from < 0 || to < 0) return
    ids.splice(to, 0, ids.splice(from, 1)[0])
    setDraggingId(null)
    reorderShots.mutate(ids, {
      onError: (caught) =>
        setError(caught instanceof Error ? caught.message : '排序失败'),
    })
  }

  function toggleMergeSelection(shotId: string) {
    setMergeSelection((current) =>
      current.includes(shotId)
        ? current.filter((id) => id !== shotId)
        : [...current, shotId].slice(-2),
    )
  }

  if (projectQuery.isError && !project) {
    return <div className="flex items-center gap-2 text-sm text-muted-foreground">
      当前作品路径加载失败
      <Button variant="outline" size="sm" onClick={() => void projectQuery.refetch()}>重试</Button>
    </div>
  }
  if (pathQuery.isError && pathKey === null) {
    return <div className="flex items-center gap-2 text-sm text-muted-foreground">
      当前路径加载失败
      <Button variant="outline" size="sm" onClick={() => void pathQuery.refetch()}>重试</Button>
    </div>
  }
  if (shotsQuery.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        正在加载分镜…
      </div>
    )
  }

  if (shotsQuery.isError && !shotsQuery.data) {
    return (
      <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">{pathConflict?'活动路径已变化，未加载其他分支镜头。':'分镜加载失败'}</p>
        <Button variant="outline" size="sm" onClick={() => void (pathConflict?refreshPath():shotsQuery.refetch())}>
          <RefreshCw aria-hidden="true" />
          {pathConflict?'刷新并核对当前路径':'重试'}
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {pathConflict?<Callout tone="warning">
        活动路径已变化；当前页面与本地修改仍保留，不会自动切换或覆盖其他分支。
        {draftDirty?' 请先保存当前镜头，或复制并放弃本地修改，再刷新。':''}
        <Button className="ml-2" size="sm" variant="outline" disabled={draftDirty||shotBusy||pathQuery.isFetching}
          onClick={()=>void refreshPath()}>刷新并核对当前路径</Button>
      </Callout>:null}
      <PageHeader
        title="分镜"
        actions={
          <>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setVisualOpen(true)}
            >
              画风
              <Badge variant={hasVisual ? 'secondary' : 'outline'}>
                {hasVisual ? '已设置' : '未设置'}
              </Badge>
            </Button>
            <HelpButton section="shots" block="visual-style" label="画风" />
            <select
              aria-label="生成模式"
              className="h-8 max-sm:flex-1 rounded-md border border-input bg-card px-2.5 text-[13px] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/40"
              value={generateMode}
              onChange={(event) =>
                setGenerateMode(event.target.value as 'prompt' | 'handoff')
              }
            >
              <option value="handoff">模式 3 · 交接文档</option>
              <option value="prompt">模式 2 · 提示词</option>
            </select>
            <Button
              size="sm"
              disabled={needsPreviewDecision || jobs.isFetching || planShots.isPending || bulkCreateSettings.isPending || settingCandidates.isFetching || planJob.data?.status === 'running' || planJob.data?.status === 'pending'}
              onClick={() => void handleGenerate()}
            >
              {planShots.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <Sparkles aria-hidden="true" />
              )}
              {planShots.isPending ? '创建任务中…' : '生成'}
            </Button>
            <HelpButton
              section="shots"
              block="generate"
              label="从当前路径生成分镜"
            />
            <Button size="sm" variant="outline" onClick={() => void handleCreate()}>
              <Plus aria-hidden="true" />
              新增镜头
            </Button>
          </>
        }
      />

      <label className="flex items-center gap-2 text-xs text-muted-foreground">
        <input type="checkbox" checked={autoSettings} onChange={(event) => setAutoSettings(event.target.checked)} />
        生成前自动建空白角色、场景和道具卡（明确选择后立即建卡，不覆盖已有设定）
      </label>

      {!hasVisual ? (
        <Callout
          tone="warning"
          action={
            <Button size="sm" variant="outline" onClick={() => setVisualOpen(true)}>
              去设置
            </Button>
          }
        >
          还没设置画风，提示词会缺少统一视觉语言。
        </Callout>
      ) : null}

      <ShotPlanProgress
        job={planJob.data}
        pending={planShots.isPending}
        cancelling={cancelPlan.isPending}
        dismissible={!needsPreviewDecision}
        onCancel={() => {
          if (planJobId) {
            cancelPlan.mutate(planJobId)
          }
        }}
        onDismiss={() => {setDismissedJobId(planJobId); setActiveJob(null)}}
      />

      {needsPreviewDecision ? <Card className="space-y-3 p-3">
        <CardTitle className="text-base">{previewState==='ready'?'新分镜预览（尚未写入正式镜头）':'未完成的分镜预览（旧镜头保留）'}</CardTitle>
        <p className="text-xs text-muted-foreground">{planJob.data?.preview_shots?.length??0} 镜 · {planJob.data?.replace_existing?'采用后替换当前路径未锁定镜头':'采用后追加至当前路径'}。保留锁定镜头及其他分支专属镜头；共用节点和未绑定手工镜头影响各分支。正文、设定或正式镜头变化则要求重新生成。</p>
        <div className="max-h-80 overflow-y-auto space-y-2">{(planJob.data?.preview_shots??[]).map((shot,index)=><details key={index} className="border rounded-md p-2 text-sm">
          <summary className="cursor-pointer line-clamp-2">第 {index+1} 镜 · {String(shot.visual_description??shot.narration??'（空）')}</summary>
          <p className="whitespace-pre-wrap"><strong>旁白：</strong>{String(shot.narration??'')}</p>
          <p className="whitespace-pre-wrap"><strong>画面：</strong>{String(shot.visual_description??'')}</p>
          <p className="whitespace-pre-wrap text-xs"><strong>正向提示词：</strong>{String(shot.positive_prompt??'')}</p>
          <p className="whitespace-pre-wrap text-xs"><strong>负向提示词：</strong>{String(shot.negative_prompt??'')}</p>
        </details>)}</div>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" disabled={previewAction.isPending} onClick={()=>void decidePlan('discard')}>丢弃分镜预览</Button>
          {previewState==='ready'?<Button disabled={previewAction.isPending || draftDirty} onClick={()=>void decidePlan('apply')}>采用并保存分镜</Button>:null}
        </div>
      </Card>:null}
      {previewState==='applied'?<Button variant="outline" size="sm" disabled={previewAction.isPending || draftDirty} onClick={()=>void decidePlan('undo')}>撤销本次分镜采用</Button>:null}
      {error ? <Callout tone="danger">{error}</Callout> : null}
      {message ? <Callout>{message}</Callout> : null}

      {shots.length === 0 ? (
        <EmptyState
          icon={Clapperboard}
          title="还没有镜头"
          description="按当前路径拆分镜头，或手动新增。"
        >
          <Button size="sm" disabled={needsPreviewDecision || planShots.isPending || planJob.data?.status==='running' || planJob.data?.status==='pending'} onClick={() => void handleGenerate()}>
            <Sparkles aria-hidden="true" />
            从当前路径生成
          </Button>
        </EmptyState>
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_420px]">
          <Card className="min-w-0">
            <CardHeader>
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="text-base">镜头表</CardTitle>
                <Badge variant="outline">当前路径（含共用镜头）</Badge>
                <Badge variant="secondary">{shots.length} 镜</Badge>
                <Badge variant="outline">
                  已锁 {shots.filter((shot) => shot.approved_at).length}
                </Badge>
                <div className="ml-auto flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={lockAllShots.isPending}
                    onClick={() => void handleLockAll()}
                  >
                    {lockAllShots.isPending ? (
                      <Loader2 className="animate-spin" aria-hidden="true" />
                    ) : (
                      <Lock aria-hidden="true" />
                    )}
                    锁定全部
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={mergeSelection.length !== 2 || mergeShots.isPending}
                    onClick={() => void handleMerge()}
                  >
                    <Merge aria-hidden="true" />
                    合并选中
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent className="p-0">
              <div className="w-full overflow-x-auto">
              <table className="w-full min-w-[620px] text-sm">
                <thead className="border-y bg-muted/40 text-left text-[11px] font-medium tracking-wide text-muted-foreground">
                  <tr>
                    <th className="w-8 px-2 py-2" />
                    <th className="w-8 px-2 py-2">#</th>
                    <th className="px-2 py-2">旁白摘要</th>
                    <th className="px-2 py-2">角色</th>
                    <th className="px-2 py-2">场景</th>
                    <th className="px-2 py-2">模式</th>
                    <th className="w-8 px-2 py-2">锁</th>
                    <th className="w-8 px-2 py-2">合</th>
                  </tr>
                </thead>
                <tbody>
                  {shots.map((shot) => (
                    <tr
                      key={shot.id}
                      draggable
                      onDragStart={() => setDraggingId(shot.id)}
                      onDragOver={(event) => event.preventDefault()}
                      onDrop={() => handleDrop(shot.id)}
                      onClick={() => focusShot(shot.id)}
                      className={`cursor-pointer border-b transition-colors ${
                        selected?.id === shot.id ? 'bg-accent' : 'hover:bg-accent/60'
                      }`}
                    >
                      <td className="px-2 py-2 text-muted-foreground">
                        <GripVertical className="size-3" aria-hidden="true" />
                      </td>
                      <td className="px-2 py-2">{shot.order_index}</td>
                      <td className="max-w-[280px] truncate px-2 py-2">
                        {shot.narration || '（暂无旁白）'}
                      </td>
                      <td className="max-w-[120px] truncate px-2 py-2 text-xs">
                        {shot.character_ids
                          .map((id) => characterName.get(id) ?? id)
                          .join('、') || '—'}
                      </td>
                      <td className="max-w-[100px] truncate px-2 py-2 text-xs">
                        {shot.scene_id
                          ? sceneName.get(shot.scene_id) ?? shot.scene_id
                          : '—'}
                      </td>
                      <td className="px-2 py-2 text-xs">{shot.mode}</td>
                      <td className="px-2 py-2">
                        {shot.approved_at ? (
                          <Lock
                            className="size-3 text-success"
                            aria-label={`镜头 ${shot.order_index} 已锁定`}
                          />
                        ) : (
                          <span className="text-muted-foreground" aria-hidden="true">
                            —
                          </span>
                        )}
                      </td>
                      <td className="px-2 py-2">
                        <input
                          type="checkbox"
                          checked={mergeSelection.includes(shot.id)}
                          onClick={(event) => event.stopPropagation()}
                          onChange={() => toggleMergeSelection(shot.id)}
                          aria-label={`选择镜头 ${shot.order_index} 用于合并`}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </CardContent>
          </Card>

          <div className="space-y-4">
            <ShotChecksPanel
              checks={checksQuery.data?.checks}
              pathCovered={checksQuery.data?.path_covered ?? 0}
              pathTotal={checksQuery.data?.path_total ?? 0}
              pending={checksQuery.isPending}
              errored={checksQuery.isError}
              onRefresh={() => void checksQuery.refetch()}
              onFocusShot={focusShot}
            />

            {selected && draft ? (
            <Card className="h-fit">
              <CardHeader>
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-base">
                    镜头 {String(selected.order_index).padStart(2, '0')}
                  </CardTitle>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={splitShot.isPending || Boolean(selected.approved_at)}
                      onClick={() => void handleSplit()}
                    >
                      <Scissors aria-hidden="true" />
                      拆分
                    </Button>
                    <Button
                      size="sm"
                      disabled={shotBusy || Boolean(selected.approved_at)}
                      onClick={() => void handleSave()}
                    >
                      保存
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                {draftDirty ? <Callout tone="warning">
                  当前镜头有未保存修改。
                  <Button className="ml-2" size="sm" variant="outline" disabled={shotBusy} onClick={() => {
                    if (window.confirm('确定放弃当前镜头未保存修改？')) adoptDraft(selected)
                  }}>放弃本地修改</Button>
                </Callout> : null}
                {selected.prompt_stale ? <Callout tone="warning">
                  提示词已过期：画面或引用素材变化后，旧提示词不再代表本镜内容。请保存手工修改后重新装配。
                  <Button className="ml-2" size="sm" variant="outline" disabled={shotBusy || draftDirty || Boolean(selected.approved_at)} onClick={() => void handleAssemble('')}>重新装配提示词</Button>
                </Callout> : null}
                <ShotLockBar
                  approvedAt={selected.approved_at}
                  locking={lockShot.isPending}
                  unlocking={unlockShot.isPending}
                  onLock={() => void handleLock()}
                  onUnlock={() => void handleUnlock()}
                />

                {/* 锁定后整个编辑区置灰：任何字段改动都会被后端 409 挡回来，
                    与其让人填完才吃到错误，不如一开始就说明白。 */}
                <fieldset
                  disabled={Boolean(selected.approved_at) || shotBusy}
                  className={
                    selected.approved_at
                      ? 'space-y-4 opacity-60'
                      : 'space-y-4'
                  }
                >
                  <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="shot-narration">旁白</Label>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={rewriteNarration.isPending}
                      onClick={() => void handleRewriteNarration()}
                    >
                      {rewriteNarration.isPending ? (
                        <Loader2 className="animate-spin" aria-hidden="true" />
                      ) : (
                        <Sparkles aria-hidden="true" />
                      )}
                      AI 改写
                    </Button>
                  </div>
                  {narrationUndo?.shotId===selected.id?<Button size="sm" variant="outline" disabled={draftDirty||applyNarration.isPending} onClick={()=>void adoptNarration(true)}>撤销本次旁白采用</Button>:null}
                  <Textarea
                    id="shot-narration"
                    rows={3}
                    value={draft.narration}
                    onChange={(event) => updateDraft('narration', event.target.value)}
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="shot-visual">画面描述</Label>
                  <Textarea
                    id="shot-visual"
                    rows={3}
                    value={draft.visualDescription}
                    onChange={(event) =>
                      updateDraft('visualDescription', event.target.value)
                    }
                  />
                </div>

                <details className="rounded-lg border p-3">
                  <summary className="cursor-pointer text-sm font-medium">高级镜头参数 · 景别、构图、连戏与参考</summary>
                  <div className="mt-3 space-y-4">
                <div className="grid grid-cols-2 gap-3">
                  <ShotSlotSelect
                    slotId="shot_type"
                    label="景别"
                    value={draft.shotType}
                    slots={shotSlots}
                    onChange={(value) => updateDraft('shotType', value)}
                  />
                  <ShotSlotSelect
                    slotId="angle"
                    label="角度"
                    value={draft.angle}
                    slots={shotSlots}
                    onChange={(value) => updateDraft('angle', value)}
                  />
                  <ShotSlotSelect
                    slotId="camera_motion"
                    label="运镜"
                    value={draft.cameraMotion}
                    slots={shotSlots}
                    onChange={(value) => updateDraft('cameraMotion', value)}
                  />
                  <ShotSlotSelect
                    slotId="focal_length"
                    label="焦段"
                    value={draft.focalLength}
                    slots={shotSlots}
                    onChange={(value) => updateDraft('focalLength', value)}
                  />
                  <ShotSlotSelect
                    slotId="lighting"
                    label="光线"
                    value={draft.lighting}
                    slots={shotSlots}
                    onChange={(value) => updateDraft('lighting', value)}
                  />
                  <ShotSlotSelect
                    slotId="composition"
                    label="构图"
                    value={draft.composition}
                    slots={shotSlots}
                    onChange={(value) => updateDraft('composition', value)}
                  />
                  <ShotSlotSelect
                    slotId="beat"
                    label="节拍"
                    value={draft.beat}
                    slots={shotSlots}
                    onChange={(value) => updateDraft('beat', value)}
                  />
                  <div className="space-y-1">
                    <Label htmlFor="shot-scene-no">集数</Label>
                    <Input
                      id="shot-scene-no"
                      inputMode="numeric"
                      placeholder="未定"
                      value={draft.sceneNo}
                      onChange={(event) =>
                        updateDraft('sceneNo', event.target.value.replace(/\D/g, ''))
                      }
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="shot-mood">氛围</Label>
                    <Input
                      id="shot-mood"
                      placeholder="压抑 / 松弛…"
                      value={draft.mood}
                      onChange={(event) => updateDraft('mood', event.target.value)}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="shot-mode">模式</Label>
                    <select
                      id="shot-mode"
                      className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
                      value={draft.mode}
                      onChange={(event) =>
                        updateDraft('mode', event.target.value as ShotDraft['mode'])
                      }
                    >
                      {SHOT_MODES.map((mode) => (
                        <option key={mode.value} value={mode.value}>
                          {mode.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <Label htmlFor="shot-start-state">起始状态</Label>
                    <Textarea
                      id="shot-start-state"
                      rows={2}
                      placeholder="开场时人和物在哪"
                      value={draft.startState}
                      onChange={(event) =>
                        updateDraft('startState', event.target.value)
                      }
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="shot-end-state">结束状态</Label>
                    <Textarea
                      id="shot-end-state"
                      rows={2}
                      placeholder="本镜结束时人和物在哪"
                      value={draft.endState}
                      onChange={(event) => updateDraft('endState', event.target.value)}
                    />
                    <p className="text-xs text-muted-foreground">
                      下一镜靠它接力，必须写。
                    </p>
                  </div>
                </div>

                <div className="space-y-2">
                  <Label>角色引用</Label>
                  <div className="flex flex-wrap gap-3 text-sm">
                    {characters.length === 0 ? (
                      <span className="text-xs text-muted-foreground">
                        视觉设定里还没有人物卡
                      </span>
                    ) : (
                      characters.map((character) => (
                        <label key={character.id} className="flex items-center gap-1">
                          <input
                            type="checkbox"
                            checked={draft.characterIds.includes(character.id)}
                            onChange={(event) =>
                              updateDraft(
                                'characterIds',
                                event.target.checked
                                  ? [...draft.characterIds, character.id]
                                  : draft.characterIds.filter(
                                      (id) => id !== character.id,
                                    ),
                              )
                            }
                          />
                          {character.name}
                        </label>
                      ))
                    )}
                  </div>
                </div>

                <div className="space-y-1">
                  <Label htmlFor="shot-scene">场景引用</Label>
                  <select
                    id="shot-scene"
                    className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
                    value={draft.sceneId}
                    onChange={(event) => updateDraft('sceneId', event.target.value)}
                  >
                    <option value="">无</option>
                    {scenes.map((scene) => (
                      <option key={scene.id} value={scene.id}>
                        {scene.name}
                      </option>
                    ))}
                  </select>
                </div>

                <PromptBindingsPanel
                  shot={selected}
                  characterName={characterName}
                  disabled={Boolean(selected.approved_at)}
                  onAdd={() => setBindingPickerOpen(true)}
                  onRemove={(index) => void handleRemoveBinding(index)}
                />

                <PromptBlocksPanel
                  shot={selected}
                  onRegenerate={(block) => void handleAssemble(block)}
                  regeneratingBlock={
                    assemblePrompt.isPending
                      ? (assemblePrompt.variables?.block ?? 'all')
                      : null
                  }
                />

                  </div>
                </details>

                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="shot-positive">{selected.prompt_stale ? '正向提示词（已过期，仅供核对）' : '正向提示词（成品）'}</Label>
                    <HelpButton
                      section="shots"
                      block="prompt"
                      label="生成提示词"
                    />
                  </div>
                  <Textarea
                    id="shot-positive"
                    rows={3}
                    value={draft.positivePrompt}
                    onChange={(event) =>
                      updateDraft('positivePrompt', event.target.value)
                    }
                  />
                  <p className="text-xs text-muted-foreground">
                    {selected.prompt_stale ? '旧提示词已失效；请重新装配，或明确改成符合当前画面的新正向提示词后保存。' : '这里是装配后的成品，手工改动会在下次装配时被覆盖。'}
                  </p>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="shot-negative">{selected.prompt_stale ? '负向提示词（已过期，仅供核对）' : '负向提示词'}</Label>
                  <Textarea
                    id="shot-negative"
                    rows={2}
                    value={draft.negativePrompt}
                    onChange={(event) =>
                      updateDraft('negativePrompt', event.target.value)
                    }
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="shot-continuity">连续性备注</Label>
                  <Textarea
                    id="shot-continuity"
                    rows={2}
                    value={draft.continuityNote}
                    onChange={(event) =>
                      updateDraft('continuityNote', event.target.value)
                    }
                  />
                </div>
                </fieldset>

                <div className="flex justify-end border-t pt-3">
                  <Button
                    size="sm"
                    variant="outline"
                    className="text-destructive"
                    disabled={deleteShot.isPending || Boolean(selected.approved_at)}
                    onClick={() => void handleDelete()}
                  >
                    <Trash2 aria-hidden="true" />
                    删除镜头
                  </Button>
                </div>
              </CardContent>
            </Card>
            ) : null}
          </div>
        </div>
      )}

      <Dialog open={Boolean(narrationPreview)} onOpenChange={open=>{if(!open&&!applyNarration.isPending)setNarrationPreview(null)}} title="AI 旁白预览" description="采用前不会覆盖正式旁白；你可编辑建议。">
        {narrationPreview?<div className="space-y-3">
          {error?<Callout tone="danger">{error}</Callout>:null}
          <p className="text-sm">原旁白：{narrationPreview.before??'（空）'}</p>
          <Textarea aria-label="AI 旁白新稿" value={narrationPreview.text} maxLength={12000} onChange={e=>setNarrationPreview(old=>old?{...old,text:e.target.value}:null)}/>
          <div className="flex gap-2 justify-end"><Button variant="outline" disabled={applyNarration.isPending} onClick={()=>setNarrationPreview(null)}>取消</Button><Button disabled={applyNarration.isPending||!narrationPreview.text.trim()||draftDirty} onClick={()=>void adoptNarration()}>采用并保存旁白</Button></div>
        </div>:null}
      </Dialog>

      <Dialog
        open={generateChoiceOpen}
        onOpenChange={setGenerateChoiceOpen}
        title="重新生成分镜"
        description={`当前路径已有 ${shots.length} 个镜头。先生成预览；只有采用后才替换当前路径未锁定镜头或追加。其他分支专属镜头保留，共用节点及未绑定手工镜头的修改会影响各分支。`}
      >
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => setGenerateChoiceOpen(false)}
          >
            取消
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={planShots.isPending}
            onClick={() => void runGenerate(false)}
          >
            预览追加到现有镜头
          </Button>
          <Button
            type="button"
            disabled={planShots.isPending}
            onClick={() => void runGenerate(true)}
          >
            预览替换现有镜头
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={bindingPickerOpen}
        onOpenChange={setBindingPickerOpen}
        title="选择参考图"
        description="只能选已上传到视觉设定里的参考图；没有图就先去设定页上传。"
      >
        {(() => {
          const withImages = settings.filter(
            (item) => (item.reference_images?.length ?? 0) > 0,
          )
          if (withImages.length === 0) {
            return (
              <p className="text-sm text-muted-foreground">
                视觉设定里还没有任何参考图。先去「故事事实 / 视觉设定」上传，
                再回来绑定。
              </p>
            )
          }
          return (
            <div className="max-h-96 space-y-3 overflow-auto">
              {withImages.map((item) => (
                <div key={item.id} className="space-y-1">
                  <p className="text-xs font-medium">
                    {item.name}
                    <span className="ml-2 text-muted-foreground">
                      {item.type === 'character' ? '人物' : item.type === 'scene' ? '场景' : '道具'}
                    </span>
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {item.reference_images.map((image) => (
                      <button
                        key={image.path}
                        type="button"
                        className="rounded-md border px-2 py-1 text-left text-xs hover:bg-accent"
                        onClick={() => {
                          setBindingPickerOpen(false)
                          void handleAddBinding(item.id, image.path)
                        }}
                      >
                        <span className="block">{image.name}</span>
                        <code className="block text-[10px] text-muted-foreground">
                          {image.path}
                        </code>
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )
        })()}
      </Dialog>

      {visualOpen && project ? (
        <VisualStyleDialog
          open={visualOpen}
          onOpenChange={setVisualOpen}
          projectId={projectId}
          project={project}
        />
      ) : null}
    </div>
  )
}