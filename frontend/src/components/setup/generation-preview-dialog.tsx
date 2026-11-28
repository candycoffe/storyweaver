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
    PREVIEW_FIELDS.map((field) => [field.key, textValue(source?.[field.key])]),
  )
}

interface GenerationPreviewDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  /** AI 原始结果；用于初始值与「恢复 AI 原文」，只有 6 个字段参与编辑。 */
  data: Record<string, unknown>
  /** 生成前的表单值；任一字段非空时显示只读对比。 */
  oldData?: Record<string, string>
  /** 应用编辑后的 6 个字段；由调用方关闭弹窗。 */
  onApply: (edited: Record<string, unknown>) => void
}

/**
 * 故事事实生成预览：旧内容只读对比，AI 新内容可编辑；
 * 点「应用到表单」才把编辑值交给调用方，应用前不改表单。
 */
export function GenerationPreviewDialog({
  open,
  onOpenChange,
  title,
  data,
  oldData,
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
      onApply={onApply}
    />
  )
}

interface PreviewSessionProps {
  onOpenChange: (open: boolean) => void
  title: string
  data: Record<string, unknown>
  oldData?: Record<string, string>
  onApply: (edited: Record<string, unknown>) => void
}

/** 单次打开期间的预览：编辑值随弹窗卸载自然清空。 */
function PreviewSession({
  onOpenChange,
  title,
  data,
  oldData,
  onApply,
}: PreviewSessionProps) {
  // data 只在本次打开期间固定；初始值用于「恢复 AI 原文」和判断是否有改动。
  const initialValues = fieldValues(data)
  const [edited, setEdited] = useState<Record<string, string>>(() =>
    fieldValues(data),
  )

  const hasOldContent = PREVIEW_FIELDS.some(
    (field) => textValue(oldData?.[field.key]).trim().length > 0,
  )
  const isPristine = PREVIEW_FIELDS.every(
    (field) => (edited[field.key] ?? '') === initialValues[field.key],
  )

  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title={title}
      className="max-w-5xl"
    >
      <div className="space-y-3">
        <div className="flex justify-end">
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
          {PREVIEW_FIELDS.map((field) => {
            const oldText = textValue(oldData?.[field.key])
            const newText = edited[field.key] ?? ''
            return (
              <section
                key={field.key}
                className={cn(
                  'space-y-2 rounded-md border p-3',
                  field.highlight && 'border-primary/30 bg-primary/5',
                )}
              >
                <h3 className="text-sm font-semibold">{field.label}</h3>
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

                  <div className="min-w-0">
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
          <Button type="button" onClick={() => onApply({ ...edited })}>
            应用到表单
          </Button>
        </div>
      </div>
    </Dialog>
  )
}