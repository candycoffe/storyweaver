import { AlertTriangle, CheckCircle2, Loader2, X, XCircle } from 'lucide-react'

import type { ShotPlanJob } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

interface ShotPlanProgressProps {
  job: ShotPlanJob | undefined
  pending?: boolean
  onCancel: () => void
  onDismiss: () => void
  cancelling?: boolean
  dismissible?: boolean
}

const STATUS_LABELS: Record<string, string> = {
  pending: '排队中',
  running: '拆镜中',
  succeeded: '已完成',
  failed: '失败',
  partial: '部分完成',
  cancelled: '已取消',
}

/** 后台拆镜进度：批次进度 + token 用量 + 需人工确认数。 */
export function ShotPlanProgress({
  job,
  pending,
  onCancel,
  onDismiss,
  cancelling,
  dismissible = true,
}: ShotPlanProgressProps) {
  if (!job && !pending) return null

  const status = job?.status ?? 'pending'
  const active = status === 'pending' || status === 'running'
  const total = job?.total_batches ?? 0
  const done = job?.completed_batches ?? 0
  const percent = total > 0 ? Math.round((done / total) * 100) : 0
  const tokenPercent =
    job && job.token_budget > 0
      ? Math.min(Math.round((job.tokens_used / job.token_budget) * 100), 100)
      : 0

  return (
    <div className="space-y-2 rounded-md border bg-muted/20 px-3 py-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {active ? (
          <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
        ) : status === 'succeeded' ? (
          <CheckCircle2 className="size-3.5 text-success" aria-hidden="true" />
        ) : status === 'cancelled' ? (
          <XCircle className="size-3.5 text-muted-foreground" aria-hidden="true" />
        ) : (
          <AlertTriangle
            className="size-3.5 text-warning"
            aria-hidden="true"
          />
        )}
        <span className="font-medium">{STATUS_LABELS[status] ?? status}</span>
        {total > 0 ? (
          <span className="text-muted-foreground">
            第 {done}/{total} 批 · 已出 {job?.total_shots ?? 0} 镜
          </span>
        ) : null}
        {job?.needs_review ? (
          <Badge variant="outline" className="text-[10px]">
            {job.needs_review} 镜待确认
          </Badge>
        ) : null}
        <div className="ml-auto flex items-center gap-1">
          {active ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={cancelling}
              onClick={onCancel}
            >
              取消
            </Button>
          ) : dismissible ? (
            <Button size="sm" variant="ghost" onClick={onDismiss}>
              <X aria-hidden="true" />
              收起
            </Button>
          ) : null}
        </div>
      </div>

      {total > 0 ? (
        <div className="space-y-1">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-border">
            <div
              className="h-full rounded-full bg-primary transition-all"
              style={{ width: `${percent}%` }}
            />
          </div>
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>{percent}%</span>
            <span>
              token {job?.tokens_used ?? 0} / {job?.token_budget ?? 0}
              {tokenPercent >= 90 ? '（接近预算上限）' : ''}
            </span>
          </div>
        </div>
      ) : null}

      {job?.last_error_message ? (
        <p className="text-xs text-destructive">{job.last_error_message}</p>
      ) : null}
    </div>
  )
}