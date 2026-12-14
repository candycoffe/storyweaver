import { useNodeDetail } from '@/api/tree'
import type { StoryNode } from '@/api/types'
import { TextDiffView } from '@/components/common/text-diff-view'
import { Button } from '@/components/ui/button'

/** 只有作者看过差异、明确确认后才推进基线。原稿保留在输入框，可手动合并。 */
export function SaveConflict({ projectId, nodeId, draft, onCompare }: {
  projectId: string
  nodeId: string
  draft: string
  onCompare: (latest: StoryNode) => void
}) {
  const latest = useNodeDetail(projectId, nodeId)
  const node = latest.data
  if (latest.isError) {
    return (
      <Button type="button" variant="outline" onClick={() => void latest.refetch()}>
        重新读取最新正文
      </Button>
    )
  }
  if (!node || latest.isFetching) return <p className="text-sm">正在核对最新正文…</p>
  return (
    <section className="min-w-0 space-y-3 rounded-lg border bg-card p-3 text-sm">
      <TextDiffView before={node.content} after={draft} beforeLabel="已保存的最新版" afterLabel="你的草稿" />
      <p className="text-xs leading-5 text-muted-foreground">
        请在编辑框中合并需要保留的内容。确认后草稿会留在编辑框，下次保存将替换上面的最新版。
      </p>
      <Button type="button" size="sm" variant="outline" onClick={() => onCompare(node)}>
        已核对，继续编辑草稿
      </Button>
    </section>
  )
}
