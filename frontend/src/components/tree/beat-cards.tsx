import { useState } from 'react'

import {
  useBeats,
  useCreateBeat,
  useDeleteBeat,
  useReorderBeats,
  useUpdateBeat,
} from '@/api/beats'
import type { BeatKind, BeatStatus } from '@/api/types'
import { BeatGenerateDialog } from '@/components/tree/beat-generate-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { readableError } from '@/lib/errors'

const KIND_LABELS: Record<BeatKind, string> = {
  scene: '场景',
  beat: '节拍',
  info: '信息',
  turn: '转折',
  conflict: '冲突',
  hook: '钩子',
}

const STATUS_LABELS: Record<BeatStatus, string> = {
  planned: '计划',
  done: '已写',
  skipped: '略过',
}

const KINDS = Object.keys(KIND_LABELS) as BeatKind[]
const STATUSES = Object.keys(STATUS_LABELS) as BeatStatus[]

interface BeatCardsProps {
  projectId: string
  nodeId: string
}

/**
 * 节点详情里的「节拍卡」（方案 §3.3）：这一章要发生什么。
 *
 * 只规划、不驱动生成——节拍卡不进正文 prompt，也不阻断任何生成流程；
 * 写不写、按不按节拍写，都是作者的事。
 */
export function BeatCards({ projectId, nodeId }: BeatCardsProps) {
  const beatsQuery = useBeats(projectId, nodeId)
  const createBeat = useCreateBeat(projectId, nodeId)
  const updateBeat = useUpdateBeat(projectId, nodeId)
  const deleteBeat = useDeleteBeat(projectId, nodeId)
  const reorderBeats = useReorderBeats(projectId, nodeId)
  const [title, setTitle] = useState('')
  const [detail, setDetail] = useState('')
  const [kind, setKind] = useState<BeatKind>('scene')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [generateOpen, setGenerateOpen] = useState(false)
  const [editTitle, setEditTitle] = useState('')
  const [editDetail, setEditDetail] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const beats = beatsQuery.data?.items ?? []

  async function handleAdd() {
    const text = title.trim()
    if (!text) return
    setActionError(null)
    try {
      await createBeat.mutateAsync({ title: text, kind, detail: detail.trim() })
      setTitle('')
      setDetail('')
    } catch (error) {
      setActionError(readableError(error, '添加节拍卡失败，请重试'))
    }
  }

  async function handleStatus(beatId: string, status: BeatStatus) {
    setActionError(null)
    try {
      await updateBeat.mutateAsync({ beatId, status })
    } catch (error) {
      setActionError(readableError(error, '修改节拍卡失败，请重试'))
    }
  }

  async function handleSaveEdit(beatId: string) {
    const text = editTitle.trim()
    if (!text) {
      setActionError('节拍标题不能为空')
      return
    }
    setActionError(null)
    try {
      await updateBeat.mutateAsync({
        beatId,
        title: text,
        detail: editDetail.trim(),
      })
      setEditingId(null)
    } catch (error) {
      setActionError(readableError(error, '保存节拍卡失败，请重试'))
    }
  }

  /** 把某张卡向前/向后挪一位：传整份新顺序，后端只认这一份。 */
  async function handleMove(index: number, delta: -1 | 1) {
    const target = index + delta
    if (target < 0 || target >= beats.length) return
    const ids = beats.map((item) => item.id)
    const [moved] = ids.splice(index, 1)
    ids.splice(target, 0, moved)
    setActionError(null)
    try {
      await reorderBeats.mutateAsync(ids)
    } catch (error) {
      setActionError(readableError(error, '调整节拍卡顺序失败，请重试'))
    }
  }

  async function handleDelete(beatId: string) {
    setActionError(null)
    try {
      await deleteBeat.mutateAsync(beatId)
    } catch (error) {
      setActionError(readableError(error, '删除节拍卡失败，请重试'))
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium">节拍卡</span>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => setGenerateOpen(true)}
          >
            AI 生成
          </Button>
          <span className="text-xs text-muted-foreground">{beats.length}</span>
        </div>
      </div>
      {beats.length === 0 && !beatsQuery.isPending ? (
        <p className="text-xs text-muted-foreground">还没有节拍卡</p>
      ) : null}
      <ul className="space-y-2">
        {beats.map((beat, index) => (
          <li key={beat.id} className="space-y-1">
            {/* 两行结构：标题独占一行（侧栏最窄 280px 时也能读完整），
                状态与操作另起一行并按需换行——挤在一行会把标题压成一个字。 */}
            <div className="flex items-start gap-2">
              <Badge variant="outline" className="mt-0.5 shrink-0">
                {KIND_LABELS[beat.kind]}
              </Badge>
              <span className="min-w-0 flex-1 break-words text-sm">
                {beat.title}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 pl-1">
              <select
                aria-label={`${beat.title} 的状态`}
                className="h-7 rounded-md border bg-transparent px-2 text-xs"
                value={beat.status}
                disabled={updateBeat.isPending}
                onChange={(event) =>
                  void handleStatus(beat.id, event.target.value as BeatStatus)
                }
              >
                {STATUSES.map((status) => (
                  <option key={status} value={status}>
                    {STATUS_LABELS[status]}
                  </option>
                ))}
              </select>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-7 px-2"
                aria-label={`编辑节拍卡 ${beat.title}`}
                disabled={updateBeat.isPending}
                onClick={() => {
                  setEditingId(beat.id)
                  setEditTitle(beat.title)
                  setEditDetail(beat.detail ?? '')
                }}
              >
                编辑
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-7 px-2"
                aria-label={`上移节拍卡 ${beat.title}`}
                title="上移"
                disabled={index === 0 || reorderBeats.isPending}
                onClick={() => void handleMove(index, -1)}
              >
                {/* 用箭头而不是「上移」两个字：280px 窄侧栏里这一行要放下
                    状态 + 编辑 + 上移 + 下移 + 删除，两个汉字就会把删除挤到下一行。 */}
                <span aria-hidden="true">↑</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-7 px-2"
                aria-label={`下移节拍卡 ${beat.title}`}
                title="下移"
                disabled={
                  index === beats.length - 1 || reorderBeats.isPending
                }
                onClick={() => void handleMove(index, 1)}
              >
                <span aria-hidden="true">↓</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-7 px-2"
                aria-label={`删除节拍卡 ${beat.title}`}
                disabled={deleteBeat.isPending}
                onClick={() => void handleDelete(beat.id)}
              >
                删除
              </Button>
            </div>
            {beat.detail ? (
              <p className="break-words pl-1 text-xs text-muted-foreground">
                {beat.detail}
              </p>
            ) : null}
            {editingId === beat.id ? (
              <div className="space-y-1.5">
                <Input
                  aria-label="节拍标题"
                  value={editTitle}
                  maxLength={60}
                  onChange={(event) => setEditTitle(event.target.value)}
                />
                <Input
                  aria-label="节拍补充"
                  value={editDetail}
                  placeholder="补充（可选）"
                  maxLength={300}
                  onChange={(event) => setEditDetail(event.target.value)}
                />
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    disabled={updateBeat.isPending}
                    onClick={() => void handleSaveEdit(beat.id)}
                  >
                    保存
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => setEditingId(null)}
                  >
                    取消
                  </Button>
                </div>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      <div className="space-y-1.5">
        <Input
          value={title}
          placeholder="这一段要发生什么"
          maxLength={60}
          onChange={(event) => setTitle(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') void handleAdd()
          }}
        />
        <Input
          value={detail}
          placeholder="补充（可选）"
          maxLength={300}
          onChange={(event) => setDetail(event.target.value)}
        />
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="节拍类型"
            className="h-9 rounded-md border bg-transparent px-2 text-sm"
            value={kind}
            onChange={(event) => setKind(event.target.value as BeatKind)}
          >
            {KINDS.map((item) => (
              <option key={item} value={item}>
                {KIND_LABELS[item]}
              </option>
            ))}
          </select>
          <Button
            type="button"
            size="sm"
            disabled={createBeat.isPending || !title.trim()}
            onClick={() => void handleAdd()}
          >
            添加
          </Button>
        </div>
      </div>
      {actionError ? (
        <p className="text-xs text-destructive">{actionError}</p>
      ) : null}

      <BeatGenerateDialog
        open={generateOpen}
        onOpenChange={setGenerateOpen}
        projectId={projectId}
        nodeId={nodeId}
      />
    </div>
  )
}
