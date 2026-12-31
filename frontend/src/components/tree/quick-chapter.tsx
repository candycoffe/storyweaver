import { useEffect, useRef, useState } from 'react'
import { Loader2 } from 'lucide-react'

import { usePrepareChapter, useUpdateNode } from '@/api/tree'
import type { GenerationSettings, LedgerPatch, StoryNode } from '@/api/types'
import { AiContentPreviewDialog } from '@/components/generation/ai-content-preview-dialog'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { useTakeGenerationSettings } from '@/lib/generation-settings'
import { readableError } from '@/lib/errors'

interface QuickChapterProps {
  projectId: string
  parent: StoryNode | null
  existingNode?: StoryNode
  candidateId?: string
  onClose: () => void
  onSaved: (node: StoryNode) => void
}

/** 只有用户明确请求后才挂载。准备一个章节，正文仍需用户采用。 */
export function QuickChapter({ projectId, parent, existingNode, candidateId, onClose, onSaved }: QuickChapterProps) {
  const { mutate, data, error } = usePrepareChapter(projectId)
  const node = existingNode ?? data
  const update = useUpdateNode(projectId)
  const takeSettings=useTakeGenerationSettings()
  const roundSettings=useRef<GenerationSettings|null|undefined>(undefined)
  const [roundSnapshot,setRoundSnapshot]=useState<GenerationSettings|null|undefined>(undefined)
  const attempt = useRef<{ payload: string; key: string } | null>(null)

  async function save(content: string, patch: LedgerPatch | null, patchHash: string | null, base: StoryNode, ledgerSync: 'gate' | 'background' = 'gate') {
    const payload = {
      content, base_content_hash: base.content_hash, ledger_sync: ledgerSync,
      ledger_candidate_policy: 'safe_partial' as const,
      ...(patch ? { ledger_patch: patch, patch_hash: patchHash } : {}),
    }
    const fingerprint = JSON.stringify(payload)
    if (attempt.current?.payload !== fingerprint) {
      attempt.current = { payload: fingerprint, key: crypto.randomUUID() }
    }
    const saved = await update.mutateAsync({ nodeId: base.id, payload: {
      ...payload, idempotency_key: attempt.current.key,
    } })
    onSaved(saved)
  }

  useEffect(() => {
    if (existingNode) return
    // StrictMode 的第一次挂载会在定时器触发前清理，避免双发。
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      if(roundSettings.current===undefined) roundSettings.current=takeSettings('writing')
      setRoundSnapshot(roundSettings.current)
      mutate({ parent, candidateId, signal: controller.signal, roundSettings:roundSettings.current })
    }, 0)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [mutate, parent, existingNode, candidateId,takeSettings])

  const onOpenChange = (open: boolean) => { if (!open) onClose() }
  if (node) {
    return (
      <AiContentPreviewDialog
        open
        autoStart
        roundSettings={roundSnapshot}
        node={node}
        mode="generate"
        title={node.parent_id || parent ? '续写预览' : '开篇预览'}
        onOpenChange={onOpenChange}
        onApply={save}
      />
    )
  }
  return (
    <Dialog open onOpenChange={onOpenChange} title={parent ? '接着写' : '直接写开篇'}>
      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {readableError(error, '没能准备好章节，请回到故事树查看。')}
        </p>
      ) : (
        <p role="status" className="flex items-center gap-2 text-sm">
          <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          {parent ? '正在衔接上一章…' : '正在根据灵感构思开篇…'}
        </p>
      )}
      <div className="mt-4 flex justify-end">
        <Button variant="outline" onClick={onClose}>{error ? '关闭' : '取消'}</Button>
      </div>
    </Dialog>
  )
}
