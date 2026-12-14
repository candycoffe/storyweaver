import * as React from 'react'

import { cn } from '@/lib/utils'

/**
 * 基于原生 `<dialog>` 的受控弹窗。
 * 供新建、删除确认、生成分支等场景复用，不引入额外弹窗库。
 */
interface DialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  children: React.ReactNode
  className?: string
}

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  className,
}: DialogProps) {
  const dialogRef = React.useRef<HTMLDialogElement>(null)
  const titleId = React.useId()

  React.useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) {
      return
    }

    if (open && !dialog.open) {
      dialog.showModal()
    } else if (!open && dialog.open) {
      dialog.close()
    }
  }, [open])

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault()
        onOpenChange(false)
      }}
      onClick={(event) => {
        // 点击遮罩（事件目标是 dialog 自身）时关闭；点击内容区不关闭。
        if (event.target === dialogRef.current) {
          onOpenChange(false)
        }
      }}
      className={cn(
        'm-auto max-h-[88dvh] w-[calc(100%-1.5rem)] max-w-lg overflow-y-auto overscroll-contain rounded-xl border bg-card p-0 text-card-foreground shadow-xl backdrop:bg-black/35 backdrop:backdrop-blur-[2px]',
        className,
      )}
    >
      <div className="space-y-4 p-5 sm:p-6">
        <div className="space-y-1.5">
          <h2 id={titleId} className="text-base font-semibold tracking-tight">
            {title}
          </h2>
          {description ? (
            <p className="text-sm leading-relaxed text-muted-foreground">{description}</p>
          ) : null}
        </div>
        {children}
      </div>
    </dialog>
  )
}