import { useState } from 'react'
import { Copy, Loader2, Save, Sparkles } from 'lucide-react'

import {
  useGenerateRunHandoff,
  useRunHandoff,
  useSaveRunHandoff,
} from '@/api/agent'
import { ApiError } from '@/api/http'
import type { AgentHandoff, AgentHandoffSave } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'

/**
 * 交接单：上一轮怎么干的，写给下一轮当起点。
 *
 * 三条产品约束：
 * 1. 生成只出草稿——作者改完点保存才落库，与项目里其它 AI 产出同一形状；
 * 2. 默认用一次模型调用，也可以不调模型、直接用执行记录拼（省钱且确定）；
 * 3. 保存后如果来源正文被改过，立刻标「来源已变」，不假装仍然有效。
 */

interface HandoffForm {
  goal: string
  confirmed: string
  open: string
  rejected: string
  nextSteps: string
}

const EMPTY_FORM: HandoffForm = {
  goal: '',
  confirmed: '',
  open: '',
  rejected: '',
  nextSteps: '',
}

const SOURCE_STATUS_LABELS: Record<string, string> = {
  current: '仍有效',
  changed: '正文已改',
  deleted: '章节已删',
  unknown: '无法判定',
}

const FALLBACK_LABELS: Record<string, string> = {
  author_choice: '没有调用模型（你的选择）',
  budget_exhausted: '额度不足，改用执行记录',
  provider_error: '模型调用失败，改用执行记录',
}

function toForm(record: AgentHandoff): HandoffForm {
  return {
    goal: record.goal ?? '',
    confirmed: (record.confirmed ?? []).join('\n'),
    open: (record.open ?? []).join('\n'),
    rejected: (record.rejected ?? []).join('\n'),
    nextSteps: (record.next_steps ?? []).join('\n'),
  }
}

/** 一行一条；换行是最省事的列表编辑方式，不必为四个列表各做一套增删控件。 */
function lines(value: string): string[] {
  return value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
}

function formatTime(value: string | null | undefined): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString('zh-CN', { hour12: false })
}

function Field({
  label,
  value,
  rows,
  onChange,
  placeholder,
}: {
  label: string
  value: string
  rows: number
  onChange: (value: string) => void
  placeholder?: string
}) {
  return (
    <label className="block space-y-1.5">
      <span className="text-xs font-medium">{label}</span>
      <Textarea
        value={value}
        rows={rows}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="bg-card text-xs"
      />
    </label>
  )
}

function HandoffBody({
  projectId,
  runId,
}: {
  projectId: string
  runId: string
}) {
  const query = useRunHandoff(projectId, runId)
  const generate = useGenerateRunHandoff(projectId)
  const save = useSaveRunHandoff(projectId)
  // preview 覆盖服务器版本：刚生成/刚保存的这份就是作者眼前看到的这份，
  // 不能因为后台 refetch 又跳回旧内容。
  const [preview, setPreview] = useState<AgentHandoff | null>(null)
  // form 只是「相对 record 的编辑覆盖层」：没编辑过就是 null，按 record 渲染。
  const [form, setForm] = useState<HandoffForm | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const record = preview ?? query.data ?? null
  const shown = form ?? (record ? toForm(record) : null)

  const edit = (patch: Partial<HandoffForm>) => {
    setForm({ ...(shown ?? EMPTY_FORM), ...patch })
  }

  const runGenerate = async (useModel: boolean) => {
    setError(null)
    setNotice(null)
    try {
      const next = await generate.mutateAsync({ runId, useModel })
      setPreview(next)
      setForm(null)
      setNotice(
        next.generator === 'model'
          ? '已用一次模型调用整理出草稿；改完再保存。'
          : '已用执行记录整理出草稿（没有调用模型）；改完再保存。',
      )
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '生成交接失败')
    }
  }

  const onSave = async () => {
    if (!shown) return
    setError(null)
    setNotice(null)
    try {
      const payload: AgentHandoffSave = {
        goal: shown.goal.trim(),
        confirmed: lines(shown.confirmed),
        open: lines(shown.open),
        rejected: lines(shown.rejected),
        next_steps: lines(shown.nextSteps),
        notes: record?.notes ?? [],
        generator: record?.generator ?? 'model',
        fallback_reason: record?.fallback_reason ?? null,
        created_at: record?.created_at ?? null,
      }
      const next = await save.mutateAsync({ runId, payload })
      setPreview(next)
      setForm(null)
      setNotice('已保存。下一轮任务可以照这份交接继续。')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '保存交接失败')
    }
  }

  const onCopy = async () => {
    const markdown = record?.markdown
    if (!markdown) return
    try {
      await navigator.clipboard.writeText(markdown)
      setNotice('已复制交接单。')
      setError(null)
    } catch {
      setError('复制失败；可以手动选中文本复制。')
    }
  }

  const busy = generate.isPending || save.isPending
  const stale = record?.saved ? record.stale : undefined

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        {record ? (
          <>
            <Badge variant={record.generator === 'model' ? 'secondary' : 'outline'}>
              {record.generator === 'model' ? '模型整理' : '执行记录整理'}
            </Badge>
            {record.fallback_reason ? (
              <span>{FALLBACK_LABELS[record.fallback_reason] ?? record.fallback_reason}</span>
            ) : null}
            {record.saved ? (
              <span>保存于 {formatTime(record.saved_at)}</span>
            ) : (
              <span>草稿未保存</span>
            )}
            {stale === true ? <Badge variant="warning">来源已变</Badge> : null}
            {stale === null ? <Badge variant="outline">来源无法判定</Badge> : null}
            {stale === false ? <Badge variant="success">来源仍有效</Badge> : null}
          </>
        ) : (
          <span>还没有交接单</span>
        )}
      </div>

      {stale === true ? (
        <p className="rounded-md border border-warning/35 bg-warning-soft px-2.5 py-1.5 text-[11px] leading-relaxed text-warning-foreground">
          交接里引用的章节正文已经改过，下面「已确认 / 未决」的结论可能对不上现在的稿子。
          重新生成，或按当前正文改一遍再保存。
        </p>
      ) : null}

      {query.isPending && !shown ? (
        <p className="text-xs text-muted-foreground">正在读取已保存的交接…</p>
      ) : null}

      {!shown && !query.isPending ? (
        <p className="rounded-md border border-dashed bg-muted/25 px-2.5 py-2 text-xs leading-relaxed text-muted-foreground">
          交接单只记录这一轮怎么干的：读了什么、生成了什么、什么还没定。它不改正文，
          也不进台账。
        </p>
      ) : null}

      {shown ? (
        <div className="space-y-2.5">
          <Field
            label="目标"
            value={shown.goal}
            rows={2}
            onChange={(value) => edit({ goal: value })}
            placeholder="这一轮要完成什么"
          />
          <Field
            label="已确认"
            value={shown.confirmed}
            rows={3}
            onChange={(value) => edit({ confirmed: value })}
            placeholder="一行一条：读到了什么、生成了什么、采纳了什么"
          />
          <Field
            label="未决"
            value={shown.open}
            rows={3}
            onChange={(value) => edit({ open: value })}
            placeholder="一行一条：待确认提案、失败步骤、还没回答的问题"
          />
          <Field
            label="已拒绝"
            value={shown.rejected}
            rows={2}
            onChange={(value) => edit({ rejected: value })}
            placeholder="一行一条：作者明确不要的方向"
          />
          <Field
            label="下一步"
            value={shown.nextSteps}
            rows={3}
            onChange={(value) => edit({ nextSteps: value })}
            placeholder="一行一条：下一轮的建议做法"
          />
        </div>
      ) : null}

      {(record?.notes ?? []).length > 0 ? (
        <ul className="space-y-0.5 text-[11px] leading-relaxed text-muted-foreground">
          {(record?.notes ?? []).map((note) => (
            <li key={note}>· {note}</li>
          ))}
        </ul>
      ) : null}

      {(record?.sources ?? []).length > 0 ? (
        <details className="text-[11px] text-muted-foreground">
          <summary className="cursor-pointer">
            来源 {record?.sources?.length ?? 0} 个
          </summary>
          <ul className="mt-1 space-y-0.5">
            {(record?.sources ?? []).map((source) => (
              <li key={String(source.node_id) + String(source.revision_id)}>
                · {source.node_title ?? source.node_id ?? '未知章节'}
                {source.status
                  ? '｜' + (SOURCE_STATUS_LABELS[source.status] ?? source.status)
                  : ''}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      {notice ? (
        <p className="text-[11px] text-muted-foreground">{notice}</p>
      ) : null}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}

      {/* 操作行贴底：五个字段加起来一定超过 88vh，按钮不能被推到滚动区外面。
          <dialog> 本身就是滚动容器，sticky 因此以它为准。 */}
      <div className="sticky bottom-0 z-10 -mx-5 -mb-5 flex flex-wrap gap-2 border-t bg-card px-5 py-3 sm:-mx-6 sm:-mb-6 sm:px-6">
        <Button
          size="sm"
          onClick={() => void runGenerate(true)}
          disabled={busy}
        >
          {generate.isPending ? <Loader2 className="animate-spin" /> : <Sparkles />}
          {record ? '重新生成（用模型）' : '用模型整理'}
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={() => void runGenerate(false)}
          disabled={busy}
        >
          不调模型，直接用执行记录
        </Button>
        {shown ? (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => void onSave()}
            disabled={busy || !shown.goal.trim()}
          >
            {save.isPending ? <Loader2 className="animate-spin" /> : <Save />}
            保存
          </Button>
        ) : null}
        {record?.markdown ? (
          <Button size="sm" variant="ghost" onClick={() => void onCopy()}>
            <Copy />
            复制交接单
          </Button>
        ) : null}
      </div>
    </div>
  )
}

export function AgentHandoffDialog({
  projectId,
  runId,
  open,
  onOpenChange,
}: {
  projectId: string
  runId: string | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="交接单"
      description="把这一轮的目标、已确认、未决与下一步写给下一轮。"
      className="max-w-2xl"
    >
      {open && runId ? (
        <HandoffBody
          key={projectId + ':' + runId}
          projectId={projectId}
          runId={runId}
        />
      ) : null}
    </Dialog>
  )
}
