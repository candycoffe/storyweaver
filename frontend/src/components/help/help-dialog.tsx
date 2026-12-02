import { useEffect, useMemo, useRef, useState } from 'react'

import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  HELP_SECTIONS,
  searchHelp,
  type HelpSection,
} from '@/lib/help-content'
import { cn } from '@/lib/utils'

interface HelpDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  initialSection?: string
  initialBlock?: string
}

function HelpBlocks({ section }: { section: HelpSection }) {
  return (
    <div className="space-y-5">
      {section.intro ? (
        <p className="text-sm leading-6 text-muted-foreground">{section.intro}</p>
      ) : null}
      {section.blocks.map((block) => (
        <section
          key={block.id}
          id={`help-${block.id}`}
          className="scroll-mt-4 space-y-2"
        >
          <h3 className="text-sm font-semibold">{block.title}</h3>
          <ul className="list-disc space-y-1.5 pl-5 text-sm leading-6 text-muted-foreground">
            {block.points.map((point) => (
              <li key={point}>{point}</li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

/** 全局使用说明弹窗：左侧目录 + 右侧内容 + 搜索；区块「?」通过 initialBlock 定位。 */
export function HelpDialog({
  open,
  onOpenChange,
  initialSection,
  initialBlock,
}: HelpDialogProps) {
  const [query, setQuery] = useState('')
  const [activeSection, setActiveSection] = useState(initialSection ?? 'start')
  const [focusBlock, setFocusBlock] = useState<string | null>(initialBlock ?? null)
  const contentRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) {
      return
    }
    setQuery('')
    setActiveSection(initialSection ?? 'start')
    setFocusBlock(initialBlock ?? null)
  }, [open, initialSection, initialBlock])

  useEffect(() => {
    if (!open || !focusBlock) {
      return
    }
    const timer = window.setTimeout(() => {
      document
        .getElementById(`help-${focusBlock}`)
        ?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    }, 60)
    return () => window.clearTimeout(timer)
  }, [open, activeSection, focusBlock])

  const filtered = useMemo(() => searchHelp(query), [query])
  const searching = Boolean(query.trim())
  const active =
    filtered.find((section) => section.id === activeSection) ??
    filtered[0] ??
    HELP_SECTIONS[0]

  function selectSection(sectionId: string) {
    setActiveSection(sectionId)
    setFocusBlock(null)
    contentRef.current?.scrollTo({ top: 0 })
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="使用说明"
      description="按当前步骤定位；也可以直接搜索。"
      className="max-w-5xl"
    >
      <div className="space-y-3">
        <Input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索：方向冲突、候选、导出、视觉设定…"
          aria-label="搜索使用说明"
        />

        <div className="flex h-[62vh] min-h-[320px] gap-4">
          {!searching ? (
            <>
              <nav
                className="hidden w-40 shrink-0 space-y-1 overflow-y-auto border-r pr-3 md:block"
                aria-label="使用说明目录"
              >
                {HELP_SECTIONS.map((section) => (
                  <button
                    key={section.id}
                    type="button"
                    onClick={() => selectSection(section.id)}
                    className={cn(
                      'block w-full rounded-md px-3 py-2 text-left text-sm transition-colors',
                      active.id === section.id
                        ? 'bg-primary text-primary-foreground'
                        : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                    )}
                  >
                    {section.title}
                  </button>
                ))}
              </nav>

              <div ref={contentRef} className="min-w-0 flex-1 overflow-y-auto pr-1">
                <div className="md:hidden">
                  <select
                    className="mb-3 h-9 w-full rounded-md border bg-transparent px-3 text-sm"
                    value={active.id}
                    onChange={(event) => selectSection(event.target.value)}
                    aria-label="选择使用说明章节"
                  >
                    {HELP_SECTIONS.map((section) => (
                      <option key={section.id} value={section.id}>
                        {section.title}
                      </option>
                    ))}
                  </select>
                </div>
                <h2 className="mb-3 text-base font-semibold">{active.title}</h2>
                <HelpBlocks section={active} />
              </div>
            </>
          ) : (
            <div className="min-w-0 flex-1 overflow-y-auto pr-1">
              {filtered.length === 0 ? (
                <p className="text-sm text-muted-foreground">没有找到匹配的说明。</p>
              ) : (
                <div className="space-y-6">
                  {filtered.map((section) => (
                    <section key={section.id} className="space-y-3">
                      <h2 className="text-base font-semibold">{section.title}</h2>
                      <HelpBlocks section={section} />
                    </section>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </Dialog>
  )
}