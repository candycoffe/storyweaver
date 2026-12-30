import { Loader2, RefreshCw, Sparkles } from 'lucide-react'

import { useGenerateSummary, useNodeSummary } from '@/api/summaries'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { readableError } from '@/lib/errors'

/**
 * 节点详情里的章节摘要（方案 §4 C2）。
 *
 * 摘要是派生内容：只作检索导航，正文一变它自动过期。所以这里不显示任何
 * 「编辑摘要」入口——手改摘要会让它与正文脱钩，而它本来就不该是真相源。
 */
export function NodeSummarySection({
  projectId,
  nodeId,
  contentHash,
}: {
  projectId: string
  nodeId: string
  contentHash: string
}) {
  const summaryQuery = useNodeSummary(nodeId)
  const generate = useGenerateSummary(projectId, nodeId)
  const row = summaryQuery.data ?? null
  // 先核对当前已保存正文的 hash，防止后台摘要查询返回前短暂显示旧稿摘要。
  const current = Boolean(row && row.status === 'active' && row.source_hash === contentHash)
  const error = generate.isError ? readableError(generate.error, '生成摘要失败') : null

  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium">章节摘要</span>
        <div className="flex items-center gap-2">
          {row ? (
            <Badge variant={current ? 'success' : 'warning'}>
              {current ? '可用' : '摘要已过期（正文已变，需重生成）'}
            </Badge>
          ) : (
            <Badge variant="outline">未生成</Badge>
          )}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={generate.isPending}
            onClick={() => generate.mutate()}
          >
            {generate.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : row ? (
              <RefreshCw aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            {row ? '重新生成' : '生成摘要'}
          </Button>
        </div>
      </div>
      {row && current ? (
        <p className="whitespace-pre-wrap rounded-md bg-muted/40 px-2 py-1.5 text-xs leading-relaxed">
          {row.summary}
        </p>
      ) : row ? (
        <p className="text-xs text-muted-foreground">旧摘要属于其他正文版本，已隐藏；重新生成后才会显示为当前摘要。</p>
      ) : (
        <p className="text-xs text-muted-foreground">
          正文足够长时才生成；摘要只用于检索导航，不是正文的一部分。
        </p>
      )}
      {current && generate.data?.reused ? (
        <p className="text-xs text-muted-foreground">正文没变，复用了已有摘要。</p>
      ) : null}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  )
}
