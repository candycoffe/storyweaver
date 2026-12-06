import { useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  FileText,
  Loader2,
  Maximize2,
  Minimize2,
  PanelRight,
  Pencil,
  RefreshCw,
  Save,
  Sparkles,
} from 'lucide-react'
import {
  Link,
  useBlocker,
  useParams,
  useSearchParams,
} from 'react-router-dom'

import { ApiError } from '@/api/http'
import { useLedgerSyncJobs } from '@/api/ledger'
import { useProject } from '@/api/projects'
import { treeQueryKey, useStoryTree, useUpdateNode } from '@/api/tree'
import type {
  LedgerPatch,
  StoryNode,
  UnappliedPatchEvent,
} from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { AiContentPreviewDialog } from '@/components/generation/ai-content-preview-dialog'
import { PatchNotAppliedDialog } from '@/components/generation/patch-not-applied-dialog'
import { DraftRecovery } from '@/components/tree/draft-recovery'
import { ReferencePanel } from '@/components/manuscript/reference-panel'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout, EmptyState } from '@/components/ui/callout'
import { Dialog } from '@/components/ui/dialog'
import { PageHeader } from '@/components/ui/page-header'
import { Textarea } from '@/components/ui/textarea'
import { Toast } from '@/components/ui/toast'
import { readableError } from '@/lib/errors'
import {
  focusPrefsStorageKey,
  loadFocusPrefs,
  saveFocusPrefs,
  type FocusPrefs,
} from '@/lib/focus-prefs'
import { UNSYNCED_LABELS, findNodeJob } from '@/lib/ledger-sync'
import { useNodeDraft } from '@/lib/use-node-draft'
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
  const [staleEditingNodeId, setStaleEditingNodeId] = useState<string | null>(
    null,
  )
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
  const nodes = useMemo(() => treeQuery.data?.nodes ?? [], [treeQuery.data?.nodes])
  const nodeMap = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes])
  const pathNodes = useMemo(() => {
    const path = treeQuery.data?.active_path ?? []
    return path
      .map((nodeId) => nodeMap.get(nodeId))
      .filter((node): node is StoryNode => Boolean(node))
  }, [nodeMap, treeQuery.data?.active_path])

  // §3.8 专注模式与参考栏：偏好存本地，跨标签页同步。
  const [focusPrefs, setFocusPrefs] = useState<FocusPrefs>(loadFocusPrefs)
  // 专注状态条上的字数：纯派生值，不进 state（用 effect 同步 state 会多一次渲染）。
  const draftWords = editingId ? countCharacters(draft) : 0
  const projectQuery = useProject(projectId)

  function updatePrefs(patch: Partial<FocusPrefs>) {
    setFocusPrefs((previous) => {
      const next = { ...previous, ...patch }
      saveFocusPrefs(next)
      return next
    })
  }

  // 别的标签页改了布局：跟上，否则同一项目开两个窗口会各显示一套。
  useEffect(() => {
    const key = focusPrefsStorageKey()
    const handleStorage = (event: StorageEvent) => {
      if (event.key !== key && event.key !== null) {
        return
      }
      setFocusPrefs(loadFocusPrefs())
    }
    window.addEventListener('storage', handleStorage)
    return () => window.removeEventListener('storage', handleStorage)
  }, [])

  const editingNode = editingId ? nodeMap.get(editingId) : undefined
  const dirty = Boolean(editingNode) && draft !== (editingNode?.content ?? '')
  const aiNode = aiNodeId ? (nodeMap.get(aiNodeId) ?? null) : null

  // 方案 §3.5 / §9.3：长篇写作主入口同样要能恢复未保存的正文。
  // 只在进入编辑态时启用，避免把每个节点的空 draft 都写成草稿。
  const draftState = useNodeDraft({
    projectId,
    nodeId: editingId,
    content: draft,
    officialContent: editingNode?.content ?? null,
    officialHash: editingNode?.content_hash ?? null,
    enabled: Boolean(editingId && editingNode) && !updateNode.isPending,
  })
  const clearDraft = draftState.clear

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

  // §3.8 快捷键。方案验收要求「键盘可进入/退出」。
  //
  // 三个键的分工：
  //   - Ctrl/Cmd+Shift+F 切换专注（F 是 focus；加 Shift 是为了不和浏览器
  //     自带的 Ctrl+F 查找冲突）。
  //   - Esc 退出专注。但编辑中也按 Esc 通常是「取消编辑」，所以当弹窗开着、
  //     或有未保存修改要走确认流程时，让别处先处理，这里只负责「专注态」。
  //   - Ctrl/Cmd+S 保存本章。必须 preventDefault，否则会弹浏览器的「保存网页」。
  //
  // 用 ref 拿最新的处理函数，避免每次都重新绑事件（重新绑会丢掉正在按下的键）。
  // 在 effect 里写 ref 而不是渲染期直接赋值：渲染期改 ref 是副作用，React
  // 严格模式下会被判为不安全；而键盘事件只会在渲染提交之后才可能触发。
  const shortcutRef = useRef<{
    focus: boolean
    editing: boolean
    dirty: boolean
    saving: boolean
    blocking: boolean
    toggleFocus: () => void
    save: () => void
  } | null>(null)

  useEffect(() => {
    shortcutRef.current = {
      focus: focusPrefs.focus,
      editing: Boolean(editingId),
      dirty,
      saving: updateNode.isPending,
      blocking:
        pendingIntent !== null || patchNotApplied !== null || blocker.state === 'blocked',
      toggleFocus: () => {
        // 只切专注本身。参考栏是独立开关：普通布局里也有它，
        // 退出专注时顺手关掉等于每次都要重新打开一次。
        updatePrefs({ focus: !focusPrefs.focus })
      },
      save: () => {
        if (editingId && dirty && !updateNode.isPending) {
          void saveEditing()
        }
      },
    }
  })

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      const state = shortcutRef.current
      if (!state) {
        return
      }
      const mod = event.metaKey || event.ctrlKey
      if (mod && event.shiftKey && (event.key === 'f' || event.key === 'F')) {
        event.preventDefault()
        state.toggleFocus()
        return
      }
      if (mod && !event.shiftKey && (event.key === 's' || event.key === 'S')) {
        if (!state.editing) {
          return
        }
        event.preventDefault()
        state.save()
        return
      }
      if (event.key === 'Escape' && state.focus && !state.blocking) {
        // 有未保存修改时不在这里替他决定：交给已有的确认弹窗链路。
        if (state.dirty && state.editing) {
          return
        }
        event.preventDefault()
        state.toggleFocus()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [])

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
      patchAction?: 'register' | 'discard'
    } = {},
  ): Promise<boolean> {
    if (!editingNode) {
      return true
    }
    if (updateNode.isPending) {
      return false
    }
    setEditingError(null)
    setStaleEditingNodeId(null)
    setSyncFailure(null)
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
          ...(draft.trim() !== (editingNode.content ?? '').trim()
            ? { base_content_hash: editingNode.content_hash }
            : {}),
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
      // 已落服务端，本地草稿使命完成。
      void clearDraft()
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
      if (error instanceof ApiError && error.code === 'NODE_CONTENT_STALE') {
        setStaleEditingNodeId(editingNode.id)
        setEditingError('正文已被其他操作修改，请刷新后再保存。')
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
      <Callout
        tone="danger"
        action={
          <Button variant="outline" size="sm" onClick={() => void treeQuery.refetch()}>
            <RefreshCw aria-hidden="true" />
            重试
          </Button>
        }
      >
        {readableError(treeQuery.error, '正文加载失败')}
      </Callout>
    )
  }

  const isEmpty = pathNodes.length === 0
  const syncJobs = syncJobsQuery.data?.jobs ?? []
  const focus = focusPrefs.focus
  // 参考栏的落点：优先正在编辑的章；保存后编辑态会退出，此时退到
  // 「当前视口所在的章」（activeChapterId），否则参考栏会在保存瞬间变空，
  // 作者正看着设定，一保存就没了——比不显示更烦。
  const referenceNode = editingNode ?? nodeMap.get(activeChapterId ?? '') ?? null
  const showReference = focusPrefs.referenceOpen && !isEmpty

  return (
    <div className="space-y-4">
      {/*
        §3.8：专注模式下收起页头与目录，只留正文与一条细状态条。
        但**保存状态、字数、退出入口必须始终可见**——方案把「隐藏保存状态
        让用户误以为已保存」列为主要风险，所以这里不是「全屏无 UI」，
        而是「把 UI 压到一行」。
      */}
      {focus ? (
        <div className="sticky top-14 z-10 -mx-4 flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b bg-background/95 px-4 py-2 backdrop-blur sm:-mx-6 sm:px-6">
          <Badge variant="outline" className="font-normal">
            专注
          </Badge>
          <span className="min-w-0 truncate text-sm font-medium">
            {referenceNode?.title ?? '正文'}
          </span>
          {referenceNode ? (
            <span className="text-xs tabular-nums text-muted-foreground">
              {draftWords} 字
            </span>
          ) : null}
          <span
            className={cn(
              'text-xs',
              dirty ? 'font-medium text-warning-foreground' : 'text-muted-foreground',
            )}
          >
            {editingId
              ? dirty
                ? '未保存的草稿'
                : '已保存'
              : '未进入编辑'}
          </span>
          <div className="ml-auto flex items-center gap-1.5">
            {editingId ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-7"
                disabled={!dirty || updateNode.isPending}
                onClick={() => void saveEditing()}
              >
                {updateNode.isPending ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : (
                  <Save aria-hidden="true" />
                )}
                保存
              </Button>
            ) : null}
            <Button
              type="button"
              size="sm"
              variant={showReference ? 'secondary' : 'ghost'}
              className="h-7"
              aria-pressed={showReference}
              aria-label={showReference ? '收起参考栏' : '打开参考栏'}
              onClick={() => updatePrefs({ referenceOpen: !showReference })}
            >
              <PanelRight aria-hidden="true" />
              <span className="hidden sm:inline">参考</span>
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="h-7"
              aria-label="退出专注模式"
              title="退出专注模式（Esc）"
              onClick={() => updatePrefs({ focus: false })}
            >
              <Minimize2 aria-hidden="true" />
              <span className="hidden sm:inline">退出专注</span>
            </Button>
          </div>
        </div>
      ) : (
        <PageHeader
          title="正文"
          help={<HelpButton section="manuscript" block="ai-rewrite" label="AI 重写" />}
          actions={
            <>
              <Button
                type="button"
                size="sm"
                variant="outline"
                aria-pressed={focusPrefs.referenceOpen}
                onClick={() => updatePrefs({ referenceOpen: !focusPrefs.referenceOpen })}
              >
                <PanelRight aria-hidden="true" />
                参考栏
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                title="专注模式（Ctrl/Cmd+Shift+F）"
                onClick={() => updatePrefs({ focus: true })}
              >
                <Maximize2 aria-hidden="true" />
                专注
              </Button>
            </>
          }
        />
      )}

      {isEmpty ? (
        <EmptyState
          icon={FileText}
          title="还没有正文"
          description="故事树里还没有节点，先写下开场。"
        >
          <Button asChild size="sm">
            <Link to={`/projects/${projectId}/tree`}>去故事树</Link>
          </Button>
        </EmptyState>
      ) : (
        <div
          className={cn(
            'flex flex-col gap-6 lg:flex-row lg:items-start',
            // 参考栏用 flex 而不是三列 grid：宽度是用户拖出来的像素值，
            // grid 的 fr 单位反而要在模板串里拼变量，改起来更容易错。
          )}
        >
          {/* 专注模式下目录让位：它的价值是「跳章」，而专注就是在一章里。
              用 `hidden` 而不是不渲染——保留 DOM，避免滚动监听里的 id 查不到。 */}
          <aside
            className={cn(
              'max-h-64 w-full overflow-y-auto rounded-xl border bg-card p-2.5',
              focus ? 'hidden' : 'lg:sticky lg:top-28 lg:max-h-[calc(100vh-9rem)]',
              // 普通模式下目录是固定窄栏；开了参考栏后仍保持这个宽度。
              !showReference && 'lg:w-[260px] lg:shrink-0',
              showReference && !focus && 'lg:w-[220px] lg:shrink-0',
            )}
          >
            <div className="px-2 py-1.5">
              <h3 className="text-xs font-medium tracking-wide text-muted-foreground">目录</h3>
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

          <div className="min-w-0 flex-1">
            <div
              className={cn(
                'mx-auto max-w-[44rem] rounded-xl border bg-[var(--paper)] px-5 py-9 sm:px-11 sm:py-12',
                // 专注模式去掉纸张边框与内边距变化，让文字尽量靠中。
                focus && 'border-transparent bg-transparent py-2 sm:py-4',
              )}
            >
              <div className="space-y-16">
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
                      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="text-[11px] tracking-wide text-muted-foreground/80 uppercase">
                            {titleHasOrdinal(node.title)
                              ? `${words} 字`
                              : `第 ${index + 1} 章 · ${words} 字`}
                          </p>
                          <h3 className="mt-1.5 font-serif text-2xl leading-snug font-semibold break-words">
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
                            disabled={updateNode.isPending}
                            onChange={(event) => {
                              setDraft(event.target.value)
                              setEditingError(null)
                              // 改动正文视为新的保存意图；重试不再复用旧幂等键。
                              setSaveKey(null)
                            }}
                            className="min-h-[260px] font-serif text-[1.0625rem] leading-[2]"
                          />
                          <DraftRecovery
                            projectId={projectId}
                            nodeId={node.id}
                            officialContent={node.content ?? null}
                            officialHash={node.content_hash ?? null}
                            draft={draftState.draft}
                            otherTabs={draftState.otherTabs}
                            storageNotice={draftState.storageNotice}
                            onRecover={(content) => {
                              setDraft(content)
                              setEditingError(null)
                              setSaveKey(null)
                            }}
                            onDiscarded={() => draftState.refresh()}
                          />
                          {editingError ? (
                            <p className="text-sm text-destructive">{editingError}</p>
                          ) : null}
                          {staleEditingNodeId === node.id ? (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => window.location.reload()}
                            >
                              刷新页面
                            </Button>
                          ) : null}

                          {syncFailure?.nodeId === node.id ? (
                            <Callout tone="danger">
                              <p>
                                台账同步失败（已尝试 {syncFailure.attempts}/3）：
                                {syncFailure.message}
                              </p>
                              <p className="mt-1 text-xs opacity-80">
                                {syncFailure.code}
                                {syncFailure.retryable ? ' · 可重试' : ' · 请检查模型配置'}
                              </p>
                              <div className="mt-2.5 flex flex-wrap gap-2">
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
                            </Callout>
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
                                {updateNode.isPending
                                  ? '保存中…'
                                  : aiDraftNodeId === node.id
                                    ? '保存并同步台账'
                                    : '保存本章'}
                              </Button>
                            </div>
                          </div>
                        </div>
                      ) : (node.content ?? '').trim() ? (
                        <div className="read-prose whitespace-pre-wrap break-words">
                          {node.content}
                        </div>
                      ) : (
                        <div className="rounded-lg border border-dashed border-border px-4 py-8 text-center">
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

          {/* §3.8 参考栏：宽屏常驻、窄屏抽屉。
              它严格只读——参考栏里一旦能编辑，就会变成第二份需要同步的
              故事事实，而项目已明确「设定只有一份，在设置页」。 */}
          {showReference ? (
            <div className="hidden lg:block">
              <div className="sticky top-28">
                <ReferencePanel
                  projectId={projectId}
                  node={referenceNode}
                  pathNodes={pathNodes}
                  storyBible={projectQuery.data?.story_bible ?? null}
                  width={focusPrefs.referenceWidth}
                  onWidthChange={(next) => updatePrefs({ referenceWidth: next })}
                  onClose={() => updatePrefs({ referenceOpen: false })}
                  variant="sidebar"
                  onFocusChapter={(nodeId) => requestIntent({ kind: 'scroll', nodeId })}
                />
              </div>
            </div>
          ) : null}
        </div>
      )}

      {/* 窄屏参考栏走抽屉：方案验收要求「窄屏可切换为抽屉模式」。 */}
      {showReference ? (
        <div className="lg:hidden">
          <ReferencePanel
            projectId={projectId}
            node={referenceNode}
            pathNodes={pathNodes}
            storyBible={projectQuery.data?.story_bible ?? null}
            width={focusPrefs.referenceWidth}
            onWidthChange={(next) => updatePrefs({ referenceWidth: next })}
            onClose={() => updatePrefs({ referenceOpen: false })}
            variant="drawer"
            onFocusChapter={(nodeId) => requestIntent({ kind: 'scroll', nodeId })}
          />
        </div>
      ) : null}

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