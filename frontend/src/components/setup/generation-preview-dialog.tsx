import { useState } from 'react'
import { RefreshCw } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

/** 故事事实 6 个字段的固定顺序；key 与后端 story_bible 字段一一对应。 */
const PREVIEW_FIELDS: {
  key: string
  label: string
  highlight?: boolean
}[] = [
  { key: 'logline', label: '一句话梗概', highlight: true },
  { key: 'characters', label: '人物与关系' },
  { key: 'world', label: '世界 / 环境' },
  { key: 'tone', label: '情绪基调' },
  { key: 'rules', label: '世界规则' },
  { key: 'ending_direction', label: '结局方向' },
]

function textValue(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function fieldValues(
  source: Record<string, unknown> | undefined,
): Record<string, string> {
  return Object.fromEntries(
    PREVIEW_FIELDS.filter((field) => field.key in (source ?? {})).map((field) => [
      field.key,
      textValue(source?.[field.key]),
    ]),
  )
}

interface GenerationPreviewDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  /** AI 原始结果；只有出现在这里的字段参与预览与勾选。 */
  data: Record<string, unknown>
  /** 生成/同步前的表单值；用于只读对比与默认勾选。 */
  oldData?: Record<string, string>
  /** 同步结果的正文证据，按字段展示。 */
  evidence?: Record<string, string>
  /** 只把勾选字段写回表单；由调用方关闭弹窗。 */
  onApply: (selected: Record<string, unknown>) => void
}

/**
 * 故事事实预览：左旧值只读、右新值可编辑；逐字段勾选「采用」。
 * 默认只勾有变化的字段；恢复 AI 原文不改变勾选。
 */
export function GenerationPreviewDialog({
  open,
  onOpenChange,
  title,
  data,
  oldData,
  evidence,
  onApply,
}: GenerationPreviewDialogProps) {
  if (!open) {
    return null
  }
  return (
    <PreviewSession
      onOpenChange={onOpenChange}
      title={title}
      data={data}
      oldData={oldData}
      evidence={evidence}
      onApply={onApply}
    />
  )
}

interface PreviewSessionProps {
  onOpenChange: (open: boolean) => void
  title: string
  data: Record<string, unknown>
  oldData?: Record<string, string>
  evidence?: Record<string, string>
  onApply: (selected: Record<string, unknown>) => void
}

/** 单次打开期间的预览：编辑值、勾选状态随弹窗卸载自然清空。 */
function PreviewSession({
  onOpenChange,
  title,
  data,
  oldData,
  evidence,
  onApply,
}: PreviewSessionProps) {
  const fields = PREVIEW_FIELDS.filter((field) => field.key in data)
  const initialValues = fieldValues(data)
  const [edited, setEdited] = useState<Record<string, string>>(() => ({
    ...initialValues,
  }))
  const [selected, setSelected] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(
      fields.map((field) => [
        field.key,
        textValue(data[field.key]).trim() !==
          textValue(oldData?.[field.key]).trim(),
      ]),
    ),
  )

  const hasOldContent = fields.some(
    (field) => textValue(oldData?.[field.key]).trim().length > 0,
  )
  const isPristine = fields.every(
    (field) => (edited[field.key] ?? '') === initialValues[field.key],
  )
  const selectedCount = fields.filter((field) => selected[field.key]).length

  function setAllChecked(checked: boolean) {
    setSelected(
      Object.fromEntries(fields.map((field) => [field.key, checked])),
    )
  }

  function applySelected() {
    const result: Record<string, unknown> = {}
    for (const field of fields) {
      if (selected[field.key]) {
        result[field.key] = edited[field.key] ?? ''
      }
    }
    onApply(result)
  }

  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title={title}
      className="max-w-6xl"
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => setAllChecked(true)}
            >
              全选
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => setAllChecked(false)}
            >
              全不选
            </Button>
          </div>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={isPristine}
            onClick={() => setEdited({ ...initialValues })}
          >
            <RefreshCw aria-hidden="true" />
            恢复 AI 原文
          </Button>
        </div>

        <div className="max-h-[60vh] space-y-3 overflow-y-auto pr-1">
          {fields.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              没有可应用的故事事实。
            </p>
          ) : null}
          {fields.map((field) => {
            const oldText = textValue(oldData?.[field.key])
            const newText = edited[field.key] ?? ''
            const proof = evidence?.[field.key]
            return (
              <section
                key={field.key}
                className={cn(
                  'space-y-2 rounded-md border p-3',
                  field.highlight && 'border-primary/30 bg-primary/5',
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold">{field.label}</h3>
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="size-4 accent-primary"
                      aria-label={`采用${field.label}`}
                      checked={Boolean(selected[field.key])}
                      onChange={(event) =>
                        setSelected((current) => ({
                          ...current,
                          [field.key]: event.target.checked,
                        }))
                      }
                    />
                    采用
                  </label>
                </div>
                <div
                  className={cn(
                    'grid gap-3',
                    hasOldContent && 'lg:grid-cols-2',
                  )}
                >
                  {hasOldContent ? (
                    <div className="min-w-0">
                      <p className="whitespace-pre-wrap rounded-md border bg-muted/30 p-2 text-sm leading-6">
                        {oldText.trim() ? (
                          oldText
                        ) : (
                          <span className="text-muted-foreground">
                            （此前为空）
                          </span>
                        )}
                      </p>
                    </div>
                  ) : null}

                  <div className="min-w-0 space-y-1">
                    <Textarea
                      aria-label={`${field.label} AI 新内容`}
                      rows={2}
                      maxHeight="40vh"
                      value={newText}
                      onChange={(event) =>
                        setEdited((current) => ({
                          ...current,
                          [field.key]: event.target.value,
                        }))
                      }
                    />
                    {proof ? (
                      <p className="text-xs text-muted-foreground">
                        正文证据：{proof}
                      </p>
                    ) : null}
                  </div>
                </div>
              </section>
            )
          })}
        </div>

        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            取消
          </Button>
          {selectedCount > 0 ? (
            <Button type="button" onClick={applySelected}>
              应用所选（{selectedCount}/{fields.length}）
            </Button>
          ) : null}
        </div>
      </div>
    </Dialog>
  )
}