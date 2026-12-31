import { useEffect, useRef, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import {
  ArrowLeft,
  Flag,
  GitBranch,
  Loader2,
  Save,
  Scissors,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { z } from 'zod'

import { ApiError } from '@/api/http'
import { useLedgerSyncJobs } from '@/api/ledger'
import { useProject, useUpdateProject } from '@/api/projects'
import {
  useGenerateCandidates,
  useSelectNode,
  useSetEnding,
  useUpdateNode,
} from '@/api/tree'
import type {
  LedgerPatch,
  StoryNode,
  UnappliedPatchEvent,
} from '@/api/types'
import { AiContentPreviewDialog } from '@/components/generation/ai-content-preview-dialog'
import { PatchNotAppliedDialog } from '@/components/generation/patch-not-applied-dialog'
import { NodeOutlineSelect } from '@/components/tree/node-outline-select'
import { NodeProposalsSection } from '@/components/tree/node-proposals-section'
import { NodeSummarySection } from '@/components/tree/node-summary-section'
import { BeatCards } from '@/components/tree/beat-cards'
import { RevisionHistory } from '@/components/tree/revision-history'
import { SaveConflict } from '@/components/tree/save-conflict'
import { DraftRecovery } from '@/components/tree/draft-recovery'
import { LocalEditDialog } from '@/components/tree/local-edit-dialog'
import { useNodeDraft } from '@/lib/use-node-draft'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Toast } from '@/components/ui/toast'
import { readableError } from '@/lib/errors'
import { UNSYNCED_LABELS, findNodeJob, ledgerSyncFailureHint, ledgerSyncPartialHint, ledgerSaveMessage } from '@/lib/ledger-sync'

const nodeSchema = z.object({
  title: z.string().trim().min(1, '请输入标题'),
  summary: z.string().trim().min(1, '请输入一句话事件'),
  core: z.string().trim().min(1, '请输入核心内容'),
  content: z.string(),
  baseHash: z.string(),
})

type NodeFormValues = z.infer<typeof nodeSchema>


function toFormValues(node: StoryNode): NodeFormValues {
  return {
    title: node.title,
    summary: node.summary,
    core: node.core ?? '',
    content: node.content ?? '',
    baseHash: node.content_hash,
  }
}

interface NodeDetailPanelProps {
  projectId: string
  node: StoryNode | undefined
  isActiveNode: boolean
  onDelete: (node: StoryNode) => void
  /** 候选节点返回父节点；父节点不存在时不传，也不显示返回按钮。 */
  onBackToParent?: () => void
  parentTitle?: string
  /** 「从此分支」生成成功后通知页面把侧栏滚到候选区。 */
  onCandidatesGenerated?: () => void
  onEditState?: (state: { dirty: boolean; saving: boolean }) => void
}

/** 右侧节点详情：编辑字段、AI 起草/润色、选中/生成分支/删除（设计说明 2.2）。 */
export function NodeDetailPanel({
  projectId,
  node,
  isActiveNode,
  onDelete,
  onBackToParent,
  parentTitle,
  onCandidatesGenerated,
  onEditState,
}: NodeDetailPanelProps) {
  const updateNode = useUpdateNode(projectId)
  const syncJobsQuery = useLedgerSyncJobs(projectId)
  const projectQuery = useProject(projectId)
  const updateProject = useUpdateProject()
  const selectNode = useSelectNode(projectId)
  const setEnding = useSetEnding(projectId)
  const generateCandidates = useGenerateCandidates(projectId)
  const [actionError, setActionError] = useState<string | null>(null)
  const [pendingAiKind, setPendingAiKind] = useState<'generate' | 'polish' | null>(
    null,
  )
  const [aiDialogKind, setAiDialogKind] = useState<'generate' | 'polish' | null>(
    null,
  )
  const [sampleMessage, setSampleMessage] = useState<string | null>(null)
  // AI 预览里应用的台账补丁：只随「保存修改」提交，取消/重生成前一直挂起。
  const [appliedPatch, setAppliedPatch] = useState<{
    patch: LedgerPatch
    patchHash: string | null
  } | null>(null)
  // AI 预览替换后的保存走 gate；保存成功/放弃后清除。
  const [aiDraft, setAiDraft] = useState(false)
  const [saveKey, setSaveKey] = useState<{ fingerprint: string; key: string } | null>(null)
  const [patchNotApplied, setPatchNotApplied] = useState<{
    events: UnappliedPatchEvent[]
  } | null>(null)
  const [saveMessage, setSaveMessage] = useState<string | null>(null)
  // 局部 AI 编辑（§3.9）：记住正文框里选中的区间；null 表示没在选。
  const [localEdit, setLocalEdit] = useState<{ start: number; end: number } | null>(
    null,
  )
  const [staleConflictNodeId, setStaleConflictNodeId] = useState<string | null>(
    null,
  )
  const [syncFailure, setSyncFailure] = useState<{
    attempts: number
    code: string
    message: string
    retryable: boolean
    canSaveBackground: boolean
    patchAction?: 'register' | 'discard'
  } | null>(null)
  const {
    control,
    register,
    handleSubmit,
    getValues,
    reset,
    setValue,
    formState: { errors, isDirty, isSubmitting, dirtyFields },
  } = useForm<NodeFormValues>({
    resolver: zodResolver(nodeSchema),
    defaultValues: node ? toFormValues(node) : undefined,
  })
  useEffect(() => {
    onEditState?.({ dirty: isDirty, saving: isSubmitting || updateNode.isPending })
    return () => onEditState?.({ dirty: false, saving: false })
  }, [isDirty, isSubmitting, updateNode.isPending, onEditState])
  const contentValue = useWatch({ control, name: 'content' })
  const baseHash = useWatch({ control, name: 'baseHash' })
  // 局部编辑要先拿到 textarea 的真实选区；受控组件自己记不住光标。
  const contentRef = useRef<HTMLTextAreaElement | null>(null)
  const captureSelection = () => {
    const el = contentRef.current
    if (!el) return
    const { selectionStart, selectionEnd } = el
    // 没选区或只选了空白就不弹窗——「改这一段」没有段可改。
    if (selectionStart === selectionEnd) {
      setSaveMessage('先在正文里选中要改的一段')
      return
    }
    // 局部编辑基于**已保存**的正文：后端按库里的正文算偏移、也按它拼回整篇。
    // 表单里若有未保存修改，偏移会错位，采纳后其它未保存的改动还会被静默
    // 覆盖——所以要求先保存，而不是「先改了再说」。
    if ((contentValue ?? '') !== (node?.content ?? '')) {
      setSaveMessage(
        '局部编辑基于已保存的正文：请先点「保存修改」，再重新选中这一段',
      )
      return
    }
    setLocalEdit({ start: selectionStart, end: selectionEnd })
  }
  const nodeSyncJob = findNodeJob(syncJobsQuery.data?.jobs, node?.id)
  // 方案 §3.5 / §9.3：正文写本地草稿，刷新/崩溃后可恢复。
  const draftState = useNodeDraft({
    projectId,
    nodeId: node?.id,
    content: contentValue ?? '',
    officialContent: node?.content ?? null,
    officialHash: baseHash,
    enabled: Boolean(node) && !updateNode.isPending,
  })
  const clearDraft = draftState.clear

  // 正文可能被别处改掉（在节点详情里应用 Agent 提案、另一处保存）：
  // 表单干净时跟着同步，否则作者会对着旧文本继续写、一保存又把刚应用的稿
  // 覆盖回去。有未保存修改时不覆盖——作者的字优先，冲突交给保存时的乐观锁。
  const syncedNodeRef = useRef('')
  useEffect(() => {
    if (!node) {
      return
    }
    const signature = JSON.stringify(toFormValues(node))
    if (syncedNodeRef.current === signature) {
      return
    }
    if (isDirty) return
    syncedNodeRef.current = signature
    reset(toFormValues(node))
  }, [node, isDirty, reset])

  useEffect(() => {
    if (!saveMessage) {
      return
    }
    const timer = window.setTimeout(() => setSaveMessage(null), 3200)
    return () => window.clearTimeout(timer)
  }, [saveMessage])

  if (!node) {
    return (
      <div className="flex min-h-40 items-center justify-center p-6 text-center text-sm text-muted-foreground">
        点击画布上的节点查看并编辑详情。
      </div>
    )
  }

  function nodePayload(
    values: NodeFormValues,
    options: {
      syncMode: 'gate' | 'background'
      idempotencyKey: string
      patchAction?: 'register' | 'discard'
    },
  ) {
    return {
      // 保存正文时，不能顺带把其他窗口刚改好的标题和事件改回旧版。
      ...(dirtyFields.title ? { title: values.title.trim() } : {}),
      ...(dirtyFields.summary ? { summary: values.summary.trim() } : {}),
      ...(dirtyFields.core ? { core: values.core.trim() } : {}),
      content: values.content.trim() ? values.content : null,
      ledger_sync: options.syncMode,
      ledger_candidate_policy: 'safe_partial' as const,
      idempotency_key: options.idempotencyKey,
      base_content_hash: values.baseHash,
      ...(options.patchAction
        ? { patch_not_applied_action: options.patchAction }
        : {}),
      ...(appliedPatch
        ? {
            ledger_patch: appliedPatch.patch,
            patch_hash: appliedPatch.patchHash,
          }
        : {}),
    }
  }

  /** 保存并按通道处理台账同步结果；返回是否成功写入正文。 */
  async function submitSave(
    values: NodeFormValues,
    options: {
      syncMode: 'gate' | 'background'
      patchAction?: 'register' | 'discard'
    },
  ): Promise<boolean> {
    if (updateNode.isPending) {
      return false
    }
    setActionError(null)
    setStaleConflictNodeId(null)
    setSyncFailure(null)
    setSaveMessage(null)
    const fingerprint = JSON.stringify(nodePayload(values, {
      syncMode: options.syncMode, idempotencyKey: '', patchAction: options.patchAction,
    }))
    const idempotencyKey = saveKey?.fingerprint === fingerprint ? saveKey.key : crypto.randomUUID()
    setSaveKey({ fingerprint, key: idempotencyKey })
    try {
      const saved = await updateNode.mutateAsync({
        nodeId: node.id,
        payload: nodePayload(values, {
          syncMode: options.syncMode,
          idempotencyKey,
          patchAction: options.patchAction,
        }),
      })
      setAppliedPatch(null)
      setAiDraft(false)
      setSaveKey(null)
      setPatchNotApplied(null)
      reset(toFormValues(saved))
      // 已落服务端，本地草稿使命完成；不清会在下次打开时误报"有草稿"。
      void clearDraft()
      const suffix = options.patchAction === 'discard' ? '（补丁未登记）' : ''
      setSaveMessage(
        ledgerSaveMessage(saved.ledger_sync, saved.content) + suffix,
      )
      return true
    } catch (error) {
      if (error instanceof ApiError && error.code === 'LEDGER_PATCH_NOT_APPLIED') {
        const rawEvents = error.details.events
        setPatchNotApplied({
          events: Array.isArray(rawEvents)
            ? (rawEvents as UnappliedPatchEvent[])
            : [],
        })
        setActionError('补丁中的伏笔没有落到正文里，请选择是否仍然登记。')
        return false
      }
      if (error instanceof ApiError && error.code === 'NODE_CONTENT_STALE') {
        setStaleConflictNodeId(node.id)
        setActionError('正文已变化。你的草稿已保留，请核对差异。')
        return false
      }
      if (error instanceof ApiError && error.code === 'LEDGER_SYNC_FAILED') {
        setSyncFailure({
          attempts: Number(error.details.attempts ?? 0),
          code: String(error.details.last_error_code ?? error.code),
          message: String(
            error.details.last_error_message ?? error.message,
          ),
          retryable: Boolean(error.details.retryable ?? error.retryable),
          canSaveBackground: error.details.can_save_background === true,
          patchAction: options.patchAction,
        })
        return false
      }
      setActionError(readableError(error, '保存失败，请重试'))
      return false
    }
  }

  async function copyDraft(): Promise<void> {
    try {
      await navigator.clipboard.writeText(getValues().content)
      setSaveMessage('正文已复制到剪贴板')
    } catch {
      setActionError('复制失败，请手动选中正文复制')
    }
  }

  const onSave = handleSubmit(async (values) => {
    await submitSave(values, {
      syncMode: aiDraft ? 'gate' : 'background',
    })
  })

  function handlePatchNotAppliedRegister() {
    setPatchNotApplied(null)
    void submitSave(getValues(), {
      syncMode: aiDraft ? 'gate' : 'background',
      patchAction: 'register',
    })
  }

  function handlePatchNotAppliedDiscard() {
    setPatchNotApplied(null)
    void submitSave(getValues(), {
      syncMode: aiDraft ? 'gate' : 'background',
      patchAction: 'discard',
    })
  }

  function handlePatchNotAppliedCancel() {
    setPatchNotApplied(null)
    setActionError(null)
  }

  async function handleSelect() {
    setActionError(null)
    try {
      await selectNode.mutateAsync(node.id)
    } catch (error) {
      setActionError(readableError(error, '切换路径失败，请重试'))
    }
  }

  async function handleToggleEnding() {
    setActionError(null)
    try {
      await setEnding.mutateAsync({ nodeId: node.id, isEnding: !node.is_ending })
    } catch (error) {
      setActionError(readableError(error, '标记结束失败，请重试'))
    }
  }

  /** 「从此分支」不再打开手动新建，而是直接为该节点生成 3 个候选。 */
  async function handleBranch() {
    setActionError(null)
    try {
      const result = await generateCandidates.mutateAsync({
        nodeId: node.id,
        payload: { count: 3 },
      })
      const notices = [
        result.skipped && result.skipped > 0
          ? `已跳过 ${result.skipped} 条不合格候选，其余已生成。`
          : null,
        ...(result.warnings ?? []),
      ].filter((item): item is string => Boolean(item))
      if (notices.length > 0) {
        setActionError(notices.join(' '))
      }
      onCandidatesGenerated?.()
    } catch (error) {
      setActionError(readableError(error, '生成候选失败，请重试'))
    }
  }

  function requestGenerateContent(kind: 'generate' | 'polish') {
    setActionError(null)
    if (isDirty) {
      setPendingAiKind(kind)
      return
    }
    setAiDialogKind(kind)
  }

  async function handleSetSample() {
    const content = contentValue.trim()
    const project = projectQuery.data
    if (!content || !project) {
      return
    }
    if (
      !window.confirm(
        '只把你亲手改过的段落设为样例；AI 原稿会污染文风。确定继续吗？',
      )
    ) {
      return
    }
    setSampleMessage(null)
    try {
      await updateProject.mutateAsync({
        projectId,
        expectedRevision: project.revision ?? undefined,
        payload: {
          writing_style: {
            ...(project.writing_style ?? {}),
            sample: content.slice(0, 500),
            sample_source: 'human',
          },
        },
      })
      setSampleMessage('已设为语感样例')
    } catch (error) {
      setActionError(readableError(error, '设为样例失败，请重试'))
    }
  }

  async function saveThenGenerate() {
    const kind = pendingAiKind
    if (!kind) {
      return
    }
    const saved = await submitSave(getValues(), {
      syncMode: 'background',
    })
    if (!saved) {
      return
    }
    setPendingAiKind(null)
    setAiDialogKind(kind)
  }

  function discardThenGenerate() {
    const kind = pendingAiKind
    if (!kind) {
      return
    }
    reset(toFormValues(node))
    setAppliedPatch(null)
    setAiDraft(false)
    setSaveKey(null)
    setSyncFailure(null)
    setPendingAiKind(null)
    setAiDialogKind(kind)
  }

  /** AI 预览确认后只回填表单草稿；补丁也先挂起，PATCH 时才提交。 */
  function handleApplyAiContent(
    content: string,
    patch: LedgerPatch | null,
    patchHash: string | null,
    base: StoryNode,
  ) {
    setValue('baseHash', base.content_hash)
    setValue('content', content, { shouldDirty: true, shouldValidate: true })
    setAppliedPatch(patch ? { patch, patchHash } : null)
    setAiDraft(true)
    setSaveKey(null)
    setSyncFailure(null)
    setPatchNotApplied(null)
    setAiDialogKind(null)
  }

  /** 回到父节点会重新挂载表单、丢弃未保存内容，所以有改动时先确认。 */
  function handleBackToParent() {
    if (!onBackToParent) {
      return
    }
    if (
      isDirty &&
      !window.confirm('有未保存的修改，返回父节点会丢弃这些修改。确定返回吗？')
    ) {
      return
    }
    setAppliedPatch(null)
    setAiDraft(false)
    setSaveKey(null)
    setSyncFailure(null)
    onBackToParent()
  }

  return (
    <div className="flex flex-col">
      <div className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 border-b bg-card/95 px-4 py-2.5 backdrop-blur-sm">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {node.status === 'candidate' && onBackToParent ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="-ml-2 h-7 shrink-0 px-2 text-xs text-muted-foreground"
              title={parentTitle ? `返回父节点：${parentTitle}` : '返回父节点'}
              onClick={handleBackToParent}
            >
              <ArrowLeft aria-hidden="true" />
              返回
            </Button>
          ) : null}
          <h2 className="text-[13px] font-semibold tracking-tight">节点详情</h2>
          <Badge variant="outline">
            {node.status === 'selected'
              ? '当前路径'
              : node.status === 'candidate'
                ? '候选'
                : '旧分支'}
          </Badge>
          {node.is_ending ? <Badge variant="secondary">已标记结束</Badge> : null}
          {nodeSyncJob && UNSYNCED_LABELS[nodeSyncJob.status] ? (
            <Badge
              variant={
                nodeSyncJob.status === 'failed' ? 'destructive' : 'outline'
              }
              title={
                nodeSyncJob.last_error_message ?? ledgerSyncPartialHint(nodeSyncJob) ??
                `已尝试 ${nodeSyncJob.attempts} 次`
              }
            >
              {UNSYNCED_LABELS[nodeSyncJob.status]}{nodeSyncJob.status === 'partial' && nodeSyncJob.skipped > 0 ? ` · 跳过 ${nodeSyncJob.skipped} 条` : ''}
            </Badge>
          ) : null}
        </div>
        {isDirty ? <span className="text-xs text-muted-foreground">未保存修改</span> : null}
      </div>

      <form onChange={() => { setSaveKey(null); setSyncFailure(null) }} onSubmit={onSave} className="space-y-3.5 px-4 py-4">
        <div className="space-y-1.5">
          <Label htmlFor="node-title">标题</Label>
          <Input
            id="node-title"
            aria-invalid={Boolean(errors.title)}
            disabled={updateNode.isPending}
            {...register('title')}
          />
          {errors.title ? <p className="text-xs text-destructive">{errors.title.message}</p> : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="node-summary">一句话事件</Label>
          <Textarea
            id="node-summary"
            rows={2}
            aria-invalid={Boolean(errors.summary)}
            disabled={updateNode.isPending}
            {...register('summary')}
          />
          {errors.summary ? (
            <p className="text-xs text-destructive">{errors.summary.message}</p>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="node-core">核心 / 作用</Label>
          <Textarea
            id="node-core"
            rows={2}
            aria-invalid={Boolean(errors.core)}
            disabled={updateNode.isPending}
            {...register('core')}
          />
          {errors.core ? <p className="text-xs text-destructive">{errors.core.message}</p> : null}
        </div>

        {/* 12.14：所属大纲改完立刻保存，不经过下面的「保存修改」。 */}
        <NodeOutlineSelect projectId={projectId} node={node} />

        {/* 计划中的节拍供起草参考。 */}
        <BeatCards projectId={projectId} nodeId={node.id} />

        {/* C2：章节摘要（派生内容，正文一变即过期）。 */}
        <NodeSummarySection projectId={projectId} nodeId={node.id} contentHash={node.content_hash} />

        {/* §3.9：待确认的 Agent 提案（没有就不渲染）。 */}
        <NodeProposalsSection projectId={projectId} nodeId={node.id} />

        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Label htmlFor="node-content">正文（可选）</Label>
            {/* 侧栏最窄 280px 时这排按钮（样例/起草/润色/改选中段）合计会超出
                可用宽度；不换行就会把整块容器撑出横向滚动条。 */}
            <div className="flex flex-wrap items-center gap-1">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={
                  !contentValue.trim() ||
                  updateProject.isPending ||
                  updateNode.isPending
                }
                onClick={() => void handleSetSample()}
              >
                设为样例
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!isActiveNode || updateNode.isPending}
                title={isActiveNode ? undefined : '先选中此节点'}
                onClick={() => requestGenerateContent('generate')}
              >
                <Sparkles aria-hidden="true" />
                {contentValue.trim() ? 'AI 重新起草' : 'AI 起草'}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={
                  !isActiveNode || !contentValue.trim() || updateNode.isPending
                }
                title={isActiveNode ? undefined : '先选中此节点'}
                onClick={() => requestGenerateContent('polish')}
              >
                润色
              </Button>
              {/* §3.9：整章润色会重排全篇；只想改一句时用这个。 */}
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!isActiveNode || !contentValue.trim() || updateNode.isPending}
                title={
                  isActiveNode ? '在正文里选中一段后点这里' : '先选中此节点'
                }
                onClick={captureSelection}
              >
                <Scissors aria-hidden="true" />
                改选中段
              </Button>
            </div>
          </div>
          <Textarea
            id="node-content"
            rows={6}
            disabled={updateNode.isPending}
            {...(() => {
              // RHF 需要它自己的 ref 才能读值；局部编辑又需要同一个 DOM
              // 节点读选区。合并成一个 callback ref，别互相覆盖。
              const field = register('content')
              return {
                ...field,
                ref: (el: HTMLTextAreaElement | null) => {
                  field.ref(el)
                  contentRef.current = el
                },
              }
            })()}
          />
          {/* 方案 §3.5 / §9.3：本地草稿自动恢复。放在编辑器下方——
              作者刚发现正文没了时，视线就在这里。 */}
          <DraftRecovery
            projectId={projectId}
            nodeId={node.id}
            officialContent={node.content ?? null}
            officialHash={node.content_hash}
            draft={draftState.draft}
            otherTabs={draftState.otherTabs}
            storageNotice={draftState.storageNotice}
            onRecover={(content) => {
              setSaveKey(null)
              setValue('baseHash', node.content_hash)
              // 只回填编辑器，不写服务端：让作者看过差异再决定保存，
              // 避免把半句话直接写成正式版本。
              setValue('content', content, { shouldDirty: true, shouldValidate: true })
              setSaveMessage('草稿已填回编辑器；确认后点「保存修改」写入')
            }}
            onDiscarded={() => draftState.refresh()}
          />
          {sampleMessage ? (
            <p className="text-xs text-success-foreground">{sampleMessage}</p>
          ) : null}

          {/* §3.9 局部编辑：改完只回填编辑器，保存仍走「保存修改」。 */}
          <LocalEditDialog
            open={localEdit !== null}
            onOpenChange={(next) => {
              if (!next) setLocalEdit(null)
            }}
            nodeId={node.id}
            content={contentValue ?? ''}
            baseContentHash={baseHash}
            selectionStart={localEdit?.start ?? 0}
            selectionEnd={localEdit?.end ?? 0}
            onAdopt={(next, hash) => {
              setSaveKey(null)
              setValue('baseHash', hash)
              setValue('content', next, { shouldDirty: true, shouldValidate: true })
              setSaveMessage('局部改写已填回编辑器；确认后点「保存修改」写入')
            }}
          />

          {/* 版本历史：恢复只回填表单草稿，仍需「保存修改」才写库。 */}
          <RevisionHistory
            projectId={projectId}
            nodeId={node.id}
            currentContent={node.content ?? null}
            baseContentHash={node.content_hash}
            onRestored={(content, hash) => {
              setValue('baseHash', hash)
              // 恢复已由后端写库；回填表单让作者看到最新正文，并清掉挂起补丁。
              setValue('content', content, { shouldDirty: false })
              setAppliedPatch(null)
              setAiDraft(false)
              setSaveKey(null)
              setSaveMessage('已恢复该版本，正文已写入')
            }}
          />
        </div>

        {actionError ? <p className="text-sm text-destructive">{actionError}</p> : null}
        {staleConflictNodeId === node.id ? (
          <SaveConflict
            projectId={projectId}
            nodeId={node.id}
            draft={contentValue}
            onCompare={(latest) => {
              setValue('baseHash', latest.content_hash)
              setSaveKey(null)
              setStaleConflictNodeId(null)
              setActionError(null)
            }}
          />
        ) : null}

        {syncFailure ? (
          <div className="space-y-2 rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
            <p>
              台账同步失败，正文未保存（已尝试 {syncFailure.attempts || 1} 次）：
              {syncFailure.message}
            </p>
            <p className="text-xs">
              错误码：{syncFailure.code}
              {ledgerSyncFailureHint(syncFailure.code, syncFailure.retryable)}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={updateNode.isPending}
                onClick={() =>
                  void submitSave(getValues(), { syncMode: 'gate', patchAction: syncFailure.patchAction })
                }
              >
                重试同步
              </Button>
              {syncFailure.canSaveBackground && saveKey ? <Button type="button" size="sm" variant="outline" disabled={updateNode.isPending}
                onClick={() => {
                  if (window.confirm('先保存当前正文并安排后台台账同步？这不会跳过冲突检查。')) void submitSave(getValues(), { syncMode: 'background', patchAction: syncFailure.patchAction })
                }}>先保存正文，后台同步台账</Button> : null}
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void copyDraft()}
              >
                复制正文
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setSyncFailure(null)}
              >
                取消
              </Button>
            </div>
          </div>
        ) : null}

        <Button
          type="submit"
          size="sm"
          disabled={isSubmitting || !isDirty || updateNode.isPending}
        >
          {isSubmitting || updateNode.isPending ? (
            <Loader2 aria-hidden="true" className="animate-spin" />
          ) : (
            <Save aria-hidden="true" />
          )}
          {updateNode.isPending
            ? '保存中…'
            : isSubmitting && aiDraft
              ? '正在同步台账（最多 3 次）…'
              : aiDraft
                ? '保存并同步台账'
                : '保存修改'}
        </Button>
      </form>

      <div className="space-y-2 border-t bg-muted/20 px-4 py-3">
        <Button
          type="button"
          size="sm"
          className="w-full"
          disabled={isActiveNode || selectNode.isPending}
          onClick={() => void handleSelect()}
        >
          {selectNode.isPending ? (
            <Loader2 aria-hidden="true" className="animate-spin" />
          ) : null}
          {isActiveNode ? '已是当前节点' : '选中此节点'}
        </Button>
        <div className="flex gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="flex-1"
            disabled={generateCandidates.isPending}
            onClick={() => void handleBranch()}
          >
            {generateCandidates.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <GitBranch aria-hidden="true" />
            )}
            {generateCandidates.isPending ? '生成中…' : '从此分支'}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="flex-1"
            disabled={setEnding.isPending}
            onClick={() => void handleToggleEnding()}
          >
            <Flag aria-hidden="true" />
            {node.is_ending ? '取消结束' : '标记结束'}
          </Button>
        </div>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="w-full text-destructive"
          onClick={() => onDelete(node)}
        >
          <Trash2 aria-hidden="true" />
          删除节点及子分支
        </Button>
      </div>

      <AiContentPreviewDialog
        open={aiDialogKind !== null}
        onOpenChange={(open) => {
          if (!open) {
            setAiDialogKind(null)
          }
        }}
        node={node}
        mode={aiDialogKind ?? 'generate'}
        onApply={handleApplyAiContent}
      />

      <PatchNotAppliedDialog
        open={patchNotApplied !== null}
        events={patchNotApplied?.events ?? []}
        isSaving={updateNode.isPending}
        onRegister={handlePatchNotAppliedRegister}
        onDiscard={handlePatchNotAppliedDiscard}
        onCancel={handlePatchNotAppliedCancel}
      />

      <Dialog
        open={pendingAiKind !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPendingAiKind(null)
          }
        }}
        title="节点有未保存修改"
        description="先保存或放弃这些修改，然后进入写作方向页；AI 会基于已保存版本生成。"
      >
        <div className="space-y-3">
          {actionError ? <p className="text-sm text-destructive">{actionError}</p> : null}
          <div className="flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => setPendingAiKind(null)}
            >
              取消
            </Button>
            <Button
              type="button"
              variant="outline"
              className="text-destructive"
              onClick={discardThenGenerate}
            >
              放弃修改并选方向
            </Button>
            <Button
              type="button"
              disabled={updateNode.isPending}
              onClick={() => void saveThenGenerate()}
            >
              {updateNode.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : null}
              保存后选方向
            </Button>
          </div>
        </div>
      </Dialog>

      <Toast message={saveMessage} />
    </div>
  )
}
