import { useState } from 'react'
import { ArrowRightLeft, ChevronDown, ChevronRight } from 'lucide-react'

import { useRunSnapshotDiff } from '@/api/agent'
import { ApiError } from '@/api/http'
import type { AgentSnapshotBlockDiff } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { REASON_LABELS } from '@/lib/context-reasons'
import { cn } from '@/lib/utils'

/**
 * 块级变化的中文说明。后端只给稳定 code（added/removed/changed/unchanged/
 * unknown），文案留在这里；未收录代码原样显示，不吞掉。
 */
const STATUS_LABELS: Record<string, string> = {
  added: '新增',
  removed: '移除',
  changed: '有变化',
  unchanged: '未变',
  unknown: '判不出',
}

const STATUS_BADGE = {
  added: 'success',
  removed: 'destructive',
  changed: 'warning',
  unchanged: 'secondary',
  unknown: 'outline',
} as const

const FIELD_LABELS: Record<string, string> = {
  content: '内容',
  reason: '注入状态',
  dropped: '是否注入',
  chars: '字数',
}

/** 快照 id 前 6 位：同一秒内的两次快照时间戳一样，只有 id 能区分「哪一份」。 */
function shortId(value: string | null | undefined): string {
  return value ? String(value).slice(0, 6) : '—'
}

function formatTime(value: string | null | undefined): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString('zh-CN', { hour12: false })
}

/** 这次到底在比哪两份：不给出来，作者无法判断变化是从哪一步开始的。 */
function describeScope(scope: string): string {
  if (scope === 'same_run') return '与本轮上一次生成对比'
  if (scope === 'cross_run') return '与上一轮任务对比'
  return '与指定快照对比'
}

function reasonLabel(reason: string | null | undefined): string {
  if (!reason) return '—'
  return REASON_LABELS[reason] ?? reason
}

/** 块状态是后端自由字典（dict[str, Any]），取值前必须窄化，不能直接渲染。 */
function describeState(state: Record<string, unknown> | null | undefined) {
  if (!state) return null
  const chars = Number(state.chars ?? 0)
  const reason = typeof state.reason === 'string' ? state.reason : ''
  const hash = typeof state.content_hash === 'string' ? state.content_hash : ''
  return { chars, reason, hash }
}

function BlockRow({ block }: { block: AgentSnapshotBlockDiff }) {
  const [open, setOpen] = useState(false)
  const tone =
    STATUS_BADGE[(block.status ?? 'unchanged') as keyof typeof STATUS_BADGE] ??
    'outline'
  const fields = (block.changed_fields ?? [])
    .map((field) => FIELD_LABELS[field] ?? field)
    .join('、')

  return (
    <li
      className={cn(
        'rounded-md border px-2.5 py-2 text-xs',
        block.status === 'added' && 'border-success/35 bg-success-soft/35',
        block.status === 'removed' && 'border-destructive/30 bg-destructive/5',
        block.status === 'changed' && 'border-warning/35 bg-warning-soft/35',
        block.status === 'unknown' && 'border-dashed bg-muted/25',
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-label={open ? '收起差异' : '展开差异'}
          className="text-muted-foreground hover:text-foreground"
          onClick={() => setOpen((value) => !value)}
        >
          {open ? (
            <ChevronDown aria-hidden="true" className="size-3.5" />
          ) : (
            <ChevronRight aria-hidden="true" className="size-3.5" />
          )}
        </button>
        <span className="font-medium">{block.label}</span>
        <Badge variant={tone}>{STATUS_LABELS[block.status] ?? block.status}</Badge>
        {fields ? (
          <span className="text-[11px] text-muted-foreground">变了：{fields}</span>
        ) : null}
        {block.hash_available === false ? (
          <Badge variant="outline" className="font-normal">
            缺内容 hash
          </Badge>
        ) : null}
      </div>

      {open ? (
        <div className="mt-2 grid gap-2 border-t pt-2 text-[11px] leading-relaxed text-muted-foreground sm:grid-cols-2">
          <div className="space-y-0.5">
            <p className="font-medium text-foreground">上一次</p>
            {describeState(block.base) ? (
              <>
                <p>{reasonLabel(describeState(block.base)?.reason)}</p>
                <p className="tabular-nums">
                  {describeState(block.base)?.chars} 字
                  {describeState(block.base)?.hash
                    ? ' · hash ' + describeState(block.base)?.hash.slice(0, 10) + '…'
                    : ' · 无 hash'}
                </p>
              </>
            ) : (
              <p>（这次才有）</p>
            )}
          </div>
          <div className="space-y-0.5">
            <p className="font-medium text-foreground">这一次</p>
            {describeState(block.target) ? (
              <>
                <p>{reasonLabel(describeState(block.target)?.reason)}</p>
                <p className="tabular-nums">
                  {describeState(block.target)?.chars} 字
                  {describeState(block.target)?.hash
                    ? ' · hash ' + describeState(block.target)?.hash.slice(0, 10) + '…'
                    : ' · 无 hash'}
                </p>
              </>
            ) : (
              <p>（这次没有了）</p>
            )}
          </div>
        </div>
      ) : null}
    </li>
  )
}

export function SnapshotDiffPanel({
  projectId,
  runId,
  className,
}: {
  projectId: string
  runId: string
  className?: string
}) {
  const query = useRunSnapshotDiff(projectId, runId)
  const [onlyChanged, setOnlyChanged] = useState(true)

  if (query.isPending) {
    return (
      <p className={cn('text-xs text-muted-foreground', className)}>
        正在比对上下文…
      </p>
    )
  }

  if (query.isError) {
    const error = query.error
    // 「快照不够两次」是正常状态，不是故障：先说清楚，别无意义地重试。
    if (error instanceof ApiError && error.code === 'AGENT_SNAPSHOT_DIFF_NEEDS_TWO') {
      return (
        <p className={cn('text-xs text-muted-foreground', className)}>
          {error.message}。生成过一次草稿之后再生成一次，就能看到两次的差别。
        </p>
      )
    }
    return (
      <p className={cn('text-xs text-destructive', className)}>
        读取上下文变化失败；不影响继续写作。
      </p>
    )
  }

  const diff = query.data
  const blocks = diff?.blocks ?? []
  const visible = onlyChanged
    ? blocks.filter((block) => block.status !== 'unchanged')
    : blocks
  const totals = diff?.totals ?? {}
  const changedCount =
    (totals.added ?? 0) + (totals.removed ?? 0) + (totals.changed ?? 0)

  return (
    <div className={cn('space-y-2', className)}>
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>{describeScope(diff?.scope ?? 'same_run')}</span>
        <span className="tabular-nums">
          新增 {totals.added ?? 0} · 移除 {totals.removed ?? 0} · 变化{' '}
          {totals.changed ?? 0} · 未变 {totals.unchanged ?? 0}
          {(totals.unknown ?? 0) > 0 ? ` · 判不出 ${totals.unknown}` : ''}
        </span>
        <span className="tabular-nums">
          {formatTime(diff?.base?.created_at)} #{shortId(diff?.base?.id)} →{' '}
          {formatTime(diff?.target?.created_at)} #{shortId(diff?.target?.id)}
        </span>
        {diff?.fingerprint_changed ? (
          <Badge variant="warning">上下文指纹已变</Badge>
        ) : null}
      </div>

      {(diff?.notes ?? []).map((note) => (
        <p
          key={note}
          className="rounded-md border border-dashed bg-muted/25 px-2.5 py-1.5 text-[11px] leading-relaxed text-muted-foreground"
        >
          {note}
        </p>
      ))}

      {changedCount === 0 ? (
        <p className="text-xs text-muted-foreground">
          两次快照的上下文块完全一致——这说明「换了生成结果」不是上下文造成的。
        </p>
      ) : null}

      {blocks.length > 0 ? (
        <label className="flex w-fit cursor-pointer items-center gap-1.5 text-[11px] text-muted-foreground">
          <input
            type="checkbox"
            className="size-3.5 accent-current"
            checked={onlyChanged}
            onChange={(event) => setOnlyChanged(event.target.checked)}
          />
          只看有变化的 {changedCount} 块
        </label>
      ) : null}

      <ul className="space-y-1">
        {visible.map((block) => (
          <BlockRow key={block.id} block={block} />
        ))}
      </ul>
    </div>
  )
}

/** 折叠入口：和「上下文检查」并排，默认收起，不挤占时间线。 */
export function SnapshotDiffToggle({
  projectId,
  runId,
}: {
  projectId: string
  runId: string | null
}) {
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
        <ArrowRightLeft aria-hidden="true" className="size-3.5" />
        上下文变化
        <span className="ml-auto font-normal text-muted-foreground">
          两次生成差在哪
        </span>
      </button>
      {open ? (
        <div className="border-t px-2.5 py-2">
          <SnapshotDiffPanel projectId={projectId} runId={runId} />
        </div>
      ) : null}
    </div>
  )
}
