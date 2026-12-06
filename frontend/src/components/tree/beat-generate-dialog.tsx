import { useState } from 'react'

import { useApplyBeats, useGenerateBeats } from '@/api/beats'
import type { BeatGeneratedItem } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { readableError } from '@/lib/errors'

const KIND_LABELS: Record<string, string> = {
  scene: '场景',
  beat: '节拍',
  info: '信息',
  turn: '转折',
  conflict: '冲突',
  hook: '钩子',
}

interface BeatGenerateDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectId: string
  nodeId: string
}

/**
 * AI 生成节拍卡（方案 §3.3）：先生成，再由作者勾选要哪几条。
 *
 * 刻意做成「先看再选」而不是「点一下就写进去」：节拍卡是作者的规划，
 * 模型给的是草稿；直接落库会让作者在自己的规划里替模型背书。
 */
export function BeatGenerateDialog({
  open,
  onOpenChange,
  projectId,
  nodeId,
}: BeatGenerateDialogProps) {
  const generate = useGenerateBeats(projectId, nodeId)
  const apply = useApplyBeats(projectId, nodeId)
  const [items, setItems] = useState<BeatGeneratedItem[]>([])
  const [selected, setSelected] = useState<number[]>([])
  const [warnings, setWarnings] = useState<string[]>([])
  const [actionError, setActionError] = useState<string | null>(null)

  async function handleGenerate() {
    setActionError(null)
    try {
      const result = await generate.mutateAsync({})
      setItems(result.items)
      setSelected(result.items.map((_, index) => index))
      setWarnings(result.warnings)
    } catch (error) {
      setActionError(readableError(error, '生成节拍卡失败，请重试'))
    }
  }

  async function handleApply() {
    setActionError(null)
    const picked = selected
      .map((index) => items[index])
      .filter((item): item is BeatGeneratedItem => Boolean(item))
    try {
      await apply.mutateAsync(
        picked.map((item) => ({
          kind: item.kind,
          title: item.title,
          detail: item.detail,
        })),
      )
      onOpenChange(false)
    } catch (error) {
      setActionError(readableError(error, '应用节拍卡失败，请重试'))
    }
  }

  if (!open) {
    return null
  }

  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title="AI 生成节拍卡"
      description="节拍是这一章要发生什么的清单，不是正文。生成后由你决定要哪几条。"
      className="max-w-2xl"
    >
      <div className="space-y-4">
        {items.length === 0 ? (
          <div className="space-y-3">
            <p className="text-sm text-muted-foreground">
              会读故事事实、本章标题与已有正文，给出 2–6 条节拍。
            </p>
            <Button
              type="button"
              disabled={generate.isPending}
              onClick={() => void handleGenerate()}
            >
              {generate.isPending ? '生成中…' : '生成节拍'}
            </Button>
          </div>
        ) : (
          <>
            <ul className="max-h-[45vh] space-y-2 overflow-y-auto pr-1">
              {items.map((item, index) => (
                <li key={index} className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    aria-label={`采用第 ${index + 1} 条`}
                    className="mt-2"
                    checked={selected.includes(index)}
                    onChange={(event) =>
                      setSelected((current) =>
                        event.target.checked
                          ? [...current, index]
                          : current.filter((value) => value !== index),
                      )
                    }
                  />
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center gap-2">
                      <Badge variant="outline">
                        {KIND_LABELS[item.kind] ?? item.kind}
                      </Badge>
                      <span className="text-sm">{item.title}</span>
                    </div>
                    {item.detail ? (
                      <p className="text-xs text-muted-foreground">{item.detail}</p>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
            {warnings.length > 0 ? (
              <ul className="space-y-1 rounded-md bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
                {warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            ) : null}
          </>
        )}

        {actionError ? (
          <p className="text-xs text-destructive">{actionError}</p>
        ) : null}

        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            取消
          </Button>
          {items.length > 0 ? (
            <Button
              type="button"
              variant="outline"
              disabled={generate.isPending}
              onClick={() => void handleGenerate()}
            >
              重新生成
            </Button>
          ) : null}
          {items.length > 0 ? (
            <Button
              type="button"
              disabled={apply.isPending || selected.length === 0}
              onClick={() => void handleApply()}
            >
              应用所选（{selected.length}）
            </Button>
          ) : null}
        </div>
      </div>
    </Dialog>
  )
}
