import { useEffect, useRef, useState } from 'react'
import { Loader2, RefreshCw, Sparkles } from 'lucide-react'

import { ApiError, cancelAiRequest } from '@/api/http'
import { useAuditNodeContent } from '@/api/ledger'
import {
  usePreviewNodeContent,
  useStreamNodeContent,
  type ContentPreviewMode,
} from '@/api/tree'
import type {
  Conflict,
  ContentAudit,
  ContextBlock,
  LedgerPatch,
  NodeContent,
  QualityReport,
  StoryNode,
  TextAudit,
} from '@/api/types'
import { ContentConflictPanel } from '@/components/generation/content-conflict-panel'
import { ContextManifestList } from '@/components/generation/context-manifest-list'
import {
  ContentDirectionFields,
  type ContentDirectionConfirmPayload,
} from '@/components/generation/content-direction-fields'
import { SemanticAuditPanel } from '@/components/generation/semantic-audit-panel'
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
  base: StoryNode
  content: string
  model: string
  completionTokens: number | null
  styleHash: string | null
  audit: TextAudit | null
  conflicts: Conflict[]
  quality: QualityReport | null
  contextManifest: ContextBlock[] | null
  ledgerPatch: LedgerPatch | null
  patchHash: string | null
  directionNote: string | null
}

interface AiContentPreviewDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  node: StoryNode | null
  mode: ContentPreviewMode
  /** 确认后把编辑过的 AI 新稿与本次补丁交给调用方，只进编辑草稿，不写库。 */
  onApply: (
    content: string,
    patch: LedgerPatch | null,
    patchHash: string | null,
    base: StoryNode,
  ) => void
  /** 可选：调用方覆盖默认标题。 */
  title?: string
}

/**
 * 树页与正文页共用的 AI 正文预览：先选写作方向，再对比/编辑新旧稿。
 * 台账冲突未清零或手改后未复检时，「替换到正文」不可用。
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
  onApply: (
    content: string,
    patch: LedgerPatch | null,
    patchHash: string | null,
    base: StoryNode,
  ) => void
  title?: string
}

/** 单次打开期间的预览流程：方向 → 预览/编辑/复检 → 确认。 */
function PreviewSession({
  onOpenChange,
  node,
  mode,
  onApply,
  title,
}: PreviewSessionProps) {
  const preview = usePreviewNodeContent()
  const streamContent = useStreamNodeContent()
  const auditNodeContent = useAuditNodeContent()
  // 流式起草/润色期间 result 还是空的：单独一个状态驱动「正在写」视图。
  const [streaming, setStreaming] = useState(false)
  // 长文分段润色没有 delta，用一条状态文案替代「正在等待第一段」。
  const [streamStatus, setStreamStatus] = useState<string | null>(null)
  const [result, setResult] = useState<PreviewResult | null>(null)
  const [checked, setChecked] = useState<ContentAudit | null>(null)
  const [draft, setDraft] = useState('')
  const [lastBrief, setLastBrief] =
    useState<ContentDirectionConfirmPayload | null>(null)
  // F1：作者在清单里排除的块；下一次生成才生效，所以不在点击时立刻重跑。
  const [authorExcludes, setAuthorExcludes] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const requestRef = useRef<{
    id: string
    controller: AbortController
    seq: number
  } | null>(null)
  const seqRef = useRef(0)

  function beginRequest(): { id: string; controller: AbortController; seq: number } {
    const previous = requestRef.current
    previous?.controller.abort()
    cancelAiRequest(previous?.id)
    const controller = new AbortController()
    const id = crypto.randomUUID()
    seqRef.current += 1
    const request = { id, controller, seq: seqRef.current }
    requestRef.current = request
    return request
  }

  function abortActive(): void {
    const request = requestRef.current
    request?.controller.abort()
    cancelAiRequest(request?.id)
    requestRef.current = null
  }

  function closeDialog(): void {
    abortActive()
    onOpenChange(false)
  }

  useEffect(() => {
    return () => abortActive()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const currentContent = (result?.base ?? node).content ?? ''
  const defaultTitle =
    mode === 'polish'
      ? 'AI 润色'
      : currentContent.trim()
        ? 'AI 重新起草'
        : 'AI 起草'
  const previewTitle = title ?? defaultTitle
  const directionTitle = mode === 'polish' ? '润色方向' : '起草方向'

  const audit = checked?.audit ?? result?.audit ?? null
  const conflicts = checked?.conflicts ?? result?.conflicts ?? []
  const quality = checked?.quality ?? result?.quality ?? null
  const blocked = Boolean(quality?.blocked)
  const degradedNote = quality?.notes?.find((note) =>
    note.includes('已返回上一版草稿'),
  )
  const edited = Boolean(result) && draft !== result.content
  const needsCheck = edited && checked === null
  const busy = streaming || preview.isPending
  const canApply =
    Boolean(result) &&
    draft.trim().length > 0 &&
    !blocked &&
    !needsCheck &&
    !busy

  function applyResponse(
    response: NodeContent,
    payload: ContentDirectionConfirmPayload,
  ) {
    setResult({
      base: response.node,
      content: response.content,
      model: response.meta.model,
      completionTokens: response.meta.completion_tokens,
      styleHash: response.meta.style_hash ?? null,
      audit: response.audit ?? null,
      conflicts: response.conflicts ?? [],
      quality: response.quality ?? null,
      contextManifest: response.context_manifest ?? null,
      ledgerPatch: response.ledger_patch ?? payload.ledgerPatch ?? null,
      patchHash: response.patch_hash ?? payload.patchHash ?? null,
      directionNote: response.direction_note ?? null,
    })
    setChecked(null)
    setDraft(response.content)
    setLastBrief(payload)
  }

  async function handleGenerate(
    payload: ContentDirectionConfirmPayload,
    instruction?: string,
  ) {
    setError(null)
    const request = beginRequest()
    const variables = {
      nodeId: node.id,
      mode,
      instruction,
      direction: payload.direction,
      relaxedRuleIds: payload.relaxedRuleIds,
      ledgerPatch: payload.ledgerPatch,
      requestId: request.id,
      authorExcludes,
      signal: request.controller.signal,
    }

    if (mode === 'generate' || mode === 'polish') {
      setStreaming(true)
      setStreamStatus(null)
      setResult(null)
      setChecked(null)
      setDraft('')
      const streamed: string[] = []
      const holder: { result: NodeContent | null; error: ApiError | null } = {
        result: null,
        error: null,
      }

      try {
        await streamContent(variables, (event) => {
          if (
            request.controller.signal.aborted ||
            seqRef.current !== request.seq
          ) {
            return
          }
          if (event.type === 'status') {
            setStreamStatus(
              typeof event.message === 'string' ? event.message : null,
            )
            return
          }
          if (event.type === 'delta') {
            const text = typeof event.text === 'string' ? event.text : ''
            if (text) {
              streamed.push(text)
              setDraft(streamed.join(''))
            }
            return
          }
          if (event.type === 'done') {
            holder.result = event.result as NodeContent
            return
          }
          if (event.type === 'error') {
            const info = (event.error ?? {}) as {
              code?: string
              message?: string
              retryable?: boolean
            }
            holder.error = new ApiError(
              info.message || '生成失败',
              info.code || 'STREAM_ERROR',
              0,
              Boolean(info.retryable),
            )
          }
        })

        if (request.controller.signal.aborted || seqRef.current !== request.seq) {
          return
        }
        if (holder.error) throw holder.error
        if (holder.result) {
          applyResponse(holder.result, payload)
          return
        }
        // 没有 done 事件：退回同步接口，别让一次协议问题白等。
        const response = await preview.mutateAsync(variables)
        if (request.controller.signal.aborted || seqRef.current !== request.seq) {
          return
        }
        applyResponse(response, payload)
      } catch (caught) {
        let failure: unknown = caught
        if (
          request.controller.signal.aborted ||
          (caught as Error)?.name === 'AbortError'
        ) {
          return
        }
        // 一个 delta 都没收到时也回退同步接口；已经看到文字就保留现场报错。
        if (streamed.length === 0 && !(caught instanceof ApiError && (
          caught.code === 'AI_DAILY_LIMIT' || caught.code === 'AI_CANCELLED'
        ))) {
          try {
            const response = await preview.mutateAsync(variables)
            if (
              request.controller.signal.aborted ||
              seqRef.current !== request.seq
            ) {
              return
            }
            applyResponse(response, payload)
            return
          } catch (fallback) {
            failure = fallback
          }
        }
        setError(readableError(failure, '生成正文失败，请重试'))
      } finally {
        setStreaming(false)
        if (requestRef.current?.seq === request.seq) {
          requestRef.current = null
        }
      }
      return
    }
  }

  async function handleRecheck() {
    if (!result) return
    setError(null)
    const request = beginRequest()
    try {
      const response = await auditNodeContent.mutateAsync({
        nodeId: node.id,
        content: draft,
        ledgerPatch: result.ledgerPatch,
        requestId: request.id,
        signal: request.controller.signal,
      })
      if (request.controller.signal.aborted || seqRef.current !== request.seq) {
        return
      }
      setChecked(response)
    } catch (caught) {
      if (
        request.controller.signal.aborted ||
        (caught as Error)?.name === 'AbortError'
      ) {
        return
      }
      setError(readableError(caught, '重新检查冲突失败，请重试'))
    } finally {
      if (requestRef.current?.seq === request.seq) {
        requestRef.current = null
      }
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next) {
          closeDialog()
        }
      }}
      title={
        streaming
          ? mode === 'polish'
            ? 'AI 润色'
            : 'AI 起草'
          : result
            ? previewTitle
            : directionTitle
      }
      description={
        streaming
          ? '正在生成；只作预览，不会写回节点。'
          : result
            ? '替换只进入编辑草稿；保存时自动同步台账，预览本身不会写库。'
            : `${node.title} · 先选写作方向；结果只作预览，不会自动写回节点。`
      }
      className="max-w-4xl"
    >
      {streaming ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold">
              <Sparkles className="size-4 text-primary" aria-hidden="true" />
              AI 正在起草…
            </h3>
            <Badge>{countCharacters(draft)} 字</Badge>
          </div>
          <div className="max-h-[52vh] overflow-y-auto rounded-lg border bg-muted/20 p-3 text-sm leading-7 whitespace-pre-wrap">
            {draft.trim() ? (
              draft
            ) : (
              <span className="text-muted-foreground">
                {streamStatus ?? '正在等待第一段…'}
              </span>
            )}
          </div>
          {error ? <p className="text-sm text-destructive">{error}</p> : null}
          <div className="flex justify-end">
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                abortActive()
                setStreaming(false)
              }}
            >
              停止生成
            </Button>
          </div>
        </div>
      ) : result ? (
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
                onChange={(event) => {
                  setDraft(event.target.value)
                  setChecked(null)
                }}
                className="min-h-24 text-sm leading-7"
              />
            </section>
          </div>

          {degradedNote ? (
            <p className="rounded-md border border-warning/35 bg-warning-soft p-3 text-xs text-warning-foreground">
              {degradedNote}
            </p>
          ) : null}

          <ContentConflictPanel
            conflicts={conflicts}
            quality={quality}
            onRecheck={() => void handleRecheck()}
            isChecking={auditNodeContent.isPending}
          />

          {needsCheck ? (
            <div className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/20 p-3 text-xs">
              <span className="text-muted-foreground">
                草稿已手动修改；替换前请先重新检查台账冲突。
              </span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="ml-auto"
                disabled={auditNodeContent.isPending}
                onClick={() => void handleRecheck()}
              >
                {auditNodeContent.isPending ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                重新检查冲突
              </Button>
            </div>
          ) : null}

          {audit ? (
            <ContentAuditPanel
              audit={audit}
              isRewriting={busy}
              onRewrite={
                audit.issues.length > 0
                  ? () =>
                      void handleGenerate(
                        lastBrief ?? {
                        direction: '',
                        relaxedRuleIds: [],
                        ledgerPatch: null,
                        patchHash: null,
                      },
                        auditRewriteInstruction(audit),
                      )
                  : undefined
              }
            />
          ) : null}

          <SemanticAuditPanel quality={quality} />

          {result.contextManifest && result.contextManifest.length > 0 ? (
            <details
              className="rounded-md border bg-muted/20 p-3"
              open={authorExcludes.length > 0}
            >
              <summary className="cursor-pointer text-sm font-medium">
                上下文清单
                {authorExcludes.length > 0
                  ? ` · 已排除 ${authorExcludes.length} 块（下次生成生效）`
                  : ''}
              </summary>
              {authorExcludes.length > 0 ? (
                <div className="mt-2 flex flex-wrap items-center gap-2 rounded border border-warning/35 bg-warning-soft/40 px-2 py-1.5 text-xs">
                  <span className="min-w-0">
                    已排除：
                    {authorExcludes
                      .map(
                        (id) =>
                          result.contextManifest?.find((block) => block.id === id)
                            ?.label ?? id,
                      )
                      .join('、')}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="ml-auto"
                    disabled={busy}
                    onClick={() =>
                      void handleGenerate(
                        lastBrief ?? {
                          direction: '',
                          relaxedRuleIds: [],
                          ledgerPatch: null,
                          patchHash: null,
                        },
                      )
                    }
                  >
                    {busy ? (
                      <Loader2 className="animate-spin" aria-hidden="true" />
                    ) : (
                      <RefreshCw aria-hidden="true" />
                    )}
                    按当前排除重新生成
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => setAuthorExcludes([])}
                  >
                    清除
                  </Button>
                </div>
              ) : null}
              <div className="mt-2">
                <ContextManifestList
                  blocks={result.contextManifest}
                  excludedIds={authorExcludes}
                  onExclude={(block) =>
                    setAuthorExcludes((prev) =>
                      prev.includes(block.id) ? prev : [...prev, block.id],
                    )
                  }
                  onRestore={(blockId) =>
                    setAuthorExcludes((prev) => prev.filter((id) => id !== blockId))
                  }
                />
              </div>
            </details>
          ) : null}

          {result.ledgerPatch ? (
            <section className="rounded-md border border-destructive/25 bg-destructive/5 p-3 text-xs text-destructive">
              <h3 className="text-sm font-semibold">方向应用说明</h3>
              <pre className="mt-2 whitespace-pre-wrap font-sans leading-6">
                {result.directionNote ??
                  `【方向应用说明】
方向原文：${lastBrief?.direction || '（未提供）'}
临时假设：${result.ledgerPatch.summary || '（无）'}
正文怎么处理：${result.ledgerPatch.prompt_note || '按临时假设写，不解释原因。'}
确认保存后写入：补丁中的新增事件/事实/知情更新；旧事实只标覆盖，不删除。
放弃预览：不写数据库，临时假设与补丁一并丢弃。`}
              </pre>
            </section>
          ) : null}

          {result.completionTokens ? (
            <p className="text-xs text-muted-foreground">
              本次生成输出 {result.completionTokens} tokens。
            </p>
          ) : null}

          {error ? <p className="text-sm text-destructive">{error}</p> : null}

          {quality && quality.warnings > 0 && !blocked ? (
            <p className="text-xs text-warning-foreground">
              有 {quality.warnings} 条 warning，不阻塞替换；可先手改再重新检查。
            </p>
          ) : null}

          <div className="flex flex-wrap items-center justify-end gap-2">
            {blocked ? (
              <span className="mr-auto text-xs text-destructive">
                台账冲突未清零，先修改冲突句并重新检查。
              </span>
            ) : needsCheck ? (
              <span className="mr-auto text-xs text-warning-foreground">
                手改后需先重新检查冲突。
              </span>
            ) : null}
            <Button type="button" variant="outline" onClick={closeDialog}>
              取消
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() => {
                abortActive()
                setError(null)
                setResult(null)
                setChecked(null)
                setDraft('')
              }}
            >
              调整要求
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() =>
                void handleGenerate(
                  lastBrief ?? {
                        direction: '',
                        relaxedRuleIds: [],
                        ledgerPatch: null,
                        patchHash: null,
                      },
                )
              }
            >
              {busy ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              {busy ? '生成中…' : '重新生成'}
            </Button>
            <Button
              type="button"
              disabled={!canApply}
              onClick={() =>
                onApply(draft, result.ledgerPatch, result.patchHash, result.base)
              }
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
            isGenerating={busy}
            error={error}
            confirmLabel="生成预览"
          />
          <div className="flex justify-end">
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={closeDialog}
            >
              取消
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  )
}