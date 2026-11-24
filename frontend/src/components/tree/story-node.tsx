import { Handle, Position, type NodeProps } from '@xyflow/react'
import { Circle, CircleCheck, Flag } from 'lucide-react'

import { cn } from '@/lib/utils'
import type { StoryFlowNode } from '@/lib/tree-graph'

const STATUS_LABEL: Record<StoryFlowNode['data']['status'], string> = {
  selected: '当前路径',
  candidate: '候选',
  branch: '旧分支',
}

/** 故事树画布节点：标题 + 一句话事件 + 状态（设计说明 2.2）。 */
export function StoryNodeCard({ data, selected }: NodeProps<StoryFlowNode>) {
  const dimmed = !data.onActivePath

  return (
    <div
      className={cn(
        'flex h-24 w-[200px] flex-col justify-between rounded-lg border px-3 py-2 text-left shadow-sm transition-colors',
        data.onActivePath
          ? 'border-primary/60 bg-card text-card-foreground'
          : 'border-dashed border-muted-foreground/40 bg-muted/50 text-muted-foreground',
        data.isActive && 'ring-2 ring-primary ring-offset-2 ring-offset-background',
        selected && 'border-ring',
      )}
    >
      <Handle type="target" position={Position.Top} className="!size-1.5 !bg-border" />

      <div className="flex items-start justify-between gap-2">
        <p
          className={cn(
            'line-clamp-2 text-sm leading-snug font-medium',
            dimmed && 'text-muted-foreground',
          )}
        >
          {data.title}
        </p>
        {data.isEnding ? (
          <span
            className="inline-flex shrink-0 items-center gap-0.5 rounded bg-secondary px-1 py-0.5 text-[10px] text-secondary-foreground"
            title="已标记结束"
          >
            <Flag aria-hidden="true" className="size-3" />
            结束
          </span>
        ) : null}
      </div>

      <p className="line-clamp-2 text-xs leading-snug text-muted-foreground">{data.summary}</p>

      <div className="flex items-center gap-1 text-[10px] text-muted-foreground">
        {data.isOnActivePath ? (
          <CircleCheck aria-hidden="true" className="size-3 text-primary" />
        ) : (
          <Circle aria-hidden="true" className="size-3" />
        )}
        {STATUS_LABEL[data.status]}
      </div>

      <Handle type="source" position={Position.Bottom} className="!size-1.5 !bg-border" />
    </div>
  )
}