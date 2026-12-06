import { useState } from 'react'

import {
  useApplyAgentProposal,
  useNodeProposals,
  useRejectAgentProposal,
} from '@/api/agent'
import { ApiError } from '@/api/http'

import { ProposalCard } from '@/components/agent/proposal-card'

/**
 * 节点详情里的待确认提案（方案 §3.9「与 Agent 提案打通」）。
 *
 * 提案改的就是这一章的正文，作者写字的地方才该看得见它。只在 Agent 面板
 * 里显示时，得先想起是哪个 Run 产出的——而作者通常只想知道「这一章有没有
 * 等我确认的稿」。没有提案时整块不渲染，不占版面。
 *
 * 应用仍走同一个端点：指纹校验、乐观锁、版本与台账都在服务端那一条路上，
 * 这里只是换了个入口，不复制任何保存逻辑。
 */
export function NodeProposalsSection({
  projectId,
  nodeId,
}: {
  projectId: string
  nodeId: string
}) {
  const query = useNodeProposals(projectId, nodeId)
  const apply = useApplyAgentProposal(projectId)
  const reject = useRejectAgentProposal(projectId)
  const [error, setError] = useState<string | null>(null)

  const items = query.data?.items ?? []
  if (query.isPending || items.length === 0) return null

  const run = async (action: 'apply' | 'reject', proposalId: string) => {
    setError(null)
    try {
      if (action === 'apply') {
        await apply.mutateAsync(proposalId)
      } else {
        await reject.mutateAsync(proposalId)
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : action === 'apply'
            ? '应用提案失败'
            : '拒绝提案失败',
      )
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-medium">待确认提案（{items.length}）</p>
        <span className="text-[11px] text-muted-foreground">
          Agent 写好的稿，确认后才进正文
        </span>
      </div>
      {items.map((proposal) => (
        <ProposalCard
          key={proposal.id}
          proposal={proposal}
          applying={apply.isPending}
          rejecting={reject.isPending}
          onApply={() => void run('apply', proposal.id)}
          onReject={() => void run('reject', proposal.id)}
        />
      ))}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  )
}
