import { useState } from 'react'
import { RefreshCw } from 'lucide-react'

import type { OutlineGeneratedItem } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

interface CurrentRow {
  text: string
  nodeTitles: string[]
}

interface OutlinePreviewDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 当前草稿；只读对比。 */
  current: CurrentRow[]
  items: OutlineGeneratedItem[]
  warnings: string[]
  /** 只把勾选并编辑后的条目回填草稿；由调用方关闭弹窗。 */
  onApply: (selected: OutlineGeneratedItem[]) => void
  onSave?: (selected: OutlineGeneratedItem[]) => void
  saving?: boolean
  error?: string | null
}

/**
 * 大纲生成预览：左当前大纲只读、右 AI 新大纲可编辑；逐条勾选「采用」。
 * 应用后只回填草稿，大纲页点「保存」才落库。
 */
export function OutlinePreviewDialog({
  open,
  onOpenChange,
  current,
  items,
  warnings,
  onApply, onSave, saving, error,
}: OutlinePreviewDialogProps) {
  if (!open) {
    return null
  }
  return (
    <PreviewSession
      onOpenChange={onOpenChange}
      current={current}
      items={items}
      warnings={warnings}
      onApply={onApply}
      onSave={onSave}
      saving={saving}
      error={error}
    />
  )
}

interface PreviewSessionProps {
  onOpenChange: (open: boolean) => void
  current: CurrentRow[]
  items: OutlineGeneratedItem[]
  warnings: string[]
  onApply: (selected: OutlineGeneratedItem[]) => void
  onSave?: (selected: OutlineGeneratedItem[]) => void
  saving?: boolean
  error?: string | null
}

/** 单次打开期间的预览：编辑值、勾选状态随弹窗卸载自然清空。 */
function PreviewSession({
  onOpenChange,
  current,
  items,
  warnings,
  onApply, onSave, saving = false, error,
}: PreviewSessionProps) {
  const initialTexts = items.map((item) => item.text)
  const [edited, setEdited] = useState<string[]>(() => [...initialTexts])
  const [selected, setSelected] = useState<boolean[]>(() => items.map(() => true))

  const hasCurrent = current.length > 0
  const isPristine = edited.every((text, index) => text === initialTexts[index])
  const selectedCount = selected.filter(Boolean).length

  function setAll(checked: boolean) {
    setSelected(items.map(() => checked))
  }

  function applySelected(save = false) {
    const chosen = items.flatMap((item, index) =>
      selected[index]
        ? [{ ...item, text: (edited[index] ?? '').trim() }]
        : [],
    )
    if (save && onSave) onSave(chosen)
    else onApply(chosen)
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => { if (!saving) onOpenChange(open) }}
      title="AI 生成大纲"
      description="勾选并编辑要采用的条目，可直接保存，也可先回到编辑页调整。"
      className="max-w-5xl"
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setAll(true)}>
              全选
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setAll(false)}>
              全不选
            </Button>
          </div>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={isPristine}
            onClick={() => setEdited([...initialTexts])}
          >
            <RefreshCw aria-hidden="true" />
            恢复 AI 原文
          </Button>
        </div>

        {warnings.length > 0 ? (
          <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
            {warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        ) : null}

        <div
          className={cn(
            'max-h-[60vh] grid gap-4 overflow-y-auto pr-1',
            hasCurrent && 'lg:grid-cols-2',
          )}
        >
          {hasCurrent ? (
            <section className="space-y-2">
              <h3 className="text-sm font-semibold">当前大纲（{current.length} 条）</h3>
              <ol className="space-y-2">
                {current.map((row, index) => (
                  <li
                    key={index}
                    className="rounded-md border bg-muted/30 p-3 text-sm leading-6"
                  >
                    <span className="mr-2 text-muted-foreground">{index + 1}.</span>
                    {row.text}
                    {row.nodeTitles.length > 0 ? (
                      <p className="mt-1 text-xs text-muted-foreground">
                        已写节点：{row.nodeTitles.join('、')}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ol>
            </section>
          ) : null}

          <section className="space-y-2">
            <h3 className="text-sm font-semibold">
              AI 新大纲（{selectedCount}/{items.length}）
            </h3>
            <ol className="space-y-2">
              {items.map((item, index) => (
                <li key={index} className="space-y-2 rounded-md border p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium">第 {index + 1} 条</span>
                    <label className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        className="size-4 accent-primary"
                        aria-label={`采用第 ${index + 1} 条`}
                        checked={Boolean(selected[index])}
                        onChange={(event) =>
                          setSelected((currentSelected) =>
                            currentSelected.map((value, i) =>
                              i === index ? event.target.checked : value,
                            ),
                          )
                        }
                      />
                      采用
                    </label>
                  </div>
                  <Textarea
                    aria-label={`第 ${index + 1} 条 AI 新大纲`}
                    rows={2}
                    maxHeight="30vh"
                    maxLength={200}
                    value={edited[index] ?? ''}
                    onChange={(event) =>
                      setEdited((currentEdited) =>
                        currentEdited.map((value, i) =>
                          i === index ? event.target.value : value,
                        ),
                      )
                    }
                  />
                  {item.node_titles && item.node_titles.length > 0 ? (
                    <p className="text-xs text-muted-foreground">
                      已写节点：{item.node_titles.join('、')}
                    </p>
                  ) : null}
                </li>
              ))}
            </ol>
          </section>
        </div>

        <div className="flex flex-wrap justify-end gap-2">
          {error ? <p role="alert" className="w-full text-sm text-destructive">{error}</p> : null}
          <Button type="button" disabled={saving} variant="outline" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button
            type="button"
            variant={onSave ? 'outline' : 'default'}
            disabled={selectedCount === 0 || saving}
            onClick={() => applySelected()}
          >
            应用所选（{selectedCount}/{items.length}）
          </Button>
          {onSave ? <Button type="button" disabled={selectedCount === 0 || saving} onClick={() => applySelected(true)}>{saving ? '保存中…' : '采用并保存'}</Button> : null}
        </div>
      </div>
    </Dialog>
  )
}
