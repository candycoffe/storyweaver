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

/** 把体检问题拼成给下一次生成用的附加指令。 */
export function auditRewriteInstruction(audit: TextAudit): string {
  const lines = audit.issues
    .slice(0, 8)
    .map(
      (issue, index) =>
        `${index + 1}. ${issue.label}：「${issue.excerpt}」——${issue.suggestion}`,
    )
  return `请按下面 ${lines.length} 条体检问题重写；保持情节、人物、信息与视角不变，只改语言：\n${lines.join('\n')}`
}