import { Check, ExternalLink, FileText, RotateCcw, X } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'

import type { AgentProposal } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'

const statusLabel: Record<string, string> = {
  proposed: '待确认',
  applied: '已应用',
  rejected: '已拒绝',
  stale: '已过期',
}

export function ProposalCard({
  proposal,
  applying,
  rejecting,
  onApply,
  onReject,
}: {
  proposal: AgentProposal
  applying: boolean
  rejecting: boolean
  onApply: () => void
  onReject: () => void
}) {
  const { projectId = '' } = useParams()
  const content =
    typeof proposal.payload.content === 'string' ? proposal.payload.content : ''
  const canAct = proposal.status === 'proposed'

  return (
    <Card className="gap-0 overflow-hidden py-0">
      <CardHeader className="border-b bg-muted/25 py-3">
        <div className="flex items-center justify-between gap-3">
          <CardTitle className="flex items-center gap-2 text-sm">
            <FileText className="size-4 text-primary" />
            正文提案
          </CardTitle>
          <div className="flex items-center gap-1.5">
            {proposal.stale === true ? (
              <Badge variant="warning" className="font-normal">
                依据已变化
              </Badge>
            ) : null}
            <Badge
              variant={proposal.status === 'applied' ? 'success' : 'secondary'}
              className="font-normal"
            >
              {statusLabel[proposal.status] ?? proposal.status}
            </Badge>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 py-3">
        <p className="text-xs leading-relaxed text-muted-foreground">
          {proposal.summary}
        </p>
        {content ? (
          <div className="max-h-52 overflow-y-auto rounded-md border bg-paper px-3 py-2.5">
            <p className="read-prose text-[13px] leading-7 whitespace-pre-wrap">
              {content}
            </p>
          </div>
        ) : null}
        {proposal.source_refs.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-muted-foreground">来源</span>
            {proposal.source_refs.slice(0, 4).map((ref, index) => {
              const nodeId = typeof ref.node_id === 'string' ? ref.node_id : ''
              const title = typeof ref.title === 'string' ? ref.title : `来源 ${index + 1}`
              return nodeId ? (
                <Button key={`${nodeId}-${index}`} variant="outline" size="sm" asChild>
                  <Link to={`/projects/${projectId}/manuscript?node=${nodeId}`}>
                    <ExternalLink />
                    {title}
                  </Link>
                </Button>
              ) : null
            })}
          </div>
        ) : null}
        {canAct ? (
          <div className="flex gap-2">
            <Button size="sm" onClick={onApply} disabled={applying || rejecting}>
              {applying ? <RotateCcw className="animate-spin" /> : <Check />}
              确认并保存
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={onReject}
              disabled={applying || rejecting}
            >
              <X />
              拒绝
            </Button>
          </div>
        ) : proposal.status === 'stale' ? (
          <p className="text-xs leading-relaxed text-warning-foreground">
            目标正文在提案建立后发生变化。该稿不会覆盖作者修改，请重新发起任务。
          </p>
        ) : null}
      </CardContent>
    </Card>
  )
}

