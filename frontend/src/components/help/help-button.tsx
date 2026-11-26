import { useHelp } from '@/lib/help-context'
import { cn } from '@/lib/utils'

interface HelpButtonProps {
  section: string
  block: string
  label: string
  className?: string
}

/** 大功能旁的「?」：打开使用说明并定位到对应小节。 */
export function HelpButton({ section, block, label, className }: HelpButtonProps) {
  const { openHelp } = useHelp()

  return (
    <button
      type="button"
      aria-label={`使用说明：${label}`}
      title={`使用说明：${label}`}
      onClick={() => openHelp({ section, block })}
      className={cn(
        'inline-flex size-5 shrink-0 items-center justify-center rounded-full border border-muted-foreground/40 text-[11px] font-semibold leading-none text-muted-foreground transition-colors hover:border-primary hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
        className,
      )}
    >
      ?
    </button>
  )
}