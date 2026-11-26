import { useEffect, useId, useState } from 'react'
import { ChevronDown, X } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { PRESET_MAIN_COUNT } from '@/lib/style-presets'
import { cn } from '@/lib/utils'

interface PresetChipsProps {
  label: string
  options: readonly string[]
  selected: string[]
  customPresets: string[]
  onChange: (next: string[]) => void
  onCustomPresetsChange: (next: string[]) => void
  /** 主风格用 single；辅风格/禁令用默认的 multi。 */
  mode?: 'single' | 'multi'
}

/** 主行常用预设 + 「更多」浮层（隐藏预设、自定义预设与内联新增）。 */
export function PresetChips({
  label,
  options,
  selected,
  customPresets,
  onChange,
  onCustomPresetsChange,
  mode = 'multi',
}: PresetChipsProps) {
  const [open, setOpen] = useState(false)
  const [customDraft, setCustomDraft] = useState('')
  const panelId = useId()

  useEffect(() => {
    if (!open) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [open])

  const visibleOptions = options.slice(0, PRESET_MAIN_COUNT)
  const hiddenOptions = options.slice(PRESET_MAIN_COUNT)
  const cleanCustom = Array.from(
    new Set(customPresets.filter((value) => !options.includes(value))),
  )
  const selectedExtras = Array.from(
    new Set([
      ...hiddenOptions.filter((option) => selected.includes(option)),
      ...cleanCustom.filter((value) => selected.includes(value)),
      ...selected.filter(
        (value) => !options.includes(value) && !cleanCustom.includes(value),
      ),
    ]),
  )

  function toggle(value: string) {
    if (mode === 'single') {
      onChange(selected.includes(value) ? [] : [value])
      return
    }
    onChange(
      selected.includes(value)
        ? selected.filter((item) => item !== value)
        : [...selected, value],
    )
  }

  function addCustom() {
    const value = customDraft.trim().replace(/\s+/g, ' ')
    if (!value) {
      return
    }
    if (!options.includes(value) && !customPresets.includes(value)) {
      onCustomPresetsChange([...customPresets, value])
    }
    if (mode === 'single') {
      onChange([value])
    } else if (!selected.includes(value)) {
      onChange([...selected, value])
    }
    setCustomDraft('')
  }

  function removeCustom(value: string) {
    onCustomPresetsChange(customPresets.filter((item) => item !== value))
    if (selected.includes(value)) {
      onChange(selected.filter((item) => item !== value))
    }
  }

  return (
    <div className="relative" role="group" aria-label={`${label}预设`}>
      <div className="flex flex-wrap gap-2">
        {visibleOptions.map((option) => (
          <Button
            key={`builtin-${option}`}
            type="button"
            size="sm"
            variant={selected.includes(option) ? 'default' : 'outline'}
            aria-pressed={selected.includes(option)}
            onClick={() => toggle(option)}
          >
            {option}
          </Button>
        ))}

        {selectedExtras.map((value) => (
          <Button
            key={`extra-${value}`}
            type="button"
            size="sm"
            variant="default"
            aria-pressed={true}
            title={cleanCustom.includes(value) ? '自定义预设' : undefined}
            onClick={() => toggle(value)}
          >
            {value}
          </Button>
        ))}

        <Button
          type="button"
          size="sm"
          variant="outline"
          className="ml-auto"
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen((current) => !current)}
        >
          更多
          <ChevronDown
            aria-hidden="true"
            className={cn('size-4 transition-transform', open && 'rotate-180')}
          />
        </Button>
      </div>

      {open ? (
        <>
          <button
            type="button"
            tabIndex={-1}
            aria-label={`关闭${label}更多预设`}
            className="fixed inset-0 z-10 cursor-default border-0 bg-transparent p-0"
            onClick={() => setOpen(false)}
          />
          <div
            id={panelId}
            role="dialog"
            aria-label={`${label}更多预设`}
            className="absolute top-full right-0 z-20 mt-2 max-h-[60vh] w-[min(22rem,calc(100vw-2rem))] space-y-4 overflow-y-auto rounded-xl border bg-card p-3 shadow-lg"
          >
            {hiddenOptions.length > 0 ? (
              <section className="space-y-2">
                <h4 className="text-xs font-semibold text-muted-foreground">更多内置预设</h4>
                <div className="flex flex-wrap gap-2">
                  {hiddenOptions.map((option) => (
                    <Button
                      key={`hidden-${option}`}
                      type="button"
                      size="sm"
                      variant={selected.includes(option) ? 'default' : 'outline'}
                      aria-pressed={selected.includes(option)}
                      onClick={() => toggle(option)}
                    >
                      {option}
                    </Button>
                  ))}
                </div>
              </section>
            ) : null}

            <section className="space-y-2">
              <h4 className="text-xs font-semibold text-muted-foreground">自定义预设</h4>
              {cleanCustom.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {cleanCustom.map((value) => (
                    <div
                      key={`custom-${value}`}
                      className={cn(
                        'inline-flex items-center overflow-hidden rounded-md border',
                        selected.includes(value) ? 'border-primary bg-primary' : 'bg-background',
                      )}
                    >
                      <button
                        type="button"
                        aria-pressed={selected.includes(value)}
                        onClick={() => toggle(value)}
                        className={cn(
                          'px-2.5 py-1 text-xs font-medium',
                          selected.includes(value)
                            ? 'text-primary-foreground'
                            : 'text-foreground hover:bg-accent',
                        )}
                      >
                        {value}
                      </button>
                      <button
                        type="button"
                        aria-label={`删除自定义预设「${value}」`}
                        title="删除自定义预设"
                        onClick={() => removeCustom(value)}
                        className={cn(
                          'border-l p-1',
                          selected.includes(value)
                            ? 'border-primary-foreground/30 text-primary-foreground/80 hover:text-primary-foreground'
                            : 'text-muted-foreground hover:bg-accent hover:text-foreground',
                        )}
                      >
                        <X className="size-3" aria-hidden="true" />
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">还没有自定义预设。</p>
              )}

              <div className="flex gap-2">
                <Input
                  value={customDraft}
                  maxLength={20}
                  placeholder="输入自定义预设（最多 20 字）"
                  aria-label={`新增${label}自定义预设`}
                  onChange={(event) => setCustomDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault()
                      addCustom()
                    }
                  }}
                />
                <Button
                  type="button"
                  size="sm"
                  disabled={!customDraft.trim()}
                  onClick={addCustom}
                >
                  添加
                </Button>
              </div>
            </section>
          </div>
        </>
      ) : null}
    </div>
  )
}