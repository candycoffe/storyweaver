import { useMemo, useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'

import type { ContextBlock } from '@/api/types'
import { Badge } from '@/components/ui/badge'
// 文案单独放常量模块：组件文件只导出组件，热更新才不会整页刷新。
import { REASON_LABELS } from '@/lib/context-reasons'
import { cn } from '@/lib/utils'

const KIND_LABELS: Record<string, string> = {
  canon: '设定',
  ledger: '台账',
  outline: '大纲',
  target: '当前节点',
  style: '文风',
  intent: '意图',
  chapter_text: '前文',
  settings: '设置',
  overlay: '临时补丁',
  summary: '前情摘要',
  handoff: '上一轮交接',
}

const PRIORITY_HINT: Record<number, string> = {
  0: '高优先',
  1: '最后丢弃',
  2: '可删',
  3: '最后丢弃',
}

function reasonLabel(reason: string | undefined): string {
  if (!reason) return '已注入'
  return REASON_LABELS[reason] ?? reason
}

function kindLabel(kind: string | undefined): string {
  if (!kind) return '其他'
  return KIND_LABELS[kind] ?? kind
}

/** 把来源引用压成一行可读文本；未知类型退化为 JSON 片段，不静默丢弃。 */
function describeRef(ref: Record<string, unknown>): string {
  const type = String(ref.type ?? 'ref')
  if (type === 'input_budget') {
    const strategy = ref.candidate_fallback ? '新版选材异常，已回退旧版'
      : ref.strategy === 'candidate' ? '新版按需检索'
      : ref.strategy === 'shadow' ? '旧版选材（影子对照）' : '旧版选材'
    return [strategy, `本轮输入 ${ref.input_chars} 字符`,
      // The enhanced selector reports only the externally safe final coverage state.
      // Do not infer a hidden item's name/count from internal candidate diagnostics.
      ref.history_coverage === 'partial' ? '起草时部分历史依据未核实' :
        ref.history_coverage === undefined && ref.missing_count ? `${ref.missing_count} 处线索待核实` : '',
      ref.checks_fallback ? '本轮增强选材不可用，沿用原选材结果' : '',
      ref.skipped_list_incomplete ? '来源清单已截短' : '',
      ref.retry_with_note ? '截断后重试' : ''].filter(Boolean).join(' · ')
  }
  if (type === 'node' || type === 'summary') {
    const title = ref.title ? `「${String(ref.title)}」` : ''
    const historical = ref.historical ? '（历史版本）' : ''
    const hasRange =
      Number.isInteger(ref.start) &&
      Number.isInteger(ref.end) &&
      Number(ref.start) >= 0 &&
      Number(ref.end) > Number(ref.start)
    const isSummary = type === 'summary' || Boolean(ref.summary)
    const range = hasRange
      ? ` · ${isSummary ? '摘要' : '正文'}第 ${Number(ref.start) + 1}–${Number(ref.end)} 字（按 Unicode 字符）`
      : ''
    const summary = isSummary ? ' · 摘要（用于导航，不等于原文证据）' : ''
    const hash = typeof ref.content_hash === 'string' ? ` · 校验 ${ref.content_hash.slice(0, 12)}…` : ''
    const revision = ref.revision ? ` · 版本 ${String(ref.revision)}` : ''
    const effect = ref.role ?? ref.effect
    const purpose = effect ? ` · 作用：${String(effect)}` : ''
    const reason = typeof ref.reason === 'string' ? ` · 作用：${reasonLabel(ref.reason)}` : ''
    const unverified = ref.verified === false ? ' · 未核实（不可作为已确认事实）' : ''
    return `节点${title}${historical}${range}${summary}${hash}${revision}${purpose}${reason}${unverified}`
  }
  if (type === 'node_revision') {
    return '正文历史版本'
  }
  if (type === 'narrative_fact') {
    const name = ref.subject ? `事实：${String(ref.subject)}` : '叙事事实'
    const source = ref.id ? ` · 来源编号 ${String(ref.id)}` : ''
    return name + source
  }
  if (type === 'character_relation') return '人物关系'
  if (type === 'narrative_event') {
    return ref.kind ? `事件：${String(ref.kind)}` : '叙事事件'
  }
  if (type === 'outline_item') return '大纲条目'
  if (type === 'project') return `项目字段：${String(ref.field ?? '')}`
  if (type === 'ledger_patch') return '生成期补丁'
  if (type === 'setting_item') return ref.name ? `设定卡：${String(ref.name)}` : '设定卡'
  return type
}

function blockTone(block: ContextBlock): 'included' | 'author' | 'budget' | 'empty' {
  if (block.reason === 'excluded_by_author') return 'author'
  if (block.dropped) return 'budget'
  if (block.reason === 'empty_source') return 'empty'
  return 'included'
}

const TONE_BADGE = {
  included: 'secondary',
  author: 'warning',
  budget: 'outline',
  empty: 'outline',
} as const

interface ContextManifestListProps {
  blocks: ContextBlock[]
  /** 是否默认展开来源引用；快照页展开，预览弹窗收起。 */
  defaultShowRefs?: boolean
  className?: string
  /** F1：作者排除/恢复某块；不传则不显示操作（快照页只读）。 */
  onExclude?: (block: ContextBlock) => void
  onRestore?: (blockId: string) => void
  excludedIds?: string[]
}

// P0 任务块由后端强制注入（策略管「读什么材料」，不管「写什么」），
// 给它们显示「排除」只会让人以为点了有用。
const UNFILTERABLE_BLOCKS = new Set(['current_node', 'intent', 'author_constraints'])

/**
 * 统一的上下文清单渲染：正文预览与 Agent 快照共用。
 *
 * 之前预览弹窗只显示「P0/块名/字数」，看不出某块为什么没进、来自哪一条
 * 记录。这里把 reason、来源、token 估算一起展示，并且区分「作者排除」
 * 与「预算不足」——两者的处置建议完全不同。
 */
export function ContextManifestList({
  blocks,
  defaultShowRefs = false,
  className,
  onExclude,
  onRestore,
  excludedIds = [],
}: ContextManifestListProps) {
  const [showRefs, setShowRefs] = useState(defaultShowRefs)
  const [expanded, setExpanded] = useState<string | null>(null)

  const stats = useMemo(() => {
    const included = blocks.filter((block) => !block.dropped)
    return {
      total: blocks.length,
      included: included.length,
      dropped: blocks.length - included.length,
      tokens: included.reduce(
        (sum, block) => sum + (block.estimated_tokens ?? 0),
        0,
      ),
      chars: included.reduce((sum, block) => sum + (block.chars ?? 0), 0),
    }
  }, [blocks])

  if (blocks.length === 0) {
    return (
      <p className={cn('text-xs text-muted-foreground', className)}>
        本次没有记录到上下文块。
      </p>
    )
  }

  return (
    <div className={cn('space-y-2', className)}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>
          共 {stats.total} 块 · 注入 {stats.included}
          {stats.dropped > 0 ? ` · 未注入 ${stats.dropped}` : ''}
        </span>
        <span>
          约 {stats.tokens.toLocaleString('zh-CN')} tokens /{' '}
          {stats.chars.toLocaleString('zh-CN')} 字
        </span>
        <label className="ml-auto flex cursor-pointer items-center gap-1.5">
          <input
            type="checkbox"
            className="size-3.5 accent-current"
            checked={showRefs}
            onChange={(event) => setShowRefs(event.target.checked)}
          />
          显示来源
        </label>
      </div>

      <ul className="space-y-1">
        {blocks.map((block) => {
          const tone = blockTone(block)
          // 已勾选但还没重新生成：标「下次生效」；重新生成后由后端 reason 接管。
          const pendingExclude = excludedIds.includes(block.id) && !block.dropped
          const isOpen = expanded === block.id
          const hasDetail =
            Boolean(block.source_refs?.length) ||
            Boolean(block.excerpt) ||
            block.reason !== 'included'
          return (
            <li
              key={block.id}
              data-context-block={block.id}
              className={cn(
                'rounded-md border px-2.5 py-2 text-xs',
                tone === 'author' && 'border-warning/35 bg-warning-soft/40',
                tone === 'budget' && 'border-dashed bg-muted/30 text-muted-foreground',
                tone === 'empty' && 'border-dashed bg-muted/20 text-muted-foreground',
                tone === 'included' && 'bg-card',
              )}
            >
              <div className="flex flex-wrap items-center gap-2">
                {hasDetail ? (
                  <button
                    type="button"
                    aria-label={isOpen ? '收起详情' : '展开详情'}
                    className="text-muted-foreground hover:text-foreground"
                    onClick={() => setExpanded(isOpen ? null : block.id)}
                  >
                    {isOpen ? (
                      <ChevronDown aria-hidden="true" className="size-3.5" />
                    ) : (
                      <ChevronRight aria-hidden="true" className="size-3.5" />
                    )}
                  </button>
                ) : (
                  <span className="size-3.5" />
                )}
                <span className="font-mono text-[11px] text-muted-foreground">
                  P{block.priority}
                </span>
                <span
                  className={cn(
                    (block.dropped || pendingExclude) && 'line-through decoration-1',
                  )}
                >
                  {block.label}
                </span>
                <Badge variant="outline" className="font-normal">
                  {kindLabel(block.kind)}
                </Badge>
                <Badge variant={pendingExclude ? 'warning' : TONE_BADGE[tone]}>
                  {pendingExclude ? '已排除 · 下次生效' : reasonLabel(block.reason)}
                </Badge>
                {block.temporary ? (
                  <Badge variant="warning">临时</Badge>
                ) : null}
                <span className="ml-auto tabular-nums text-muted-foreground">
                  {block.dropped ? (
                    <span title={PRIORITY_HINT[block.priority] ?? ''}>
                      {block.chars > 0 ? `本应 ${block.chars} 字` : '空'}
                    </span>
                  ) : (
                    <>
                      {block.chars} 字 · 约 {block.estimated_tokens ?? 0} tk
                    </>
                  )}
                </span>
                {excludedIds.includes(block.id) ? (
                  <button
                    type="button"
                    className="rounded px-1.5 py-0.5 text-[11px] text-primary underline-offset-2 hover:underline"
                    onClick={() => onRestore?.(block.id)}
                  >
                    恢复
                  </button>
                ) : onExclude && !block.dropped && !UNFILTERABLE_BLOCKS.has(block.id) ? (
                  <button
                    type="button"
                    className="rounded px-1.5 py-0.5 text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
                    onClick={() => onExclude(block)}
                  >
                    排除
                  </button>
                ) : null}
              </div>

              {isOpen ? (
                <div className="mt-2 space-y-1.5 border-t pt-2 text-[11px] leading-relaxed text-muted-foreground">
                  <p>
                    来源：{block.source_type ?? block.source ?? '未知'}
                    {block.source_id ? ` #${block.source_id}` : ''}
                  </p>
                  {block.truncated ? (
                    <p className="text-warning-foreground">
                      该块因限制被截断，未注入完整内容。
                    </p>
                  ) : null}
                  {block.path_id ? (
                    <p className="font-mono">分支：{block.path_id}</p>
                  ) : null}
                  {block.content_hash ? (
                    <p className="font-mono">
                      内容 hash：{block.content_hash.slice(0, 12)}…
                    </p>
                  ) : null}
                  {showRefs && block.source_refs?.length ? (
                    <ul className="space-y-0.5">
                      {block.source_refs.map((ref, index) => (
                        <li key={`${block.id}-ref-${index}`}>
                          · {describeRef(ref as Record<string, unknown>)}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {block.excerpt ? (
                    <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded border bg-muted/40 p-2 font-sans">
                      {block.excerpt}
                    </pre>
                  ) : null}
                </div>
              ) : null}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
