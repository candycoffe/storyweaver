import { AlertTriangle, CheckCircle2, Info } from 'lucide-react'

import type { QualityReport } from '@/api/types'
import { Badge } from '@/components/ui/badge'

interface SemanticAuditPanelProps {
  quality: QualityReport | null | undefined
}

/** 语义体检：6 类模型检查；FAIL 触发重写，2 轮后仍 FAIL 时随报告交付。 */
export function SemanticAuditPanel({ quality }: SemanticAuditPanelProps) {
  if (!quality) return null
  const notes = quality.notes ?? []
  // Old reports predate the structured flags but already disclose clipped text in notes.
  const limitedText = notes.some((note) => note.startsWith('语义体检仅覆盖前 '))
  const incomplete = quality.review_complete === false || limitedText
  const partial = quality.history_partial === true
  const failed = quality.semantic === 'error'
  if (quality.semantic === 'skipped' && !incomplete && !partial) return null

  const scope = (incomplete || partial || quality.window_verified === false) ? (
    <details className="rounded border p-2 text-xs text-muted-foreground"
      open={(incomplete || partial) ? true : undefined}>
      <summary className="cursor-pointer">本稿审核范围</summary>
      {incomplete ? <p>本次审核未完成，不代表整篇正文已经通过。</p> : null}
      {partial ? <p>部分历史依据尚未核实。</p> : null}
      {quality.window_verified === false ? <p>模型输入窗口未核实。</p> : null}
    </details>
  ) : null
  const findings = quality.semantic_findings ?? []
  if (failed || findings.length === 0) {
    const limited = quality.semantic !== 'pass' || incomplete || partial || quality.window_verified === false
    const Icon = limited ? Info : CheckCircle2
    return (
      <div className="space-y-1">
        <p className={`flex items-center gap-1 text-xs ${limited ? 'text-muted-foreground' : 'text-success-foreground'}`}>
          <Icon className="size-3.5" aria-hidden="true" />
          {failed ? '语义体检调用未完成；请以已有检查结果为准。'
            : quality.semantic === 'fail' ? '语义体检未通过，当前没有可定位的问题。'
              : limited ? '当前没有可报告的语义问题。' : '语义体检：通过'}
        </p>
        {scope}
      </div>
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
      {scope}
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