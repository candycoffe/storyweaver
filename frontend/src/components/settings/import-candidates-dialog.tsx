import { useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle2, Loader2 } from 'lucide-react'

import type { SettingBulkItem, SettingCandidate } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'

type ItemType = 'character' | 'scene' | 'prop'
type Filter = 'all' | ItemType

const TYPE_LABEL: Record<ItemType, string> = {
  character: '人物',
  scene: '场景',
  prop: '道具',
}

const TYPE_ORDER: ItemType[] = ['character', 'scene', 'prop']

const TIER_MARK: Record<SettingCandidate['tier'], string> = {
  hot: '★★★',
  warm: '★★',
  cold: '·',
}

interface RowState {
  checked: boolean
  type: ItemType | ''
}

interface ImportCandidatesDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  candidates: SettingCandidate[]
  isPending: boolean
  isError: boolean
  onRetry: () => void
  onSubmit: (items: SettingBulkItem[]) => Promise<void>
  submitting: boolean
}

function initialRows(candidates: SettingCandidate[]): Record<string, RowState> {
  const rows: Record<string, RowState> = {}
  for (const candidate of candidates) {
    rows[candidate.key] = {
      checked: candidate.default_checked,
      type: candidate.suggested_type ?? '',
    }
  }
  return rows
}

/** 从台账导入候选：预览 → 勾选改类型 → 批量建空壳卡。
 *
 * 只建 type + name，不生成锁词与描述——锁词要求原样进提示词，
 * 批量生成会让措辞漂移，E07 只会校验「词是否原样出现」，
 * 不校验「词对不对」，错得极隐蔽。
 */
export function ImportCandidatesDialog({
  open,
  onOpenChange,
  candidates,
  isPending,
  isError,
  onRetry,
  onSubmit,
  submitting,
}: ImportCandidatesDialogProps) {
  // 每次打开都按最新候选重置：候选是台账的投影，重新打开应看到
  // 最新状态，而不是上次的残留勾选。用 key 重挂载实现，而不是在
  // effect 里 setState——后者会多跑一轮渲染。
  const sessionKey = open ? `open-${candidates.length}` : 'closed'
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="从台账导入候选"
      description="推导自叙事台账，只建名字与类型；锁词、描述、参考图稍后按镜头需要补。"
      className="max-w-3xl"
    >
      <DialogBody
        key={sessionKey}
        candidates={candidates}
        isPending={isPending}
        isError={isError}
        onRetry={onRetry}
        onClose={() => onOpenChange(false)}
        onSubmit={onSubmit}
        submitting={submitting}
      />
    </Dialog>
  )
}

type DialogBodyProps = Omit<ImportCandidatesDialogProps, 'open' | 'onOpenChange'> & {
  onClose: () => void
}

function DialogBody({
  candidates,
  isPending,
  isError,
  onRetry,
  onClose,
  onSubmit,
  submitting,
}: DialogBodyProps) {
  const [rows, setRows] = useState<Record<string, RowState>>(() =>
    initialRows(candidates),
  )
  const [filter, setFilter] = useState<Filter>('all')
  const [onlySuggested, setOnlySuggested] = useState(false)
  const [nameDraft, setNameDraft] = useState<Record<string, string>>({})
  const [submitError, setSubmitError] = useState<string | null>(null)

  const visible = useMemo(() => {
    return candidates.filter((candidate) => {
      if (onlySuggested && candidate.existing) return false
      if (filter === 'all') return true
      const type = rows[candidate.key]?.type || candidate.suggested_type
      return type === filter
    })
  }, [candidates, filter, onlySuggested, rows])

  const checkedRows = useMemo(
    () => candidates.filter((candidate) => rows[candidate.key]?.checked),
    [candidates, rows],
  )

  const missingType = checkedRows.filter(
    (candidate) => !rows[candidate.key]?.type,
  ).length

  const counts = useMemo(() => {
    const result: Record<Filter, number> = {
      all: candidates.length,
      character: 0,
      scene: 0,
      prop: 0,
    }
    for (const candidate of candidates) {
      const type = candidate.suggested_type
      if (type) result[type] += 1
    }
    return result
  }, [candidates])

  function toggle(key: string) {
    setRows((current) => {
      const row = current[key]
      if (!row) return current
      return { ...current, [key]: { ...row, checked: !row.checked } }
    })
  }

  function setType(key: string, type: ItemType) {
    setRows((current) => {
      const row = current[key]
      if (!row) return current
      return { ...current, [key]: { ...row, type } }
    })
  }

  function effectiveName(candidate: SettingCandidate) {
    const draft = nameDraft[candidate.key]
    return (draft ?? candidate.name).trim()
  }

  async function handleSubmit() {
    const items: SettingBulkItem[] = []
    for (const candidate of checkedRows) {
      const type = rows[candidate.key]?.type
      const name = effectiveName(candidate)
      if (!type || !name) continue
      items.push({ type, name })
    }
    if (items.length === 0) return
    setSubmitError(null)
    try {
      await onSubmit(items)
    } catch (caught) {
      // 失败时保留对话框与勾选，让用户能重试；单事务已回滚，不会有残留。
      setSubmitError(caught instanceof Error ? caught.message : '批量建卡失败')
    }
  }

  const conflicts = checkedRows.filter(
    (candidate) => candidate.conflicts.length > 0,
  )

  return (
    <div className="space-y-3">
        {isPending ? (
          <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
            <Loader2 aria-hidden="true" className="size-4 animate-spin" />
            正在读取台账…
          </div>
        ) : isError ? (
          <div className="flex flex-col items-center gap-3 py-8 text-sm">
            <p className="text-muted-foreground">台账读取失败</p>
            <Button variant="outline" size="sm" onClick={onRetry}>
              重试
            </Button>
          </div>
        ) : candidates.length === 0 ? (
          <div className="space-y-2 rounded-lg border border-dashed px-4 py-8 text-center">
            <p className="text-sm text-muted-foreground">
              台账还是空的，没有可导入的实体。
            </p>
            <p className="text-xs text-muted-foreground">
              先在正文页确认几章，台账会自动提取实体；也可以直接用右上角按钮手工建卡。
            </p>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              {(['all', ...TYPE_ORDER] as Filter[]).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setFilter(key)}
                  className={cn(
                    'rounded-md border px-2.5 py-1 text-xs transition-colors',
                    filter === key
                      ? 'border-primary bg-accent font-medium'
                      : 'text-muted-foreground hover:bg-accent',
                  )}
                >
                  {key === 'all' ? '全部' : TYPE_LABEL[key]} {counts[key]}
                </button>
              ))}
              <label className="ml-auto flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
                <input
                  type="checkbox"
                  className="size-3.5 accent-primary"
                  checked={onlySuggested}
                  onChange={(event) => setOnlySuggested(event.target.checked)}
                />
                隐藏已建卡
              </label>
            </div>

            <div className="max-h-[50vh] divide-y overflow-y-auto rounded-lg border">
              {visible.map((candidate) => {
                const row = rows[candidate.key] ?? {
                  checked: false,
                  type: candidate.suggested_type ?? '',
                }
                const existing = candidate.existing
                const hasConflict = candidate.conflicts.length > 0
                return (
                  <div
                    key={candidate.key}
                    className={cn(
                      'flex items-start gap-3 px-3 py-2.5',
                      existing ? 'bg-muted/40 opacity-70' : null,
                      !existing && hasConflict ? 'bg-amber-50 dark:bg-amber-950/20' : null,
                    )}
                  >
                    <input
                      type="checkbox"
                      className="mt-1 size-3.5 shrink-0 accent-primary"
                      checked={row.checked}
                      disabled={Boolean(existing) || submitting}
                      onChange={() => toggle(candidate.key)}
                      aria-label={`选择 ${candidate.name}`}
                    />
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        {existing ? (
                          <span className="text-sm font-medium text-muted-foreground">
                            {candidate.name}
                          </span>
                        ) : (
                          <Input
                            value={nameDraft[candidate.key] ?? candidate.name}
                            disabled={submitting}
                            onChange={(event) =>
                              setNameDraft((current) => ({
                                ...current,
                                [candidate.key]: event.target.value,
                              }))
                            }
                            className="h-7 w-40 px-2 text-sm"
                            aria-label={`${candidate.name} 的名称`}
                          />
                        )}
                        <select
                          value={row.type}
                          disabled={Boolean(existing) || submitting}
                          onChange={(event) =>
                            setType(candidate.key, event.target.value as ItemType)
                          }
                          className={cn(
                            'h-7 rounded-md border bg-transparent px-1.5 text-xs',
                            !row.type ? 'border-destructive text-destructive' : null,
                          )}
                          aria-label={`${candidate.name} 的类型`}
                        >
                          <option value="">请选择</option>
                          {TYPE_ORDER.map((type) => (
                            <option key={type} value={type}>
                              {TYPE_LABEL[type]}
                            </option>
                          ))}
                        </select>
                        {existing ? (
                          <Badge variant="secondary" className="gap-1">
                            <CheckCircle2 aria-hidden="true" />
                            已存在
                            {existing.matched_by === 'alias' ? '（别名）' : null}
                          </Badge>
                        ) : (
                          <>
                            <span className="text-xs text-muted-foreground">
                              {TIER_MARK[candidate.tier]} {candidate.score} 分
                            </span>
                            <span className="text-xs text-muted-foreground">
                              {candidate.sources.facts} 条事实
                            </span>
                            {candidate.sources.first_node_title ? (
                              <span className="text-xs text-muted-foreground">
                                首次：{candidate.sources.first_node_title}
                              </span>
                            ) : null}
                            {candidate.type_conflict ? (
                              <span className="text-xs text-amber-600 dark:text-amber-500">
                                类型存在并列
                              </span>
                            ) : null}
                            {candidate.variants.length > 1 ? (
                              <span className="text-xs text-muted-foreground">
                                写法：{candidate.variants.join(' / ')}
                              </span>
                            ) : null}
                          </>
                        )}
                      </div>
                      {existing ? null : hasConflict ? (
                        <p className="flex items-start gap-1 text-xs text-amber-700 dark:text-amber-500">
                          <AlertTriangle aria-hidden="true" className="mt-0.5 size-3" />
                          <span>
                            与「
                            {candidate.conflicts.map((item) => item.name).join('」「')}
                            」名字相近，可能是同一人，也可能是不同人
                          </span>
                        </p>
                      ) : null}
                      {candidate.sources.example_facts.length > 0 ? (
                        <p className="truncate text-xs text-muted-foreground">
                          {candidate.sources.example_facts.join(' / ')}
                        </p>
                      ) : null}
                    </div>
                  </div>
                )
              })}
              {visible.length === 0 ? (
                <p className="px-3 py-6 text-center text-xs text-muted-foreground">
                  当前筛选下没有候选
                </p>
              ) : null}
            </div>

            {conflicts.length > 0 ? (
              <p className="text-xs text-amber-700 dark:text-amber-500">
                有 {conflicts.length} 项与已有名字相近，已按分数默认勾选，请确认后再提交。
              </p>
            ) : null}

            {submitError ? (
              <p className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                {submitError}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-2 border-t pt-3">
              <span className="text-sm text-muted-foreground">
                已选 {checkedRows.length} 张
                {missingType > 0 ? (
                  <span className="ml-2 text-destructive">
                    有 {missingType} 项需要选择类型
                  </span>
                ) : null}
              </span>
              <div className="ml-auto flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={submitting}
                  onClick={onClose}
                >
                  取消
                </Button>
                <Button
                  type="button"
                  disabled={
                    submitting ||
                    checkedRows.length === 0 ||
                    missingType > 0
                  }
                  onClick={() => void handleSubmit()}
                >
                  {submitting ? (
                    <Loader2 className="animate-spin" aria-hidden="true" />
                  ) : null}
                  建 {checkedRows.length} 张卡
                </Button>
              </div>
            </div>
          </>
        )}
    </div>
  )
}