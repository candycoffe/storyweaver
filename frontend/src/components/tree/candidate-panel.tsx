import { Loader2, Pencil, Plus, RefreshCw } from 'lucide-react'

import { useOutline } from '@/api/outline'
import type { StoryNode } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

interface CandidatePanelProps {
  projectId: string
  parent: StoryNode | undefined
  candidates: StoryNode[]
  isGenerating: boolean
  selectingId: string | null
  onRegenerate: () => void
  onWriteOwn: () => void
  onEditCandidate: (node: StoryNode) => void
  onSelectCandidate: (node: StoryNode) => void
}

/** 画布下方候选区：未选分支卡片 + 换一批 + 自己写一个（设计说明 2.2）。 */
export function CandidatePanel({
  projectId,
  parent,
  candidates,
  isGenerating,
  selectingId,
  onRegenerate,
  onWriteOwn,
  onEditCandidate,
  onSelectCandidate,
}: CandidatePanelProps) {
  // 12.14：候选卡显示它属于第几条大纲；与父节点不同条时标「进入」。
  const outlineQuery = useOutline(projectId)
  const outlineItems = outlineQuery.data?.items ?? []

  function outlineBadge(candidate: StoryNode) {
    const itemId = candidate.outline_item_id
    if (!itemId) {
      return null
    }
    const index = outlineItems.findIndex((item) => item.id === itemId)
    if (index < 0) {
      return null
    }
    const entering = itemId !== (parent?.outline_item_id ?? null)
    return (
      <Badge variant="secondary" title={`大纲：${outlineItems[index].text}`}>
        {entering ? '进入' : ''}第 {index + 1} 条
      </Badge>
    )
  }

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">候选分支</h2>
          <HelpButton section="tree" block="candidates" label="候选分支" />
        </div>
        {candidates.length > 0 ? (
          <Badge variant="outline">{candidates.length} 个未选</Badge>
        ) : null}
        <div className="ml-auto flex gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!parent || isGenerating}
            onClick={onRegenerate}
          >
            {isGenerating ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <RefreshCw aria-hidden="true" />
            )}
            换一批
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={!parent} onClick={onWriteOwn}>
            <Plus aria-hidden="true" />
            自己写一个
          </Button>
        </div>
      </div>

      {candidates.length === 0 ? null : (
        <div className="grid gap-3 sm:grid-cols-2">
          {candidates.map((candidate) => (
            <article key={candidate.id} className="flex flex-col gap-2 rounded-lg border p-3">
              <div className="flex items-start justify-between gap-2">
                <h3 className="text-sm font-medium">{candidate.title}</h3>
                <div className="flex shrink-0 flex-wrap justify-end gap-1.5">
                  {outlineBadge(candidate)}
                  <Badge variant="outline">候选</Badge>
                </div>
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
                  onClick={() => onEditCandidate(candidate)}
                >
                  <Pencil aria-hidden="true" />
                  编辑
                </Button>
                <Button
                  type="button"
                  size="sm"
                  className="flex-1"
                  disabled={selectingId === candidate.id}
                  onClick={() => onSelectCandidate(candidate)}
                >
                  {selectingId === candidate.id ? (
                    <Loader2 aria-hidden="true" className="animate-spin" />
                  ) : null}
                  选中
                </Button>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}
