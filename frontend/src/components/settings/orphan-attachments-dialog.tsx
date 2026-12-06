import { useState } from 'react'
import { Loader2, Trash2 } from 'lucide-react'

import { useCleanupOrphanAttachments, useOrphanAttachments } from '@/api/attachments'
import type { AttachmentCleanupResult, AttachmentOrphanPreview } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/callout'
import { Dialog } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

const SKIP_REASON: Record<string, string> = {
  NOW_REFERENCED: '已被重新引用',
  OUTSIDE_PROJECT: '不在本项目目录内',
  NOT_FOUND: '文件已不存在',
  NOT_A_FILE: '不是普通文件',
  DELETE_FAILED: '删除失败',
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

interface OrphanAttachmentsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectId: string
}

/** 孤儿附件：先预览、再确认执行（方案 §9.3）。
 *
 * 预览与执行分成两步，界面上也分成两步：列出文件 → 勾选 → 「确认删除」。
 * 执行端点只删勾选的路径，并且会重算引用集——预览之后被重新引用的文件
 * 会被跳过并在结果里说明。
 */
export function OrphanAttachmentsDialog({
  open,
  onOpenChange,
  projectId,
}: OrphanAttachmentsDialogProps) {
  const preview = useOrphanAttachments(projectId, open)
  const cleanup = useCleanupOrphanAttachments(projectId)
  const [result, setResult] = useState<AttachmentCleanupResult | null>(null)
  const data = preview.data
  // 数据到位后重挂载 body：勾选状态按最新预览重新初始化，
  // 而不是沿用上一次打开时的残留。
  const sessionKey = open
    ? `open-${data?.files ?? 0}-${data?.orphans.length ?? 0}`
    : 'closed'

  async function handleCleanup(paths: string[]) {
    const outcome = await cleanup.mutateAsync(paths)
    setResult(outcome)
  }

  function handleOpenChange(next: boolean) {
    if (next) setResult(null)
    onOpenChange(next)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={handleOpenChange}
      title="清理孤儿附件"
      className="max-w-2xl"
    >
      <OrphanBody
        key={sessionKey}
        data={data}
        isPending={preview.isPending}
        isError={preview.isError}
        onRetry={() => void preview.refetch()}
        onClose={() => handleOpenChange(false)}
        onCleanup={handleCleanup}
        submitting={cleanup.isPending}
        result={result}
      />
    </Dialog>
  )
}

interface OrphanBodyProps {
  data: AttachmentOrphanPreview | undefined
  isPending: boolean
  isError: boolean
  onRetry: () => void
  onClose: () => void
  onCleanup: (paths: string[]) => Promise<void>
  submitting: boolean
  result: AttachmentCleanupResult | null
}

function OrphanBody({
  data,
  isPending,
  isError,
  onRetry,
  onClose,
  onCleanup,
  submitting,
  result,
}: OrphanBodyProps) {
  const orphans = data?.orphans ?? []
  const [selected, setSelected] = useState<string[]>(() =>
    (data?.orphans ?? []).map((item) => item.path),
  )
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const allSelected = orphans.length > 0 && selected.length === orphans.length

  function toggle(path: string) {
    setSelected((current) =>
      current.includes(path)
        ? current.filter((item) => item !== path)
        : [...current, path],
    )
  }

  function toggleAll() {
    setSelected(allSelected ? [] : orphans.map((item) => item.path))
  }

  async function handleConfirm() {
    setError(null)
    try {
      await onCleanup(selected)
      setConfirming(false)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '清理失败')
    }
  }

  if (isPending) {
    return (
      <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
        <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        正在扫描附件…
      </div>
    )
  }

  if (isError || !data) {
    return (
      <div className="flex flex-col items-center gap-3 py-8 text-sm">
        <p className="text-muted-foreground">附件扫描失败</p>
        <Button variant="outline" size="sm" onClick={onRetry}>
          重试
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        磁盘上 {data.files} 个附件，{data.referenced} 个被引用；孤儿 {orphans.length} 个，共{' '}
        {formatBytes(data.orphan_bytes)}
      </p>

      {result ? (
        <Callout tone="success">
          已删除 {result.deleted.length} 个文件，释放 {formatBytes(result.freed_bytes)}
          {result.skipped.length > 0
            ? `；跳过 ${result.skipped.length} 个（${result.skipped
                .map((item) => `${item.path}：${SKIP_REASON[item.reason] ?? item.reason}`)
                .join('、')}）`
            : null}
        </Callout>
      ) : null}

      {data.missing.length > 0 ? (
        <Callout tone="warning">
          有 {data.missing.length} 张被引用的参考图在磁盘上找不到，清理不会动它们：
          <span className="mt-1 block break-all text-xs">
            {data.missing.slice(0, 5).join('、')}
          </span>
        </Callout>
      ) : null}

      {orphans.length === 0 ? (
        <div className="rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground">
          没有孤儿附件
        </div>
      ) : (
        <>
          <div className="flex items-center justify-between gap-2">
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
              <input
                type="checkbox"
                className="size-3.5 accent-primary"
                checked={allSelected}
                onChange={toggleAll}
              />
              全选
            </label>
            <span className="text-xs text-muted-foreground">
              已选 {selected.length} / {orphans.length}
            </span>
          </div>

          <div className="max-h-[45vh] divide-y overflow-y-auto rounded-lg border">
            {orphans.map((item) => (
              <label
                key={item.path}
                className={cn(
                  'flex cursor-pointer items-start gap-3 px-3 py-2.5',
                  selected.includes(item.path) ? 'bg-accent/40' : null,
                )}
              >
                <input
                  type="checkbox"
                  className="mt-1 size-3.5 shrink-0 accent-primary"
                  checked={selected.includes(item.path)}
                  onChange={() => toggle(item.path)}
                  aria-label={`选择 ${item.path}`}
                />
                <span className="min-w-0 flex-1">
                  <span className="block break-all text-sm">{item.path}</span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">
                    {formatBytes(item.bytes)} · {item.modified_at}
                  </span>
                </span>
              </label>
            ))}
          </div>
        </>
      )}

      {error ? <Callout tone="danger">{error}</Callout> : null}

      {confirming ? (
        <Callout tone="danger">
          确认删除选中的 {selected.length} 个文件？删除后无法恢复。
        </Callout>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 border-t pt-3">
        <div className="ml-auto flex gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={submitting}
            onClick={() => {
              if (confirming) {
                setConfirming(false)
              } else {
                onClose()
              }
            }}
          >
            {confirming ? '返回' : '取消'}
          </Button>
          {confirming ? (
            <Button
              type="button"
              variant="destructive"
              disabled={submitting || selected.length === 0}
              onClick={() => void handleConfirm()}
            >
              {submitting ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <Trash2 aria-hidden="true" />
              )}
              确认删除
            </Button>
          ) : (
            <Button
              type="button"
              disabled={selected.length === 0}
              onClick={() => setConfirming(true)}
            >
              <Trash2 aria-hidden="true" />
              清理选中的 {selected.length} 个
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
