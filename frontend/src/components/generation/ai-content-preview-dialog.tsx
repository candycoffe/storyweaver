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
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { countCharacters } from '@/lib/word-count'

interface PreviewResult {
  content: string
  model: string
  completionTokens: number | null
  styleHash: string | null
  audit: TextAudit | null
}

interface AiContentPreviewDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  node: StoryNode | null
  mode: ContentPreviewMode
  /** 确认后把编辑过的 AI 新稿交给调用方，只进编辑草稿，不写库。 */
  onApply: (content: string) => void
  /** 可选：调用方覆盖默认标题。 */
  title?: string
}

/**
 * 树页与正文页共用的 AI 正文预览：先选写作方向，再对比/编辑新旧稿，
 * 用户确认后才把文本交给调用方；预览与替换都不会写库。
 */
export function AiContentPreviewDialog({
  open,
  onOpenChange,
  node,
  mode,
  onApply,
  title,
}: AiContentPreviewDialogProps) {
  if (!open || !node) {
    return null
  }
  // 每次打开或节点/模式变化都换 key：子组件整体重挂，结果与草稿自然清空。
  return (
    <PreviewSession
      key={`${node.id}-${mode}`}
      onOpenChange={onOpenChange}
      node={node}
      mode={mode}
      onApply={onApply}
      title={title}
    />
  )
}

interface PreviewSessionProps {
  onOpenChange: (open: boolean) => void
  node: StoryNode
  mode: ContentPreviewMode
  onApply: (content: string) => void
  title?: string
}

/** 单次打开期间的预览流程：方向 → 预览/编辑 → 确认。 */
function PreviewSession({
  onOpenChange,
  node,
  mode,
  onApply,
  title,
}: PreviewSessionProps) {
  const preview = usePreviewNodeContent()
  const [result, setResult] = useState<PreviewResult | null>(null)
  const [draft, setDraft] = useState('')
  const [lastBrief, setLastBrief] = useState<{
    direction: string
    relaxedRuleIds: string[]
  } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const currentContent = node.content ?? ''
  const defaultTitle =
    mode === 'polish'
      ? 'AI 润色'
      : currentContent.trim()
        ? 'AI 重新起草'
        : 'AI 起草'
  const previewTitle = title ?? defaultTitle
  const directionTitle = mode === 'polish' ? '润色方向' : '起草方向'

  async function handleGenerate(
    payload: {
      direction: string
      relaxedRuleIds: string[]
    },
    instruction?: string,
  ) {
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
      setDraft(response.content)
      setLastBrief(payload)
    } catch (caught) {
      setError(
        readableError(
          caught,
          mode === 'polish' ? '润色失败，请重试' : '生成正文失败，请重试',
        ),
      )
    }
  }

  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title={result ? previewTitle : directionTitle}
      description={
        result
          ? '替换只进入编辑草稿，仍需手动保存；预览本身不会写库。'
          : `${node.title} · 先选写作方向；结果只作预览，不会自动写回节点。`
      }
      className="max-w-4xl"
    >
      {result ? (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2">
            <section className="min-w-0 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">当前正文</h3>
                <Badge variant="outline">
                  {countCharacters(currentContent)} 字
                </Badge>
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
                  AI 新稿（可编辑）
                </h3>
                <div className="flex items-center gap-2">
                  <Badge>{countCharacters(draft)} 字</Badge>
                  <span className="text-xs text-muted-foreground">
                    {result.model}
                    {result.styleHash ? ` · 文风卡 #${result.styleHash}` : ''}
                  </span>
                </div>
              </div>
              <Textarea
                aria-label="AI 新稿，可编辑"
                rows={6}
                maxHeight="42vh"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                className="min-h-24 text-sm leading-7"
              />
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
                setDraft('')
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
            <Button
              type="button"
              disabled={!draft.trim()}
              onClick={() => onApply(draft)}
            >
              替换到正文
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
          <div className="flex justify-end">
            <Button
              type="button"
              variant="outline"
              disabled={preview.isPending}
              onClick={() => onOpenChange(false)}
            >
              取消
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  )
}