import { useMemo, useState } from 'react'
import { History, Loader2, RotateCcw } from 'lucide-react'

import { useRestoreRevision, useNodeRevisions } from '@/api/tree'
import type { NodeRevision } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { readableError } from '@/lib/errors'
import { cn } from '@/lib/utils'

interface RevisionHistoryProps {
  projectId: string
  nodeId: string
  /** 当前正文；用于标出与哪个版本相同，避免"看起来都能恢复"。 */
  currentContent: string | null
  /** 恢复成功后通知父组件刷新表单，避免表单还停在旧正文。 */
  onRestored?: (content: string) => void
  className?: string
}

function formatTime(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString('zh-CN', { hour12: false })
}

function preview(content: string | null): string {
  const text = (content ?? '').replace(/\s+/g, ' ').trim()
  if (!text) return '（空正文）'
  return text.length > 60 ? `${text.slice(0, 60)}…` : text
}

/**
 * 正文版本历史与恢复。
 *
 * 恢复是「再写一次」：旧版本留在列表里，当前正文变成新版本，所以恢复
 * 本身可以再撤回来。为避免误操作，按钮文案与提示都按这个语义写。
 */
export function RevisionHistory({
  projectId,
  nodeId,
  currentContent,
  onRestored,
  className,
}: RevisionHistoryProps) {
  const query = useNodeRevisions(nodeId, Boolean(nodeId))
  const restore = useRestoreRevision(projectId)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [pendingId, setPendingId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)

  const normalizedCurrent = (currentContent ?? '').trim()
  const revisions = useMemo(
    () =>
      [...(query.data?.revisions ?? [])].sort((a, b) => {
        // 后端已按 seq 排序；这里兜底，避免旧数据（seq=0）顺序漂移。
        if (b.seq !== a.seq) return b.seq - a.seq
        return b.created_at.localeCompare(a.created_at)
      }),
    [query.data],
  )

  async function handleRestore(revision: NodeRevision) {
    setError(null)
    setMessage(null)
    if (
      !window.confirm(
        '把这个版本恢复为当前正文？\n当前正文会作为新版本保留，随时可以恢复回来。',
      )
    ) {
      return
    }
    setPendingId(revision.id)
    try {
      const saved = await restore.mutateAsync({
        nodeId,
        revisionId: revision.id,
        idempotencyKey: crypto.randomUUID(),
      })
      setMessage('已恢复为当前正文；恢复前的版本仍保留在列表里。')
      onRestored?.(saved.content ?? '')
    } catch (err) {
      setError(readableError(err, '恢复失败，请重试'))
    } finally {
      setPendingId(null)
    }
  }

  return (
    <section className={cn('space-y-2', className)}>
      <div className="flex items-center gap-1.5">
        <History aria-hidden="true" className="size-3.5 text-muted-foreground" />
        <h3 className="text-xs font-medium">版本历史</h3>
        {revisions.length > 0 ? (
          <Badge variant="outline" className="font-normal">
            最近 {revisions.length} 个
          </Badge>
        ) : null}
      </div>

      {query.isPending ? (
        <p className="text-xs text-muted-foreground">读取版本…</p>
      ) : query.isError ? (
        <p className="text-xs text-destructive">读取版本失败，可稍后重试。</p>
      ) : revisions.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          还没有历史版本；正文第一次被覆盖后会出现在这里。
        </p>
      ) : (
        <ul className="space-y-1.5">
          {revisions.map((revision, index) => {
            const isCurrent =
              normalizedCurrent.length > 0 &&
              (revision.content ?? '').trim() === normalizedCurrent
            const isOpen = expandedId === revision.id
            const busy = pendingId === revision.id
            return (
              <li
                key={revision.id}
                className={cn(
                  'rounded-md border px-2.5 py-2 text-xs',
                  isCurrent && 'border-primary/35 bg-primary/5',
                )}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-[11px] text-muted-foreground">
                    v{revision.seq > 0 ? revision.seq : revisions.length - index}
                  </span>
                  <span className="text-muted-foreground">
                    {formatTime(revision.created_at)}
                  </span>
                  {isCurrent ? <Badge variant="secondary">与当前正文相同</Badge> : null}
                  <span className="ml-auto tabular-nums text-muted-foreground">
                    {(revision.content ?? '').length} 字
                  </span>
                </div>
                <p className="mt-1 leading-relaxed text-muted-foreground">
                  {isOpen ? (
                    <span className="whitespace-pre-wrap">
                      {revision.content || '（空正文）'}
                    </span>
                  ) : (
                    preview(revision.content)
                  )}
                </p>
                <div className="mt-1.5 flex flex-wrap items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="h-6 px-1.5 text-[11px]"
                    onClick={() => setExpandedId(isOpen ? null : revision.id)}
                  >
                    {isOpen ? '收起' : '展开全文'}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-6 px-1.5 text-[11px]"
                    disabled={
                      isCurrent ||
                      !(revision.content ?? '').trim() ||
                      restore.isPending
                    }
                    title={
                      isCurrent
                        ? '与当前正文相同，无需恢复'
                        : '恢复后当前正文会作为新版本保留'
                    }
                    onClick={() => void handleRestore(revision)}
                  >
                    {busy ? (
                      <Loader2 aria-hidden="true" className="size-3 animate-spin" />
                    ) : (
                      <RotateCcw aria-hidden="true" className="size-3" />
                    )}
                    {busy ? '恢复中…' : '恢复此版本'}
                  </Button>
                </div>
              </li>
            )
          })}
        </ul>
      )}

      {message ? (
        <p className="text-[11px] text-success-foreground">{message}</p>
      ) : null}
      {error ? <p className="text-[11px] text-destructive">{error}</p> : null}
    </section>
  )
}