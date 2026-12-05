import { Check, CircleAlert, Clock3, Loader2, Wrench } from 'lucide-react'

import type { AgentStep } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

const labels: Record<string, string> = {
  assistant_decision: '规划下一步',
  tool_call: '执行工具',
  tool_result: '读取结果',
  evaluation: '复核',
  clarification: '等待澄清',
}

export function RunTimeline({ steps }: { steps: AgentStep[] }) {
  if (steps.length === 0) {
    return (
      <div className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
        Agent 正在读取项目状态，第一步会出现在这里。
      </div>
    )
  }

  return (
    <ol className="space-y-2.5" aria-label="Agent 执行时间线">
      {steps.map((step, index) => {
        const done = ['success', 'error'].includes(step.status)
        const failed = step.status === 'error'
        return (
          <li key={step.id} className="relative flex gap-2.5 pb-1">
            {index < steps.length - 1 ? (
              <span
                aria-hidden="true"
                className="absolute top-6 left-[0.6875rem] h-[calc(100%-1rem)] border-l"
              />
            ) : null}
            <span
              className={cn(
                'relative z-10 mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full border bg-card',
                failed && 'border-destructive/35 text-destructive',
                !failed && done && 'border-success/35 text-success',
                !done && 'border-primary/30 text-primary',
              )}
            >
              {!done ? (
                <Loader2 className="size-3 animate-spin" />
              ) : failed ? (
                <CircleAlert className="size-3" />
              ) : step.tool_name ? (
                <Wrench className="size-3" />
              ) : (
                <Check className="size-3" />
              )}
            </span>
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs font-medium">
                  {step.tool_name ?? labels[step.kind] ?? step.kind}
                </span>
                {step.latency_ms != null ? (
                  <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                    <Clock3 className="size-3" />
                    {step.latency_ms} ms
                  </span>
                ) : null}
                {step.error_code ? (
                  <Badge variant="destructive" className="font-normal">
                    {step.error_code}
                  </Badge>
                ) : null}
              </div>
              <p className="line-clamp-2 text-xs leading-relaxed text-muted-foreground">
                {step.summary ?? labels[step.kind] ?? '正在执行'}
              </p>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

