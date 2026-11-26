import { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Loader2, Pencil, RefreshCw, Save, Sparkles } from 'lucide-react'
import { Link, useBlocker, useParams } from 'react-router-dom'

import { treeQueryKey, useStoryTree, useUpdateNode } from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { AiRewriteDialog } from '@/components/manuscript/ai-rewrite-dialog'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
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
  const treeQuery = useStoryTree(projectId)
  const updateNode = useUpdateNode(projectId)
  const queryClient = useQueryClient()

  const [editingId, setEditingId] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [editingError, setEditingError] = useState<string | null>(null)
  const [pendingIntent, setPendingIntent] = useState<PendingIntent | null>(null)
  const [aiNodeId, setAiNodeId] = useState<string | null>(null)
  const [aiSession, setAiSession] = useState(0)
  const [activeChapterId, setActiveChapterId] = useState<string | null>(null)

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
    window.requestAnimationFrame(() => scrollToChapter(nodeId))
  }

  function stopEditing() {
    setEditingId(null)
    setDraft('')
    setEditingError(null)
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

  async function saveEditing(): Promise<boolean> {
    if (!editingNode) {
      return true
    }
    setEditingError(null)
    try {
      await updateNode.mutateAsync({
        nodeId: editingNode.id,
        payload: { content: draft.trim() ? draft : null },
      })
      await queryClient.invalidateQueries({ queryKey: treeQueryKey(projectId) })
      setEditingId(null)
      setDraft('')
      return true
    } catch (error) {
      setEditingError(readableError(error, '保存失败，请重试'))
      return false
    }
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

  function handleAiApply(content: string) {
    if (!aiNode) {
      return
    }
    setEditingId(aiNode.id)
    setDraft(content)
    setEditingError(null)
    setAiNodeId(null)
    window.requestAnimationFrame(() => scrollToChapter(aiNode.id))
  }

  function aiDisabledReason(node: StoryNode): string | null {
    if (node.writing_mode === 'human') {
      return '该节点是「我来写」模式，请先在故事树改为 AI 起草'
    }
    if (node.writing_mode === 'polish' && !(node.content ?? '').trim()) {
      return '正文为空，先写一段再来润色'
    }
    return null
  }

  function aiActionLabel(node: StoryNode): string {
    if (node.writing_mode === 'human') {
      return 'AI 重写本章'
    }
    if (node.writing_mode === 'polish') {
      return 'AI 润色本章'
    }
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
                const reason = aiDisabledReason(node)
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
                        title={reason ?? `${aiActionLabel(node)}「${node.title}」`}
                        disabled={Boolean(reason)}
                        onClick={() => requestIntent({ kind: 'ai', nodeId: node.id })}
                        className="rounded-md p-1.5 text-muted-foreground opacity-0 transition-opacity hover:bg-background hover:text-primary focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring group-hover:opacity-100 group-focus-within:opacity-100 disabled:cursor-not-allowed disabled:opacity-30 max-lg:opacity-100"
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
                  const reason = aiDisabledReason(node)
                  const words = displayWords(node)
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
                              disabled={Boolean(reason)}
                              title={reason ?? undefined}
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
                            }}
                            className="min-h-[240px] text-[15px] leading-8"
                          />
                          {editingError ? (
                            <p className="text-sm text-destructive">{editingError}</p>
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
                                保存本章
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
                            {reason ? null : (
                              <Button
                                type="button"
                                size="sm"
                                onClick={() => requestIntent({ kind: 'ai', nodeId: node.id })}
                              >
                                <Sparkles aria-hidden="true" />
                                {aiActionLabel(node)}
                              </Button>
                            )}
                          </div>
                          {reason ? (
                            <p className="mt-2 text-xs text-muted-foreground">{reason}</p>
                          ) : null}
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

      <AiRewriteDialog
        key={`${aiNode?.id ?? 'none'}-${aiSession}`}
        open={aiNode !== null}
        onOpenChange={(open) => {
          if (!open) {
            setAiNodeId(null)
          }
        }}
        node={aiNode}
        onApply={handleAiApply}
      />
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