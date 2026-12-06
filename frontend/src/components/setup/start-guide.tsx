import { Lightbulb, X } from 'lucide-react'
import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { shouldShowGuidance, workTypeMeta } from '@/lib/work-type'

export interface StartGuideProps {
  /** 项目的作品类型与创作经验（空串 = 未表态）。 */
  workType: string
  guidance: string
  /** 是否已经有正文；有正文就不该再教「先写什么」。 */
  hasContent: boolean
}

/**
 * 3.1 起步入口的「首次进入下一步提示」。
 *
 * 只在**明确选了「带我走一遍」**时显示（`guidance === 'guided'`），
 * 未表态和「直接开始」都不显示——方案要求熟练作者能跳过向导，
 * 而「未表态」不能被当成「要引导」。
 *
 * 有正文之后自动不再显示：那时作者已经在写了，再教「先想清核心人物」
 * 是在打断他。
 *
 * 关闭后本会话不再出现（不落库）：它是提示，不是需要记住的偏好。
 */
export function StartGuide({ workType, guidance, hasContent }: StartGuideProps) {
  const [dismissed, setDismissed] = useState(false)
  const meta = workTypeMeta(workType)

  if (dismissed || hasContent || !shouldShowGuidance(guidance) || !meta) {
    return null
  }

  return (
    <div
      // 给回归脚本一个稳定落点：文案会改，`data-slot` 不会。
      data-slot="start-guide"
      className="rounded-xl border border-primary/25 bg-primary/5 px-4 py-3.5"
    >
      <div className="flex items-start gap-2.5">
        <Lightbulb aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-medium">
              这是一篇{meta.label}，先想清这三件事
            </p>
            <Badge variant="outline" className="font-normal">
              随时可跳过
            </Badge>
          </div>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            {meta.checklist.map((item, index) => (
              <li key={item} className="flex items-center gap-1.5">
                <span className="tabular-nums text-muted-foreground/60">
                  {index + 1}
                </span>
                {item}
              </li>
            ))}
          </ul>
          <p className="text-xs leading-relaxed text-muted-foreground">{meta.nextStep}</p>
        </div>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="-mt-1 -mr-1 h-7 shrink-0 px-2 text-muted-foreground"
          aria-label="关闭提示"
          onClick={() => setDismissed(true)}
        >
          <X aria-hidden="true" />
        </Button>
      </div>
    </div>
  )
}