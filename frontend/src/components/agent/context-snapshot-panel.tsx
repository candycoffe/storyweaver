import { useState } from 'react'
import { ChevronDown, ChevronRight, History, ShieldAlert } from 'lucide-react'

import { useRunContextSnapshots } from '@/api/agent'
import type { ContextBlock } from '@/api/types'
import { ContextManifestList } from '@/components/generation/context-manifest-list'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

interface ContextSnapshotPanelProps {
  projectId: string
  runId: string | null
  className?: string
}

function formatTime(value: string): string {
  // 后端统一存 UTC ISO 串；这里按本地时区展示，避免作者按 UTC 猜时间。
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString('zh-CN', { hour12: false })
}

/**
 * Agent 本次运行实际看到的上下文。
 *
 * 与草稿预览共用同一份清单结构，所以这里不再重写渲染逻辑：只补「哪次
 * 生成、是否已过期、被作者排除了什么」这三件快照独有的事。
 */
export function ContextSnapshotPanel({
  projectId,
  runId,
  className,
}: ContextSnapshotPanelProps) {
  const query = useRunContextSnapshots(projectId, runId)
  const [openId, setOpenId] = useState<string | null>(null)
  const [onlyDropped, setOnlyDropped] = useState(false)

  if (!runId) return null

  if (query.isPending) {
    return (
      <p className={cn('text-xs text-muted-foreground', className)}>
        正在读取上下文快照…
      </p>
    )
  }

  if (query.isError) {
    return (
      <p className={cn('text-xs text-destructive', className)}>
        读取上下文快照失败；不影响继续写作。
      </p>
    )
  }

  const items = query.data?.items ?? []
  if (items.length === 0) {
    return (
      <p className={cn('text-xs text-muted-foreground', className)}>
        还没有生成草稿，因此没有上下文快照。
      </p>
    )
  }

  const current = items.find((item) => item.id === openId) ?? items[0]
  const blocks: ContextBlock[] = (current.blocks ?? []) as ContextBlock[]
  const visible = onlyDropped
    ? blocks.filter((block) => block.dropped)
    : blocks
  const droppedCount = blocks.filter((block) => block.dropped).length
  const excludedCount = blocks.filter(
    (block) => block.reason === 'excluded_by_author',
  ).length
  const excerptCount = blocks.filter((block) => block.excerpt).length
  const purged = current.excerpt_state === 'purged'
  const incomplete = current.excerpt_state === 'incomplete'

  return (
    <div className={cn('space-y-2', className)}>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <History aria-hidden="true" className="size-3.5 text-muted-foreground" />
        <span className="text-muted-foreground">
          快照 {items.length} 次
        </span>
        {current.stale ? (
          <Badge variant="warning" className="gap-1">
            <ShieldAlert aria-hidden="true" className="size-3" />
            依据已变化
          </Badge>
        ) : (
          <Badge variant="secondary">依据仍有效</Badge>
        )}
        {excludedCount > 0 ? (
          <Badge variant="warning">作者排除 {excludedCount} 块</Badge>
        ) : null}
        {excerptCount > 0 ? (
          <Badge variant="outline">
            原文副本 {excerptCount} 块 ·{' '}
            {(current.excerpt_bytes ?? 0).toLocaleString('zh-CN')} B
          </Badge>
        ) : null}
        <span className="text-muted-foreground">{formatTime(current.created_at)}</span>
      </div>

      {purged ? (
        <p className="rounded-md border border-dashed bg-muted/30 px-2.5 py-1.5 text-[11px] leading-relaxed text-muted-foreground">
          原文副本已过保留窗口（90 天）并被清除，现在只剩内容 hash 与来源引用。
          {current.excerpt_purged_at
            ? `清理时间：${formatTime(current.excerpt_purged_at)}。`
            : ''}
          仍可核对当时注入了哪些来源、各自内容是否变过，但不能还原原文。
        </p>
      ) : null}

      {incomplete ? (
        <p className="rounded-md border border-warning/35 bg-warning-soft px-2.5 py-1.5 text-[11px] leading-relaxed text-warning-foreground">
          摘录副本超出单个快照 64 KiB 上限，只保存了部分来源的原文；未保存的
          块仍保留 hash 与来源，但看不到当时的具体文字。
        </p>
      ) : null}

      {items.length > 1 ? (
        <div className="flex flex-wrap gap-1">
          {items.map((item, index) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setOpenId(item.id)}
              className={cn(
                'rounded border px-2 py-0.5 text-[11px] transition-colors',
                item.id === current.id
                  ? 'border-primary/40 bg-primary/10 text-foreground'
                  : 'text-muted-foreground hover:bg-accent',
              )}
            >
              #{items.length - index}
            </button>
          ))}
        </div>
      ) : null}

      {current.stale ? (
        <p className="rounded-md border border-warning/35 bg-warning-soft px-2.5 py-1.5 text-[11px] leading-relaxed text-warning-foreground">
          生成依据已经变化（设定、台账或前文被改动），这份快照只作历史参考；
          若据此继续写，需要重新生成草稿。
        </p>
      ) : null}

      {droppedCount > 0 ? (
        <label className="flex w-fit cursor-pointer items-center gap-1.5 text-[11px] text-muted-foreground">
          <input
            type="checkbox"
            className="size-3.5 accent-current"
            checked={onlyDropped}
            onChange={(event) => setOnlyDropped(event.target.checked)}
          />
          只看未注入的 {droppedCount} 块
        </label>
      ) : null}

      <ContextManifestList blocks={visible} defaultShowRefs />

      {current.totals && Object.keys(current.totals).length > 0 ? (
        <details className="text-[11px] text-muted-foreground">
          <summary className="cursor-pointer">装配参数</summary>
          <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-0.5">
            {Object.entries(current.totals).map(([key, value]) => (
              <div key={key} className="flex justify-between gap-2">
                <dt className="font-mono">{key}</dt>
                <dd className="tabular-nums">{String(value)}</dd>
              </div>
            ))}
          </dl>
          {current.policy ? (
            <p className="mt-1">
              模式：{String(current.policy.mode ?? '—')}｜可删预算{' '}
              {String(current.policy.removable_budget ?? '—')} 字
              {current.policy.degraded ? '｜已降级' : ''}
            </p>
          ) : null}
        </details>
      ) : null}
    </div>
  )
}

interface SnapshotToggleProps {
  projectId: string
  runId: string | null
}

/** 折叠入口：默认收起，避免时间线被清单挤走。 */
export function ContextSnapshotToggle({ projectId, runId }: SnapshotToggleProps) {
  const [open, setOpen] = useState(false)
  if (!runId) return null

  return (
    <div className="rounded-md border">
      <button
        type="button"
        className="flex w-full items-center gap-1.5 px-2.5 py-2 text-xs font-medium"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
      >
        {open ? (
          <ChevronDown aria-hidden="true" className="size-3.5" />
        ) : (
          <ChevronRight aria-hidden="true" className="size-3.5" />
        )}
        上下文检查
        <span className="ml-auto font-normal text-muted-foreground">
          本次实际注入 / 排除了什么
        </span>
      </button>
      {open ? (
        <div className="border-t px-2.5 py-2">
          <ContextSnapshotPanel projectId={projectId} runId={runId} />
        </div>
      ) : null}
    </div>
  )
}