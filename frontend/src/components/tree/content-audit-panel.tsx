import { useState } from 'react'
import { AlertTriangle, CheckCircle2, Info, Sparkles } from 'lucide-react'

import type { TextAudit } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'

interface ContentAuditPanelProps {
  audit: TextAudit | null | undefined
  onRewrite?: () => void
  isRewriting?: boolean
  compact?: boolean
}

const SEVERITY_LABELS = {
  error: '硬问题',
  warning: '建议',
  info: '提示',
} as const

/** 生成后体检：只展示可定位的问题，不给“AI 味总分”。 */
export function ContentAuditPanel({
  audit,
  onRewrite,
  isRewriting = false,
  compact = false,
}: ContentAuditPanelProps) {
  const [open, setOpen] = useState(false)

  if (!audit) {
    return null
  }

  const issues = audit.issues ?? []
  if (issues.length === 0) {
    if (compact) {
      return null
    }
    return (
      <p className="flex items-center gap-1 text-xs text-success-foreground">
        <CheckCircle2 className="size-3.5" aria-hidden="true" />
        体检：未发现明显问题
      </p>
    )
  }

  const errorCount = issues.filter((issue) => issue.severity === 'error').length
  const warningCount = issues.filter(
    (issue) => issue.severity === 'warning',
  ).length

  return (
    <div className="rounded-md border bg-muted/20 p-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">体检</span>
        <Badge variant={errorCount > 0 ? 'destructive' : 'secondary'}>
          {issues.length} 处
        </Badge>
        {errorCount > 0 ? (
          <span className="text-destructive">{errorCount} 个硬问题</span>
        ) : null}
        {warningCount > 0 ? (
          <span className="text-warning-foreground">{warningCount} 个建议</span>
        ) : null}
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="ml-auto"
          onClick={() => setOpen((current) => !current)}
        >
          {open ? '收起' : '详情'}
        </Button>
        {onRewrite ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={isRewriting}
            onClick={onRewrite}
          >
            <Sparkles aria-hidden="true" />
            按体检重写
          </Button>
        ) : null}
      </div>

      {open ? (
        <ul className="mt-3 space-y-2">
          {issues.map((issue, index) => (
            <li
              key={`${issue.rule_id}-${issue.start}-${index}`}
              className="rounded border bg-card px-2 py-1.5"
            >
              <div className="flex flex-wrap items-center gap-2">
                {issue.severity === 'error' ? (
                  <AlertTriangle
                    className="size-3.5 text-destructive"
                    aria-hidden="true"
                  />
                ) : issue.severity === 'warning' ? (
                  <AlertTriangle
                    className="size-3.5 text-warning-foreground"
                    aria-hidden="true"
                  />
                ) : (
                  <Info
                    className="size-3.5 text-muted-foreground"
                    aria-hidden="true"
                  />
                )}
                <span className="font-medium">{issue.label}</span>
                <span className="text-muted-foreground">
                  {SEVERITY_LABELS[issue.severity]}
                </span>
              </div>
              <p className="mt-1 text-muted-foreground">“{issue.excerpt}”</p>
              <p className="mt-0.5">{issue.suggestion}</p>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

// The instruction field is also parsed for explicit author permissions and required
// historical sources. Never promote an excerpt, a label or generated advice into it.
const REWRITE_ACTIONS = new Map<string, string>([
  ['ai.meta_discourse', '删去正文中的元话语，直接进入叙述。'],
  ['ai.binary_contrast', '减少机械的二元对照句式。'],
  ['ai.fatigue_word', '减少频繁使用的套话，改成具体动作或感官细节。'],
  ['ai.first_person_leak', '保持既定叙述人称，区分对白与叙述。'],
  ['ai.simile_density', '减少连续比喻，保留必要的具体描写。'],
  ['ai.punctuation_density', '用自然的断句替代密集的特殊标点。'],
  ['ai.exclamation_density', '减少不必要的感叹号。'],
  ['ai.flat_rhythm', '调整句长与节奏。'],
  ['ai.repeated_phrase', '减少不必要的重复措辞。'],
  ['ai.paragraph_elevation', '减少解释性总结，让段落自然收束。'],
  ['ai.triple_parallel', '减少机械排比与列举。'],
  ['ai.uniform_paragraphs', '按叙事需要调整段落长度。'],
  ['ai.topic_sentence_openers', '减少模板化的段首概述。'],
  ['ai.isomorphic_sentences', '调整连续相似句式。'],
  ['ai.filler_adverbs', '减少泛化的修饰词。'],
])

/** Known categories select only fixed linguistic goals, not new narrative permissions. */
export function auditRewriteInstruction(audit: TextAudit): string {
  const goals = audit.issues.flatMap(issue => {
    const goal = REWRITE_ACTIONS.get(issue.rule_id)
    return goal ? [goal] : []
  })
  return ['本次只调整文字表达，保持既有情节、人物、信息与视角。', ...new Set(goals)].join('\n')
}