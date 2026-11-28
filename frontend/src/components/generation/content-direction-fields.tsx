import { useEffect, useState } from 'react'
import { Check, Loader2, Sparkles } from 'lucide-react'

import { useContentBrief } from '@/api/tree'
import type { ContentBrief, StoryNode } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'
import { cn } from '@/lib/utils'

interface ContentDirectionFieldsProps {
  node: StoryNode
  mode: 'generate' | 'polish'
  onConfirm: (payload: { direction: string; relaxedRuleIds: string[] }) => void
  isGenerating: boolean
  confirmLabel?: string
  error?: string | null
}

/**
 * 生成前的「写作方向」：自定义方向 + 按需触发的 AI 建议 + 合同冲突裁决。
 * 静态常用方向已下线；AI 建议由用户点击触发；挂载时不预加载 content:brief。
 */
export function ContentDirectionFields({
  node,
  mode,
  onConfirm,
  isGenerating,
  confirmLabel = '按这个方向生成',
  error: externalError,
}: ContentDirectionFieldsProps) {
  const brief = useContentBrief()
  const [customText, setCustomText] = useState('')
  const [aiDirections, setAiDirections] = useState<ContentBrief['directions']>([])
  const [selectedAiDirections, setSelectedAiDirections] = useState<string[]>([])
  const [aiLoading, setAiLoading] = useState(false)
  const [conflicts, setConflicts] = useState<ContentBrief['conflicts']>([])
  const [conflictChoice, setConflictChoice] = useState<'contract' | 'relax' | null>(
    null,
  )
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const hasContent = Boolean(node.content?.trim())

  const direction = [...selectedAiDirections, customText.trim()]
    .filter(Boolean)
    .join('\n')
  const relaxedRuleIds =
    conflictChoice === 'relax' ? conflicts.map((item) => item.rule_id) : []

  useEffect(() => {
    if (!direction) {
      setConflicts([])
      setConflictChoice(null)
      setChecking(false)
      return
    }
    let cancelled = false
    // 方向一变就先锁住确认，避免 350ms 防抖窗口里跳过冲突裁决。
    setChecking(true)
    setConflicts([])
    const timer = window.setTimeout(() => {
      brief
        .mutateAsync({ nodeId: node.id, mode, useAi: false, direction })
        .then((result) => {
          if (cancelled) {
            return
          }
          setConflicts(result.conflicts)
          setConflictChoice(null)
        })
        .catch(() => {
          // 旧服务没有 content:brief 时仍允许按自定义方向生成。
          if (!cancelled) {
            setConflicts([])
          }
        })
        .finally(() => {
          if (!cancelled) {
            setChecking(false)
          }
        })
    }, 350)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [direction, node.id, mode])

  async function handleAiDirections() {
    if (!hasContent || aiLoading) {
      return
    }
    setError(null)
    setAiLoading(true)
    try {
      const result = await brief.mutateAsync({
        nodeId: node.id,
        mode,
        useAi: true,
      })
      setAiDirections(result.directions)
      setSelectedAiDirections([])
    } catch (caught) {
      setError(readableError(caught, 'AI 方向生成失败，请重试'))
    } finally {
      setAiLoading(false)
    }
  }

  function toggleAiDirection(text: string) {
    setSelectedAiDirections((current) =>
      current.includes(text)
        ? current.filter((item) => item !== text)
        : [...current, text],
    )
    setConflictChoice(null)
  }

  function clearDirection() {
    setCustomText('')
    setSelectedAiDirections([])
    setConflicts([])
    setConflictChoice(null)
  }

  function handleConfirm() {
    if (checking) {
      return
    }
    onConfirm({ direction, relaxedRuleIds })
  }

  const directActionLabel = mode === 'polish' ? '直接润色' : '直接起草'
  const skipActionLabel =
    mode === 'polish' ? '跳过方向直接润色' : '跳过方向直接起草'

  return (
    <div className="space-y-5">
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
              ? '正在读正文…'
              : mode === 'polish'
                ? '按当前正文帮我想'
                : '帮我想这次怎么写'}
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
          onChange={(event) => setCustomText(event.target.value)}
          placeholder={
            mode === 'polish'
              ? '例如：把洗漱过程压成一句，结尾停在出门动作。'
              : '例如：从敲门声切入，写到门开之前收住。'
          }
        />
      </div>

      {checking ? (
        <p className="text-xs text-muted-foreground">正在检查方向与合同是否冲突…</p>
      ) : null}

      {conflicts.length ? (
        <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm">
          <p className="font-medium text-amber-900">这个方向和文风合同冲突：</p>
          <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-amber-800">
            {conflicts.map((item) => (
              <li key={item.rule_id}>
                {item.rule_id} {item.label}：{item.reason}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-amber-800">你打算：</p>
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
              本次放宽这 {conflicts.length} 条
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={clearDirection}>
              改方向
            </Button>
          </div>
          {conflictChoice === 'contract' ? (
            <p className="mt-2 text-xs text-amber-800">
              方向中与合同冲突的部分会被忽略；生成时仍按合同执行。
            </p>
          ) : null}
          {conflictChoice === 'relax' ? (
            <p className="mt-2 text-xs text-amber-800">
              本次只放宽：{conflicts.map((item) => item.label).join('、')}；其他规则仍然生效。
            </p>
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
            onClick={() => onConfirm({ direction: '', relaxedRuleIds: [] })}
          >
            {skipActionLabel}
          </Button>
        ) : null}
        <Button
          type="button"
          disabled={
            isGenerating || checking || (conflicts.length > 0 && !conflictChoice)
          }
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