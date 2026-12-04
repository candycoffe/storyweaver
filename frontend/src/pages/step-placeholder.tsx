import { ArrowLeft, ArrowRight, CalendarClock } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'

interface StepLink {
  segment: string
  label: string
}

interface StepPlaceholderProps {
  step: number
  title: string
  description: string
  /** 该页内容计划在哪个里程碑开放（W2 / W3）。 */
  milestone: string
  planned: readonly string[]
  previous: StepLink
  next?: StepLink
}

/**
 * 项目内步骤占位页（W1）。
 * 只展示计划内容与前后步骤导航，不读写数据；避免出现“空白页死路”。
 */
export function StepPlaceholder({
  step,
  title,
  description,
  milestone,
  planned,
  previous,
  next,
}: StepPlaceholderProps) {
  const { projectId = '' } = useParams()
  const href = (segment: string) => `/projects/${projectId}/${segment}`

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="mr-auto">
          <div className="flex items-center gap-2">
            <h2 className="text-[1.375rem] leading-tight font-semibold tracking-tight">{title}</h2>
            <Badge variant="outline">步骤 {step}/5</Badge>
          </div>
          <p className="mt-1 text-sm text-muted-foreground">{description}</p>
        </div>
        <div className="flex gap-2">
          <Button asChild size="sm" variant="outline">
            <Link to={href(previous.segment)}>
              <ArrowLeft aria-hidden="true" />
              {previous.label}
            </Link>
          </Button>
          {next ? (
            <Button asChild size="sm">
              <Link to={href(next.segment)}>
                {next.label}
                <ArrowRight aria-hidden="true" />
              </Link>
            </Button>
          ) : null}
        </div>
      </div>

      <Card className="border-dashed">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <CalendarClock aria-hidden="true" className="size-4 text-muted-foreground" />
            {milestone} 开放
          </CardTitle>
          <CardDescription>
            W1 先把 5 步流程和故事树跑通；本页暂为占位页，不读写数据，已有内容不受影响。
          </CardDescription>
        </CardHeader>
        <CardContent>
          <p className="text-sm font-medium">计划内容</p>
          <ul className="mt-2 space-y-1.5 text-sm text-muted-foreground">
            {planned.map((item) => (
              <li key={item} className="flex gap-2">
                <span aria-hidden="true" className="text-muted-foreground/60">
                  ·
                </span>
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </section>
  )
}