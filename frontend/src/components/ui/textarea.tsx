import * as React from 'react'

import { cn } from '@/lib/utils'

type TextareaProps = React.ComponentProps<'textarea'> & {
  /** 随内容自动增高；`rows` 仍作为最小高度。 */
  autoResize?: boolean
}

function Textarea({
  className,
  autoResize = true,
  onInput,
  ...props
}: TextareaProps) {
  const ref = React.useRef<HTMLTextAreaElement>(null)

  const resize = React.useCallback(() => {
    const element = ref.current
    if (!element || !autoResize) {
      return
    }
    element.style.height = 'auto'
    // border-box 下 height 含边框；补上边框高度，避免始终差 2px 出现滚动条。
    const borderHeight = element.offsetHeight - element.clientHeight
    element.style.height = `${element.scrollHeight + borderHeight}px`
  }, [autoResize])

  // 每次父组件重渲染都量一次：react-hook-form 的 reset/AI 回填不会触发 input。
  React.useLayoutEffect(() => {
    resize()
  })

  React.useEffect(() => {
    if (!autoResize) {
      return
    }
    // 首次挂载后 RHF 可能才把 defaultValue 写进 DOM，补量一次。
    const frame = window.requestAnimationFrame(resize)
    window.addEventListener('resize', resize)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('resize', resize)
    }
  }, [autoResize, resize])

  return (
    <textarea
      ref={ref}
      data-slot="textarea"
      className={cn(
        'flex min-h-16 w-full rounded-md border border-input bg-transparent px-3 py-2 text-base shadow-xs outline-none transition-[color,box-shadow] placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-50 md:text-sm dark:bg-input/30',
        'focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50',
        'aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40',
        autoResize && 'resize-none overflow-hidden',
        className,
      )}
      onInput={(event) => {
        resize()
        onInput?.(event)
      }}
      {...props}
    />
  )
}

export { Textarea }