import { Handle, Position, type NodeProps } from '@xyflow/react'
import { Circle, CircleCheck, Flag } from 'lucide-react'

import { cn } from '@/lib/utils'
import { STORY_NODE_WIDTH, STORY_NODE_HEIGHT, type StoryFlowNode } from '@/lib/tree-graph'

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
      style={{ width: STORY_NODE_WIDTH, height: STORY_NODE_HEIGHT }}
      className={cn(
        'flex flex-col justify-between rounded-lg border bg-card px-3 py-2.5 text-left transition-colors',
        data.onActivePath
          ? 'border-primary/25 shadow-[0_2px_10px_-6px_oklch(0.42_0.098_268_/_45%)]'
          : 'border-dashed border-border bg-card/50 text-muted-foreground',
        data.isActive && 'border-primary/60 ring-1 ring-primary/35',
        selected && 'border-primary bg-accent ring-2 ring-primary/20',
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
            'truncate text-sm leading-snug font-semibold',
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

      <p className="line-clamp-2 text-xs leading-snug text-muted-foreground">
        {data.summary}
      </p>

      <div className="flex items-center gap-1 text-[11px] text-muted-foreground">
        {data.onActivePath ? (
          <CircleCheck aria-hidden="true" className="size-3 text-primary/70" />
        ) : (
          <Circle aria-hidden="true" className="size-3" />
        )}
        {STATUS_LABEL[data.status]}
        {data.isActive && <span className="ml-auto font-medium text-primary">当前节点</span>}
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        className="!size-1.5 !border-0 !bg-border"
      />
    </div>
  )
}