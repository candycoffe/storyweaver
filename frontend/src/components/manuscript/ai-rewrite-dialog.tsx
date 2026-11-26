import { useState } from 'react'
import { Loader2, RefreshCw, Sparkles } from 'lucide-react'

import { usePreviewNodeContent, type ContentPreviewMode } from '@/api/tree'
import type { StoryNode, TextAudit } from '@/api/types'
import { ContentDirectionFields } from '@/components/generation/content-direction-fields'
import {
  ContentAuditPanel,
  auditRewriteInstruction,
} from '@/components/tree/content-audit-panel'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { readableError } from '@/lib/errors'
import { countCharacters } from '@/lib/word-count'

interface PreviewResult {
  content: string
  model: string
  completionTokens: number | null
  styleHash: string | null
  audit: TextAudit | null
}

interface AiRewriteDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  node: StoryNode | null
  onApply: (content: string) => void
}

/** AI 正文预览：先对比新旧稿，用户选择替换后才进入编辑草稿。 */
export function AiRewriteDialog({
  open,
  onOpenChange,
  node,
  onApply,
}: AiRewriteDialogProps) {
  const preview = usePreviewNodeContent()
  const [result, setResult] = useState<PreviewResult | null>(null)
  const [lastBrief, setLastBrief] = useState<{
    direction: string
    relaxedRuleIds: string[]
  } | null>(null)
  const [error, setError] = useState<string | null>(null)

  if (!node) {
    return null
  }

  const mode: ContentPreviewMode = node.writing_mode === 'polish' ? 'polish' : 'generate'
  const currentContent = node.content ?? ''
  const canPreview = mode === 'generate' || Boolean(currentContent.trim())
  const actionLabel =
    mode === 'polish'
      ? 'AI 润色本章'
      : currentContent.trim()
        ? 'AI 重写本章'
        : 'AI 起草本章'

  async function handleGenerate(
    payload: {
      direction: string
      relaxedRuleIds: string[]
    },
    instruction?: string,
  ) {
    if (!node || !canPreview) {
      return
    }
    setError(null)
    try {
      const response = await preview.mutateAsync({
        nodeId: node.id,
        mode,
        instruction,
        direction: payload.direction,
        relaxedRuleIds: payload.relaxedRuleIds,
      })
      setResult({
        content: response.content,
        model: response.meta.model,
        completionTokens: response.meta.completion_tokens,
        styleHash: response.meta.style_hash ?? null,
        audit: response.audit ?? null,
      })
      setLastBrief(payload)
    } catch (caught) {
      setError(readableError(caught, '生成失败，请重试'))
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={actionLabel}
      description={
        result
          ? '结果尚未保存；选择「替换到正文」后仍需手动保存本章。'
          : `${node.title} · 结果只作预览，不会自动写回节点。`
      }
      className="max-w-4xl"
    >
      {result ? (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2">
            <section className="min-w-0 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">当前正文</h3>
                <Badge variant="outline">{countCharacters(currentContent)} 字</Badge>
              </div>
              <div className="max-h-[42vh] overflow-y-auto whitespace-pre-wrap rounded-lg border bg-muted/20 p-3 text-sm leading-7">
                {currentContent.trim() ? (
                  currentContent
                ) : (
                  <span className="text-muted-foreground">（当前没有正文）</span>
                )}
              </div>
            </section>

            <section className="min-w-0 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-1.5 text-sm font-semibold">
                  <Sparkles className="size-4 text-primary" aria-hidden="true" />
                  AI 新稿
                </h3>
                <div className="flex items-center gap-2">
                  <Badge>{countCharacters(result.content)} 字</Badge>
                  <span className="text-xs text-muted-foreground">
                    {result.model}
                    {result.styleHash ? ` · 文风卡 #${result.styleHash}` : ''}
                  </span>
                </div>
              </div>
              <div className="max-h-[42vh] overflow-y-auto whitespace-pre-wrap rounded-lg border border-primary/30 bg-primary/5 p-3 text-sm leading-7">
                {result.content}
              </div>
            </section>
          </div>

          {result.audit ? (
            <ContentAuditPanel
              audit={result.audit}
              isRewriting={preview.isPending}
              onRewrite={
                result.audit.issues.length > 0
                  ? () =>
                      void handleGenerate(
                        lastBrief ?? { direction: '', relaxedRuleIds: [] },
                        auditRewriteInstruction(result.audit!),
                      )
                  : undefined
              }
            />
          ) : null}

          {result.completionTokens ? (
            <p className="text-xs text-muted-foreground">
              本次生成输出 {result.completionTokens} tokens。
            </p>
          ) : null}

          {error ? <p className="text-sm text-destructive">{error}</p> : null}

          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={preview.isPending}
              onClick={() => {
                setError(null)
                setResult(null)
              }}
            >
              调整要求
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={preview.isPending}
              onClick={() =>
                void handleGenerate(
                  lastBrief ?? { direction: '', relaxedRuleIds: [] },
                )
              }
            >
              {preview.isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              {preview.isPending ? '生成中…' : '重新生成'}
            </Button>
            <Button type="button" onClick={() => onApply(result.content)}>
              替换到正文
            </Button>
          </div>
        </div>
      ) : !canPreview ? (
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            正文为空，先写一段再来润色；或先在故事树改为「AI 起草」。
          </p>
          {error ? <p className="text-sm text-destructive">{error}</p> : null}
          <div className="flex justify-end">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              取消
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <ContentDirectionFields
            node={node}
            mode={mode}
            onConfirm={(payload) => void handleGenerate(payload)}
            isGenerating={preview.isPending}
            error={error}
            confirmLabel="生成预览"
          />
        </div>
      )}
    </Dialog>
  )
}