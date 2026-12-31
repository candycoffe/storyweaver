import { useEffect, useRef, useState } from 'react'
import { Loader2, RefreshCw, Sparkles } from 'lucide-react'

import { ApiError, apiFetch, cancelAiRequest } from '@/api/http'
import { useAuditNodeContent } from '@/api/ledger'
import {
  usePreviewNodeContent,
  useStreamNodeContent,
  type ContentPreviewMode,
} from '@/api/tree'
import type {
  Conflict,
  GenerationSettings,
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
import { isSemanticReviewIncomplete } from '@/lib/semantic-review'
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
import {PreferenceRecorder} from '@/components/generation/author-preference-dialog'
import {suggestPreference} from '@/lib/preference-candidates'
import { readQuickPreview, writeQuickPreview, clearQuickPreview,readInterruptedPreview,writeInterruptedPreview,clearInterruptedPreview,type InterruptedPreview } from '@/lib/writing-resume'
import {useStorageScope} from '@/api/auth'
import { useTakeGenerationSettings } from '@/lib/generation-settings'
import { draftReviewScope, reviewScopeBody, type DraftReviewScope } from '@/lib/draft-review-scope'
import { countCharacters } from '@/lib/word-count'
import { canAdoptPreviewQuality } from '@/lib/preview-adoption'

interface PreviewResult {
  /** Issued only after the current server accepted the immutable generated text. */
  integrityVersion?: 1
  /** Rejected legacy source removed; retain a distinct author edit in memory for rechecking. */
  discardedLegacySource?: boolean
  /** Present on newly generated drafts; old snapshots may have no effective scope. */
  reviewScope?: DraftReviewScope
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
    ledgerSync?: 'gate' | 'background',
  ) => void | Promise<void>
  /** 快捷写作：只在明确点击后直接生成，采用时执行调用方的保存。 */
  autoStart?: boolean
  /** 快捷流程已领取的单轮快照；null 表示本轮无临时覆盖。 */
  roundSettings?: GenerationSettings | null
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
  autoStart = false,
  roundSettings,
  title,
}: AiContentPreviewDialogProps) {
  const scope=useStorageScope()
  if (!open || !node) {
    return null
  }
  // 每次打开或节点/模式变化都换 key：子组件整体重挂，结果与草稿自然清空。
  return (
    <PreviewSession
      key={`${node.id}-${mode}-${scope??'unknown'}`}
      scope={scope}
      onOpenChange={onOpenChange}
      node={node}
      mode={mode}
      onApply={onApply}
      autoStart={autoStart}
      roundSettings={roundSettings}
      title={title}
    />
  )
}

interface PreviewSessionProps {
  scope:string|null
  onOpenChange: (open: boolean) => void
  node: StoryNode
  mode: ContentPreviewMode
  onApply: (
    content: string,
    patch: LedgerPatch | null,
    patchHash: string | null,
    base: StoryNode,
    ledgerSync?: 'gate' | 'background',
  ) => void | Promise<void>
  autoStart: boolean
  roundSettings?: GenerationSettings | null
  title?: string
}

/** 单次打开期间的预览流程：方向 → 预览/编辑/复检 → 确认。 */
function PreviewSession({
  scope,
  onOpenChange,
  node,
  mode,
  onApply,
  autoStart,
  roundSettings,
  title,
}: PreviewSessionProps) {
  const takeSettings=useTakeGenerationSettings()
  const preview = usePreviewNodeContent()
  const streamContent = useStreamNodeContent()
  const auditNodeContent = useAuditNodeContent()
  // 流式起草/润色期间 result 还是空的：单独一个状态驱动「正在写」视图。
  const [streaming, setStreaming] = useState(false)
  const [streamDraft, setStreamDraft] = useState('')
  // 长文分段润色没有 delta，用一条状态文案替代「正在等待第一段」。
  const [streamStatus, setStreamStatus] = useState<string | null>(null)
  const [restored] = useState(() => {
    if (!autoStart) return null
    const cached = readQuickPreview<{result: PreviewResult; draft: string; brief: ContentDirectionConfirmPayload | null}>(scope,node.project_id,node.id,mode)
    return cached?.result?.base?.id === node.id && cached.result.base.project_id === node.project_id &&
      typeof cached.draft === 'string' && typeof cached.result.content === 'string' ? cached : null
  })
  // A recovered draft keeps its own scope for checks; it does not give the next
  // generation access to an expired one-shot reference from the previous session.
  const capturedSettings = useRef<GenerationSettings|null|undefined>(roundSettings)
  const [interrupted,setInterrupted]=useState<InterruptedPreview|null>(()=>restored?null:readInterruptedPreview(scope,node.project_id,node.id,mode))
  const partialRef=useRef<InterruptedPreview|null>(null)
  const lastPartialSave=useRef(0)
  function persistPartial(){if(partialRef.current?.text.trim())writeInterruptedPreview(scope,node.project_id,node.id,mode,partialRef.current)}
  function forgetPartial(){partialRef.current=null;setInterrupted(null);clearInterruptedPreview(scope,node.project_id,node.id,mode)}
  const [resumeNotice, setResumeNotice] = useState(Boolean(restored))
  const [result, setResult] = useState<PreviewResult | null>(restored?.result ?? null)
  const [lastCheck, setChecked] = useState<ContentAudit | null>(null)
  const [draft, setDraft] = useState(restored?.draft ?? '')
  // A checked, distinct human edit may survive migration even though its old
  // generated source was rejected. It still requires the usual semantic audit.
  const [intactLegacyEdit, setIntactLegacyEdit] = useState<string | null>(
    restored?.result.discardedLegacySource ? restored.draft : null)
  const [lastBrief, setLastBrief] =
    useState<ContentDirectionConfirmPayload | null>(restored?.brief ?? null)
  useEffect(() => {
    if (autoStart && result?.integrityVersion === 1 &&
        (!result.discardedLegacySource || intactLegacyEdit === draft || lastCheck?.content === draft)) {
      writeQuickPreview(scope,node.project_id,node.id,mode,{result,draft,brief:lastBrief})
    }
  }, [autoStart,result,draft,lastBrief,lastCheck,intactLegacyEdit,node.id,node.project_id,mode,scope])
  // F1：作者在清单里排除的块；下一次生成才生效，所以不在点击时立刻重跑。
  const [authorExcludes, setAuthorExcludes] = useState<string[]>(() => [...(restored?.result.reviewScope?.author_excludes ?? [])])
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [canSaveBackground, setCanSaveBackground] = useState(false)
  const [recordPreference,setRecordPreference]=useState(false)
  const savingRef = useRef(false)
  const requestRef = useRef<{
    id: string
    controller: AbortController
    seq: number
  } | null>(null)
  const seqRef = useRef(0)
  const [legacyRetry, setLegacyRetry] = useState(0)
  const [legacyCheckFailed, setLegacyCheckFailed] = useState(false)
  const draftRef = useRef(draft)
  useEffect(() => { draftRef.current = draft }, [draft])
  const legacySource = result && result.integrityVersion !== 1 ? result : null
  useEffect(() => {
    if (!legacySource) return
    const controller = new AbortController()
    // The old cache predates the current integrity gate. Verify the ORIGINAL
    // once without a model call; subsequent edits follow the ordinary audit.
    void apiFetch<void>(`/nodes/${node.id}/content:integrity`, {
      method: 'POST', signal: controller.signal,
      body: JSON.stringify({...reviewScopeBody(legacySource.reviewScope), content: legacySource.content}),
    }).then(() => {
      if (!controller.signal.aborted) setResult({...legacySource, integrityVersion: 1})
    }, async (failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.code === 'LLM_CORRUPTED_OUTPUT') {
        const authorEdit = draftRef.current
        let verifiedEdit: string | null = null
        if (authorEdit !== legacySource.content && authorEdit.trim()) {
          // The source and author's edit are different records. Do not lose
          // the latter on close while migration is in flight, or certify it
          // merely because it differs by a single character.
          try {
            await apiFetch<void>(`/nodes/${node.id}/content:integrity`, {
              method: 'POST', signal: controller.signal,
              body: JSON.stringify({...reviewScopeBody(legacySource.reviewScope), content: authorEdit}),
            })
            verifiedEdit = authorEdit
          } catch { /* still editable in this window, never saved as a known-good candidate */ }
          if (controller.signal.aborted) return
        }
        clearQuickPreview(scope,node.project_id,node.id,mode)
        setResumeNotice(false)
        setChecked(null)
        if (draftRef.current !== legacySource.content && draftRef.current.trim()) {
          setIntactLegacyEdit(verifiedEdit)
          setResult({...legacySource, content: '', integrityVersion: 1, discardedLegacySource: true,
            quality: null, audit: null, conflicts: []})
          setError(verifiedEdit === draftRef.current
            ? '旧缓存中的模型原稿未通过完整性检查，已撤下；你的手动改稿仍在，已保留，复检后才能采用。'
            : '旧缓存中的模型原稿未通过完整性检查，已撤下；你的手动改稿仍在此窗口，尚未通过复检，关闭前请复制或修正并复检。')
        } else {
          setResult(null); setDraft('')
          setError('旧试稿未通过正文完整性检查，已从缓存撤下；原稿未修改，请重新生成。')
        }
      } else {
        setLegacyCheckFailed(true)
      }
    })
    return () => controller.abort()
  }, [legacySource, legacyRetry, scope, node.id, node.project_id, mode])

  function beginRequest(): { id: string; controller: AbortController; seq: number } {
    const previous = requestRef.current
    persistPartial()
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
    persistPartial()
    const request = requestRef.current
    request?.controller.abort()
    cancelAiRequest(request?.id)
    requestRef.current = null
  }

  function closeDialog(): void {
    if (savingRef.current) return
    abortActive()
    onOpenChange(false)
  }

  useEffect(() => {
    const saveBeforeUnload=()=>persistPartial()
    window.addEventListener('beforeunload',saveBeforeUnload)
    return ()=>{window.removeEventListener('beforeunload',saveBeforeUnload);abortActive()}
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const appliedExcludes = result?.reviewScope?.author_excludes ?? []
  const hasPendingExcludes = authorExcludes.some(id => !appliedExcludes.includes(id))
    || appliedExcludes.some(id => !authorExcludes.includes(id))
  const currentContent = (result?.base ?? node).content ?? ''
  const defaultTitle =
    mode === 'polish'
      ? 'AI 润色'
      : currentContent.trim()
        ? 'AI 重新起草'
        : 'AI 起草'
  const previewTitle = title ?? defaultTitle
  const directionTitle = mode === 'polish' ? '润色方向' : '起草方向'

  // A check that resolves after editing must never mark a different draft as checked.
  const edited = Boolean(result) && draft !== result?.content
  const checked = lastCheck?.content === draft ? lastCheck : null
  const currentReport = checked ?? (!edited ? result : null)
  const audit = currentReport?.audit ?? null
  const conflicts = currentReport?.conflicts ?? []
  const quality = currentReport?.quality ?? null
  const incompleteReview = isSemanticReviewIncomplete(quality)
  const blocked = Boolean(quality?.blocked || quality?.degraded)
  const adoptionQualityOk = canAdoptPreviewQuality(result?.quality, quality, edited, checked !== null)
  const degradedOriginal = Boolean(result?.quality?.degraded)
  const degradedNote = quality?.notes?.find((note) =>
    note.includes('已返回上一版草稿'),
  )
  const needsCheck = edited && checked === null
  const busy = streaming || preview.isPending || saving || auditNodeContent.isPending
  const staleRestored = Boolean(result && result.base.content_hash !== node.content_hash)
  const canApply =
    Boolean(result) && !legacySource && !staleRestored &&
    draft.trim().length > 0 &&
    !blocked && adoptionQualityOk &&
    !needsCheck &&
    !busy

  function applyResponse(
    response: NodeContent,
    payload: ContentDirectionConfirmPayload,
    reviewScope: DraftReviewScope | undefined,
  ) {
    setResumeNotice(false)
    forgetPartial()
    setCanSaveBackground(false)
    setResult({
      integrityVersion: 1,
      reviewScope,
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
    deliveredScope?: DraftReviewScope,
  ) {
    setError(null)
    const request = beginRequest()
    partialRef.current=null
    lastPartialSave.current=0
    if (!result) setLastBrief(payload)
    // 同一弹窗的生成、失败重试及协议回退都沿用本轮快照，关闭后不进入其他章。
    if(!deliveredScope && capturedSettings.current===undefined) capturedSettings.current=takeSettings('writing')
    const variables = {
      roundSettings: deliveredScope ? deliveredScope.settings : capturedSettings.current,
      nodeId: node.id,
      mode,
      instruction,
      direction: deliveredScope ? (deliveredScope.direction ?? undefined) : payload.direction,
      relaxedRuleIds: deliveredScope ? deliveredScope.relaxed_rule_ids : payload.relaxedRuleIds,
      ledgerPatch: payload.ledgerPatch,
      requestId: request.id,
      includedSources: deliveredScope?.included_sources,
      excludedSources: deliveredScope?.excluded_sources,
      authorExcludes: deliveredScope ? deliveredScope.author_excludes : authorExcludes,
      signal: request.controller.signal,
    }

    const reviewScope = draftReviewScope(variables)
    if (mode === 'generate' || mode === 'polish') {
      setStreaming(true)
      setStreamStatus(null)
      // A cancelled / failed attempt is not a delivered draft. Keep its predecessor and its scope.
      setStreamDraft('')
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
          if (holder.error) return
          if (event.type === 'status') {
            if (event.reset_draft === true) {
              // The rejected provider attempt is not a recoverable draft.
              // Keep any previous complete candidate, never concatenate attempts.
              streamed.length = 0
              setStreamDraft('')
              forgetPartial()
              lastPartialSave.current = 0
            }
            setStreamStatus(
              typeof event.message === 'string' ? event.message : null,
            )
            return
          }
          if (event.type === 'delta') {
            const text = typeof event.text === 'string' ? event.text : ''
            if (text) {
              streamed.push(text)
              const accumulated=streamed.join('')
              setStreamDraft(accumulated)
              const now=Date.now()
              if(!partialRef.current&&autoStart&&!result)clearQuickPreview(scope,node.project_id,node.id,mode)
              partialRef.current={text:accumulated,baseHash:node.content_hash,updatedAt:now}
              if(now-lastPartialSave.current>=250){persistPartial();lastPartialSave.current=now}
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
            if (info.code === 'LLM_CORRUPTED_OUTPUT' || info.code === 'LLM_STREAM_INVALID') {
              streamed.length = 0
              setStreamDraft('')
              forgetPartial()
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
          applyResponse(holder.result, payload, reviewScope)
          return
        }
        // 没有 done 可能已产生真实费用/结果；不自动重复调用。
        throw new ApiError('生成连接中断，尚未收到完整结果。已收到片段可以保留，需明确重新生成。','STREAM_INCOMPLETE',0)
      } catch (caught) {
        let failure: unknown = caught
        if (
          request.controller.signal.aborted ||
          (caught as Error)?.name === 'AbortError'
        ) {
          return
        }
        // 只有旧服务明确没有流式路由才可同步回退；不对费用/执行状态不明的错误自动重试。
        if (streamed.length===0 && caught instanceof ApiError && (caught.status===404||caught.status===405)) {
          try {
            const response = await preview.mutateAsync(variables)
            if (
              request.controller.signal.aborted ||
              seqRef.current !== request.seq
            ) {
              return
            }
            applyResponse(response, payload, reviewScope)
            return
          } catch (fallback) {
            failure = fallback
          }
        }
        if (request.controller.signal.aborted || seqRef.current !== request.seq) return
        if (failure instanceof ApiError && (failure.code === 'LLM_CORRUPTED_OUTPUT' ||
            failure.code === 'LLM_STREAM_INVALID')) {
          streamed.length = 0
          setStreamDraft('')
          forgetPartial()
        } else {
          persistPartial()
          if (partialRef.current) setInterrupted(partialRef.current)
        }
        setError(readableError(failure, '生成正文失败，请明确重试'))
      } finally {
        if(seqRef.current===request.seq)setStreaming(false)
        if (requestRef.current?.seq === request.seq) {
          requestRef.current = null
        }
      }
      return
    }
  }

  // StrictMode 的第一次 effect 会先清掉定时器，不重复调用模型。
  useEffect(() => {
    if (!autoStart || restored || interrupted || !scope) return
    const timer = window.setTimeout(() => void handleGenerate({
      direction: '', relaxedRuleIds: [], ledgerPatch: null, patchHash: null,
    }), 0)
    return () => window.clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function handleApply(ledgerSync: 'gate' | 'background' = 'gate') {
    if (!result || !canApply || savingRef.current) return
    savingRef.current = true
    setSaving(true)
    setCanSaveBackground(false)
    setError(null)
    try {
      await onApply(draft, result.ledgerPatch, result.patchHash, result.base, ledgerSync)
      if (autoStart) clearQuickPreview(scope,node.project_id,node.id,mode)
    } catch (caught) {
      const info = caught instanceof ApiError ? caught.details : {}
      const details = typeof info.details === 'object' && info.details !== null
        ? info.details as Record<string, unknown> : info
      if (autoStart && ledgerSync === 'gate' && caught instanceof ApiError &&
          caught.code === 'LEDGER_SYNC_FAILED' && details.can_save_background === true) {
        setCanSaveBackground(true)
        const reason = typeof details.last_error_message === 'string' ? details.last_error_message : ''
        setError([readableError(caught, '台账同步失败，正文未保存'), reason, '草稿仍在，可重试，或明确选择后台同步。'].filter(Boolean).join('；'))
      } else {
        setError(readableError(caught, '保存失败，草稿仍在，请重试或复制'))
      }
    } finally {
      savingRef.current = false
      setSaving(false)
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
        reviewScope: mode === 'generate' ? result.reviewScope : undefined,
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
            ? autoStart ? '确认后保存本章，预览本身不会写库。' : '替换只进入编辑草稿；保存时自动同步台账，预览本身不会写库。'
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
            <Badge>{countCharacters(streamDraft)} 字</Badge>
          </div>
          <div className="max-h-[52vh] overflow-y-auto rounded-lg border bg-muted/20 p-3 text-sm leading-7 whitespace-pre-wrap">
            {streamDraft.trim() ? (
              streamDraft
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
                if(partialRef.current)setInterrupted(partialRef.current)
                setError('生成已停止，未完成片段未写入正式正文。')
                setStreaming(false)
              }}
            >
              停止生成
            </Button>
          </div>
        </div>
      ) : result ? (
        <div className="space-y-4">
          {staleRestored ? <p role="alert" className="rounded border border-warning/40 p-3 text-sm">原稿已被修改，上次试稿仍保留，可复制或重新生成，不能直接覆盖。</p> : resumeNotice ? <p className="rounded border p-3 text-sm text-muted-foreground">已恢复上次还没采用的试稿，没有重新调用模型。</p> : null}
          <div className={`grid gap-3 ${autoStart && !currentContent.trim() ? '' : 'md:grid-cols-2'}`}>
            {(!autoStart || currentContent.trim()) ? <section className="min-w-0 space-y-2">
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
            </section> : null}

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
                disabled={saving}
                onChange={(event) => {
                  setDraft(event.target.value)
                  setCanSaveBackground(false)
                  setChecked(null)
                }}
                className="min-h-24 text-sm leading-7"
              />
            </section>
          </div>

          {edited ? <div className="text-xs">
            {recordPreference ? <PreferenceRecorder projectId={node.project_id} nodeId={node.id} suggested={suggestPreference(result.content,draft)} onDone={()=>setRecordPreference(false)}/>
              : <Button type="button" variant="ghost" size="sm" onClick={()=>setRecordPreference(true)}>记录这次改稿偏好</Button>}
          </div> : null}

          {degradedOriginal && !adoptionQualityOk ? (
            <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-xs text-destructive">
              本次生成或核对已降级，当前试稿不能直接采用。请重新生成，或实际修正内容后重新检查；这样才能解除采用限制。
            </p>
          ) : null}
          {degradedNote ? (
            <p className="rounded-md border border-warning/35 bg-warning-soft p-3 text-xs text-warning-foreground">
              {degradedNote}
            </p>
          ) : null}

          {(!autoStart || blocked || conflicts.length > 0 || !adoptionQualityOk) ? (
            <ContentConflictPanel
              conflicts={conflicts}
              quality={quality}
              onRecheck={() => void handleRecheck()}
              isChecking={auditNodeContent.isPending}
            />
          ) : quality ? (
            <details className="rounded-md border p-3">
              <summary className="cursor-pointer text-sm text-muted-foreground">一致性检查 · {quality.warnings ? `${quality.warnings} 条提醒` : '未发现阻塞冲突'}</summary>
              <ContentConflictPanel conflicts={conflicts} quality={quality} onRecheck={() => void handleRecheck()} isChecking={auditNodeContent.isPending} />
            </details>
          ) : null}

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

          {autoStart ? <details className="rounded-md border p-3" open={incompleteReview || undefined}>
            <summary className="cursor-pointer text-sm text-muted-foreground">更多文风与语义检查</summary>
            {audit ? <ContentAuditPanel audit={audit} isRewriting={busy} /> : null}
            <SemanticAuditPanel quality={quality} />
          </details> : null}
          {!autoStart && audit ? (
            <ContentAuditPanel
              audit={audit}
              isRewriting={busy}
              onRewrite={
                audit.issues.length > 0
                  ? () =>
                      void handleGenerate(
                        {
                          direction: result.reviewScope?.direction ?? lastBrief?.direction ?? '',
                          relaxedRuleIds: result.reviewScope?.relaxed_rule_ids ?? lastBrief?.relaxedRuleIds ?? [],
                          ledgerPatch: result.ledgerPatch,
                          patchHash: result.patchHash,
                        },
                        auditRewriteInstruction(audit),
                        result.reviewScope,
                      )
                  : undefined
              }
            />
          ) : null}

          {!autoStart ? <SemanticAuditPanel quality={quality} /> : null}

          {result.contextManifest && result.contextManifest.length > 0 ? (
            <details
              className="rounded-md border bg-muted/20 p-3"
              open={authorExcludes.length > 0}
            >
              <summary className="cursor-pointer text-sm font-medium">
                上下文清单
                {authorExcludes.length > 0
                  ? ` · 已排除 ${authorExcludes.length} 块（${hasPendingExcludes ? '下次生成生效' : '本稿已生效'}）`
                  : hasPendingExcludes ? ' · 下次生成恢复来源' : ''}
              </summary>
              {(authorExcludes.length > 0 || appliedExcludes.length > 0) ? (
                <div className="mt-2 flex flex-wrap items-center gap-2 rounded border border-warning/35 bg-warning-soft/40 px-2 py-1.5 text-xs">
                  <span className="min-w-0">
                    下次生成排除：
                    {authorExcludes
                      .map(
                        (id) =>
                          result.contextManifest?.find((block) => block.id === id)
                            ?.label ?? id,
                      )
                      .join('、') || '无'}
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

          {legacySource ? <p role="status" className="flex items-center gap-2 rounded border p-2 text-xs">
            {legacyCheckFailed ? '旧试稿的完整性检查未完成，已保留，尚不可采用。' : '正在核对旧试稿的完整性，尚不可采用。'}
            {legacyCheckFailed ? <Button type="button" size="sm" variant="outline" onClick={() => { setLegacyCheckFailed(false); setLegacyRetry(n => n + 1) }}>重试完整性检查</Button> : null}
          </p> : null}

          {incompleteReview ? <div role="status" className="flex flex-wrap items-center gap-2 rounded border border-warning/40 p-3 text-xs text-warning-foreground">
            <span>语义审核未完成。采用前请人工核对，或重新检查本稿；未完成不等于通过。</span>
            <Button type="button" variant="outline" size="sm" disabled={busy || !!legacySource}
              onClick={() => void handleRecheck()}>重新核对本稿</Button>
          </div> : null}

          {canSaveBackground && canApply ? (
            <div role="status" className="flex flex-wrap items-center gap-2 rounded border border-warning/40 p-3 text-sm">
              <span className="text-warning-foreground">正文尚未保存；若先保存，台账仍处于待同步状态，之后可重试。</span>
              <Button variant="outline" disabled={busy} onClick={() => {
                if (window.confirm('先保存当前正文并安排后台台账同步？这不会跳过冲突检查。')) void handleApply('background')
              }}>先保存正文，后台同步台账</Button>
            </div>
          ) : null}

          {quality && quality.warnings > 0 && !blocked && adoptionQualityOk ? (
            <p className="text-xs text-warning-foreground">
              有 {quality.warnings} 条 warning，不阻塞替换；可先手改再重新检查。
            </p>
          ) : null}

          <div className={`flex flex-wrap items-center justify-end gap-2 ${autoStart ? 'sticky bottom-0 border-t bg-card py-2' : ''}`}>
            {blocked ? (
              <span className="mr-auto text-xs text-destructive">
                当前检查未通过，先修正或重新生成，再重新检查。
              </span>
            ) : needsCheck ? (
              <span className="mr-auto text-xs text-warning-foreground">
                手改后需先重新检查冲突。
              </span>
            ) : null}
            <Button type="button" variant="outline" disabled={saving} onClick={closeDialog}>
              {autoStart ? '稍后继续' : '取消'}
            </Button>
            {autoStart ? <Button type="button" variant="ghost" disabled={saving} onClick={() => {
              clearQuickPreview(scope,node.project_id,node.id,mode)
              closeDialog()
            }}>丢弃试稿</Button> : null}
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
              onClick={() => void handleApply()}
            >
              {saving ? '保存中…' : autoStart ? '采用并保存' : '替换到正文'}
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {interrupted?<section className="space-y-2 rounded-md border border-warning/40 p-3">
            <p role="status" className="text-sm font-medium">已保留未完成试稿（不是完整结果，不会自动调用模型或保存）</p>
            {interrupted.baseHash!==node.content_hash?<p className="text-xs text-destructive">正式原稿已有变化，只能手动复制参考，不可直接采用。</p>:null}
            <Textarea aria-label="恢复的未完成试稿" value={interrupted.text} readOnly rows={5} maxHeight="30vh"/>
            <p className="text-xs text-muted-foreground">可先复制片段。模型不支持从断开位置续传；明确重新生成会从头请求，不会把旧片段伪装成完整稿。</p>
            <div className="flex flex-wrap justify-end gap-2"><Button variant="outline" onClick={forgetPartial}>丢弃未完成片段</Button><Button onClick={()=>void handleGenerate(lastBrief??{direction:'',relaxedRuleIds:[],ledgerPatch:null,patchHash:null})}>重新生成完整试稿</Button></div>
          </section>:null}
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