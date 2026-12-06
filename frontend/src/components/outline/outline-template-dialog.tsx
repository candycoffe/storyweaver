import { useState } from 'react'
import { LayoutTemplate } from 'lucide-react'

import {
  OUTLINE_TEMPLATES,
  renderTemplateBeats,
  templateInsertMode,
  type OutlineTemplate,
} from '@/lib/outline-templates'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

interface OutlineTemplateDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 项目标题，用来替换模板里的 `{title}`。 */
  projectTitle: string
  /** 当前已保存的大纲条数，决定「追加」还是「替换」。 */
  existingCount: number
  /** 作品类型，用于把对应模板排在前面。可为空。 */
  workType?: string
  /** 把选中的条目回填草稿；`mode` 决定替换还是追加。由调用方关闭弹窗。 */
  onApply: (
    texts: string[],
    mode: 'replace' | 'append',
    templateId: string,
  ) => void
}

/**
 * 大纲模板选择（方案 §3.3）。
 *
 * 交互上刻意做成「选模板 → 看到条目 → 还能改 → 再回填」，不是「点一下自动
 * 生成大纲」。理由：模板一旦表现为「一键成型」，作者就不会去改它，而方案
 * 把「模板被误认为成功公式」列为主要风险。让人先读到每一条，才有机会判断
 * 哪条不符合自己的故事。
 */
export function OutlineTemplateDialog({
  open,
  onOpenChange,
  projectTitle,
  existingCount,
  workType,
  onApply,
}: OutlineTemplateDialogProps) {
  if (!open) {
    return null
  }
  return (
    <TemplateSession
      onOpenChange={onOpenChange}
      projectTitle={projectTitle}
      existingCount={existingCount}
      workType={workType}
      onApply={onApply}
    />
  )
}

interface TemplateSessionProps {
  onOpenChange: (open: boolean) => void
  projectTitle: string
  existingCount: number
  workType?: string
  onApply: (
    texts: string[],
    mode: 'replace' | 'append',
    templateId: string,
  ) => void
}

/** 单次打开期间的选择与编辑；关闭即丢弃，不会留下半选状态。 */
function TemplateSession({
  onOpenChange,
  projectTitle,
  existingCount,
  workType,
  onApply,
}: TemplateSessionProps) {
  // 与作品类型匹配的模板排前面，其余保持定义顺序。类型为空时不动。
  const ordered = [...OUTLINE_TEMPLATES].sort((left, right) => {
    const leftHit = left.forWorkType && left.forWorkType === workType ? 0 : 1
    const rightHit = right.forWorkType && right.forWorkType === workType ? 0 : 1
    return leftHit - rightHit
  })

  const [selectedId, setSelectedId] = useState<string>(ordered[0]?.id ?? '')
  const template = ordered.find((item) => item.id === selectedId) ?? ordered[0]
  const [edited, setEdited] = useState<string[]>(() =>
    template ? renderTemplateBeats(template, projectTitle) : [],
  )

  const mode = templateInsertMode(existingCount)

  function selectTemplate(next: OutlineTemplate) {
    setSelectedId(next.id)
    setEdited(renderTemplateBeats(next, projectTitle))
  }

  function updateBeat(index: number, text: string) {
    setEdited((current) =>
      current.map((value, i) => (i === index ? text : value)),
    )
  }

  function removeBeat(index: number) {
    setEdited((current) => current.filter((_, i) => i !== index))
  }

  const usable = edited.map((text) => text.trim()).filter(Boolean)

  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title="用模板起个骨架"
      description="模板只是参考顺序，不是公式。选一个接近的，然后随便改、删、加。不选也完全没问题。"
      className="max-w-3xl"
    >
      <div className="space-y-4">
        <div className="grid gap-2 sm:grid-cols-2">
          {ordered.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={item.id === selectedId}
              onClick={() => selectTemplate(item)}
              className={cn(
                'rounded-lg border px-3 py-2.5 text-left transition-colors',
                item.id === selectedId
                  ? 'border-primary bg-primary/5'
                  : 'hover:bg-accent/60',
              )}
            >
              <span className="flex items-center gap-2 text-sm font-medium">
                <LayoutTemplate aria-hidden="true" className="size-4" />
                {item.label}
                {item.id === selectedId ? (
                  <Badge variant="secondary">已选</Badge>
                ) : null}
              </span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                {item.summary}
              </span>
            </button>
          ))}
        </div>

        {template ? (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">
                {template.label}（{edited.length} 条）
              </h3>
              {template.chaptered ? (
                <span className="text-xs text-muted-foreground">
                  按章节推进；短篇不必拆章
                </span>
              ) : null}
            </div>

            <ol className="max-h-[45vh] space-y-2 overflow-y-auto pr-1">
              {edited.map((text, index) => (
                <li key={index} className="flex items-start gap-2">
                  <span className="mt-2.5 w-5 shrink-0 text-right text-xs tabular-nums text-muted-foreground">
                    {index + 1}
                  </span>
                  <Textarea
                    aria-label={`模板第 ${index + 1} 条`}
                    rows={1}
                    maxHeight="20vh"
                    maxLength={200}
                    className="min-h-9 py-1.5 text-sm"
                    value={text}
                    onChange={(event) => updateBeat(index, event.target.value)}
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="mt-0.5 shrink-0 text-muted-foreground"
                    aria-label={`移除第 ${index + 1} 条`}
                    onClick={() => removeBeat(index)}
                  >
                    删
                  </Button>
                </li>
              ))}
            </ol>
          </div>
        ) : null}

        <p className="rounded-md bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
          {mode === 'append'
            ? `现在已有 ${existingCount} 条大纲，这些会追加在后面，不会覆盖已有内容。`
            : '应用后进入大纲草稿；点「保存」才落库，随时可以全部改掉。'}
        </p>

        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            不用模板
          </Button>
          <Button
            type="button"
            disabled={usable.length === 0}
            onClick={() => onApply(usable, mode, template.id)}
          >
            填入这些条目（{usable.length}）
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

/**
 * 模板正在被使用时的提示条。
 *
 * 为什么不塞进大纲页的 header：header 已经有大纲条数与未保存标记，再加一行
 * 会把「现在有多少条」这个最常用的信息挤掉。放在列表上方一行浅色说明，
 * 只在刚用过模板且还没保存时出现。
 */
export function TemplateNotice({
  label,
  onDismiss,
}: {
  label: string
  onDismiss: () => void
}) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border border-dashed px-3 py-2 text-xs text-muted-foreground">
      <span>
        已按「{label}」填入草稿。这些只是参考顺序——不合用的直接删，或者整段改。
      </span>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        className="shrink-0"
        onClick={onDismiss}
      >
        知道了
      </Button>
    </div>
  )
}