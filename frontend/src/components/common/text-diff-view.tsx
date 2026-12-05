import { useMemo } from 'react'

import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { diffLines, hasDiff } from '@/lib/text-diff'

interface TextDiffViewProps {
  /** 旧文本（左侧）。 */
  before: string | null | undefined
  /** 新文本（右侧）。 */
  after: string | null | undefined
  beforeLabel?: string
  afterLabel?: string
  /** 只在有差异时显示折叠汇总；默认 true。 */
  showSummary?: boolean
  className?: string
}

const OP_LABEL = {
  equal: '未变',
  insert: '新增',
  delete: '删除',
} as const

function tooLongHint(lineCount: number): string {
  return `两侧段落超过 ${lineCount} 行，已改为整体对照；逐段差异只在较短的正文里给出。`
}

/**
 * 共享的行级差异视图（方案 §3.6 / §9.3）。
 *
 * 同一份组件服务三处：版本历史里比较旧版与当前正文、草稿恢复时比较本地
 * 草稿与正式正文、以及后续 3.5 的「选区外是否被改动」判定。共用一套渲染
 * 的原因不是省代码，而是让「差异」在三个入口的判定标准完全一致——否则会
 * 出现「版本面板说有改动、草稿恢复说没有」这种自相矛盾。
 *
 * 中文正文按段（行）比较：一段一行是作者的书写习惯，按字符高亮在中文里
 * 噪声很大，也很难让人一眼看出删了哪整段。
 */
export function TextDiffView({
  before,
  after,
  beforeLabel = '旧版',
  afterLabel = '新版',
  showSummary = true,
  className,
}: TextDiffViewProps) {
  const result = useMemo(() => diffLines(before, after), [before, after])

  if (!hasDiff(result)) {
    return (
      <p className={cn('text-xs text-muted-foreground', className)}>
        两份正文没有任何差异。
      </p>
    )
  }

  return (
    <div className={cn('space-y-2', className)}>
      {showSummary ? (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>{beforeLabel} → {afterLabel}</span>
          <Badge variant="success">新增 {result.added} 行</Badge>
          <Badge variant="warning">删除 {result.removed} 行</Badge>
          {result.degraded ? (
            <Badge variant="outline">已简化</Badge>
          ) : null}
        </div>
      ) : null}

      {result.degraded ? (
        <p className="rounded-md border border-dashed bg-muted/30 px-2.5 py-1.5 text-[11px] leading-relaxed text-muted-foreground">
          {tooLongHint(800)}
        </p>
      ) : null}

      <ol className="max-h-96 overflow-auto rounded-md border bg-card font-mono text-[11px] leading-relaxed">
        {result.lines.map((line, index) => (
          <li
            key={`${line.op}-${line.left ?? 'x'}-${line.right ?? 'x'}-${index}`}
            className={cn(
              'flex gap-2 border-b px-2 py-0.5 last:border-b-0',
              line.op === 'insert' && 'bg-success-soft/50',
              line.op === 'delete' && 'bg-warning-soft/50',
            )}
          >
            <span className="w-8 shrink-0 select-none text-right text-muted-foreground tabular-nums">
              {line.left ?? ''}
            </span>
            <span className="w-8 shrink-0 select-none text-right text-muted-foreground tabular-nums">
              {line.right ?? ''}
            </span>
            <span
              className={cn(
                'w-6 shrink-0 select-none text-center',
                line.op === 'insert' && 'text-success-foreground',
                line.op === 'delete' && 'text-warning-foreground',
                line.op === 'equal' && 'text-muted-foreground/50',
              )}
              aria-label={OP_LABEL[line.op]}
            >
              {line.op === 'insert' ? '+' : line.op === 'delete' ? '−' : ' '}
            </span>
            <span
              className={cn(
                'whitespace-pre-wrap break-all',
                line.op === 'delete' && 'text-muted-foreground line-through decoration-1',
              )}
            >
              {line.text || '\u00a0'}
            </span>
          </li>
        ))}
      </ol>
    </div>
  )
}

interface DiffToggleButtonProps {
  active: boolean
  onClick: () => void
  disabled?: boolean
}

/** 版本列表里统一入口按钮，避免每个调用点各写一套文案。 */
export function DiffToggleButton({
  active,
  onClick,
  disabled,
}: DiffToggleButtonProps) {
  return (
    <button
      type="button"
      className={cn(
        'rounded border px-1.5 py-0.5 text-[11px] transition-colors',
        active
          ? 'border-primary/40 bg-primary/10 text-foreground'
          : 'text-muted-foreground hover:bg-accent',
        disabled && 'cursor-not-allowed opacity-50',
      )}
      disabled={disabled}
      onClick={onClick}
    >
      {active ? '收起差异' : '比较差异'}
    </button>
  )
}