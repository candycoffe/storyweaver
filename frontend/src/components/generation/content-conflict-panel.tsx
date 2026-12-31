import { AlertTriangle, RefreshCw, ShieldCheck } from 'lucide-react'

import type { Conflict, QualityReport } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

interface ContentConflictPanelProps {
  conflicts: Conflict[]
  quality: QualityReport | null | undefined
  onRecheck?: () => void
  isChecking?: boolean
}

/** 台账冲突区：冲突未清零时明确阻止替换，并允许手动修改后复检。 */
export function ContentConflictPanel({
  conflicts,
  quality,
  onRecheck,
  isChecking = false,
}: ContentConflictPanelProps) {
  if (!quality) {
    return null
  }

  const blocking = Boolean(quality.blocked || quality.degraded)
  const visibleNotes = [...new Set(quality.notes ?? [])]
  const notes = visibleNotes.length ? (
    <details className="mt-2 rounded border p-2 text-muted-foreground">
      <summary className="cursor-pointer">查看本稿核对说明</summary>
      <ul className="mt-2 space-y-1">
        {visibleNotes.map((note) => <li key={note}>{note}</li>)}
      </ul>
    </details>
  ) : null

  if (conflicts.length === 0 && (quality.blocked || quality.degraded)) {
    return (
      <div role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <AlertTriangle className="size-4 text-destructive" aria-hidden="true" />
          <span className="font-medium text-destructive">核对未完成或未通过，不能采用本稿。</span>
          {onRecheck ? <Button type="button" size="sm" variant="outline" disabled={isChecking} onClick={onRecheck}>
            {isChecking ? '检查中…' : '重新检查冲突'}
          </Button> : null}
        </div>
        {notes}
      </div>
    )
  }

  if (conflicts.length === 0) {
    return (
      <div className="rounded-md border bg-muted/20 p-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <ShieldCheck className="size-4 text-success-foreground" aria-hidden="true" />
          <span className="text-sm font-medium">台账冲突</span>
          <Badge variant="secondary">0</Badge>
          <span className="text-muted-foreground">
            已自动重写 {quality.rewrite_rounds} 轮（冲突 {quality.conflict_rounds} /
            去 AI 味 {quality.lint_rounds}）；冲突清零后才进入去 AI 味。
          </span>
        </div>
        {notes}
      </div>
    )
  }

  return (
    <div className={blocking ? 'rounded-md border border-destructive/40 bg-destructive/5 p-3 text-xs' : 'rounded-md border border-warning/40 bg-warning-soft p-3 text-xs'}>
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className={blocking ? 'size-4 text-destructive' : 'size-4 text-warning-foreground'} aria-hidden="true" />
        <span className="text-sm font-medium">台账冲突</span>
        <Badge variant={blocking ? 'destructive' : 'warning'}>{conflicts.length}</Badge>
        <span className={blocking ? 'text-destructive' : 'text-warning-foreground'}>{blocking ? '冲突未清零，不能替换到正文。' : '这些是非阻断提醒，请核对后再决定是否采用。'}</span>
        {onRecheck ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="ml-auto"
            disabled={isChecking}
            onClick={onRecheck}
          >
            <RefreshCw
              className={isChecking ? 'animate-spin' : undefined}
              aria-hidden="true"
            />
            {isChecking ? '检查中…' : '重新检查冲突'}
          </Button>
        ) : null}
      </div>
      <p className="mt-2 text-muted-foreground">
        已自动重写 {quality.rewrite_rounds} 轮（冲突 {quality.conflict_rounds} / 去 AI
        味 {quality.lint_rounds}）。请按下面证据手动修改冲突句，再点「重新检查冲突」。
      </p>
      {notes}
      <ul className="mt-3 space-y-2">
        {conflicts.map((conflict, index) => (
          <li
            key={`${conflict.rule_id}-${conflict.start}-${index}`}
            className="rounded border bg-card px-2 py-1.5"
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{conflict.label}</span>
              <Badge variant="outline">{conflict.severity}</Badge>
            </div>
            <p className="mt-1 text-muted-foreground">草稿：「{conflict.excerpt}」</p>
            <p className="mt-0.5">台账：{conflict.ledger_entry}</p>
            <p className="mt-0.5">{conflict.suggestion}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}