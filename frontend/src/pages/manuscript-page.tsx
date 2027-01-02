import { useStorageScope } from '@/api/auth'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  FileText,
  List,
  Type,
  BookOpenCheck,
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
import { useStoryTree, useUpdateNode } from '@/api/tree'
import type {
  LedgerPatch,
  LedgerSyncJob,
  StoryNode,
  UnappliedPatchEvent,
} from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { AiContentPreviewDialog } from '@/components/generation/ai-content-preview-dialog'
import {AuthorPreferencesDialog} from '@/components/generation/author-preference-dialog'
import {LiteraryReviewDialog} from '@/components/manuscript/literary-review-dialog'
import {GenerationUsageDialog} from '@/components/generation/generation-usage-dialog'
import { PatchNotAppliedDialog } from '@/components/generation/patch-not-applied-dialog'
import { SaveConflict } from '@/components/tree/save-conflict'
import { DraftRecovery } from '@/components/tree/draft-recovery'
import { QuickChapter } from '@/components/tree/quick-chapter'
import { ImpactReview } from '@/components/manuscript/impact-review'
import { checkImpact } from '@/lib/chapter-impact'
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
  READING_SIZES,
  focusPrefsStorageKey,
  loadFocusPrefs,
  saveFocusPrefs,
  type FocusPrefs,
} from '@/lib/focus-prefs'
import { UNSYNCED_LABELS, findNodeJob, ledgerSyncFailureHint, ledgerSyncPartialHint, ledgerSaveMessage } from '@/lib/ledger-sync'
import { useChapterNavigation } from '@/lib/use-chapter-navigation'
import { useNodeDraft } from '@/lib/use-node-draft'
import { currentTabSessionId, loadDraft } from '@/lib/draft-store'
import { readWritingResume, writeWritingResume } from '@/lib/writing-resume'
import { countCharacters } from '@/lib/word-count'
import { cn } from '@/lib/utils'

type PendingIntent =
  | { kind: 'edit'; nodeId: string }
  | { kind: 'ai'; nodeId: string }
  | { kind: 'scroll'; nodeId: string }
  | { kind: 'stopEditing' }

/** 已带中文章号或数字序号的标题不再重复编号。 */
function titleHasOrdinal(title: string): boolean {
  return /^\s*(?:\d+(?:\s|[.、:：\-—])|第[零〇一二三四五六七八九十百千万两\d]+[章节回卷幕篇])/.test(title)
}

interface ChapterSelectProps {
  pathNodes: StoryNode[]
  activeChapterId: string | null
  requestIntent: (intent: PendingIntent) => void
}

const ChapterSelect = memo(function ChapterSelect({
  pathNodes,
  activeChapterId,
  requestIntent,
}: ChapterSelectProps) {
  return (
    <label className="sticky top-14 z-10 flex min-w-0 items-center gap-2 rounded-lg border bg-card px-3 text-sm shadow-xs md:top-24 lg:hidden">
      <List aria-hidden="true" className="size-4 shrink-0 text-primary" />
      <span className="shrink-0 text-muted-foreground">目录 · {pathNodes.length} 章</span>
      <select
        aria-label="跳转章节"
        className="h-10 min-w-0 flex-1 truncate bg-transparent text-right font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring"
        value={activeChapterId ?? pathNodes[0]?.id}
        onChange={(event) => requestIntent({ kind: 'scroll', nodeId: event.target.value })}
      >
        {pathNodes.map((node, index) => (
          <option key={node.id} value={node.id}>
            {titleHasOrdinal(node.title) ? '' : `${index + 1}. `}{node.title}
          </option>
        ))}
      </select>
    </label>
  )
})

interface ChapterTocItemProps {
  node: StoryNode
  index: number
  isActive: boolean
  words: number
  aiLabel: string
  requestIntent: (intent: PendingIntent) => void
}

/** 目录单章：memo 隔离后，输入正文只会重渲染正在编辑的那一项字数。 */
const ChapterTocItem = memo(function ChapterTocItem({
  node,
  index,
  isActive,
  words,
  aiLabel,
  requestIntent,
}: ChapterTocItemProps) {
  return (
    <li>
      <div
        className={cn(
          'group flex items-center gap-1 rounded-md pr-1 transition-colors',
          isActive ? 'bg-accent text-primary' : 'hover:bg-accent/60',
        )}
      >
        <button
          type="button"
          aria-current={isActive ? 'location' : undefined}
          onClick={() => requestIntent({ kind: 'scroll', nodeId: node.id })}
          className="flex min-w-0 flex-1 items-start gap-2 rounded-md px-2 py-2 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {!titleHasOrdinal(node.title) && (
            <span className="shrink-0 pt-0.5 text-xs tabular-nums text-muted-foreground">
              {String(index + 1).padStart(2, '0')}
            </span>
          )}
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium">{node.title}</span>
            <span className="block text-xs text-muted-foreground">
              {words} 字
            </span>
          </span>
        </button>
        <button
          type="button"
          aria-label={`${aiLabel}「${node.title}」`}
          title={`${aiLabel}「${node.title}」`}
          onClick={() => requestIntent({ kind: 'ai', nodeId: node.id })}
          className="rounded-md p-1.5 text-muted-foreground opacity-0 transition-opacity hover:bg-background hover:text-primary focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring group-hover:opacity-100 group-focus-within:opacity-100 max-lg:opacity-100"
        >
          <Sparkles className="size-3.5" aria-hidden="true" />
        </button>
      </div>
    </li>
  )
})

interface ChapterReadSectionProps {
  node: StoryNode
  index: number
  words: number
  focus: boolean
  fontSize: number
  chapterJob: LedgerSyncJob | undefined
  showReview: boolean
  impactCount: number
  aiLabel: string
  onReview: (nodeId: string) => void
  requestIntent: (intent: PendingIntent) => void
}

/**
 * 长篇阅读态的单个章节（非编辑态）。
 *
 * 用 memo 隔离：输入正文时只有正在编辑的那一章随草稿重渲染，其余章节的
 * props 不变直接跳过，逐键成本不再随章节数增长；屏幕外章节还交给浏览器
 * 的 content-visibility 跳过布局绘制。
 */
const ChapterReadSection = memo(function ChapterReadSection({
  node,
  index,
  words,
  focus,
  fontSize,
  chapterJob,
  showReview,
  impactCount,
  aiLabel,
  onReview,
  requestIntent,
}: ChapterReadSectionProps) {
  return (
    <section
      id={`chapter-${node.id}`}
      className={cn(
        'relative scroll-mt-28 md:scroll-mt-40 lg:scroll-mt-28',
        index > 0 && 'border-t border-thread pt-8 sm:pt-10',
        focus && 'scroll-mt-28 md:scroll-mt-20 lg:scroll-mt-20',
        // 屏幕外的章节交给浏览器跳过渲染，滚回时再恢复。
        index > 0 && '[content-visibility:auto] [contain-intrinsic-block-size:auto_820px]',
      )}
    >
      <header className="mb-4 flex flex-wrap items-center justify-between gap-2 sm:mb-6">
        <div className="min-w-0">
          <p className="text-xs tracking-wide text-muted-foreground">
            {titleHasOrdinal(node.title) ? `${words} 字` : `第 ${index + 1} 章 · ${words} 字`}
          </p>
          <h3 className="mt-1 font-serif text-[1.375rem] leading-snug font-semibold break-words sm:text-2xl">
            {node.title}
          </h3>
          {chapterJob && UNSYNCED_LABELS[chapterJob.status] ? (
            <Badge
              className="mt-2"
              variant={chapterJob.status === 'failed' ? 'destructive' : 'outline'}
              title={
                chapterJob.last_error_message ?? ledgerSyncPartialHint(chapterJob) ??
                `已尝试 ${chapterJob.attempts} 次`
              }
            >
              {UNSYNCED_LABELS[chapterJob.status]}{chapterJob.status === 'partial' && chapterJob.skipped > 0 ? ` · 跳过 ${chapterJob.skipped} 条` : ''}
            </Badge>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-1 text-muted-foreground max-sm:-ml-2 max-sm:[&_button]:h-9 max-sm:[&_button]:px-2 max-[22rem]:[&_svg]:hidden">
          {showReview ? (
            <Button type="button" size="sm" variant="ghost" onClick={() => onReview(node.id)}>
              <BookOpenCheck aria-hidden="true" />
              检查后文{impactCount > 0 ? ` · ${impactCount} 章` : ''}
            </Button>
          ) : null}
          <Button
            type="button"
            size="sm"
            variant="secondary"
            onClick={() => requestIntent({ kind: 'edit', nodeId: node.id })}
          >
            <Pencil aria-hidden="true" />
            编辑
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => requestIntent({ kind: 'ai', nodeId: node.id })}
          >
            <Sparkles aria-hidden="true" />
            {aiLabel}
          </Button>
        </div>
      </header>
      {(node.content ?? '').trim() ? (
        <div className="read-prose whitespace-pre-wrap break-words" style={{ fontSize }}>
          {node.content}
        </div>
      ) : (
        <div className="rounded-lg border border-dashed border-border px-4 py-8 text-center">
          <p className="text-sm text-muted-foreground">本章还没有正文。</p>
          <div className="mt-3 flex flex-wrap justify-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="secondary"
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
              {aiLabel}
            </Button>
          </div>
        </div>
      )}
    </section>
  )
})

/** 正文页：左目录 + 右全篇正文；默认阅读态，单章编辑，手动保存（设计说明 2.x）。 */
export function ManuscriptPage() {
  const { projectId = '' } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const focusNodeId = searchParams.get('node')
  const treeQuery = useStoryTree(projectId)
  const updateNode = useUpdateNode(projectId)
  const syncJobsQuery = useLedgerSyncJobs(projectId)

  // 锁定开始编辑时的版本，查询缓存刷新不能把旧草稿悄悄变成基于新版本。
  const [editingNode, setEditingNode] = useState<StoryNode | null>(null)
  const editingId = editingNode?.id ?? null
  const [draft, setDraft] = useState('')
  const [editingError, setEditingError] = useState<string | null>(null)
  const [staleEditingNodeId, setStaleEditingNodeId] = useState<string | null>(
    null,
  )
  const [pendingIntent, setPendingIntent] = useState<PendingIntent | null>(null)
  const [aiNodeId, setAiNodeId] = useState<string | null>(null)
  const [reviewId, setReviewId] = useState<string | null>(null)
  const [impact, setImpact] = useState<{ id: string; count: number } | null>(null)
  const [aiSession, setAiSession] = useState(0)
  const [preferencesOpen,setPreferencesOpen]=useState(false)
  const [literaryNodeId,setLiteraryNodeId]=useState<string|null>(null)
  const [usageOpen,setUsageOpen]=useState(false)
  const [quickParent, setQuickParent] = useState<StoryNode | null>(null)
  const [quickExisting, setQuickExisting] = useState<StoryNode | null>(null)
  const [quickCandidate, setQuickCandidate] = useState<string | null>(null)
  const storageScope=useStorageScope()
  const resumeIdentity=projectId+'|'+(storageScope??'')
  const [resume, setResume] = useState(() => readWritingResume(storageScope,projectId))
  const [resumeReady, setResumeReady] = useState(false)
  const resumeProjectRef = useRef(resumeIdentity)
  // AI 预览应用的台账补丁：只随本章草稿保存提交，取消编辑/放弃草稿即丢弃。
  const [appliedPatch, setAppliedPatch] = useState<{
    nodeId: string
    patch: LedgerPatch
    patchHash: string | null
  } | null>(null)
  // AI 替换后的保存走 gate；保存成功/取消编辑后清除。
  const [aiDraftNodeId, setAiDraftNodeId] = useState<string | null>(null)
  const [saveKey, setSaveKey] = useState<{ fingerprint: string; key: string } | null>(null)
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
    canSaveBackground: boolean
    patchAction?: 'register' | 'discard'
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
  const chapterWords = useMemo(
    () => new Map(pathNodes.map((node) => [node.id, countCharacters(node.content)])),
    [pathNodes],
  )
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

  const dirty = Boolean(editingNode) && draft !== (editingNode?.content ?? '')
  const reviewSource = pathNodes.find((item) => item.id === reviewId)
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
      (dirty || updateNode.isPending) && currentLocation.pathname !== nextLocation.pathname,
  )

  // 路由参数优先；落在旧分支的已记录位置不可复用，回到当前路径末章。
  const previousTarget = focusNodeId ?? resume?.nodeId ?? null
  const target = previousTarget && pathNodes.some(n => n.id === previousTarget) ? previousTarget
    : previousTarget && pathNodes.length ? pathNodes.at(-1)!.id : null
  const { activeChapterId, scrollToChapter, contentsRef } = useChapterNavigation(
    pathNodes.map((node) => node.id).join('|'), target,
  )

  useEffect(() => {
    if (resumeProjectRef.current !== resumeIdentity) {
      resumeProjectRef.current = resumeIdentity
      setResume(readWritingResume(storageScope,projectId))
      setResumeReady(false)
      return
    }
    if (!storageScope || !treeQuery.isSuccess || resumeReady) return
    let cancelled = false
    const restore = async () => {
      const node = resume?.mode === 'edit' && (!focusNodeId || focusNodeId === resume.nodeId)
        ? pathNodes.find(item => item.id === resume.nodeId) : undefined
      if (node) {
        const saved = await loadDraft(storageScope, projectId, node.id, currentTabSessionId())
        if (cancelled) return
        setEditingNode(node)
        // 同标签页、同服务端基线才自动恢复；旧版与其他标签页交给现有恢复提示。
        setDraft(saved?.baseContentHash === node.content_hash ? saved.content : (node.content ?? ''))
        setToastMessage(saved?.baseContentHash === node.content_hash ? '已恢复上次编辑的本地草稿' : '已恢复上次编辑位置')
      }
      if (!cancelled) setResumeReady(true)
    }
    void restore()
    return () => { cancelled = true }
    // 这里只恢复一次，服务端刷新不能强制重开编辑器。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [treeQuery.isSuccess, projectId, resumeReady,resumeIdentity,storageScope])

  useEffect(() => {
    if (!resumeReady || !activeChapterId) return
    writeWritingResume(storageScope,projectId, editingId ?? activeChapterId, editingId ? 'edit' : 'read')
  }, [resumeReady, projectId, editingId, activeChapterId,storageScope])

  useEffect(() => {
    if (!dirty && !updateNode.isPending) {
      return
    }
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => window.removeEventListener('beforeunload', handleBeforeUnload)
  }, [dirty, updateNode.isPending])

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
      if (!state || event.isComposing || event.defaultPrevented || document.querySelector('dialog[open]')) {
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

  function beginEditing(nodeId: string) {
    const node = nodeMap.get(nodeId)
    if (!node) {
      return
    }
    setEditingNode(node)
    setSaveKey(null)
    setStaleEditingNodeId(null)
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
    setSearchParams(current => { const next = new URLSearchParams(current); next.set('node', nodeId); return next }, {replace:true})
    window.requestAnimationFrame(() => scrollToChapter(nodeId))
  }

  function stopEditing() {
    setEditingNode(null)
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
      // 先让旧章退出编辑，避免按编辑器展开时的高度定位下一章。
      setSearchParams(current => { const next = new URLSearchParams(current); next.set('node', intent.nodeId); return next }, {replace:true})
      window.requestAnimationFrame(() => scrollToChapter(intent.nodeId))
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

  // 阅读态章节是 memo 组件：回调必须跨渲染保持同一引用，否则输入正文时
  // 每次 setDraft 都会让整本书的章节重新渲染。ref 在每次提交后指向最新闭包。
  const requestIntentRef = useRef(requestIntent)
  useEffect(() => {
    requestIntentRef.current = requestIntent
  })
  const stableRequestIntent = useCallback(
    (intent: PendingIntent) => requestIntentRef.current(intent),
    [],
  )

  async function saveEditing(
    options: {
      patchAction?: 'register' | 'discard'
      syncMode?: 'gate' | 'background'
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
    const syncMode = options.syncMode ?? (aiDraftNodeId === editingNode.id ? 'gate' : 'background')
    const fingerprint = JSON.stringify({ nodeId: editingNode.id, base: editingNode.content_hash, draft, syncMode, patch: appliedPatch, patchAction: options.patchAction })
    const idempotencyKey = saveKey?.fingerprint === fingerprint ? saveKey.key : crypto.randomUUID()
    setSaveKey({ fingerprint, key: idempotencyKey })
    try {
      const savedContent = draft.trim() ? draft : null
      const patch =
        appliedPatch && appliedPatch.nodeId === editingNode.id
          ? appliedPatch
          : null
      const saved = await updateNode.mutateAsync({
        nodeId: editingNode.id,
        payload: {
          content: savedContent,
          ledger_sync: syncMode,
          ledger_candidate_policy: 'safe_partial' as const,
          idempotency_key: idempotencyKey,
          base_content_hash: editingNode.content_hash,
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
      // 只分析已保存的本章和当前路径后文。初稿没有历史基线，仍可手动查词。
      if (editingNode.content && pathNodes.at(-1)?.id !== saved.id) {
        const path = pathNodes.map((item) => item.id === saved.id ? saved : item)
        const count = checkImpact(path, saved.id, editingNode.content).length
        setImpact({ id: saved.id, count })
      }
      // 已落服务端，本地草稿使命完成。
      void clearDraft()
      const suffix = options.patchAction === 'discard' ? '（补丁未登记）' : ''
      setToastMessage(
        ledgerSaveMessage(saved.ledger_sync, saved.content) + suffix,
      )
      setEditingNode(null)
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
        setEditingError('正文已变化。你的草稿已保留，请核对差异。')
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
          canSaveBackground: error.details.can_save_background === true,
          patchAction: options.patchAction,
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
    if (updateNode.isPending) return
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
    base: StoryNode,
  ) {
    if (!aiNode) {
      return
    }
    setEditingNode(base)
    setStaleEditingNodeId(null)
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
    return editingId === node.id ? draftWords : (chapterWords.get(node.id) ?? 0)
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
  const lastChapter = pathNodes.at(-1)
  const leaves = lastChapter ? nodes.filter((item) => item.parent_id === lastChapter.id) : []
  const canContinue = Boolean(lastChapter?.content?.trim() && !lastChapter.is_ending &&
    lastChapter.id === treeQuery.data?.active_node_id && !leaves.length)
  const canRetry = Boolean(lastChapter && !lastChapter.content?.trim() && lastChapter.id === treeQuery.data?.active_node_id)
  const retryCandidate = lastChapter?.content?.trim() && leaves.length === 1 && leaves[0].status === 'candidate' && leaves[0].source === 'ai' ? leaves[0] : null
  const syncJobs = syncJobsQuery.data?.jobs ?? []
  const focus = focusPrefs.focus
  // 参考栏的落点：优先正在编辑的章；保存后编辑态会退出，此时退到
  // 「当前视口所在的章」（activeChapterId），否则参考栏会在保存瞬间变空，
  // 作者正看着设定，一保存就没了——比不显示更烦。
  const referenceNode = editingNode ?? nodeMap.get(activeChapterId ?? '') ?? pathNodes[0] ?? null
  const showReference = focusPrefs.referenceOpen && !isEmpty
  const wordTotal = pathNodes.reduce((total, node) => total + displayWords(node), 0)
  const sizePicker = !isEmpty && (
    <label className="relative inline-flex h-9 items-center rounded-md border border-input bg-card text-sm text-foreground focus-within:ring-2 focus-within:ring-ring/50">
      <Type aria-hidden="true" className="pointer-events-none absolute left-2 size-4" />
      <select
        aria-label="正文字号"
        title="正文字号"
        className="h-full cursor-pointer rounded-md bg-transparent pr-1 pl-7 text-[13px] outline-none"
        value={focusPrefs.fontSize}
        onChange={(event) => updatePrefs({ fontSize: Number(event.target.value) })}
      >
        {READING_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
      </select>
    </label>
  )

  return (
    <div
      className={cn('mx-auto space-y-3 sm:space-y-4', !showReference && 'max-w-[1120px]')}
      data-writing-focus={focus || undefined}
    >
      {/*
        §3.8：专注模式下收起页头与目录，只留正文与一条细状态条。
        但**保存状态、字数、退出入口必须始终可见**——方案把「隐藏保存状态
        让用户误以为已保存」列为主要风险，所以这里不是「全屏无 UI」，
        而是「把 UI 压到一行」。
      */}
      {focus ? (
        <div className="sticky top-0 z-10 -mx-4 flex flex-wrap items-center gap-x-2 gap-y-1 border-b bg-background/95 px-4 py-2 backdrop-blur sm:-mx-6 sm:px-6">
          <Badge variant="outline" className="font-normal">
            专注
          </Badge>
          <span className="min-w-0 flex-1 truncate text-sm font-medium">
            {referenceNode?.title ?? '正文'}
          </span>
          {referenceNode ? (
            <span className="text-xs tabular-nums text-muted-foreground">
              {displayWords(referenceNode)} 字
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
          <div className="ml-auto flex items-center justify-end gap-1.5 max-sm:w-full">
            {sizePicker}
            {editingId ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-9"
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
              className="h-9"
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
              className="h-9"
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
          className="items-center max-sm:[&>div:last-child]:w-auto max-[24rem]:[&>div:last-child]:gap-1"
          meta={!isEmpty && (
            <span className="hidden text-xs tabular-nums text-muted-foreground sm:inline">
              {pathNodes.length} 章 · {wordTotal.toLocaleString('zh-CN')} 字
            </span>
          )}
          help={<HelpButton section="manuscript" block="ai-rewrite" label="AI 重写" />}
          actions={
            <>
              {sizePicker}
              <Button
                aria-label="参考栏"
                className="h-9"
                type="button"
                size="sm"
                variant="outline"
                aria-pressed={focusPrefs.referenceOpen}
                onClick={() => updatePrefs({ referenceOpen: !focusPrefs.referenceOpen })}
              >
                <PanelRight aria-hidden="true" />
                <span className="max-[24rem]:hidden">参考栏</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-9"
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
            'flex flex-col gap-2 lg:flex-row lg:items-start lg:gap-5 xl:gap-7',
            // 参考栏用 flex 而不是三列 grid：宽度是用户拖出来的像素值，
            // grid 的 fr 单位反而要在模板串里拼变量，改起来更容易错。
          )}
        >
          {!focus ? (
            <ChapterSelect
              pathNodes={pathNodes}
              activeChapterId={activeChapterId}
              requestIntent={stableRequestIntent}
            />
          ) : null}
          <aside
            aria-label="章节目录"
            className={cn(
              'sticky top-28 hidden max-h-[calc(100dvh-8rem)] w-[252px] shrink-0 flex-col overflow-hidden rounded-xl border bg-card',
              !focus && 'lg:flex',
              showReference && 'w-[212px]',
            )}
          >
            <div className="flex items-center gap-2 border-b px-4 py-3.5">
              <List aria-hidden="true" className="size-4 text-primary" />
              <h3 className="text-sm font-semibold">目录</h3>
              <span className="ml-auto text-xs tabular-nums text-muted-foreground">{pathNodes.length} 章</span>
            </div>
            <ol ref={contentsRef} className="space-y-1 overflow-y-auto p-2">
              {pathNodes.map((node, index) => (
                <ChapterTocItem
                  key={node.id}
                  node={node}
                  index={index}
                  isActive={activeChapterId === node.id}
                  words={displayWords(node)}
                  aiLabel={aiActionLabel(node)}
                  requestIntent={stableRequestIntent}
                />
              ))}
            </ol>
          </aside>

          <div className="min-w-0 flex-1">
            <div
              className={cn(
                'mx-auto max-w-[52rem] rounded-xl border bg-paper px-4 py-6 sm:px-9 sm:py-10 xl:px-14',
                // 专注模式去掉纸张边框与内边距变化，让文字尽量靠中。
                focus && 'border-transparent bg-transparent px-0 py-2 sm:py-4',
              )}
            >
              <div className="space-y-10 sm:space-y-14">
                {pathNodes.map((node, index) => {
                  const isEditing = editingId === node.id
                  const words = displayWords(node)
                  const chapterJob = findNodeJob(syncJobs, node.id)
                  if (!isEditing) {
                    return (
                      <ChapterReadSection
                        key={node.id}
                        node={node}
                        index={index}
                        words={chapterWords.get(node.id) ?? 0}
                        focus={focus}
                        fontSize={focusPrefs.fontSize}
                        chapterJob={chapterJob}
                        showReview={index < pathNodes.length - 1 && !editingId}
                        impactCount={impact?.id === node.id ? impact.count : 0}
                        aiLabel={aiActionLabel(node)}
                        onReview={setReviewId}
                        requestIntent={stableRequestIntent}
                      />
                    )
                  }
                  return (
                    <section
                      key={node.id}
                      id={`chapter-${node.id}`}
                      className={cn(
                        'relative scroll-mt-28 md:scroll-mt-40 lg:scroll-mt-28',
                        index > 0 && 'border-t border-thread pt-8 sm:pt-10',
                        focus && 'scroll-mt-28 md:scroll-mt-20 lg:scroll-mt-20',
                      )}
                    >
                      <header className="mb-4 flex flex-wrap items-center justify-between gap-2 sm:mb-6">
                        <div className="min-w-0">
                          <p className="text-xs tracking-wide text-muted-foreground">
                            {titleHasOrdinal(node.title)
                              ? `${words} 字`
                              : `第 ${index + 1} 章 · ${words} 字`}
                          </p>
                          <h3 className="mt-1 font-serif text-[1.375rem] leading-snug font-semibold break-words sm:text-2xl">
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
                                chapterJob.last_error_message ?? ledgerSyncPartialHint(chapterJob) ??
                                `已尝试 ${chapterJob.attempts} 次`
                              }
                            >
                              {UNSYNCED_LABELS[chapterJob.status]}{chapterJob.status === 'partial' && chapterJob.skipped > 0 ? ` · 跳过 ${chapterJob.skipped} 条` : ''}
                            </Badge>
                          ) : null}
                        </div>
                      </header>

                      {isEditing ? (
                        <div className="mt-4 space-y-3">
                          <Textarea
                            autoFocus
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
                            style={{ fontSize: focusPrefs.fontSize }}
                            className="min-h-[260px] font-serif leading-[1.95]"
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
                            <SaveConflict
                              projectId={projectId}
                              nodeId={node.id}
                              draft={draft}
                              onCompare={(latest) => {
                                setEditingNode(latest)
                                setSaveKey(null)
                                setStaleEditingNodeId(null)
                                setEditingError(null)
                              }}
                            />
                          ) : null}

                          {syncFailure?.nodeId === node.id ? (
                            <Callout tone="danger">
                              <p>
                                台账同步失败，正文未保存（已尝试 {syncFailure.attempts || 1} 次）：
                                {syncFailure.message}
                              </p>
                              <p className="mt-1 text-xs opacity-80">
                                {syncFailure.code}
                                {ledgerSyncFailureHint(syncFailure.code, syncFailure.retryable)}
                              </p>
                              <div className="mt-2.5 flex flex-wrap gap-2">
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  disabled={updateNode.isPending}
                                  onClick={() => void saveEditing({ patchAction: syncFailure.patchAction })}
                                >
                                  重试同步
                                </Button>
                                {syncFailure.canSaveBackground && saveKey ? <Button type="button" variant="outline" size="sm" disabled={updateNode.isPending}
                                  onClick={() => {
                                    if (window.confirm('先保存当前正文并安排后台台账同步？这不会跳过冲突检查。')) void saveEditing({ syncMode: 'background', patchAction: syncFailure.patchAction })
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

                          <div className="sticky bottom-0 z-[1] flex flex-wrap items-center gap-2 border-t bg-card/95 py-2 backdrop-blur">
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
                      ) : null}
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
            <div className="hidden self-stretch lg:block">
              <div className={cn('sticky', focus ? 'top-16' : 'top-28')}>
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

      {!isEmpty && !editingId ? (
        <div className="flex flex-wrap justify-center gap-2 rounded-lg border bg-card p-3">
          {canRetry && lastChapter ? <Button type="button" onClick={() => setQuickExisting(lastChapter)}>
            <Sparkles aria-hidden="true" /> 继续试写本章
          </Button> : null}
          {retryCandidate && lastChapter ? <Button type="button" variant="outline" onClick={() => { setQuickCandidate(retryCandidate.id); setQuickParent(lastChapter) }}>
            继续试写已有方向
          </Button> : null}
          {canContinue && lastChapter ? <Button type="button" onClick={() => setQuickParent(lastChapter)}>
            <Sparkles aria-hidden="true" /> 接着写
          </Button> : null}
          {pathNodes.some((item) => item.content?.trim()) ? <Button asChild variant="outline">
            <Link to={`/projects/${projectId}/shots`}>制作分镜</Link>
          </Button> : null}
        </div>
      ) : null}
      {!isEmpty ? <details className="rounded-lg border p-3 text-sm">
        <summary className="cursor-pointer text-muted-foreground">作者工具 · 偏好、文学审稿、生成记录</summary>
        <div className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={()=>setPreferencesOpen(true)}>作者偏好</Button>
          <Button size="sm" variant="outline" disabled={Boolean(editingId) || !referenceNode?.content?.trim()} onClick={()=>setLiteraryNodeId(referenceNode?.id??null)}>文学审稿</Button>
          <Button size="sm" variant="outline" onClick={()=>setUsageOpen(true)}>生成记录</Button>
        </div>
      </details> : null}
      {quickParent || quickExisting ? <QuickChapter projectId={projectId} parent={quickParent}
        existingNode={quickExisting ?? undefined} candidateId={quickCandidate ?? undefined}
        onClose={() => {setQuickParent(null); setQuickExisting(null); setQuickCandidate(null)}}
        onSaved={(node) => {
          setQuickParent(null)
          setQuickExisting(null)
          setQuickCandidate(null)
          void treeQuery.refetch().then(() => window.requestAnimationFrame(() => scrollToChapter(node.id)))
        }}
      /> : null}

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
            onFocusChapter={(nodeId) => {
              updatePrefs({ referenceOpen: false })
              requestIntent({ kind: 'scroll', nodeId })
            }}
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

      {reviewSource && !editingId ? (
        <ImpactReview
          key={reviewSource.id}
          source={reviewSource}
          path={pathNodes}
          onClose={() => setReviewId(null)}
          onEdit={(target, suggestion) => {
            setReviewId(null)
            beginEditing(target.id)
            if (suggestion !== undefined) {
              setEditingNode(target)
              setDraft(suggestion)
              setAiDraftNodeId(target.id)
            }
          }}
        />
      ) : null}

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

      <AuthorPreferencesDialog open={preferencesOpen} onOpenChange={setPreferencesOpen} projectId={projectId} nodeId={editingId??activeChapterId??undefined} contextText={[referenceNode?.title,referenceNode?.summary,referenceNode?.core].filter(Boolean).join(' ')}/>
      <GenerationUsageDialog open={usageOpen} onOpenChange={setUsageOpen} projectId={projectId}/>
      {literaryNodeId && nodeMap.has(literaryNodeId)? <LiteraryReviewDialog key={literaryNodeId} open node={nodeMap.get(literaryNodeId)!}
        onOpenChange={open=>{if(!open)setLiteraryNodeId(null)}} onAdopt={text=>{
          const base=nodeMap.get(literaryNodeId)
          if(!base || editingId) return
          setLiteraryNodeId(null);beginEditing(base.id);setDraft(text);setAiDraftNodeId(base.id)
        }}/>:null}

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