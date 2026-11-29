import { Loader2 } from 'lucide-react'

import type { StoryBibleAuditField } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'

import { STORY_BIBLE_FIELD_LABELS, VERDICT_LABELS } from '@/lib/story-bible'

export type StoryBibleConflictAction =
  | 'text_wins'
  | 'retcon'
  | 'plan'
  | 'edit_text'

interface StoryBibleConflictDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  fields: StoryBibleAuditField[]
  pending?: boolean
  onChoose: (action: StoryBibleConflictAction) => void
}

/**
 * 故事事实与正文冲突：四个处理方向 + 取消。
 * 「去改正文」不保存，由调用方跳转到证据章节。
 */
export function StoryBibleConflictDialog({
  open,
  onOpenChange,
  fields,
  pending = false,
  onChoose,
}: StoryBibleConflictDialogProps) {
  if (!open) {
    return null
  }

  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title="故事事实与正文冲突"
      description="正文是你确认过的内容；先决定这次怎么处理，再保存。"
      className="max-w-3xl"
    >
      <div className="max-h-[55vh] space-y-3 overflow-y-auto pr-1">
        {fields.map((field) => (
          <section key={field.field} className="space-y-2 rounded-md border p-3">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold">
                {STORY_BIBLE_FIELD_LABELS[field.field] ?? field.field}
              </h3>
              <Badge
                variant={field.verdict === 'text_wins' ? 'default' : 'secondary'}
              >
                {VERDICT_LABELS[field.verdict] ?? field.verdict}
              </Badge>
              {field.evidence_node_title ? (
                <span className="text-xs text-muted-foreground">
                  证据章节：{field.evidence_node_title}
                </span>
              ) : null}
            </div>
            {field.reason ? (
              <p className="text-sm text-muted-foreground">{field.reason}</p>
            ) : null}
            <div className="grid gap-2 lg:grid-cols-2">
              <div className="min-w-0">
                <p className="text-xs text-muted-foreground">旧故事事实</p>
                <p className="max-h-32 overflow-y-auto whitespace-pre-wrap rounded-md border bg-muted/30 p-2 text-sm leading-6">
                  {field.old_value.trim() || '（此前为空）'}
                </p>
              </div>
              <div className="min-w-0">
                <p className="text-xs text-muted-foreground">你改的新值</p>
                <p className="max-h-32 overflow-y-auto whitespace-pre-wrap rounded-md border bg-muted/30 p-2 text-sm leading-6">
                  {field.new_value.trim() || '（空）'}
                </p>
              </div>
            </div>
            {field.evidence ? (
              <p className="text-xs text-muted-foreground">
                正文证据：{field.evidence}
              </p>
            ) : null}
            {field.verdict === 'text_wins' ? (
              <p className="text-xs text-muted-foreground">
                按正文修正后：{field.suggested_value || '（模型未给出修正值）'}
              </p>
            ) : null}
          </section>
        ))}
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        <Button
          type="button"
          disabled={pending}
          onClick={() => onChoose('text_wins')}
        >
          以正文为准
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => onChoose('retcon')}
        >
          只影响后续（retcon）
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => onChoose('edit_text')}
        >
          去改正文
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={pending}
          onClick={() => onChoose('plan')}
        >
          这是计划
        </Button>
      </div>
      <div className="flex justify-end">
        <Button
          type="button"
          variant="ghost"
          disabled={pending}
          onClick={() => onOpenChange(false)}
        >
          {pending ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : null}
          取消
        </Button>
      </div>
    </Dialog>
  )
}