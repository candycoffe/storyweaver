import type * as React from 'react'

import { cn } from '@/lib/utils'

interface PageHeaderProps {
  title: string
  /** 一到两句说明该页在做什么；能省则省，不要写成功能清单 */
  description?: string
  /** 标题旁的徽标、计数等 */
  meta?: React.ReactNode
  /** 右侧主次操作，按重要性从右到左排列 */
  actions?: React.ReactNode
  /** 标题后的「?」入口 */
  help?: React.ReactNode
  className?: string
}

/**
 * 页面标题区：8 个页面共用同一套字阶与间距。
 * 之前各页自己写 h2 + 一堆 size="sm" 按钮，标题字号和按钮对齐都不一致。
 */
export function PageHeader({
  title,
  description,
  meta,
  actions,
  help,
  className,
}: PageHeaderProps) {
  return (
    <header className={cn('flex flex-wrap items-start gap-x-3 gap-y-3', className)}>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-[1.375rem] leading-tight font-semibold tracking-tight">
            {title}
          </h1>
          {help}
          {meta}
        </div>
        {description ? (
          <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-muted-foreground">
            {description}
          </p>
        ) : null}
      </div>
      {actions ? (
        // 不能只写 shrink-0：flex 容器一旦不允许收缩，宽度就按最大内容算，
        // 窄屏上会把整行推出视口（分镜页的按钮就被裁掉过）。窄屏让它独占一行再换行。
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2 max-sm:w-full sm:shrink-0">
          {actions}
        </div>
      ) : null}
    </header>
  )
}