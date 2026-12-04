import { AlertTriangle, CheckCircle2, Info } from 'lucide-react'

import type { QualityReport } from '@/api/types'
import { Badge } from '@/components/ui/badge'

interface SemanticAuditPanelProps {
  quality: QualityReport | null | undefined
}

/** 语义体检：6 类模型检查；FAIL 触发重写，2 轮后仍 FAIL 时随报告交付。 */
export function SemanticAuditPanel({ quality }: SemanticAuditPanelProps) {
  if (!quality || quality.semantic === 'skipped') {
    return null
  }

  if (quality.semantic === 'error') {
    return (
      <p className="flex items-center gap-1 text-xs text-muted-foreground">
        <Info className="size-3.5" aria-hidden="true" />
        语义体检调用失败，已跳过；不影响本次交付。
      </p>
    )
  }

  const findings = quality.semantic_findings ?? []
  if (findings.length === 0) {
    return (
      <p className="flex items-center gap-1 text-xs text-success-foreground">
        <CheckCircle2 className="size-3.5" aria-hidden="true" />
        语义体检：通过
      </p>
    )
  }

  const failCount = findings.filter((item) => item.severity === 'FAIL').length

  return (
    <div className="rounded-md border bg-muted/20 p-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">语义体检</span>
        <Badge variant={failCount > 0 ? 'destructive' : 'secondary'}>
          {findings.length} 处
        </Badge>
        {failCount > 0 ? (
          <span className="text-destructive">{failCount} 个 FAIL</span>
        ) : null}
        {quality.semantic === 'fail' ? (
          <span className="text-warning-foreground">
            重写 {quality.lint_rounds} 轮后仍 FAIL，按约定交付并附报告。
          </span>
        ) : null}
      </div>
      <ul className="mt-3 space-y-2">
        {findings.map((finding, index) => (
          <li
            key={`${finding.rule_id}-${index}`}
            className="rounded border bg-card px-2 py-1.5"
          >
            <div className="flex flex-wrap items-center gap-2">
              {finding.severity === 'FAIL' ? (
                <AlertTriangle
                  className="size-3.5 text-destructive"
                  aria-hidden="true"
                />
              ) : (
                <Info
                  className="size-3.5 text-muted-foreground"
                  aria-hidden="true"
                />
              )}
              <span className="font-medium">{finding.label}</span>
              <Badge variant="outline">{finding.severity}</Badge>
            </div>
            <p className="mt-1 text-muted-foreground">「{finding.excerpt}」</p>
            <p className="mt-0.5">{finding.reason}</p>
            <p className="mt-0.5 text-muted-foreground">{finding.suggestion}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}