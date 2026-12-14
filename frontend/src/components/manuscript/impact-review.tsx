import { useMemo, useState } from 'react'
import { ArrowRight, Sparkles } from 'lucide-react'

import { useNodeRevisions } from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { TextDiffView } from '@/components/common/text-diff-view'
import { LocalEditDialog } from '@/components/tree/local-edit-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { checkImpact, type ImpactHit } from '@/lib/chapter-impact'

interface ReviewProps {
  path: StoryNode[]
  source: StoryNode
  onClose: () => void
  onEdit: (node: StoryNode, draft?: string) => void
}

export function ImpactReview({ path, source, onClose, onEdit }: ReviewProps) {
  const revisions = useNodeRevisions(source.id)
  const [query, setQuery] = useState('')
  const [repair, setRepair] = useState<{ node: StoryNode; hit: ImpactHit } | null>(null)
  const previous = revisions.data?.revisions[0]
  const hits = useMemo(
    () => previous || query.trim()
      ? checkImpact(path, source.id, previous?.content ?? '', query)
      : [],
    [path, source.id, previous, query],
  )
  if (repair) {
    const { node, hit } = repair
    const instruction = [
      `前章《${source.title.slice(0, 50)}》已修改。`,
      hit.before && `旧稿摘录「${hit.before.slice(0, 140)}」`,
      hit.after && `新稿摘录「${hit.after.slice(0, 140)}」`,
      hit.advice,
      '仅调整选段中与新版前文冲突之处。',
    ].filter(Boolean).join(' ')
    return (
      <LocalEditDialog
        open
        onOpenChange={(open) => { if (!open) setRepair(null) }}
        nodeId={node.id}
        content={node.content ?? ''}
        baseContentHash={node.content_hash}
        selectionStart={hit.start}
        selectionEnd={hit.end}
        repairInstruction={instruction}
        onAdopt={(draft) => onEdit(node, draft)}
      />
    )
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => { if (!open) onClose() }}
      title="检查后文"
      description={`《${source.title}》 · 对照上一次保存的版本，按改动词和相关情节查找当前路径的后续正文。每章展示一处线索，需人工核对。`}
      className="max-w-2xl"
    >
      {revisions.isPending ? <p className="text-sm">正在读取上一版…</p> : revisions.isError ? (
        <Button variant="outline" onClick={() => void revisions.refetch()}>读取失败，重试</Button>
      ) : previous ? (
        <details className="rounded-lg border p-3 text-sm">
          <summary className="cursor-pointer font-medium">本章改了什么</summary>
          <TextDiffView className="mt-3" before={previous.content} after={source.content} />
        </details>
      ) : (
        <p className="text-sm text-muted-foreground">暂无历史正文，可以手动输入关键词查找后文。</p>
      )}
      <Input aria-label="查找后文关键词" placeholder="输入人名、物件或线索，清空恢复自动检查" value={query}
        maxLength={60} onChange={(event) => setQuery(event.target.value)} />
      {hits.length ? (
        <div className="space-y-3">
          <p className="text-sm font-medium" role="status">有 {hits.length} 章值得核对</p>
          {hits.map((hit) => {
            const index = path.findIndex((item) => item.id === hit.id)
            const node = path[index]
            const pos = hit.evidence.indexOf(hit.term)
            return (
              <article key={node.id} className="space-y-3 rounded-lg border p-4 text-sm">
                <header className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline">第 {index + 1} 章</Badge>
                  <span className="font-semibold break-all">{node.title}</span>
                </header>
                <blockquote className="border-l-2 border-primary/50 pl-3 font-serif text-base leading-7 break-words">
                  {hit.evidence.slice(0, pos)}
                  <mark className="rounded bg-warning-soft text-warning-foreground">{hit.term}</mark>
                  {hit.evidence.slice(pos + hit.term.length)}
                </blockquote>
                <p className="text-xs text-muted-foreground">{hit.advice}</p>
                <div className="flex flex-wrap justify-end gap-2">
                  <Button size="sm" variant="outline" onClick={() => onEdit(node)}>
                    前往编辑 <ArrowRight aria-hidden="true" />
                  </Button>
                  {(hit.before || hit.after) ? (
                    <Button size="sm" onClick={() => setRepair({ node, hit })}>
                      <Sparkles aria-hidden="true" /> 预览局部修订
                    </Button>
                  ) : null}
                </div>
              </article>
            )
          })}
        </div>
      ) : (!revisions.isFetching && (previous || query.trim())) ? (
        <p role="status" className="py-5 text-center text-sm text-muted-foreground">
          未找到匹配的后文。可以换个关键词继续查找。
        </p>
      ) : null}
    </Dialog>
  )
}
