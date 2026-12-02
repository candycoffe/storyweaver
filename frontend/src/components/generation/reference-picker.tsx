import { useMemo, useState } from 'react'

import type { StoryNode } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'

const NODE_STATUS_LABELS: Record<string, string> = {
  selected: '当前路径',
  candidate: '候选',
  branch: '旧分支',
}

const NODE_GROUPS = ['selected', 'candidate', 'branch'] as const

interface ReferencePickerProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  nodes: StoryNode[]
  nodeIds: string[]
  onNodeIdsChange: (ids: string[]) => void
}

/** 参考节点选择器：搜索 + 分组 + 勾选。
 *
 * 12.15：设定卡已从这里移除。正文已由故事事实 + 叙事台账注入人物信息，
 * 再注入一份设定卡描述会形成第三份无同步的人物设定；设定卡只服务分镜层。
 */
export function ReferencePicker({
  open,
  onOpenChange,
  nodes,
  nodeIds,
  onNodeIdsChange,
}: ReferencePickerProps) {
  const [search, setSearch] = useState('')

  const keyword = search.trim().toLowerCase()

  const groupedNodes = useMemo(() => {
    const filtered = keyword
      ? nodes.filter((node) => node.title.toLowerCase().includes(keyword))
      : nodes
    const groups: {
      status: string
      label: string
      items: typeof nodes
    }[] = NODE_GROUPS.map((status) => ({
      status,
      label: NODE_STATUS_LABELS[status] ?? status,
      items: filtered.filter((node) => node.status === status),
    }))
    const other = filtered.filter(
      (node) => !NODE_GROUPS.includes(node.status as (typeof NODE_GROUPS)[number]),
    )
    if (other.length > 0) {
      groups.push({ status: 'other', label: '其他', items: other })
    }
    return groups.filter((group) => group.items.length > 0)
  }, [keyword, nodes])

  function toggleNode(id: string) {
    onNodeIdsChange(
      nodeIds.includes(id)
        ? nodeIds.filter((item) => item !== id)
        : [...nodeIds, id],
    )
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="选择参考节点"
      description="只把这里选中的节点作为内容边界注入本次生成。"
      className="max-w-2xl"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="secondary">已选 {nodeIds.length}</Badge>
        <Input
          className="ml-auto h-9 w-full max-w-56"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="搜索节点标题"
          aria-label="搜索参考节点"
        />
      </div>

      <div className="max-h-[52vh] space-y-4 overflow-y-auto rounded-md border p-3">
        {nodes.length === 0 ? (
          <p className="text-sm text-muted-foreground">还没有故事节点。</p>
        ) : groupedNodes.length === 0 ? (
          <p className="text-sm text-muted-foreground">没有匹配的节点。</p>
        ) : (
          groupedNodes.map((group) => (
            <section key={group.status} className="space-y-1">
              <p className="text-xs font-medium text-muted-foreground">
                {group.label}
              </p>
              {group.items.map((node) => (
                <label
                  key={node.id}
                  className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-accent"
                >
                  <input
                    type="checkbox"
                    checked={nodeIds.includes(node.id)}
                    onChange={() => toggleNode(node.id)}
                  />
                  <span className="min-w-0 flex-1 truncate">{node.title}</span>
                </label>
              ))}
            </section>
          ))
        )}
      </div>

      <div className="flex justify-end">
        <Button type="button" onClick={() => onOpenChange(false)}>
          完成
        </Button>
      </div>
    </Dialog>
  )
}