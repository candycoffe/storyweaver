import type * as React from 'react'
import { CircleAlert, Info, TriangleAlert } from 'lucide-react'

import { cn } from '@/lib/utils'

type CalloutTone = 'info' | 'warning' | 'danger' | 'success'

const TONE_STYLE: Record<CalloutTone, string> = {
  info: 'border-border bg-muted/50 text-foreground',
  warning:
    'border-warning/35 bg-warning-soft text-warning-foreground',
  danger: 'border-destructive/35 bg-destructive/5 text-destructive',
  success: 'border-success/35 bg-success-soft text-success-foreground',
}

const TONE_ICON = {
  info: Info,
  warning: TriangleAlert,
  danger: CircleAlert,
  success: Info,
} as const

interface CalloutProps {
  tone?: CalloutTone
  /** 关闭图标列，用于原本就是纯文字提示条的场景 */
  iconless?: boolean
  className?: string
  children: React.ReactNode
  /** 右侧操作区（如「重试」） */
  action?: React.ReactNode
}

/**
 * 页面级提示条：错误、警告、中性说明、成功统一走这里。
 * 之前这些条子在各页面手写了十几遍，圆角/边色/内边距各不相同。
 */
export function Callout({
  tone = 'info',
  iconless = false,
  className,
  children,
  action,
}: CalloutProps) {
  const Icon = TONE_ICON[tone]

  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn(
        'flex items-start gap-2.5 rounded-lg border px-3.5 py-2.5 text-sm',
        TONE_STYLE[tone],
        className,
      )}
    >
      {iconless ? null : (
        <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0 opacity-80" />
      )}
      <div className="min-w-0 flex-1">{children}</div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  )
}

interface EmptyStateProps {
  icon?: React.ComponentType<{ className?: string; 'aria-hidden'?: boolean | 'true' }>
  title: string
  description?: string
  children?: React.ReactNode
  className?: string
}

/** 空状态：虚线框 + 一句说明 + 一个主行动，避免页面出现“死路”。 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  children,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed bg-card/60 px-6 py-14 text-center',
        className,
      )}
    >
      {Icon ? (
        <span className="flex size-10 items-center justify-center rounded-full bg-muted text-muted-foreground">
          <Icon aria-hidden="true" className="size-5" />
        </span>
      ) : null}
      <div className="space-y-1">
        <p className="text-[0.9375rem] font-medium">{title}</p>
        {description ? (
          <p className="mx-auto max-w-sm text-sm leading-relaxed text-muted-foreground">
            {description}
          </p>
        ) : null}
      </div>
      {children ? (
        <div className="mt-1 flex flex-wrap items-center justify-center gap-2">{children}</div>
      ) : null}
    </div>
  )
}