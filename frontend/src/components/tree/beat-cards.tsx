import { useState } from 'react'

import {
  useBeats,
  useCreateBeat,
  useDeleteBeat,
  useUpdateBeat,
} from '@/api/beats'
import type { BeatKind, BeatStatus } from '@/api/types'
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
  const [title, setTitle] = useState('')
  const [kind, setKind] = useState<BeatKind>('scene')
  const [actionError, setActionError] = useState<string | null>(null)
  const beats = beatsQuery.data?.items ?? []

  async function handleAdd() {
    const text = title.trim()
    if (!text) return
    setActionError(null)
    try {
      await createBeat.mutateAsync({ title: text, kind })
      setTitle('')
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
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">节拍卡</span>
        <span className="text-xs text-muted-foreground">{beats.length}</span>
      </div>
      {beats.length === 0 && !beatsQuery.isPending ? (
        <p className="text-xs text-muted-foreground">还没有节拍卡</p>
      ) : null}
      <ul className="space-y-1.5">
        {beats.map((beat) => (
          <li key={beat.id} className="flex items-center gap-2">
            <Badge variant="outline">{KIND_LABELS[beat.kind]}</Badge>
            <span className="flex-1 truncate text-sm">{beat.title}</span>
            <select
              aria-label={`${beat.title} 的状态`}
              className="h-8 rounded-md border bg-transparent px-2 text-xs"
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
              aria-label={`删除节拍卡 ${beat.title}`}
              disabled={deleteBeat.isPending}
              onClick={() => void handleDelete(beat.id)}
            >
              删除
            </Button>
          </li>
        ))}
      </ul>
      <div className="flex items-center gap-2">
        <Input
          value={title}
          placeholder="这一段要发生什么"
          maxLength={60}
          onChange={(event) => setTitle(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') void handleAdd()
          }}
        />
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
      {actionError ? (
        <p className="text-xs text-destructive">{actionError}</p>
      ) : null}
    </div>
  )
}
