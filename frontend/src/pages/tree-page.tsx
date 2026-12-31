import { useEffect, useRef, useState } from 'react'
import { useUnsavedNavigationGuard } from '@/lib/unsaved-navigation'
import type {
  CSSProperties,
  KeyboardEvent as ReactKeyboardEvent,
  PointerEvent as ReactPointerEvent,
} from 'react'
import {
  Eye,
  EyeOff,
  Flag,
  GitBranch,
  GripVertical,
  Loader2,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Sparkles,
} from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { useProject, useProjectList } from '@/api/projects'
import {
  useDeleteNode,
  useDiscardOpening,
  useGenerateCandidates,
  useSelectNode,
  useSetEnding,
  useStoryTree,
  useNodeDetail,
} from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { CandidatePanel } from '@/components/tree/candidate-panel'
import { GenerateCandidatesDialog, NewNodeDialog } from '@/components/tree/node-dialogs'
import { NodeDetailPanel } from '@/components/tree/node-detail-panel'
import { OpeningCandidates } from '@/components/tree/opening-candidates'
import { QuickChapter } from '@/components/tree/quick-chapter'
import { TreeCanvas } from '@/components/tree/tree-canvas'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Callout, EmptyState } from '@/components/ui/callout'
import { Dialog } from '@/components/ui/dialog'
import { readableError } from '@/lib/errors'
import { useDraftPrune } from '@/lib/use-node-draft'
import { cn } from '@/lib/utils'

interface InspectorPrefs {
  width: number
  hidden: boolean
  canvasHidden: boolean
}

const INSPECTOR_STORAGE_KEY = 'storyweaver.tree.inspector'
const INSPECTOR_DEFAULT_WIDTH = 360
const INSPECTOR_MIN_WIDTH = 280
const INSPECTOR_MAX_WIDTH = 1600

function clampInspectorWidth(value: number): number {
  return Math.min(INSPECTOR_MAX_WIDTH, Math.max(INSPECTOR_MIN_WIDTH, Math.round(value)))
}

function loadInspectorPrefs(): InspectorPrefs {
  const fallback: InspectorPrefs = {
    width: INSPECTOR_DEFAULT_WIDTH,
    hidden: false,
    canvasHidden: false,
  }
  try {
    const raw = window.localStorage.getItem(INSPECTOR_STORAGE_KEY)
    if (!raw) {
      return fallback
    }
    const parsed = JSON.parse(raw) as Partial<InspectorPrefs>
    const hidden = parsed.hidden === true
    return {
      width:
        typeof parsed.width === 'number' && Number.isFinite(parsed.width)
          ? clampInspectorWidth(parsed.width)
          : fallback.width,
      hidden,
      // 至少保留画布或侧栏之一可见。
      canvasHidden: parsed.canvasHidden === true && !hidden,
    }
  } catch {
    return fallback
  }
}

/** 故事树页：React Flow 画布 + 节点详情 + 候选分支（设计说明 2.2）。 */
export function TreePage() {
  const { projectId = '' } = useParams()
  // 12.14：大纲页的节点名链接带 ?node=<id>，进来后直接选中并展开详情。
  const [searchParams, setSearchParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const focusNodeId = searchParams.get('node')
  const treeQuery = useStoryTree(projectId, true)
  const projectQuery = useProject(projectId)
  const selectNode = useSelectNode(projectId)
  const setEnding = useSetEnding(projectId)
  const deleteNode = useDeleteNode(projectId)
  const generateCandidates = useGenerateCandidates(projectId)
  const discardOpening = useDiscardOpening(projectId)

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(focusNodeId)
  const [editState, setEditState] = useState({ dirty: false, saving: false })
  useUnsavedNavigationGuard(editState.dirty, editState.saving, '故事树')
  function allowSwitch() {
    if (editState.saving) { window.alert('正在保存节点，请等待保存结果。'); return false }
    return !editState.dirty || window.confirm('当前节点有未保存修改，确定放弃并切换？')
  }
  const [newNodeOpen, setNewNodeOpen] = useState(false)
  const [newNodeParent, setNewNodeParent] = useState<StoryNode | null>(null)
  const [generateOpen, setGenerateOpen] = useState(false)
  const [quickOpen, setQuickOpen] = useState(() => searchParams.get('start') === 'opening' && location.state?.startOpening === true)
  const [quickCandidate, setQuickCandidate] = useState<string | null>(null)
  const openingConsumed = useRef(false)
  const [discardConfirmOpen, setDiscardConfirmOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<StoryNode | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  // 12.14：从大纲页点节点名进来（?node=<id>）时，侧栏即使上次被隐藏也要展开。
  const [inspector, setInspector] = useState<InspectorPrefs>(() => {
    const prefs = loadInspectorPrefs()
    return focusNodeId && prefs.hidden ? { ...prefs, hidden: false } : prefs
  })
  const [isResizing, setIsResizing] = useState(false)
  const splitRef = useRef<HTMLDivElement>(null)
  const candidateSectionRef = useRef<HTMLDivElement>(null)
  const [candidateFocusToken, setCandidateFocusToken] = useState(0)

  useEffect(() => {
    if (isResizing) {
      return
    }
    try {
      window.localStorage.setItem(INSPECTOR_STORAGE_KEY, JSON.stringify(inspector))
    } catch {
      // 本地存储不可用时仅影响持久化，不影响页面使用。
    }
  }, [inspector, isResizing])

  const nodes = treeQuery.data?.nodes ?? []
  const openingCandidates = treeQuery.data?.opening_candidates ?? []
  const activePath = treeQuery.data?.active_path ?? []
  const activeNodeId = treeQuery.data?.active_node_id ?? null
  const nodeCount = treeQuery.data?.node_count ?? 0

  useEffect(() => {
    if (!treeQuery.isSuccess || searchParams.get('start') !== 'opening' || openingConsumed.current) return
    openingConsumed.current = true
    const next = new URLSearchParams(searchParams)
    next.delete('start')
    // 只消费作品库或设置页的明确点击；后端与快捷准备钩子二次检查树。
    setSearchParams(next, { replace: true, state: null })
  }, [treeQuery.isSuccess, treeQuery.data?.opening_placeholder_id, nodes.length, searchParams, location.state, setSearchParams])

  // 方案 §9.3：节点/项目删除时清理孤儿草稿。传 null 表示"还没加载到"，
  // 此时不能清——否则一次加载失败就会把作者所有本地草稿清空。
  //
  // 项目清单必须给「全部项目」而不只是当前项目：只传当前项目的话，打开任意
  // 项目的树页都会把其他项目的草稿当成孤儿删掉（方案 §3.5 验收要求多项目
  // 草稿互不串用，删掉比串用更糟）。节点清单只给当前项目的。
  const projectsQuery = useProjectList({ includeArchived: true })
  useDraftPrune(
    projectsQuery.isSuccess
      ? projectsQuery.data.items.map((item) => item.id)
      : null,
    treeQuery.isSuccess && projectId
      ? { [projectId]: nodes.map((item) => item.id) }
      : null,
  )

  // 没有主动选中（或选中的节点已被删）时，详情面板回落到当前路径末端。
  const selectedNode =
    nodes.find((node) => node.id === selectedNodeId) ??
    nodes.find((node) => node.id === activeNodeId)
  // 候选节点可回到父节点继续编辑；父节点已被删或为占位根时不存在，不显示返回。
  const detail = useNodeDetail(projectId, selectedNode?.id)
  const selectedParent = selectedNode?.parent_id
    ? (nodes.find((node) => node.id === selectedNode.parent_id) ?? null)
    : null
  const candidates = selectedNode
    ? nodes.filter((node) => node.parent_id === selectedNode.id && node.status === 'candidate')
    : []

  function openNewNode(parent: StoryNode | null) {
    if (!allowSwitch()) return
    setNewNodeParent(parent)
    setNewNodeOpen(true)
  }

  /** 显式聚焦节点/候选时自动展开详情，避免在隐藏状态下“点了没反应”。 */
  function showInspector() {
    setInspector((current) => (current.hidden ? { ...current, hidden: false } : current))
  }

  /** 生成候选后把侧栏滚到「候选分支」区；侧栏隐藏时先展开。 */
  function focusCandidates() {
    setInspector((current) => (current.hidden ? { ...current, hidden: false } : current))
    setCandidateFocusToken((token) => token + 1)
  }

  useEffect(() => {
    if (candidateFocusToken === 0 || inspector.hidden) {
      return
    }
    const frame = window.requestAnimationFrame(() => {
      candidateSectionRef.current?.scrollIntoView({
        behavior: 'smooth',
        block: 'start',
      })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [candidateFocusToken, inspector.hidden])

  /** 候选生成的提示：跳过数 + 大纲回退说明（只提示不阻断）。 */
  function candidateNotice(skipped: number, warnings: string[]): string | null {
    const parts = [
      skipped > 0 ? `已跳过 ${skipped} 条不合格候选，其余已生成。` : null,
      ...(warnings ?? []),
    ].filter((item): item is string => Boolean(item))
    return parts.length > 0 ? parts.join(' ') : null
  }

  function currentMaxInspectorWidth(): number {
    const containerWidth = splitRef.current?.getBoundingClientRect().width ?? 1400
    return Math.max(
      INSPECTOR_MIN_WIDTH,
      Math.min(INSPECTOR_MAX_WIDTH, Math.round(containerWidth * 0.75)),
    )
  }

  function toggleSidebar() {
    if (!inspector.hidden && !allowSwitch()) return
    setInspector((current) => {
      if (current.hidden) {
        return { ...current, hidden: false }
      }
      // 侧栏和画布至少保留一个可见。
      return {
        ...current,
        hidden: true,
        canvasHidden: current.canvasHidden ? false : current.canvasHidden,
      }
    })
  }

  function toggleCanvas() {
    setInspector((current) => {
      if (current.canvasHidden) {
        return { ...current, canvasHidden: false }
      }
      return {
        ...current,
        canvasHidden: true,
        hidden: current.hidden ? false : current.hidden,
      }
    })
  }

  function handleCanvasSelectNode(nodeId: string) {
    if (nodeId !== selectedNode?.id && !allowSwitch()) return
    setSelectedNodeId(nodeId)
    showInspector()
  }

  function handleEditCandidate(node: StoryNode) {
    if (node.id !== selectedNode?.id && !allowSwitch()) return
    setSelectedNodeId(node.id)
    showInspector()
  }

  function handleNodeCreated(node: StoryNode) {
    setSelectedNodeId(node.id)
    showInspector()
  }

  function resetInspectorWidth() {
    setInspector((current) => ({ ...current, width: INSPECTOR_DEFAULT_WIDTH }))
  }

  function handleResizeKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    const step = event.shiftKey ? 48 : 16
    if (event.key === 'ArrowLeft') {
      event.preventDefault()
      setInspector((current) => ({
        ...current,
        width: Math.min(
          clampInspectorWidth(current.width + step),
          currentMaxInspectorWidth(),
        ),
      }))
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      setInspector((current) => ({
        ...current,
        width: clampInspectorWidth(current.width - step),
      }))
    } else if (event.key === 'Home') {
      event.preventDefault()
      resetInspectorWidth()
    } else if (event.key === 'End') {
      event.preventDefault()
      setInspector((current) => ({
        ...current,
        width: currentMaxInspectorWidth(),
      }))
    }
  }

  function handleResizeStart(event: ReactPointerEvent<HTMLDivElement>) {
    if (inspector.hidden || inspector.canvasHidden) {
      return
    }
    event.preventDefault()
    const startX = event.clientX
    const startWidth = inspector.width
    const maxWidth = currentMaxInspectorWidth()
    const previousCursor = document.body.style.cursor
    const previousUserSelect = document.body.style.userSelect

    setIsResizing(true)
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'

    const handleMove = (moveEvent: PointerEvent) => {
      const nextWidth = Math.min(
        clampInspectorWidth(startWidth + (startX - moveEvent.clientX)),
        maxWidth,
      )
      setInspector((current) => ({ ...current, width: nextWidth }))
    }

    const handleEnd = () => {
      setIsResizing(false)
      document.body.style.cursor = previousCursor
      document.body.style.userSelect = previousUserSelect
      window.removeEventListener('pointermove', handleMove)
      window.removeEventListener('pointerup', handleEnd)
      window.removeEventListener('pointercancel', handleEnd)
    }

    window.addEventListener('pointermove', handleMove)
    window.addEventListener('pointerup', handleEnd, { once: true })
    window.addEventListener('pointercancel', handleEnd, { once: true })
  }

  async function handleSelectNode(nodeId: string) {
    if (nodeId !== selectedNode?.id && !allowSwitch()) return
    setActionError(null)
    try {
      await selectNode.mutateAsync(nodeId)
      setSelectedNodeId(nodeId)
      showInspector()
    } catch (error) {
      setActionError(readableError(error, '切换路径失败，请重试'))
    }
  }

  async function handleToggleEnding() {
    if (!selectedNode) {
      return
    }
    setActionError(null)
    try {
      await setEnding.mutateAsync({
        nodeId: selectedNode.id,
        isEnding: !selectedNode.is_ending,
      })
    } catch (error) {
      setActionError(readableError(error, '标记结束失败，请重试'))
    }
  }

  async function handleRegenerate() {
    if (!selectedNode) {
      return
    }
    setActionError(null)
    try {
      const result = await generateCandidates.mutateAsync({
        nodeId: selectedNode.id,
        payload: { count: 3 },
      })
      const notice = candidateNotice(result.skipped ?? 0, result.warnings ?? [])
      if (notice) {
        setActionError(notice)
      }
      focusCandidates()
    } catch (error) {
      setActionError(readableError(error, '生成候选失败，请重试'))
    }
  }

  async function handleDelete() {
    if (!deleteTarget) {
      return
    }
    setActionError(null)
    try {
      await deleteNode.mutateAsync(deleteTarget.id)
      setSelectedNodeId(null)
      setDeleteTarget(null)
    } catch (error) {
      setActionError(readableError(error, '删除节点失败，请重试'))
    }
  }

  function handleOpeningSelected(rootId: string) {
    setSelectedNodeId(rootId)
    showInspector()
  }

  /** 有开篇候选时先确认放弃，避免误丢刚生成的方向。 */
  function handleWriteOwn() {
    if (openingCandidates.length > 0) {
      setDiscardConfirmOpen(true)
      return
    }
    openNewNode(null)
  }

  async function handleConfirmDiscard() {
    setActionError(null)
    try {
      await discardOpening.mutateAsync()
      setDiscardConfirmOpen(false)
      openNewNode(null)
    } catch (error) {
      setActionError(readableError(error, '放弃开篇候选失败，请重试'))
    }
  }

  if (treeQuery.isPending) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="mr-2 size-4 animate-spin" />
        正在加载故事树…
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
        {readableError(treeQuery.error, '故事树加载失败')}
      </Callout>
    )
  }

  const toolbar = (
    <div className="flex flex-wrap items-center gap-2">
      <div className="mr-auto flex flex-wrap items-center gap-2">
        <h1 className="text-[1.375rem] leading-tight font-semibold tracking-tight">故事树</h1>
        <Badge variant="secondary">{nodeCount} 节点</Badge>
        {nodeCount > 500 ? (
          <span className="text-xs text-muted-foreground">节点较多，可用「定位所选」回到当前选择。</span>
        ) : null}
      </div>
      <div className="flex flex-wrap gap-2 max-sm:w-full max-sm:[&>button]:h-9 max-sm:[&>button]:flex-1">
        <Button
          type="button"
          size="sm"
          disabled={!selectedNode}
          onClick={() => setGenerateOpen(true)}
        >
          <Sparkles aria-hidden="true" />
          生成分支
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!selectedNode || setEnding.isPending}
          onClick={() => void handleToggleEnding()}
        >
          <Flag aria-hidden="true" />
          {selectedNode?.is_ending ? '取消结束' : '标记结束'}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="max-sm:w-9 max-sm:flex-none!"
          aria-label={inspector.canvasHidden ? '显示画布' : '隐藏画布'}
          title={inspector.canvasHidden ? '显示画布' : '隐藏画布'}
          aria-pressed={inspector.canvasHidden}
          onClick={toggleCanvas}
        >
          {inspector.canvasHidden ? (
            <Eye aria-hidden="true" />
          ) : (
            <EyeOff aria-hidden="true" />
          )}
          <span className="hidden sm:inline">{inspector.canvasHidden ? '显示画布' : '隐藏画布'}</span>
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="max-sm:w-9 max-sm:flex-none!"
          aria-label={inspector.hidden ? '显示侧栏' : '隐藏侧栏'}
          title={inspector.hidden ? '显示侧栏' : '隐藏侧栏'}
          aria-expanded={!inspector.hidden}
          aria-controls="node-inspector"
          onClick={toggleSidebar}
        >
          {inspector.hidden ? (
            <PanelRightOpen aria-hidden="true" />
          ) : (
            <PanelRightClose aria-hidden="true" />
          )}
          <span className="hidden sm:inline">{inspector.hidden ? '显示侧栏' : '隐藏侧栏'}</span>
        </Button>
      </div>
    </div>
  )

  return (
    <div className="space-y-4">
      {toolbar}

      {actionError ? <Callout tone="danger">{actionError}</Callout> : null}

      {nodes.length === 0 ? (
        openingCandidates.length > 0 ? (
          <>
            {openingCandidates.length === 1 && openingCandidates[0].source === 'ai' && !openingCandidates[0].content?.trim() ? (
              <Callout tone="info" action={<Button type="button" size="sm" onClick={() => {setQuickCandidate(openingCandidates[0].id); setQuickOpen(true)}}>继续试写已有开篇</Button>}>
                已有一个开篇方向，可以接着试写，不需要重新生成候选。
              </Callout>
            ) : null}
            <OpeningCandidates
              projectId={projectId}
              candidates={openingCandidates}
              onSelected={handleOpeningSelected}
              onWriteOwn={handleWriteOwn}
            />
          </>
        ) : (
          <EmptyState
            icon={GitBranch}
            title="还没有根节点"
            description="先看开篇试稿，或者按自己的节奏选择方向和手写。"
          >
            <Button type="button" size="sm" onClick={() => setQuickOpen(true)}>
              <Sparkles aria-hidden="true" />
              直接写开篇
            </Button>
            <Button type="button" size="sm" onClick={() => setGenerateOpen(true)}>
              <Sparkles aria-hidden="true" />
              AI 生成开篇
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => openNewNode(null)}
            >
              <Plus aria-hidden="true" />
              写第一个节点
            </Button>
          </EmptyState>
        )
      ) : (
        <>
          <div
            ref={splitRef}
            className="flex flex-col gap-4 xl:flex-row xl:items-stretch xl:gap-2"
          >
            {!inspector.canvasHidden ? (
              <div
                className={cn(
                  'relative h-[52dvh] min-h-[340px] min-w-0 overflow-hidden rounded-xl border bg-card sm:h-[62vh] xl:h-[calc(100dvh-13.25rem)] xl:min-h-[420px] xl:flex-1',
                  inspector.hidden && 'max-xl:h-[calc(100dvh-13.25rem)]',
                )}
              >
                <TreeCanvas
                  nodes={nodes}
                  activePath={activePath}
                  activeNodeId={activeNodeId}
                  selectedNodeId={selectedNode?.id ?? null}
                  onSelectNode={handleCanvasSelectNode}
                />
              </div>
            ) : null}

            {!inspector.hidden && !inspector.canvasHidden ? (
              <div
                role="separator"
                aria-orientation="vertical"
                aria-label="调整右侧栏宽度"
                aria-valuemin={INSPECTOR_MIN_WIDTH}
                aria-valuemax={INSPECTOR_MAX_WIDTH}
                aria-valuenow={inspector.width}
                aria-valuetext={`${inspector.width} 像素`}
                tabIndex={0}
                title="拖拽调整侧栏宽度，双击恢复默认"
                onPointerDown={handleResizeStart}
                onDoubleClick={resetInspectorWidth}
                onKeyDown={handleResizeKeyDown}
                className={cn(
                  'group hidden w-2 shrink-0 touch-none cursor-col-resize items-center justify-center rounded-full bg-border/60 transition-colors hover:bg-primary/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring xl:flex',
                  isResizing && 'bg-primary/40',
                )}
              >
                <GripVertical className="size-3 text-muted-foreground" aria-hidden="true" />
              </div>
            ) : null}

            <div
              id="node-inspector"
              style={{ '--inspector-width': `${inspector.width}px` } as CSSProperties}
              className={cn(
                'flex min-h-[420px] w-full shrink-0 flex-col overflow-hidden rounded-xl border bg-card xl:h-[calc(100dvh-13.25rem)]',
                inspector.canvasHidden
                  ? 'max-w-none'
                  : 'xl:w-[var(--inspector-width)] xl:max-w-[75%]',
                inspector.hidden && 'hidden',
              )}
            >
              {/* 节点详情与候选分支共用同一个滚动区，一个滚轮翻完整栏。 */}
              <div className="min-h-0 flex-1 overflow-y-auto">
                {selectedNode && !detail.data ? (
                  <div className="p-4 text-sm text-muted-foreground">
                    {detail.isError ? (
                      <Button variant="outline" onClick={() => void detail.refetch()}>
                        正文加载失败，点击重试
                      </Button>
                    ) : '正在读取章节…'}
                  </div>
                ) : (
                  <NodeDetailPanel
                    key={selectedNode?.id ?? 'empty'}
                    projectId={projectId}
                    node={detail.data}
                    isActiveNode={Boolean(selectedNode && selectedNode.id === activeNodeId)}
                    onEditState={setEditState}
                    onDelete={(target) => { if (allowSwitch()) setDeleteTarget(target) }}
                    onBackToParent={
                      selectedParent
                        ? () => {
                            setSelectedNodeId(selectedParent.id)
                            showInspector()
                          }
                        : undefined
                    }
                    parentTitle={selectedParent?.title}
                    onCandidatesGenerated={focusCandidates}
                  />
                )}

                <div
                  ref={candidateSectionRef}
                  className="scroll-mt-14 border-t bg-muted/20 px-4 py-4"
                >
                  <CandidatePanel
                    projectId={projectId}
                    parent={selectedNode}
                    candidates={candidates}
                    isGenerating={generateCandidates.isPending}
                    selectingId={selectNode.isPending ? (selectNode.variables ?? null) : null}
                    onRegenerate={() => void handleRegenerate()}
                    onWriteOwn={() => openNewNode(selectedNode ?? null)}
                    onEditCandidate={handleEditCandidate}
                    onSelectCandidate={(node) => void handleSelectNode(node.id)}
                  />
                </div>
              </div>
            </div>
          </div>
        </>
      )}

      {quickOpen ? <QuickChapter
        projectId={projectId}
        parent={null}
        candidateId={quickCandidate ?? undefined}
        onClose={() => {setQuickOpen(false); setQuickCandidate(null)}}
        onSaved={(node) => {
          setQuickOpen(false)
          setQuickCandidate(null)
          navigate(`/projects/${projectId}/manuscript?node=${node.id}`)
        }}
      /> : null}

      <NewNodeDialog
        open={newNodeOpen}
        onOpenChange={setNewNodeOpen}
        projectId={projectId}
        parent={newNodeParent}
        onCreated={handleNodeCreated}
      />

      <GenerateCandidatesDialog
        open={generateOpen}
        onOpenChange={setGenerateOpen}
        projectId={projectId}
        node={selectedNode ?? null}
        mode={nodes.length === 0 ? 'opening' : 'branch'}
        onGenerated={
          nodes.length === 0
            ? undefined
            : (skipped, warnings) => {
                const notice = candidateNotice(skipped ?? 0, warnings ?? [])
                if (notice) {
                  setActionError(notice)
                }
                focusCandidates()
              }
        }
        hasStoryBible={Boolean(
          projectQuery.data?.story_bible &&
            Object.values(projectQuery.data.story_bible).some((value) => Boolean(value)),
        )}
      />

      <Dialog
        open={discardConfirmOpen}
        onOpenChange={(open) => {
          if (!open) {
            setDiscardConfirmOpen(false)
          }
        }}
        title="放弃 AI 开篇候选"
        description={`将删除当前 ${openingCandidates.length} 个开篇候选，再打开新建根节点。`}
      >
        <div className="flex justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => setDiscardConfirmOpen(false)}
          >
            取消
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={discardOpening.isPending}
            onClick={() => void handleConfirmDiscard()}
          >
            {discardOpening.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : null}
            放弃并新建
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) {
            setDeleteTarget(null)
          }
        }}
        title="删除节点"
        description={
          deleteTarget
            ? `将删除「${deleteTarget.title}」及其所有子分支，不能撤销。`
            : undefined
        }
      >
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => setDeleteTarget(null)}>
            取消
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={deleteNode.isPending}
            onClick={() => void handleDelete()}
          >
            {deleteNode.isPending ? <Loader2 aria-hidden="true" className="animate-spin" /> : null}
            确认删除
          </Button>
        </div>
      </Dialog>
    </div>
  )
}