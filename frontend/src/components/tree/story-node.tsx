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
        'flex h-24 w-[212px] flex-col justify-between rounded-lg border bg-card px-3 py-2.5 text-left transition-colors',
        data.onActivePath
          ? 'border-primary/25 shadow-[0_2px_10px_-6px_oklch(0.42_0.098_268_/_45%)]'
          : 'border-dashed border-border bg-card/50 text-muted-foreground',
        data.isActive && 'border-primary/60 ring-1 ring-primary/35',
        selected && 'border-ring',
      )}
    >
      <Handle
        type="target"
        position={Position.Top}
        className="!size-1.5 !border-0 !bg-border"
      />

      <div className="flex items-start justify-between gap-1.5">
        <p
          className={cn(
            'line-clamp-2 text-[13px] leading-snug font-medium',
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
            <Flag aria-hidden="true" className="size-2.5" />
            结束
          </span>
        ) : null}
      </div>

      <p className="line-clamp-2 text-[11px] leading-snug text-muted-foreground/90">
        {data.summary}
      </p>

      <div className="flex items-center gap-1 text-[10px] text-muted-foreground/80">
        {data.isOnActivePath ? (
          <CircleCheck aria-hidden="true" className="size-3 text-primary/70" />
        ) : (
          <Circle aria-hidden="true" className="size-3" />
        )}
        {STATUS_LABEL[data.status]}
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        className="!size-1.5 !border-0 !bg-border"
      />
    </div>
  )
}