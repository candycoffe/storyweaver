import { useState } from 'react'

import type { StyleOptions, StyleProfileMatch } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { conflictMessages } from '@/lib/style-profile'

interface StyleMatchDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  result: StyleProfileMatch
  options: StyleOptions
  profile: Record<string, string>
  custom: Record<string, string[]>
  prohibitions: string[]
  sample: string
  sampleSource: 'human' | 'ai' | null
  onApply: (next: {
    profile: Record<string, string>
    custom: Record<string, string[]>
    prohibitions: string[]
    sample: string
    sampleSource: 'human' | 'ai' | null
  }) => void
}

/** AI 匹配结果：逐板块保留/覆盖；确认后只覆盖勾选项。 */
export function StyleMatchDialog({
  open,
  onOpenChange,
  result,
  options,
  profile,
  custom,
  prohibitions,
  sample,
  sampleSource,
  onApply,
}: StyleMatchDialogProps) {
  const [selectedBoards, setSelectedBoards] = useState<Record<string, boolean>>(
    () =>
      Object.fromEntries(
        result.boards.map((board) => [
          board.board_id,
          Boolean(board.recommended || board.custom_nomination),
        ]),
      ),
  )
  const [selectedProhibitions, setSelectedProhibitions] = useState<
    Record<string, boolean>
  >(() =>
    Object.fromEntries(result.prohibitions_add.map((label) => [label, true])),
  )
  const [useSample, setUseSample] = useState(!sample && Boolean(result.sample))
  const [error, setError] = useState<string | null>(null)

  function handleApply() {
    const nextProfile = { ...profile }
    const nextCustom: Record<string, string[]> = Object.fromEntries(
      Object.entries(custom).map(([boardId, labels]) => [boardId, [...labels]]),
    )
    for (const board of result.boards) {
      if (!selectedBoards[board.board_id]) {
        continue
      }
      const label = board.recommended ?? board.custom_nomination
      if (!label) {
        continue
      }
      nextProfile[board.board_id] = label
      if (board.custom_nomination && !board.recommended) {
        nextCustom[board.board_id] = Array.from(
          new Set([...(nextCustom[board.board_id] ?? []), board.custom_nomination]),
        )
      }
    }

    const nextProhibitions = Array.from(
      new Set([
        ...prohibitions,
        ...result.prohibitions_add.filter(
          (label) => selectedProhibitions[label],
        ),
      ]),
    )
    const nextSample = useSample && result.sample ? result.sample : sample
    const nextSource: 'human' | 'ai' | null =
      nextSample === sample
        ? sampleSource
        : useSample && result.sample
          ? 'ai'
          : sampleSource

    const conflicts = conflictMessages(nextProfile, options.conflicts)
    if (conflicts.length) {
      setError(`${conflicts.join('；')}；请取消冲突板块或改选后再应用。`)
      return
    }

    onApply({
      profile: nextProfile,
      custom: nextCustom,
      prohibitions: nextProhibitions,
      sample: nextSample,
      sampleSource: nextSource,
    })
    onOpenChange(false)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="AI 匹配结果"
      description="逐板块选择要保留的推荐；确认后覆盖勾选的板块，未勾选的保留当前。"
      className="max-w-2xl"
    >
      <div className="space-y-4">
        <div className="space-y-2">
          {result.boards.map((board) => {
            const recommendation =
              board.recommended ?? board.custom_nomination
            return (
              <label
                key={board.board_id}
                className="flex gap-3 rounded-md border p-3"
              >
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={selectedBoards[board.board_id] ?? false}
                  onChange={(event) =>
                    setSelectedBoards((current) => ({
                      ...current,
                      [board.board_id]: event.target.checked,
                    }))
                  }
                />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium">{board.board_label}</span>
                    <Badge variant={board.kind === 'hard' ? 'secondary' : 'outline'}>
                      {board.kind === 'hard' ? '硬约束' : '软倾向'}
                    </Badge>
                    {board.custom_nomination ? (
                      <Badge variant="outline">自定义</Badge>
                    ) : null}
                  </div>
                  <p className="text-sm">
                    <span className="text-muted-foreground">
                      当前：{board.current ?? '未选'}
                    </span>
                    <span className="mx-2 text-muted-foreground">→</span>
                    <span>{recommendation ?? 'AI 无推荐'}</span>
                  </p>
                  {board.reason ? (
                    <p className="text-xs text-muted-foreground">{board.reason}</p>
                  ) : null}
                </div>
              </label>
            )
          })}
        </div>

        {result.prohibitions_add.length > 0 ? (
          <section className="space-y-2 border-t pt-3">
            <p className="text-sm font-medium">新增禁止项</p>
            <div className="flex flex-wrap gap-3">
              {result.prohibitions_add.map((label) => (
                <label key={label} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={selectedProhibitions[label] ?? true}
                    onChange={(event) =>
                      setSelectedProhibitions((current) => ({
                        ...current,
                        [label]: event.target.checked,
                      }))
                    }
                  />
                  {label}
                </label>
              ))}
            </div>
          </section>
        ) : null}

        {result.sample ? (
          <section className="space-y-2 border-t pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-sm font-medium">AI 截取样例</p>
              {sample ? (
                <Badge variant="outline">已有样例，不覆盖</Badge>
              ) : (
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={useSample}
                    onChange={(event) => setUseSample(event.target.checked)}
                  />
                  应用这段样例
                </label>
              )}
            </div>
            <div className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-md bg-muted/30 p-3 text-sm">
              {result.sample}
            </div>
          </section>
        ) : null}

        {error ? <p className="text-sm text-destructive">{error}</p> : null}

        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button type="button" onClick={handleApply}>
            应用匹配结果
          </Button>
        </div>
      </div>
    </Dialog>
  )
}