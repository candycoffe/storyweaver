import { Lock, LockOpen, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'

interface ShotLockBarProps {
  approvedAt: string | null
  locking: boolean
  unlocking: boolean
  onLock: () => void
  onUnlock: () => void
}

/**
 * 锁定状态条。
 *
 * 锁定一旦生效，编辑区整体置灰，动任何一个字段都会被后端挡回来——
 * 所以在提交前就说明白，别让人填完才吃到 409。
 */
export function ShotLockBar({
  approvedAt,
  locking,
  unlocking,
  onLock,
  onUnlock,
}: ShotLockBarProps) {
  const locked = Boolean(approvedAt)
  return (
    <div
      className={`flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-sm ${
        locked
          ? 'border-emerald-500/40 bg-emerald-500/5'
          : 'bg-muted/30 text-muted-foreground'
      }`}
    >
      {locked ? (
        <>
          <Lock className="size-4 shrink-0 text-emerald-600" aria-hidden="true" />
          <span className="mr-auto">
            已锁定（{formatTime(approvedAt)}）。重生成与装配都会跳过这一镜。
          </span>
          <Button
            size="sm"
            variant="outline"
            disabled={unlocking}
            onClick={onUnlock}
          >
            {unlocking ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <LockOpen aria-hidden="true" />
            )}
            解锁
          </Button>
        </>
      ) : (
        <>
          <span className="mr-auto">
            审完这镜就锁上，避免后续重生成把它覆盖掉。
          </span>
          <Button size="sm" variant="outline" disabled={locking} onClick={onLock}>
            {locking ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Lock aria-hidden="true" />
            )}
            锁定这镜
          </Button>
        </>
      )}
    </div>
  )
}

function formatTime(value: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}