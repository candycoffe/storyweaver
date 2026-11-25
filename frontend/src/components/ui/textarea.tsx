import * as React from 'react'

import { cn } from '@/lib/utils'

type TextareaProps = React.ComponentProps<'textarea'> & {
  /** 随内容自动增高；`rows` 仍作为最小高度。 */
  autoResize?: boolean
  /** 自动增高上限，例如 "40vh"；超过后出现内部滚动条。 */
  maxHeight?: number | string
}

function Textarea({
  className,
  autoResize = true,
  maxHeight,
  onInput,
  ref: externalRef,
  style,
  ...props
}: TextareaProps) {
  const ref = React.useRef<HTMLTextAreaElement>(null)

  // react-hook-form 的 register 会传 ref；必须和内部测高 ref 合并，否则内部 ref 为空。
  const setRef = React.useCallback(
    (element: HTMLTextAreaElement | null) => {
      ref.current = element
      if (typeof externalRef === 'function') {
        externalRef(element)
      } else if (externalRef) {
        ;(externalRef as React.RefObject<HTMLTextAreaElement | null>).current = element
      }
    },
    [externalRef],
  )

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

  const maxHeightValue =
    typeof maxHeight === 'number' ? `${maxHeight}px` : maxHeight

  return (
    <textarea
      ref={setRef}
      data-slot="textarea"
      style={{ ...style, ...(maxHeightValue ? { maxHeight: maxHeightValue } : {}) }}
      className={cn(
        'flex min-h-16 w-full rounded-md border border-input bg-transparent px-3 py-2 text-base shadow-xs outline-none transition-[color,box-shadow] placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-50 md:text-sm dark:bg-input/30',
        'focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50',
        'aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40',
        autoResize &&
          (maxHeightValue ? 'resize-none overflow-y-auto' : 'resize-none overflow-hidden'),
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