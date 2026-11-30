import { useState } from 'react'

import { useOutline, useSetNodeOutline } from '@/api/outline'
import type { StoryNode } from '@/api/types'
import { Label } from '@/components/ui/label'
import { readableError } from '@/lib/errors'

interface NodeOutlineSelectProps {
  projectId: string
  node: StoryNode
}

/**
 * 节点详情里的「所属大纲」（设计说明 12.14）：手动改这个节点属于第几条。
 * 改完立刻保存，不经过「保存修改」；大纲是方向不是锁死，这里不做任何拦截。
 */
export function NodeOutlineSelect({ projectId, node }: NodeOutlineSelectProps) {
  const outlineQuery = useOutline(projectId)
  const setOutline = useSetNodeOutline(projectId)
  const [error, setError] = useState<string | null>(null)
  // 选择后先显示新值，等故事树刷新到同一值再撤掉，避免下拉框闪回旧值。
  const [pendingValue, setPendingValue] = useState<string | null>(null)
  const items = outlineQuery.data?.items ?? []

  if (pendingValue !== null && node.outline_item_id === pendingValue) {
    setPendingValue(null)
  }

  async function handleChange(nextItemId: string) {
    const next = nextItemId || null
    setError(null)
    setPendingValue(next)
    try {
      await setOutline.mutateAsync({ nodeId: node.id, outlineItemId: next })
    } catch (error) {
      setPendingValue(null)
      setError(readableError(error, '修改所属大纲失败，请重试'))
    }
  }

  return (
    <div className="space-y-1.5">
      <Label htmlFor="node-outline">所属大纲</Label>
      <select
        id="node-outline"
        className="h-9 w-full rounded-md border bg-transparent px-3 text-sm"
        value={pendingValue ?? node.outline_item_id ?? ''}
        disabled={setOutline.isPending || outlineQuery.isPending}
        onChange={(event) => void handleChange(event.target.value)}
      >
        <option value="">未归属</option>
        {items.map((item, index) => (
          <option key={item.id} value={item.id}>
            第 {index + 1} 条：{item.text}
          </option>
        ))}
      </select>
      {!outlineQuery.isPending && items.length === 0 ? (
        <p className="text-xs text-muted-foreground">还没有大纲</p>
      ) : null}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  )
}
