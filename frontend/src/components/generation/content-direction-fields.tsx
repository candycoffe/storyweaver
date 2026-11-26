import { useEffect, useState } from 'react'
import { Loader2, Sparkles } from 'lucide-react'

import { ApiError } from '@/api/http'
import { useContentBrief } from '@/api/tree'
import type { ContentBrief, StoryNode } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { readableError } from '@/lib/errors'

/** 旧服务没有 content:brief 时的前端兜底；重启后会用后端按合同定制的方向。 */
const FALLBACK_DIRECTIONS: ContentBrief['directions'] = [
  {
    text: '节奏更紧：把过渡压成一句',
    reason: '让事件推进更快',
    source: 'static',
  },
  {
    text: '结尾停在动作或物件上',
    reason: '避免总结和升华',
    source: 'static',
  },
  {
    text: '心理只留一句，其余用动作',
    reason: '减少内心解释',
    source: 'static',
  },
  {
    text: '对白更少，用动作替代解释',
    reason: '让信息从行为里漏出来',
    source: 'static',
  },
  {
    text: '多留白：不解释人物动机',
    reason: '把判断留给读者',
    source: 'static',
  },
]

interface ContentDirectionFieldsProps {
  node: StoryNode
  mode: 'generate' | 'polish'
  onConfirm: (payload: { direction: string; relaxedRuleIds: string[] }) => void
  isGenerating: boolean
  confirmLabel?: string
  error?: string | null
}

/**
 * 生成前的「写作方向」：静态 5 条 + 按当前正文 AI 建议 + 合同冲突裁决。
 * 只负责选择方向与放宽规则，不直接调用正文生成。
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
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [serviceNotice, setServiceNotice] = useState<string | null>(null)
  const [staticDirections, setStaticDirections] = useState<
    ContentBrief['directions']
  >([])
  const [aiDirections, setAiDirections] = useState<ContentBrief['directions']>([])
  const [contractRules, setContractRules] = useState<
    ContentBrief['contract_rules']
  >([])
  const [hasContent, setHasContent] = useState(false)
  const [selectedText, setSelectedText] = useState('')
  const [customText, setCustomText] = useState('')
  const [conflicts, setConflicts] = useState<ContentBrief['conflicts']>([])
  const [conflictChoice, setConflictChoice] = useState<'contract' | 'relax' | null>(
    null,
  )
  const [checking, setChecking] = useState(false)
  const [aiLoading, setAiLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const direction = customText.trim() || selectedText
  const relaxedRuleIds =
    conflictChoice === 'relax' ? conflicts.map((item) => item.rule_id) : []

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setLoadError(null)
    setServiceNotice(null)
    brief
      .mutateAsync({ nodeId: node.id, mode, useAi: false })
      .then((result) => {
        if (cancelled) {
          return
        }
        setStaticDirections(result.directions)
        setContractRules(result.contract_rules)
        setHasContent(result.has_content)
      })
      .catch((caught) => {
        if (cancelled) {
          return
        }
        // 旧服务没有 content:brief，或用的是 SPA 的 GET 兜底；不让页面直接红掉。
        setStaticDirections(FALLBACK_DIRECTIONS)
        setContractRules([])
        setHasContent(Boolean(node.content?.trim()))
        if (
          caught instanceof ApiError &&
          (caught.status === 404 || caught.status === 405)
        ) {
          setServiceNotice(
            '方向服务未就绪：当前本地服务可能还是旧版本，请重启 start-local。你仍然可以直接选方向生成；冲突裁决要等重启后才生效。',
          )
        } else {
          setLoadError(readableError(caught, '加载写作方向失败'))
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [node.id, mode])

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
        .catch((caught) => {
          if (!cancelled) {
            setConflicts([])
            if (
              caught instanceof ApiError &&
              (caught.status === 404 || caught.status === 405)
            ) {
              setServiceNotice(
                '方向服务未就绪：当前本地服务可能还是旧版本，请重启 start-local。',
              )
            }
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
    } catch (caught) {
      setError(readableError(caught, 'AI 方向生成失败，先选上面的常用方向'))
    } finally {
      setAiLoading(false)
    }
  }

  function selectDirection(text: string) {
    setSelectedText(text)
    setCustomText('')
    setConflictChoice(null)
  }

  function clearDirection() {
    setSelectedText('')
    setCustomText('')
    setConflicts([])
    setConflictChoice(null)
  }

  function handleConfirm() {
    if (checking) {
      return
    }
    onConfirm({ direction: direction.trim(), relaxedRuleIds })
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" aria-hidden="true" />
        正在准备写作方向…
      </div>
    )
  }

  return (
    <div className="space-y-5">
      {serviceNotice ? (
        <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          {serviceNotice}
        </p>
      ) : null}
      {loadError ? <p className="text-sm text-destructive">{loadError}</p> : null}

      <section className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <Label>常用方向</Label>
          <span className="text-xs text-muted-foreground">选一个，或自己写</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {staticDirections.map((item) => (
            <Button
              key={item.text}
              type="button"
              size="sm"
              variant={selectedText === item.text ? 'default' : 'outline'}
              title={item.reason ?? undefined}
              onClick={() => selectDirection(item.text)}
            >
              {item.text}
            </Button>
          ))}
        </div>
        {staticDirections.length === 0 ? (
          <p className="text-xs text-muted-foreground">暂无常用方向，直接自己写一个。</p>
        ) : null}
      </section>

      <section className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Label>AI 建议</Label>
            {aiDirections.length ? <Badge variant="outline">按当前正文</Badge> : null}
          </div>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={!hasContent || aiLoading || Boolean(serviceNotice)}
            title={
              serviceNotice
                ? '方向服务未就绪，重启本地服务后再试'
                : hasContent
                  ? undefined
                  : '本章还没有正文，先写一段再让 AI 读'
            }
            onClick={() => void handleAiDirections()}
          >
            {aiLoading ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles aria-hidden="true" />
            )}
            {aiLoading ? '正在读正文…' : '按当前正文帮我想'}
          </Button>
        </div>
        {!hasContent ? (
          <p className="text-xs text-muted-foreground">
            本章还没有正文；可以直接选常用方向，或在下面自己写。
          </p>
        ) : null}
        {aiDirections.length ? (
          <div className="flex flex-wrap gap-2">
            {aiDirections.map((item) => (
              <Button
                key={item.text}
                type="button"
                size="sm"
                variant={selectedText === item.text ? 'default' : 'outline'}
                title={item.reason ?? undefined}
                onClick={() => selectDirection(item.text)}
              >
                {item.text}
              </Button>
            ))}
          </div>
        ) : null}
      </section>

      <div className="space-y-2">
        <Label htmlFor="content-direction">自己写方向（可选）</Label>
        <Textarea
          id="content-direction"
          rows={3}
          maxLength={500}
          value={customText}
          onChange={(event) => {
            setCustomText(event.target.value)
            if (event.target.value.trim()) {
              setSelectedText('')
            }
          }}
          placeholder="例如：把洗漱过程压成一句，结尾停在出门动作。"
        />
        <p className="text-right text-xs text-muted-foreground">
          {customText.length}/500
        </p>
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
        <span className="mr-auto text-xs text-muted-foreground">
          {serviceNotice
            ? '合同未加载（服务未就绪）'
            : `本次合同 ${contractRules.length} 条硬规则；方向只影响这一次。`}
        </span>
        {direction ? (
          <Button
            type="button"
            variant="outline"
            disabled={isGenerating}
            onClick={() => onConfirm({ direction: '', relaxedRuleIds: [] })}
          >
            跳过方向直接生成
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
          {direction ? confirmLabel : '直接生成'}
        </Button>
      </div>
    </div>
  )
}