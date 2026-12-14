import { useEffect, useRef, useState } from 'react'
import { Check, Loader2, Sparkles } from 'lucide-react'
import { Link } from 'react-router-dom'

import { apiFetch, cancelAiRequest } from '@/api/http'
import { useContentBrief, useDirectionPatch } from '@/api/tree'
import type {
  ContentBrief,
  DirectionPatch,
  LedgerPatch,
  StoryNode,
} from '@/api/types'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { UNSYNCED_LABELS } from '@/lib/ledger-sync'
import { cn } from '@/lib/utils'

export interface ContentDirectionConfirmPayload {
  direction: string
  relaxedRuleIds: string[]
  ledgerPatch: LedgerPatch | null
  patchHash: string | null
}

interface ContentDirectionFieldsProps {
  node: StoryNode
  mode: 'generate' | 'polish'
  onConfirm: (payload: ContentDirectionConfirmPayload) => void
  isGenerating: boolean
  confirmLabel?: string
  error?: string | null
}

const REASON_MAX_LENGTH = 200

/**
 * 生成前的「写作方向」：自定义方向 + 按需触发的 AI 建议 + 合同冲突裁决
 * + 台账方向预检。台账冲突必须改方向、去台账页，或补充理由生成一次性补丁。
 */
export function ContentDirectionFields({
  node,
  mode,
  onConfirm,
  isGenerating,
  confirmLabel = '按这个方向生成',
  error: externalError,
}: ContentDirectionFieldsProps) {
  const { mutateAsync: fetchBrief } = useContentBrief()
  const directionPatch = useDirectionPatch()
  const [customText, setCustomText] = useState('')
  const [aiDirections, setAiDirections] = useState<ContentBrief['directions']>([])
  const [selectedAiDirections, setSelectedAiDirections] = useState<string[]>([])
  const [aiLoading, setAiLoading] = useState(false)
  const [checked, setChecked] = useState<{
    direction: string
    brief?: ContentBrief
    failure?: string
  } | null>(null)
  const [retry, setRetry] = useState(0)
  const [conflictChoice, setConflictChoice] = useState<'contract' | 'relax' | null>(
    null,
  )
  const [ledgerChoice, setLedgerChoice] = useState<'continue' | null>(null)
  const [reason, setReason] = useState('')
  const [patchResult, setPatchResult] = useState<DirectionPatch | null>(null)
  const [patchLoading, setPatchLoading] = useState(false)
  const [patchError, setPatchError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [unsyncedChapters, setUnsyncedChapters] = useState<
    NonNullable<ContentBrief['unsynced_chapters']>
  >([])
  const aiRequestRef = useRef<{ id: string; controller: AbortController } | null>(
    null,
  )
  const patchVersion = useRef(0)
  const checkControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      const ai = aiRequestRef.current
      ai?.controller.abort()
      cancelAiRequest(ai?.id)
      aiRequestRef.current = null
      checkControllerRef.current?.abort()
      checkControllerRef.current = null
    }
  }, [])

  const hasContent = Boolean(node.content?.trim())

  const direction = [...selectedAiDirections, customText.trim()]
    .filter(Boolean)
    .join('\n')
  const currentCheck = direction && checked?.direction === direction ? checked : null
  const checking = Boolean(direction && !currentCheck)
  const contractConflicts = currentCheck?.brief?.conflicts ?? []
  const ledgerConflicts = currentCheck?.brief?.ledger_conflicts ?? []
  const relaxedRuleIds =
    conflictChoice === 'relax'
      ? contractConflicts.map((item) => item.rule_id)
      : []
  const appliedPatch: LedgerPatch | null =
    ledgerConflicts.length > 0 && patchResult?.status === 'ok' ? (patchResult.patch ?? null) : null

  // 打开方向页时先查一次当前路径的未同步章节；只提示，不阻塞生成。
  useEffect(() => {
    let cancelled = false
    apiFetch<ContentBrief>(`/nodes/${node.id}/content:brief`, {
      method: 'POST',
      body: JSON.stringify({ use_ai: false, mode, direction: null }),
    })
      .then((result) => {
        if (!cancelled) {
          setUnsyncedChapters(result.unsynced_chapters ?? [])
        }
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [node.id, mode])

  useEffect(() => {
    if (!direction) return
    let cancelled = false
    // 只有本次方向检查成功后才能确认，包括等待防抖和重试的时间。
    const timer = window.setTimeout(() => {
      checkControllerRef.current?.abort()
      const controller = new AbortController()
      checkControllerRef.current = controller
      const timeout = window.setTimeout(() => {
        controller.abort()
        if (!cancelled) {
          setChecked({ direction, failure: '方向检查超时，请重试' })
        }
      }, 15000)
      fetchBrief({
        nodeId: node.id,
        mode,
        useAi: false,
        direction,
        signal: controller.signal,
      })
        .then((result) => {
          if (cancelled || controller.signal.aborted) {
            return
          }
          setChecked({ direction, brief: result })
          setUnsyncedChapters(result.unsynced_chapters ?? [])
          setConflictChoice(null)
        })
        .catch((caught) => {
          if (
            cancelled ||
            controller.signal.aborted ||
            (caught as Error)?.name === 'AbortError'
          ) {
            return
          }
          setChecked({ direction, failure: readableError(caught, '方向检查失败，请重试') })
        })
        .finally(() => {
          window.clearTimeout(timeout)
          if (checkControllerRef.current === controller) {
            checkControllerRef.current = null
          }
        })
    }, 350)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
      checkControllerRef.current?.abort()
      checkControllerRef.current = null
    }
  }, [direction, node.id, mode, fetchBrief, retry])

  async function handleAiDirections() {
    if (!hasContent || aiLoading) {
      return
    }
    const previous = aiRequestRef.current
    previous?.controller.abort()
    cancelAiRequest(previous?.id)
    const controller = new AbortController()
    const requestId = crypto.randomUUID()
    aiRequestRef.current = { id: requestId, controller }
    setError(null)
    setAiLoading(true)
    try {
      const result = await fetchBrief({
        nodeId: node.id,
        mode,
        useAi: true,
        requestId,
        signal: controller.signal,
      })
      if (controller.signal.aborted) {
        return
      }
      setAiDirections(result.directions)
      resetCheck()
      setSelectedAiDirections([])
    } catch (caught) {
      if (
        controller.signal.aborted ||
        (caught as Error)?.name === 'AbortError'
      ) {
        return
      }
      setError(readableError(caught, 'AI 方向生成失败，请重试'))
    } finally {
      if (aiRequestRef.current?.controller === controller) {
        aiRequestRef.current = null
        setAiLoading(false)
      }
    }
  }

  function toggleAiDirection(text: string) {
    setSelectedAiDirections((current) =>
      current.includes(text)
        ? current.filter((item) => item !== text)
        : [...current, text],
    )
    resetCheck()
  }

  function clearDirection() {
    setCustomText('')
    setSelectedAiDirections([])
    resetCheck()
  }

  function resetCheck() {
    patchVersion.current++
    setChecked(null)
    setRetry((value) => value + 1)
    setConflictChoice(null)
    setLedgerChoice(null)
    setReason('')
    setPatchResult(null)
    setPatchError(null)
  }

  function clearPatch() {
    patchVersion.current++
    setPatchResult(null)
    setPatchError(null)
  }

  async function handleGeneratePatch() {
    if (!reason.trim() || patchLoading) {
      return
    }
    setPatchError(null)
    setPatchLoading(true)
    const version = patchVersion.current
    try {
      const result = await directionPatch.mutateAsync({
        nodeId: node.id,
        direction,
        reason: reason.trim(),
      })
      if (version !== patchVersion.current) return
      setPatchResult(result)
      if (result.status === 'needs_fix') {
        setPatchError(result.reason ?? '补丁未生成，请补充更具体的理由。')
      }
    } catch (caught) {
      if (version !== patchVersion.current) return
      setPatchResult(null)
      setPatchError(
        readableError(
          caught,
          '无法自动生成补丁；可以改方向，或先去台账页修改。',
        ),
      )
    } finally {
      setPatchLoading(false)
    }
  }

  function handleConfirm() {
    if (checking || currentCheck?.failure || patchLoading) {
      return
    }
    if (contractConflicts.length > 0 && !conflictChoice) {
      return
    }
    if (ledgerConflicts.length > 0 && !appliedPatch) {
      return
    }
    onConfirm({
      direction,
      relaxedRuleIds,
      ledgerPatch: appliedPatch,
      patchHash: appliedPatch ? (patchResult?.patch_hash ?? null) : null,
    })
  }

  const directActionLabel = mode === 'polish' ? '直接润色' : '直接起草'
  const skipActionLabel =
    mode === 'polish' ? '跳过方向直接润色' : '跳过方向直接起草'
  const confirmDisabled =
    isGenerating ||
    checking || Boolean(currentCheck?.failure) ||
    patchLoading ||
    (contractConflicts.length > 0 && !conflictChoice) ||
    (ledgerConflicts.length > 0 && !appliedPatch)

  return (
    <div className="space-y-5">
      {unsyncedChapters.length > 0 ? (
        <div className="rounded-md border border-warning/35 bg-warning-soft p-3 text-xs text-warning-foreground">
          <p className="font-medium">
            第{' '}
            {unsyncedChapters
              .map((item) =>
                item.chapter_index ? String(item.chapter_index) : '?',
              )
              .join('、')}{' '}
            章台账未同步，可能使用旧事实。
          </p>
          <ul className="mt-1 space-y-0.5 pl-4">
            {unsyncedChapters.map((item) => (
              <li key={item.node_id} className="list-disc">
                「{item.node_title}」：
                {UNSYNCED_LABELS[item.status] ?? item.status}，尝试{' '}
                {item.attempts} 次
                {item.last_error_message ? `（${item.last_error_message}）` : ''}
              </li>
            ))}
          </ul>
          <Button asChild size="sm" variant="outline" className="mt-2">
            <Link to={`/projects/${node.project_id}/ledger`} target="_blank">
              去台账页同步
            </Link>
          </Button>
        </div>
      ) : null}

      <section className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <Label>AI 建议</Label>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!hasContent || aiLoading}
            title={hasContent ? undefined : '本章还没有正文，先写一段再让 AI 读'}
            onClick={() => void handleAiDirections()}
          >
            {aiLoading ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            {aiLoading
              ? '正在思考'
              : mode === 'polish'
                ? '帮我想润色方向'
                : '帮我想重写策略'}
          </Button>
        </div>
        {aiDirections.length ? (
          <div className="space-y-2">
            {aiDirections.map((item) => {
              const selected = selectedAiDirections.includes(item.text)
              return (
                <button
                  key={item.text}
                  type="button"
                  aria-pressed={selected}
                  title={item.reason ?? undefined}
                  onClick={() => toggleAiDirection(item.text)}
                  className={cn(
                    'flex w-full items-start gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors',
                    selected
                      ? 'border-primary bg-primary/10'
                      : 'hover:bg-accent hover:text-accent-foreground',
                  )}
                >
                  <span
                    aria-hidden="true"
                    className={cn(
                      'mt-0.5 flex size-4 shrink-0 items-center justify-center rounded border',
                      selected
                        ? 'border-primary bg-primary text-primary-foreground'
                        : 'border-muted-foreground/40',
                    )}
                  >
                    {selected ? <Check className="size-3" /> : null}
                  </span>
                  <span className="whitespace-normal break-words">{item.text}</span>
                </button>
              )
            })}
          </div>
        ) : null}
      </section>

      <div className="space-y-2">
        <Label htmlFor="content-direction">自己写方向（可选）</Label>
        <Textarea
          id="content-direction"
          rows={3}
          maxHeight="40vh"
          maxLength={500}
          value={customText}
          onChange={(event) => {
            setCustomText(event.target.value)
            resetCheck()
          }}
          placeholder={
            mode === 'polish'
              ? '例如：把洗漱过程压成一句，结尾停在出门动作。'
              : '例如：从敲门声切入，写到门开之前收住。'
          }
        />
      </div>

      {currentCheck?.failure ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-destructive">
          {currentCheck.failure}
          <Button size="sm" variant="outline" type="button" onClick={resetCheck}>重新检查方向</Button>
        </div>
      ) : null}
      {checking ? (
        <p className="text-xs text-muted-foreground">
          正在检查方向与合同/台账是否冲突…
        </p>
      ) : null}

      {contractConflicts.length ? (
        <div className="rounded-md border border-warning/35 bg-warning-soft p-3 text-sm">
          <p className="font-medium text-warning-foreground">这个方向和文风合同冲突：</p>
          <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-warning-foreground/90">
            {contractConflicts.map((item) => (
              <li key={item.rule_id}>
                {item.rule_id} {item.label}：{item.reason}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-warning-foreground/90">你打算：</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button
              type="button"
              size="sm"
              variant={conflictChoice === 'contract' ? 'default' : 'outline'}
              onClick={() => setConflictChoice('contract')}
            >
              按合同执行
            </Button>
            <Button
              type="button"
              size="sm"
              variant={conflictChoice === 'relax' ? 'default' : 'outline'}
              onClick={() => setConflictChoice('relax')}
            >
              本次放宽这 {contractConflicts.length} 条
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={clearDirection}>
              改方向
            </Button>
          </div>
          {conflictChoice === 'contract' ? (
            <p className="mt-2 text-xs text-warning-foreground/90">
              方向中与合同冲突的部分会被忽略；生成时仍按合同执行。
            </p>
          ) : null}
          {conflictChoice === 'relax' ? (
            <p className="mt-2 text-xs text-warning-foreground/90">
              本次只放宽：
              {contractConflicts.map((item) => item.label).join('、')}
              ；其他规则仍然生效。
            </p>
          ) : null}
        </div>
      ) : null}

      {ledgerConflicts.length ? (
        <div className="rounded-md border border-destructive/35 bg-destructive/5 p-3 text-sm">
          <p className="font-medium text-destructive">这个方向和叙事台账冲突：</p>
          <ul className="mt-1 space-y-2 text-xs text-destructive">
            {ledgerConflicts.map((item) => (
              <li key={`${item.rule_id}-${item.start}-${item.entity}`}>
                <p className="font-medium">
                  {item.label}
                  {item.entity ? `（${item.entity}）` : ''}
                </p>
                <p className="mt-0.5">方向原文：「{item.excerpt}」</p>
                <p>台账：{item.ledger_entry}</p>
                <p className="text-destructive">{item.suggestion}</p>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-destructive/90">
            继续必须补充理由；补丁只对本次生成生效，确认保存前不写库。
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button type="button" size="sm" variant="outline" onClick={clearDirection}>
              改方向
            </Button>
            <Button
              type="button"
              size="sm"
              variant={ledgerChoice === 'continue' ? 'default' : 'outline'}
              onClick={() => setLedgerChoice('continue')}
            >
              继续并说明理由
            </Button>
            <Button asChild size="sm" variant="outline">
              <Link to={`/projects/${node.project_id}/ledger`}>去台账页修改</Link>
            </Button>
          </div>

          {ledgerChoice === 'continue' ? (
            <div className="mt-3 space-y-2">
              <Label htmlFor="ledger-patch-reason">
                理由（必填，最多 {REASON_MAX_LENGTH} 字）
              </Label>
              <Textarea
                id="ledger-patch-reason"
                rows={2}
                maxHeight="30vh"
                maxLength={REASON_MAX_LENGTH}
                value={reason}
                onChange={(event) => {
                  setReason(event.target.value)
                  patchVersion.current++
                  setPatchResult(null)
                  setPatchError(null)
                }}
                placeholder="例如：老周是假死伏笔，这次只写成他出现，不解释原因。"
              />
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs text-destructive">
                  {reason.trim().length}/{REASON_MAX_LENGTH}
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={!reason.trim() || patchLoading}
                  onClick={() => void handleGeneratePatch()}
                >
                  {patchLoading ? (
                    <Loader2 className="animate-spin" aria-hidden="true" />
                  ) : null}
                  {patchLoading ? '正在生成补丁…' : '生成补丁'}
                </Button>
              </div>
              {patchError ? (
                <p className="text-xs text-destructive">{patchError}</p>
              ) : null}
              {patchResult?.status === 'ok' && patchResult.patch ? (
                <div className="rounded-md border border-destructive/20 bg-card/70 p-3 text-xs text-destructive">
                  <p className="text-sm font-medium">补丁预览（只对本次生效）</p>
                  {patchResult.diff?.summary || patchResult.patch.summary ? (
                    <p className="mt-1">
                      {patchResult.diff?.summary ?? patchResult.patch.summary}
                    </p>
                  ) : null}
                  <div className="mt-2 space-y-2">
                    {patchResult.diff?.added_events?.length ? (
                      <PatchList
                        title="新增事件"
                        items={patchResult.diff.added_events}
                      />
                    ) : null}
                    {patchResult.diff?.added_facts?.length ? (
                      <PatchList
                        title="新增事实"
                        items={patchResult.diff.added_facts}
                      />
                    ) : null}
                    {patchResult.diff?.superseded_facts?.length ? (
                      <PatchList
                        title="覆盖事实"
                        items={patchResult.diff.superseded_facts}
                      />
                    ) : null}
                    {patchResult.diff?.known_by_updates?.length ? (
                      <PatchList
                        title="知情更新"
                        items={patchResult.diff.known_by_updates}
                      />
                    ) : null}
                    {patchResult.diff?.allowed_conflicts?.length ? (
                      <PatchList
                        title="本次放行冲突"
                        items={patchResult.diff.allowed_conflicts}
                      />
                    ) : null}
                    <PatchList
                      title="写作约束"
                      items={[
                        patchResult.diff?.prompt_note ||
                          patchResult.patch.prompt_note ||
                          '（无额外约束）',
                      ]}
                    />
                  </div>
                  <div className="mt-3 flex flex-wrap justify-end gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={isGenerating}
                      onClick={clearPatch}
                    >
                      取消补丁
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      disabled={confirmDisabled}
                      onClick={handleConfirm}
                    >
                      {isGenerating ? (
                        <Loader2 className="animate-spin" aria-hidden="true" />
                      ) : null}
                      应用并生成
                    </Button>
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {error ? <p className="text-sm text-destructive">{error}</p> : null}
      {externalError ? (
        <p className="text-sm text-destructive">{externalError}</p>
      ) : null}

      <div className="flex flex-wrap items-center justify-end gap-2">
        {direction ? (
          <Button
            type="button"
            variant="outline"
            disabled={isGenerating}
            onClick={() =>
              onConfirm({
                direction: '',
                relaxedRuleIds: [],
                ledgerPatch: null,
                patchHash: null,
              })
            }
          >
            {skipActionLabel}
          </Button>
        ) : null}
        <Button
          type="button"
          disabled={confirmDisabled}
          onClick={handleConfirm}
        >
          {isGenerating ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : null}
          {direction ? confirmLabel : directActionLabel}
        </Button>
      </div>
    </div>
  )
}

function PatchList({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <p className="font-medium">{title}</p>
      <ul className="mt-0.5 list-disc space-y-0.5 pl-4">
        {items.map((item) => (
          <li key={`${title}-${item}`}>{item}</li>
        ))}
      </ul>
    </div>
  )
}