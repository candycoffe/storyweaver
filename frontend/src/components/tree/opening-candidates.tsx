import { useState } from 'react'
import { Loader2, Pencil, Plus, RefreshCw, Sparkles } from 'lucide-react'

import { useOutline } from '@/api/outline'
import {
  useGenerateOpeningCandidates,
  useSelectOpeningCandidate,
  useUpdateNode,
} from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'

interface OpeningCandidatesProps {
  projectId: string
  candidates: StoryNode[]
  /** 选中成功后回传正式根节点 id（后端把候选内容并入临时根）。 */
  onSelected: (rootId: string) => void
  onWriteOwn: () => void
}

/** 空树开篇候选区：3 张卡内联编辑、换一批、选中成为根。 */
export function OpeningCandidates({
  projectId,
  candidates,
  onSelected,
  onWriteOwn,
}: OpeningCandidatesProps) {
  const generate = useGenerateOpeningCandidates(projectId)
  const select = useSelectOpeningCandidate(projectId)
  const updateNode = useUpdateNode(projectId)
  // 12.14：有大纲时，开篇候选对应第一条；选中后这一条归属并入正式根。
  const outlineQuery = useOutline(projectId)
  const firstOutlineItem = outlineQuery.data?.items?.[0]

  const [actionError, setActionError] = useState<string | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [editSummary, setEditSummary] = useState('')
  const [editCore, setEditCore] = useState('')

  function startEdit(candidate: StoryNode) {
    setActionError(null)
    setEditingId(candidate.id)
    setEditTitle(candidate.title)
    setEditSummary(candidate.summary)
    setEditCore(candidate.core ?? '')
  }

  function cancelEdit() {
    setEditingId(null)
    setActionError(null)
  }

  async function saveEdit() {
    if (!editingId) {
      return
    }
    if (!editTitle.trim() || !editSummary.trim()) {
      setActionError('标题和一句话事件不能为空')
      return
    }
    setActionError(null)
    try {
      await updateNode.mutateAsync({
        nodeId: editingId,
        payload: {
          title: editTitle.trim(),
          summary: editSummary.trim(),
          core: editCore.trim() || null,
        },
      })
      setEditingId(null)
    } catch (error) {
      setActionError(readableError(error, '保存开篇候选失败，请重试'))
    }
  }

  async function handleSelect(candidate: StoryNode) {
    setActionError(null)
    try {
      const result = await select.mutateAsync(candidate.id)
      onSelected(result.active_node_id)
    } catch (error) {
      setActionError(readableError(error, '选中开篇失败，请重试'))
    }
  }

  async function handleRegenerate() {
    setActionError(null)
    try {
      const result = await generate.mutateAsync({
        count: candidates.length >= 5 ? 5 : candidates.length === 4 ? 4 : 3,
      })
      const skipped = result.skipped ?? 0
      if (skipped > 0) {
        setActionError(`已跳过 ${skipped} 条不合格候选，其余已生成。`)
      }
    } catch (error) {
      setActionError(readableError(error, '换一批失败，请重试'))
    }
  }

  return (
    <section className="space-y-3 rounded-xl border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Sparkles className="size-4 text-muted-foreground" aria-hidden="true" />
        <h2 className="text-base font-semibold">AI 开篇候选</h2>
        <HelpButton section="tree" block="opening" label="AI 生成开篇" />
        <Badge variant="secondary">{candidates.length} 个</Badge>
        <div className="ml-auto flex gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={generate.isPending}
            onClick={() => void handleRegenerate()}
          >
            {generate.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <RefreshCw aria-hidden="true" />
            )}
            换一批
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={onWriteOwn}>
            <Plus aria-hidden="true" />
            自己写一个
          </Button>
        </div>
      </div>

      {actionError ? (
        <p className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {actionError}
        </p>
      ) : null}

      {firstOutlineItem ? (
        <p className="text-xs text-muted-foreground">
          开篇对应大纲第 1 条：{firstOutlineItem.text}
        </p>
      ) : null}

      <div className="grid gap-3 lg:grid-cols-3">
        {candidates.map((candidate) => {
          const editing = editingId === candidate.id
          return (
            <article
              key={candidate.id}
              className="flex flex-col gap-2 rounded-lg border p-3"
            >
              {editing ? (
                <div className="space-y-2">
                  <div className="space-y-1">
                    <Label htmlFor={`opening-title-${candidate.id}`}>标题</Label>
                    <Input
                      id={`opening-title-${candidate.id}`}
                      value={editTitle}
                      onChange={(event) => setEditTitle(event.target.value)}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor={`opening-summary-${candidate.id}`}>一句话事件</Label>
                    <Textarea
                      id={`opening-summary-${candidate.id}`}
                      rows={2}
                      maxHeight="40vh"
                      value={editSummary}
                      onChange={(event) => setEditSummary(event.target.value)}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor={`opening-core-${candidate.id}`}>状态变化</Label>
                    <Textarea
                      id={`opening-core-${candidate.id}`}
                      rows={2}
                      maxHeight="40vh"
                      value={editCore}
                      onChange={(event) => setEditCore(event.target.value)}
                    />
                  </div>
                  <div className="flex gap-2 pt-1">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="flex-1"
                      onClick={cancelEdit}
                    >
                      取消
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      className="flex-1"
                      disabled={updateNode.isPending}
                      onClick={() => void saveEdit()}
                    >
                      {updateNode.isPending ? (
                        <Loader2 aria-hidden="true" className="animate-spin" />
                      ) : null}
                      保存
                    </Button>
                  </div>
                </div>
              ) : (
                <>
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-sm font-medium">{candidate.title}</h3>
                    <Badge variant="outline">候选</Badge>
                  </div>
                  <p className="whitespace-pre-wrap text-xs leading-relaxed text-muted-foreground">
                    {candidate.summary}
                  </p>
                  {candidate.core ? (
                    <p className="whitespace-pre-wrap text-xs leading-relaxed">
                      <span className="text-muted-foreground">状态变化：</span>
                      {candidate.core}
                    </p>
                  ) : null}
                  <div className="mt-auto flex gap-2 pt-1">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="flex-1"
                      onClick={() => startEdit(candidate)}
                    >
                      <Pencil aria-hidden="true" />
                      编辑
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      className="flex-1"
                      disabled={select.isPending}
                      onClick={() => void handleSelect(candidate)}
                    >
                      {select.isPending && select.variables === candidate.id ? (
                        <Loader2 aria-hidden="true" className="animate-spin" />
                      ) : null}
                      选中
                    </Button>
                  </div>
                </>
              )}
            </article>
          )
        })}
      </div>
    </section>
  )
}