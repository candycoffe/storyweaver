import type { UnappliedPatchEvent } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'

interface PatchNotAppliedDialogProps {
  open: boolean
  events: UnappliedPatchEvent[]
  isSaving: boolean
  onRegister: () => void
  onDiscard: () => void
  onCancel: () => void
}

/** 12.11 收尾：补丁里的伏笔没有落到正文时，让作者三选一。 */
export function PatchNotAppliedDialog({
  open,
  events,
  isSaving,
  onRegister,
  onDiscard,
  onCancel,
}: PatchNotAppliedDialogProps) {
  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          onCancel()
        }
      }}
      title="这条伏笔没有落到正文里，是否仍然登记？"
      description="补丁里的伏笔没有在最终正文中找到关键词或关联实体。登记会让它进入台账，之后正文仍可再改。"
    >
      <div className="space-y-3">
        <ul className="space-y-2">
          {events.map((event, index) => (
            <li
              key={`${event.operation_index ?? index}-${event.description}`}
              className="rounded-md border bg-muted/20 px-3 py-2 text-sm"
            >
              <p className="font-medium">{event.description}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                关联：{event.related.length ? event.related.join('、') : '未提供'}
              </p>
              <p className="text-xs text-muted-foreground">
                关键词：{event.keywords.length ? event.keywords.join('、') : '未提供'}
              </p>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" disabled={isSaving} onClick={onCancel}>
            取消
          </Button>
          <Button type="button" variant="outline" disabled={isSaving} onClick={onDiscard}>
            丢弃补丁并保存
          </Button>
          <Button type="button" disabled={isSaving} onClick={onRegister}>
            仍然登记
          </Button>
        </div>
      </div>
    </Dialog>
  )
}