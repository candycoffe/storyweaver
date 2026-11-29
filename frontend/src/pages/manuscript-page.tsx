import { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Loader2, Pencil, RefreshCw, Save, Sparkles } from 'lucide-react'
import {
  Link,
  useBlocker,
  useParams,
  useSearchParams,
} from 'react-router-dom'

import { ApiError } from '@/api/http'
import { useLedgerSyncJobs } from '@/api/ledger'
import { treeQueryKey, useStoryTree, useUpdateNode } from '@/api/tree'
import type {
  LedgerPatch,
  StoryNode,
  UnappliedPatchEvent,
} from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { AiContentPreviewDialog } from '@/components/generation/ai-content-preview-dialog'
import { PatchNotAppliedDialog } from '@/components/generation/patch-not-applied-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { Toast } from '@/components/ui/toast'
import { readableError } from '@/lib/errors'
import { UNSYNCED_LABELS, findNodeJob } from '@/lib/ledger-sync'
import { countCharacters } from '@/lib/word-count'
import { cn } from '@/lib/utils'

type PendingIntent =
  | { kind: 'edit'; nodeId: string }
  | { kind: 'ai'; nodeId: string }
  | { kind: 'scroll'; nodeId: string }
  | { kind: 'stopEditing' }

/** 正文页：左目录 + 右全篇正文；默认阅读态，单章编辑，手动保存（设计说明 2.x）。 */
export function ManuscriptPage() {
  const { projectId = '' } = useParams()
  const [searchParams] = useSearchParams()
  const focusNodeId = searchParams.get('node')
  const treeQuery = useStoryTree(projectId)
  const updateNode = useUpdateNode(projectId)
  const syncJobsQuery = useLedgerSyncJobs(projectId)
  const queryClient = useQueryClient()

  const [editingId, setEditingId] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [editingError, setEditingError] = useState<string | null>(null)
  const [pendingIntent, setPendingIntent] = useState<PendingIntent | null>(null)
  const [aiNodeId, setAiNodeId] = useState<string | null>(null)
  const [aiSession, setAiSession] = useState(0)
  const [activeChapterId, setActiveChapterId] = useState<string | null>(null)
  // AI 预览应用的台账补丁：只随本章草稿保存提交，取消编辑/放弃草稿即丢弃。
  const [appliedPatch, setAppliedPatch] = useState<{
    nodeId: string
    patch: LedgerPatch
    patchHash: string | null
  } | null>(null)
  // AI 替换后的保存走 gate；保存成功/取消编辑后清除。
  const [aiDraftNodeId, setAiDraftNodeId] = useState<string | null>(null)
  const [saveKey, setSaveKey] = useState<string | null>(null)
  const [patchNotApplied, setPatchNotApplied] = useState<{
    nodeId: string
    events: UnappliedPatchEvent[]
  } | null>(null)
  const [toastMessage, setToastMessage] = useState<string | null>(null)
  const [syncFailure, setSyncFailure] = useState<{
    nodeId: string
    attempts: number
    code: string
    message: string
    retryable: boolean
  } | null>(null)
  const [emptyConfirm, setEmptyConfirm] = useState<{
    nodeId: string
    attempts: number
  } | null>(null)

  const nodes = useMemo(() => treeQuery.data?.nodes ?? [], [treeQuery.data?.nodes])
  const nodeMap = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes])
  const pathNodes = useMemo(() => {
    const path = treeQuery.data?.active_path ?? []
    return path
      .map((nodeId) => nodeMap.get(nodeId))
      .filter((node): node is StoryNode => Boolean(node))
  }, [nodeMap, treeQuery.data?.active_path])

  const editingNode = editingId ? nodeMap.get(editingId) : undefined
  const dirty = Boolean(editingNode) && draft !== (editingNode?.content ?? '')
  const aiNode = aiNodeId ? (nodeMap.get(aiNodeId) ?? null) : null

  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname,
  )

  const pathKey = pathNodes.map((node) => node.id).join('|')

  useEffect(() => {
    // 设置页「去改正文」会带 ?node=当前章节；只滚到目标章，不自动进入编辑。
    if (!focusNodeId || !pathKey.split('|').includes(focusNodeId)) {
      return
    }
    const frame = window.requestAnimationFrame(() => {
      document.getElementById(`chapter-${focusNodeId}`)?.scrollIntoView({
        behavior: 'smooth',
        block: 'start',
      })
      setActiveChapterId(focusNodeId)
    })
    return () => window.cancelAnimationFrame(frame)
  }, [focusNodeId, pathKey])

  useEffect(() => {
    const ids = pathKey ? pathKey.split('|') : []
    if (ids.length === 0) {
      return
    }
    const updateActiveChapter = () => {
      const threshold = 96
      let current = ids[0]
      for (const id of ids) {
        const element = document.getElementById(`chapter-${id}`)
        if (!element) {
          continue
        }
        if (element.getBoundingClientRect().top <= threshold) {
          current = id
        } else {
          break
        }
      }
      setActiveChapterId((previous) => (previous === current ? previous : current))
    }

    const frame = window.requestAnimationFrame(updateActiveChapter)
    window.addEventListener('scroll', updateActiveChapter, { passive: true })
    window.addEventListener('resize', updateActiveChapter)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', updateActiveChapter)
      window.removeEventListener('resize', updateActiveChapter)
    }
  }, [pathKey])

  useEffect(() => {
    if (!dirty) {
      return
    }
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => window.removeEventListener('beforeunload', handleBeforeUnload)
  }, [dirty])

  useEffect(() => {
    if (!toastMessage) {
      return
    }
    const timer = window.setTimeout(() => setToastMessage(null), 3200)
    return () => window.clearTimeout(timer)
  }, [toastMessage])

  function scrollToChapter(nodeId: string) {
    document.getElementById(`chapter-${nodeId}`)?.scrollIntoView({
      behavior: 'smooth',
      block: 'start',
    })
    setActiveChapterId(nodeId)
  }

  function beginEditing(nodeId: string) {
    const node = nodeMap.get(nodeId)
    if (!node) {
      return
    }
    setEditingId(nodeId)
    setDraft(node.content ?? '')
    setEditingError(null)
    if (appliedPatch && appliedPatch.nodeId !== nodeId) {
      setAppliedPatch(null)
    }
    if (aiDraftNodeId && aiDraftNodeId !== nodeId) {
      setAiDraftNodeId(null)
      setSaveKey(null)
    }
    if (syncFailure && syncFailure.nodeId !== nodeId) {
      setSyncFailure(null)
    }
    if (emptyConfirm && emptyConfirm.nodeId !== nodeId) {
      setEmptyConfirm(null)
    }
    window.requestAnimationFrame(() => scrollToChapter(nodeId))
  }

  function stopEditing() {
    setEditingId(null)
    setDraft('')
    setEditingError(null)
    setAppliedPatch(null)
    setAiDraftNodeId(null)
    setSaveKey(null)
    setSyncFailure(null)
    setEmptyConfirm(null)
    setPatchNotApplied(null)
  }

  function openAi(nodeId: string) {
    setAiNodeId(nodeId)
    setAiSession((session) => session + 1)
  }

  function runIntent(intent: PendingIntent) {
    if (intent.kind === 'edit') {
      beginEditing(intent.nodeId)
    } else if (intent.kind === 'ai') {
      openAi(intent.nodeId)
    } else if (intent.kind === 'scroll') {
      scrollToChapter(intent.nodeId)
    } else {
      stopEditing()
    }
  }

  function requestIntent(intent: PendingIntent) {
    // 只是在本章内定位时不需要拦截；切到别的章/打开 AI 才保护未保存草稿。
    const sameChapterScroll = intent.kind === 'scroll' && intent.nodeId === editingId
    if (!dirty || sameChapterScroll) {
      runIntent(intent)
      return
    }
    setPendingIntent(intent)
  }

  async function saveEditing(
    options: {
      allowEmpty?: boolean
      patchAction?: 'register' | 'discard'
    } = {},
  ): Promise<boolean> {
    if (!editingNode) {
      return true
    }
    setEditingError(null)
    setSyncFailure(null)
    setEmptyConfirm(null)
    setToastMessage(null)
    const syncMode =
      aiDraftNodeId === editingNode.id ? 'gate' : 'background'
    const idempotencyKey = saveKey ?? crypto.randomUUID()
    setSaveKey(idempotencyKey)
    try {
      const savedContent = draft.trim() ? draft : null
      const patch =
        appliedPatch && appliedPatch.nodeId === editingNode.id
          ? appliedPatch
          : null
      await updateNode.mutateAsync({
        nodeId: editingNode.id,
        payload: {
          content: savedContent,
          ledger_sync: syncMode,
          idempotency_key: idempotencyKey,
          ...(options.allowEmpty ? { allow_empty: true } : {}),
          ...(options.patchAction
            ? { patch_not_applied_action: options.patchAction }
            : {}),
          ...(patch
            ? {
                ledger_patch: patch.patch,
                patch_hash: patch.patchHash,
              }
            : {}),
        },
      })
      setAppliedPatch(null)
      setAiDraftNodeId(null)
      setSaveKey(null)
      setPatchNotApplied(null)
      await queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) })
      const suffix = options.patchAction === 'discard' ? '（补丁未登记）' : ''
      setToastMessage(
        syncMode === 'gate'
          ? `正文与台账已同步${suffix}`
          : `正文已保存，台账同步中${suffix}`,
      )
      setEditingId(null)
      setDraft('')
      return true
    } catch (error) {
      if (error instanceof ApiError && error.code === 'LEDGER_PATCH_NOT_APPLIED') {
        const rawEvents = error.details.events
        setPatchNotApplied({
          nodeId: editingNode.id,
          events: Array.isArray(rawEvents)
            ? (rawEvents as UnappliedPatchEvent[])
            : [],
        })
        setEditingError('补丁中的伏笔没有落到正文里，请选择是否仍然登记。')
        return false
      }
      if (error instanceof ApiError && error.code === 'LEDGER_SYNC_FAILED') {
        setSyncFailure({
          nodeId: editingNode.id,
          attempts: Number(error.details.attempts ?? 0),
          code: String(error.details.last_error_code ?? error.code),
          message: String(
            error.details.last_error_message ?? error.message,
          ),
          retryable: Boolean(error.details.retryable ?? error.retryable),
        })
        setEditingError('台账同步失败，正文未保存；可重试同步或复制正文。')
        return false
      }
      if (error instanceof ApiError && error.code === 'LEDGER_EXTRACTION_EMPTY') {
        setEmptyConfirm({
          nodeId: editingNode.id,
          attempts: Number(error.details.attempts ?? 0),
        })
        setEditingError('本章提取为空，请确认是否真的没有新变化。')
        return false
      }
      setEditingError(readableError(error, '保存失败，请重试'))
      return false
    }
  }

  function handlePatchNotAppliedRegister() {
    setPatchNotApplied(null)
    void saveEditing({ patchAction: 'register' })
  }

  function handlePatchNotAppliedDiscard() {
    setPatchNotApplied(null)
    void saveEditing({ patchAction: 'discard' })
  }

  function handlePatchNotAppliedCancel() {
    setPatchNotApplied(null)
    setEditingError(null)
  }

  async function handleGuardSave() {
    const intent = pendingIntent
    const saved = await saveEditing()
    if (!saved) {
      return
    }
    setPendingIntent(null)
    if (intent) {
      runIntent(intent)
    }
  }

  function handleGuardDiscard() {
    const intent = pendingIntent
    stopEditing()
    setPendingIntent(null)
    if (intent) {
      runIntent(intent)
    }
  }

  function handleGuardCancel() {
    setPendingIntent(null)
  }

  async function handleBlockedRouteSave() {
    const saved = await saveEditing()
    if (saved && blocker.state === 'blocked') {
      blocker.proceed()
    }
  }

  function handleBlockedRouteDiscard() {
    stopEditing()
    if (blocker.state === 'blocked') {
      blocker.proceed()
    }
  }

  function handleBlockedRouteCancel() {
    if (blocker.state === 'blocked') {
      blocker.reset()
    }
  }

  function handleAiApply(
    content: string,
    patch: LedgerPatch | null,
    patchHash: string | null,
  ) {
    if (!aiNode) {
      return
    }
    setEditingId(aiNode.id)
    setDraft(content)
    setEditingError(null)
    setAppliedPatch(
      patch ? { nodeId: aiNode.id, patch, patchHash } : null,
    )
    setAiDraftNodeId(aiNode.id)
    setSaveKey(null)
    setSyncFailure(null)
    setEmptyConfirm(null)
    setAiNodeId(null)
    window.requestAnimationFrame(() => scrollToChapter(aiNode.id))
  }

  async function copyDraft(): Promise<void> {
    try {
      await navigator.clipboard.writeText(draft)
      setToastMessage('正文已复制到剪贴板')
    } catch {
      setEditingError('复制失败，请手动选中正文复制')
    }
  }

  function aiActionLabel(node: StoryNode): string {
    return (node.content ?? '').trim() ? 'AI 重写本章' : 'AI 起草本章'
  }

  function displayWords(node: StoryNode): number {
    return countCharacters(editingId === node.id ? draft : node.content)
  }

  /** 标题自带「01 / 1.」序号时不再重复显示目录序号。 */
  function titleHasOrdinal(title: string): boolean {
    return /^\s*\d+\s+/.test(title) || /^\s*\d+[.、:：\-—]/.test(title)
  }

  if (treeQuery.isPending) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="mr-2 size-4 animate-spin" />
        正在加载正文…
      </div>
    )
  }

  if (treeQuery.isError) {
    return (
      <div className="flex h-64 flex-col items-center justify-center gap-3 rounded-xl border bg-card text-sm">
        <p className="text-muted-foreground">
          {readableError(treeQuery.error, '正文加载失败')}
        </p>
        <Button variant="outline" size="sm" onClick={() => void treeQuery.refetch()}>
          <RefreshCw aria-hidden="true" />
          重试
        </Button>
      </div>
    )
  }

  const isEmpty = pathNodes.length === 0
  const syncJobs = syncJobsQuery.data?.jobs ?? []

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <h2 className="text-xl font-semibold">正文</h2>
        <HelpButton section="manuscript" block="ai-rewrite" label="AI 重写" />
      </div>

      {isEmpty ? (
        <div className="flex min-h-64 flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card px-6 py-12 text-center">
          <h3 className="text-base font-semibold">还没有正文可读</h3>
          <p className="max-w-md text-sm text-muted-foreground">
            故事树里还没有节点。先在故事树写下开场，再回来通读整篇正文。
          </p>
          <Button asChild size="sm">
            <Link to={`/projects/${projectId}/tree`}>去故事树</Link>
          </Button>
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)] lg:items-start">
          <aside className="max-h-64 overflow-y-auto rounded-xl border bg-card p-3 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)]">
            <div className="px-2 py-1">
              <h3 className="text-sm font-semibold">目录</h3>
            </div>
            <ol className="mt-2 space-y-1">
              {pathNodes.map((node, index) => {
                const isActive = activeChapterId === node.id
                return (
                  <li key={node.id}>
                    <div
                      className={cn(
                        'group flex items-center gap-1 rounded-md pr-1 transition-colors',
                        isActive ? 'bg-accent' : 'hover:bg-accent/60',
                      )}
                    >
                      <button
                        type="button"
                        aria-current={isActive ? 'location' : undefined}
                        onClick={() => requestIntent({ kind: 'scroll', nodeId: node.id })}
                        className="flex min-w-0 flex-1 items-start gap-2 rounded-md px-2 py-2 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        <span className="w-5 shrink-0 pt-0.5 text-xs tabular-nums text-muted-foreground">
                          {titleHasOrdinal(node.title)
                            ? ''
                            : String(index + 1).padStart(2, '0')}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate font-medium">{node.title}</span>
                          <span className="block text-xs text-muted-foreground">
                            {displayWords(node)} 字
                          </span>
                        </span>
                      </button>
                      <button
                        type="button"
                        aria-label={`${aiActionLabel(node)}「${node.title}」`}
                        title={`${aiActionLabel(node)}「${node.title}」`}
                        onClick={() => requestIntent({ kind: 'ai', nodeId: node.id })}
                        className="rounded-md p-1.5 text-muted-foreground opacity-0 transition-opacity hover:bg-background hover:text-primary focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring group-hover:opacity-100 group-focus-within:opacity-100 max-lg:opacity-100"
                      >
                        <Sparkles className="size-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  </li>
                )
              })}
            </ol>
          </aside>

          <div className="min-w-0">
            <div className="mx-auto max-w-3xl rounded-xl border bg-card px-5 py-8 sm:px-10">
              <div className="space-y-14">
                {pathNodes.map((node, index) => {
                  const isEditing = editingId === node.id
                  const words = displayWords(node)
                  const chapterJob = findNodeJob(syncJobs, node.id)
                  return (
                    <section
                      key={node.id}
                      id={`chapter-${node.id}`}
                      className="scroll-mt-24"
                    >
                      <header className="flex flex-wrap items-start justify-between gap-2 border-b pb-3">
                        <div className="min-w-0">
                          <p className="text-xs text-muted-foreground">
                            {titleHasOrdinal(node.title)
                              ? `${words} 字`
                              : `第 ${index + 1} 章 · ${words} 字`}
                          </p>
                          <h3 className="mt-1 break-words text-xl font-semibold">
                            {node.title}
                          </h3>
                          {chapterJob && UNSYNCED_LABELS[chapterJob.status] ? (
                            <Badge
                              className="mt-2"
                              variant={
                                chapterJob.status === 'failed'
                                  ? 'destructive'
                                  : 'outline'
                              }
                              title={
                                chapterJob.last_error_message ??
                                `已尝试 ${chapterJob.attempts} 次`
                              }
                            >
                              {UNSYNCED_LABELS[chapterJob.status]}
                            </Badge>
                          ) : null}
                        </div>
                        {!isEditing ? (
                          <div className="flex shrink-0 gap-2">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => requestIntent({ kind: 'edit', nodeId: node.id })}
                            >
                              <Pencil aria-hidden="true" />
                              编辑
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => requestIntent({ kind: 'ai', nodeId: node.id })}
                            >
                              <Sparkles aria-hidden="true" />
                              {aiActionLabel(node)}
                            </Button>
                          </div>
                        ) : null}
                      </header>

                      {isEditing ? (
                        <div className="mt-4 space-y-3">
                          <Textarea
                            aria-label={`${node.title}正文`}
                            rows={14}
                            value={draft}
                            onChange={(event) => {
                              setDraft(event.target.value)
                              setEditingError(null)
                              // 改动正文视为新的保存意图；重试不再复用旧幂等键。
                              setSaveKey(null)
                            }}
                            className="min-h-[240px] text-[15px] leading-8"
                          />
                          {editingError ? (
                            <p className="text-sm text-destructive">{editingError}</p>
                          ) : null}

                          {syncFailure?.nodeId === node.id ? (
                            <div className="space-y-2 rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
                              <p>
                                台账同步失败（已尝试 {syncFailure.attempts}/3）：
                                {syncFailure.message}
                              </p>
                              <p className="text-xs">
                                错误码：{syncFailure.code}
                                {syncFailure.retryable
                                  ? ' · 可重试'
                                  : ' · 请检查模型配置'}
                              </p>
                              <div className="flex flex-wrap gap-2">
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  disabled={updateNode.isPending}
                                  onClick={() => void saveEditing()}
                                >
                                  重试同步
                                </Button>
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
                                  onClick={() => {
                                    setSyncFailure(null)
                                    setEditingError(null)
                                  }}
                                >
                                  取消
                                </Button>
                              </div>
                            </div>
                          ) : null}

                          {emptyConfirm?.nodeId === node.id ? (
                            <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                              <p>
                                本章正文较长，但台账提取结果为空（
                                {emptyConfirm.attempts}/3）。请确认本章是否真的没有新变化。
                              </p>
                              <div className="flex flex-wrap gap-2">
                                <Button
                                  type="button"
                                  size="sm"
                                  disabled={updateNode.isPending}
                                  onClick={() =>
                                    void saveEditing({ allowEmpty: true })
                                  }
                                >
                                  确认本章无变化
                                </Button>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  disabled={updateNode.isPending}
                                  onClick={() => void saveEditing()}
                                >
                                  重新提取
                                </Button>
                                <Button
                                  asChild
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                >
                                  <Link
                                    to={`/projects/${projectId}/ledger`}
                                    target="_blank"
                                  >
                                    手动补录
                                  </Link>
                                </Button>
                              </div>
                            </div>
                          ) : null}

                          <div className="flex flex-wrap items-center gap-3">
                            <span className="text-xs text-muted-foreground">
                              {dirty ? '未保存修改' : '没有修改'}
                            </span>
                            <div className="ml-auto flex gap-2">
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                disabled={updateNode.isPending}
                                onClick={() => requestIntent({ kind: 'stopEditing' })}
                              >
                                取消
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                disabled={!dirty || updateNode.isPending}
                                onClick={() => void saveEditing()}
                              >
                                {updateNode.isPending ? (
                                  <Loader2 className="animate-spin" aria-hidden="true" />
                                ) : (
                                  <Save aria-hidden="true" />
                                )}
                                {aiDraftNodeId === node.id
                                  ? updateNode.isPending
                                    ? '正在同步台账（最多 3 次）…'
                                    : '保存并同步台账'
                                  : '保存本章'}
                              </Button>
                            </div>
                          </div>
                        </div>
                      ) : (node.content ?? '').trim() ? (
                        <div className="mt-4 whitespace-pre-wrap break-words text-[15px] leading-8 text-foreground/90">
                          {node.content}
                        </div>
                      ) : (
                        <div className="mt-4 rounded-xl border border-dashed bg-muted/20 px-4 py-8 text-center">
                          <p className="text-sm text-muted-foreground">本章还没有正文。</p>
                          <div className="mt-3 flex flex-wrap justify-center gap-2">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => requestIntent({ kind: 'edit', nodeId: node.id })}
                            >
                              <Pencil aria-hidden="true" />
                              写正文
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              onClick={() => requestIntent({ kind: 'ai', nodeId: node.id })}
                            >
                              <Sparkles aria-hidden="true" />
                              {aiActionLabel(node)}
                            </Button>
                          </div>
                        </div>
                      )}
                    </section>
                  )
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      <UnsavedDialog
        open={pendingIntent !== null}
        nodeTitle={editingNode?.title}
        error={editingError}
        isSaving={updateNode.isPending}
        onCancel={handleGuardCancel}
        onDiscard={handleGuardDiscard}
        onSave={() => void handleGuardSave()}
      />

      <UnsavedDialog
        open={blocker.state === 'blocked'}
        nodeTitle={editingNode?.title}
        error={editingError}
        isSaving={updateNode.isPending}
        onCancel={handleBlockedRouteCancel}
        onDiscard={handleBlockedRouteDiscard}
        onSave={() => void handleBlockedRouteSave()}
      />

      <AiContentPreviewDialog
        key={`${aiNode?.id ?? 'none'}-${aiSession}`}
        open={aiNode !== null}
        onOpenChange={(open) => {
          if (!open) {
            setAiNodeId(null)
          }
        }}
        node={aiNode}
        mode="generate"
        title={aiNode ? aiActionLabel(aiNode) : undefined}
        onApply={handleAiApply}
      />

      <PatchNotAppliedDialog
        open={patchNotApplied !== null}
        events={patchNotApplied?.events ?? []}
        isSaving={updateNode.isPending}
        onRegister={handlePatchNotAppliedRegister}
        onDiscard={handlePatchNotAppliedDiscard}
        onCancel={handlePatchNotAppliedCancel}
      />

      <Toast message={toastMessage} />
    </div>
  )
}

interface UnsavedDialogProps {
  open: boolean
  nodeTitle: string | undefined
  error: string | null
  isSaving: boolean
  onCancel: () => void
  onDiscard: () => void
  onSave: () => void
}

function UnsavedDialog({
  open,
  nodeTitle,
  error,
  isSaving,
  onCancel,
  onDiscard,
  onSave,
}: UnsavedDialogProps) {
  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          onCancel()
        }
      }}
      title="本章有未保存修改"
      description={nodeTitle ? `「${nodeTitle}」还没保存。` : undefined}
    >
      <div className="space-y-3">
        {error ? <p className="text-sm text-destructive">{error}</p> : null}
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" disabled={isSaving} onClick={onCancel}>
            取消
          </Button>
          <Button
            type="button"
            variant="outline"
            className="text-destructive"
            disabled={isSaving}
            onClick={onDiscard}
          >
            放弃修改
          </Button>
          <Button type="button" disabled={isSaving} onClick={onSave}>
            {isSaving ? <Loader2 className="animate-spin" aria-hidden="true" /> : null}
            保存并继续
          </Button>
        </div>
      </div>
    </Dialog>
  )
}