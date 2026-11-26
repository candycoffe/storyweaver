import { Loader2, Pencil, Plus, RefreshCw } from 'lucide-react'

import type { StoryNode } from '@/api/types'
import { HelpButton } from '@/components/help/help-button'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

interface CandidatePanelProps {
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
  parent,
  candidates,
  isGenerating,
  selectingId,
  onRegenerate,
  onWriteOwn,
  onEditCandidate,
  onSelectCandidate,
}: CandidatePanelProps) {
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">候选分支</h2>
          <HelpButton section="tree" block="candidates" label="候选分支" />
          <span className="text-xs font-normal text-muted-foreground">
            {parent ? `以「${parent.title}」为父节点` : '先选中一个节点'}
          </span>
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

      {candidates.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
          {parent
            ? '还没有候选分支。点「生成分支」先得到 3–5 个示例方向（W1 为假数据），或自己写一个。'
            : '在画布上点一个节点，再生成它的下一批候选。'}
        </p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {candidates.map((candidate) => (
            <article key={candidate.id} className="flex flex-col gap-2 rounded-lg border p-3">
              <div className="flex items-start justify-between gap-2">
                <h3 className="text-sm font-medium">{candidate.title}</h3>
                <Badge variant="outline">候选</Badge>
              </div>
              <p className="text-xs leading-relaxed text-muted-foreground">{candidate.summary}</p>
              {candidate.core ? (
                <p className="text-xs leading-relaxed">
                  <span className="text-muted-foreground">核心：</span>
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