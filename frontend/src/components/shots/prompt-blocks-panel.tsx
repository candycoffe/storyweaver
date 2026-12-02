import { ChevronDown, ChevronRight, Loader2, Wand2 } from 'lucide-react'
import { useState } from 'react'

import type { Shot } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'

/** 8 块的展示顺序与中文名；与后端 prompt_assembler.BLOCK_ORDER 一致。 */
const BLOCKS: { id: string; label: string; hint: string; budget?: number }[] = [
  { id: 'aspect', label: '画幅', hint: '项目级画幅，所有镜头统一' },
  { id: 'style', label: '风格', hint: '画风卡的媒介/色调/质感', budget: 60 },
  { id: 'framing', label: '取景', hint: '景别、角度、焦段、构图、运镜', budget: 60 },
  {
    id: 'subject',
    label: '主体',
    hint: '锁定词在最前，然后是人物与画面主体',
    budget: 160,
  },
  { id: 'expression', label: '神态', hint: '只写可见表情，不写心理活动', budget: 60 },
  { id: 'environment', label: '环境', hint: '场景锁定词与场景描述', budget: 140 },
  { id: 'light', label: '光线', hint: '光线枚举 + 场景卡光线', budget: 60 },
  { id: 'exclusions', label: '排除', hint: '负向词并集，不占正向预算' },
]

interface PromptBlocksPanelProps {
  shot: Shot
  onRegenerate: (block: string) => void
  regeneratingBlock?: string | null
}

function BlockContent({ blockId, value }: { blockId: string; value: unknown }) {
  if (blockId === 'exclusions') {
    const tokens = Array.isArray(value) ? value.map(String) : []
    if (tokens.length === 0) {
      return <span className="text-xs text-muted-foreground">（尚未装配）</span>
    }
    return (
      <div className="flex flex-wrap gap-1">
        {tokens.map((token) => (
          <span
            key={token}
            className="rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground"
          >
            {token}
          </span>
        ))}
      </div>
    )
  }
  const text = typeof value === 'string' ? value : ''
  if (!text) {
    return <span className="text-xs text-muted-foreground">（空）</span>
  }
  return <p className="whitespace-pre-wrap text-sm leading-relaxed">{text}</p>
}

/** 8 块装配结果面板：逐块可见、可单块重生成。
 *
 * 为什么逐块展示而不是只给一段成品：出了问题要能定位到哪一块。
 * 主体串到环境里、光线压过神态这类错误，看成品根本分不出来。
 */
export function PromptBlocksPanel({
  shot,
  onRegenerate,
  regeneratingBlock,
}: PromptBlocksPanelProps) {
  const blocks = (shot.prompt_blocks ?? {}) as Record<string, unknown>
  const [expanded, setExpanded] = useState<Record<string, boolean>>({
    subject: true,
  })
  const hasBlocks = Object.keys(blocks).length > 0

  if (!hasBlocks) {
    return (
      <div className="space-y-2 rounded-md border border-dashed px-3 py-4">
        <p className="text-sm text-muted-foreground">
          还没装配提示词。装配是纯代码拼装，同一镜头每次结果逐字相同。
        </p>
        <Button
          size="sm"
          disabled={regeneratingBlock === 'all'}
          onClick={() => onRegenerate('')}
        >
          {regeneratingBlock === 'all' ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : (
            <Wand2 aria-hidden="true" />
          )}
          装配 8 块
        </Button>
      </div>
    )
  }

  const positive = shot.positive_prompt ?? ''

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Label>提示词 8 块</Label>
        <Badge variant="secondary">{positive.length} 字</Badge>
        {positive.length > 600 ? (
          <Badge variant="destructive">超 600，导出会被阻断</Badge>
        ) : positive.length > 500 ? (
          <Badge variant="outline">接近上限</Badge>
        ) : null}
        <Button
          size="sm"
          variant="outline"
          className="ml-auto"
          disabled={regeneratingBlock === 'all'}
          onClick={() => onRegenerate('')}
        >
          {regeneratingBlock === 'all' ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : (
            <Wand2 aria-hidden="true" />
          )}
          重新装配
        </Button>
      </div>

      <div className="divide-y rounded-md border">
        {BLOCKS.map((block, index) => {
          const isOpen = expanded[block.id] ?? false
          const raw = blocks[block.id]
          const text = block.id === 'exclusions' ? '' : String(raw ?? '')
          const length = Array.isArray(raw) ? raw.length : text.length
          const over = block.budget != null && length > block.budget
          const busy = regeneratingBlock === block.id

          return (
            <div key={block.id}>
              <div className="flex items-center gap-1.5 px-2 py-1.5">
                <button
                  type="button"
                  className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
                  onClick={() =>
                    setExpanded((current) => ({
                      ...current,
                      [block.id]: !isOpen,
                    }))
                  }
                >
                  {isOpen ? (
                    <ChevronDown className="size-3.5 shrink-0" aria-hidden="true" />
                  ) : (
                    <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />
                  )}
                  <span className="text-xs text-muted-foreground">
                    {index + 1}
                  </span>
                  <span className="text-sm font-medium">{block.label}</span>
                  <span
                    className={`text-xs ${over ? 'text-destructive' : 'text-muted-foreground'}`}
                  >
                    {block.id === 'exclusions' ? `${length} 项` : `${length} 字`}
                    {block.budget != null ? ` / ${block.budget}` : ''}
                  </span>
                  {over ? (
                    <Badge variant="destructive" className="text-[10px]">
                      超预算
                    </Badge>
                  ) : null}
                </button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-6 px-1.5 text-xs"
                  disabled={busy}
                  onClick={() => onRegenerate(block.id)}
                  title={`只重新生成「${block.label}」这一块`}
                >
                  {busy ? (
                    <Loader2 className="size-3 animate-spin" aria-hidden="true" />
                  ) : null}
                  重生成
                </Button>
              </div>
              {isOpen ? (
                <div className="space-y-1 bg-muted/20 px-3 py-2">
                  <p className="text-xs text-muted-foreground">{block.hint}</p>
                  <BlockContent blockId={block.id} value={raw} />
                </div>
              ) : null}
            </div>
          )
        })}
      </div>
    </div>
  )
}