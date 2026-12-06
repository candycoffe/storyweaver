import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import type {
  AgentContextSnapshot,
  AgentContextSnapshotList,
  AgentConversation,
  AgentConversationDetail,
  AgentConversationList,
  AgentHandoff,
  AgentHandoffList,
  AgentHandoffSave,
  AgentProposal,
  AgentProposalApply,
  AgentProposalList,
  AgentRun,
  AgentSnapshotDiff,
  AgentTurn,
} from './types'

export const agentConversationsKey = (projectId: string) =>
  ['projects', projectId, 'agent', 'conversations'] as const
export const agentConversationKey = (projectId: string, conversationId: string) =>
  ['projects', projectId, 'agent', 'conversation', conversationId] as const
export const agentRunKey = (projectId: string, runId: string) =>
  ['projects', projectId, 'agent', 'run', runId] as const
export const agentRunContextKey = (projectId: string, runId: string) =>
  ['projects', projectId, 'agent', 'run', runId, 'context'] as const

export function useAgentConversations(projectId: string) {
  return useQuery({
    queryKey: agentConversationsKey(projectId),
    queryFn: () =>
      apiFetch<AgentConversationList>(
        `/projects/${projectId}/agent/conversations`,
      ),
    enabled: Boolean(projectId),
  })
}

export function useAgentConversation(
  projectId: string,
  conversationId: string | null,
) {
  return useQuery({
    queryKey: conversationId
      ? agentConversationKey(projectId, conversationId)
      : ['projects', projectId, 'agent', 'conversation'],
    queryFn: () =>
      apiFetch<AgentConversationDetail>(
        `/projects/${projectId}/agent/conversations/${conversationId}`,
      ),
    enabled: Boolean(projectId && conversationId),
    refetchInterval: (query) => {
      const runs = query.state.data?.runs ?? []
      return runs.some((run) => ['queued', 'running'].includes(run.status))
        ? 2500
        : false
    },
  })
}

export function useCreateAgentConversation(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (title?: string) =>
      apiFetch<AgentConversation>(
        `/projects/${projectId}/agent/conversations`,
        {
          method: 'POST',
          body: JSON.stringify({ title: title?.trim() || '新的创作任务' }),
        },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: agentConversationsKey(projectId),
      })
    },
  })
}

export function useEnsureAgentConversation(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async () => {
      const list = await apiFetch<AgentConversationList>(
        `/projects/${projectId}/agent/conversations`,
      )
      if (list?.items?.[0]) return list.items[0]
      const created = await apiFetch<AgentConversation>(
        `/projects/${projectId}/agent/conversations`,
        {
          method: 'POST',
          body: JSON.stringify({ title: '新的创作任务' }),
        },
      )
      void queryClient.invalidateQueries({
        queryKey: agentConversationsKey(projectId),
      })
      return created
    },
  })
}

export function useAgentRun(projectId: string, runId: string | null) {
  return useQuery({
    queryKey: runId ? agentRunKey(projectId, runId) : ['projects', projectId, 'agent', 'run'],
    queryFn: () => apiFetch<AgentRun>(`/projects/${projectId}/agent/runs/${runId}`),
    enabled: Boolean(projectId && runId),
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return ['queued', 'running'].includes(String(status)) ? 1500 : false
    },
  })
}

export function useStartAgentTurn(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: {
      conversationId: string
      goal: string
      nodeId?: string
      idempotencyKey: string
      /** 本次 Run 固定/排除的来源；只对本次生效（方案 §4.3 author_pins/excludes）。 */
      authorPins?: string[]
      authorExcludes?: string[]
      /** 跨分支检索必须显式开启；默认只在目标路径内。 */
      scope?: string
      /** 引用哪一轮的交接单（方案 C3）。 */
      handoffRunId?: string
    }) =>
      apiFetch<AgentTurn>(
        `/projects/${projectId}/agent/conversations/${input.conversationId}/turns`,
        {
          method: 'POST',
          body: JSON.stringify({
            goal: input.goal,
            node_id: input.nodeId || null,
            idempotency_key: input.idempotencyKey,
            author_pins: input.authorPins ?? [],
            author_excludes: input.authorExcludes ?? [],
            scope: input.scope ?? 'target_path',
            handoff_run_id: input.handoffRunId ?? null,
          }),
        },
      ),
    onSuccess: (turn) => {
      void queryClient.invalidateQueries({
        queryKey: agentConversationsKey(projectId),
      })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent', 'conversation'],
      })
      void queryClient.invalidateQueries({
        queryKey: agentRunKey(projectId, turn.run_id),
      })
    },
  })
}

export function useCancelAgentRun(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) =>
      apiFetch<void>(`/projects/${projectId}/agent/runs/${runId}:cancel`, {
        method: 'POST',
      }),
    onSuccess: (_data, runId) => {
      void queryClient.invalidateQueries({
        queryKey: agentRunKey(projectId, runId),
      })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent', 'conversation'],
      })
    },
  })
}

export function useResumeAgentRun(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) =>
      apiFetch<AgentRun>(`/projects/${projectId}/agent/runs/${runId}:resume`, {
        method: 'POST',
      }),
    onSuccess: (run) => {
      queryClient.setQueryData(agentRunKey(projectId, run.id), run)
      void queryClient.invalidateQueries({
        queryKey: agentConversationKey(projectId, run.conversation_id),
      })
    },
  })
}

export function useContinueAgentRun(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: { runId: string; message: string }) =>
      apiFetch<AgentRun>(
        `/projects/${projectId}/agent/runs/${input.runId}:continue`,
        {
          method: 'POST',
          body: JSON.stringify({ message: input.message }),
        },
      ),
    onSuccess: (run) => {
      queryClient.setQueryData(agentRunKey(projectId, run.id), run)
      void queryClient.invalidateQueries({
        queryKey: agentConversationKey(projectId, run.conversation_id),
      })
    },
  })
}

export function useApplyAgentProposal(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (proposalId: string) =>
      apiFetch<AgentProposalApply>(
        `/projects/${projectId}/agent/proposals/${proposalId}:apply`,
        {
          method: 'POST',
          body: JSON.stringify({
            idempotency_key: `agent-apply-${proposalId}`,
          }),
        },
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent', 'run'],
      })
      // 节点详情里的待确认提案用的是另一个 key，不一起失效就会「应用完了还挂着」。
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent', 'proposals'],
      })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'tree'],
      })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId],
      })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent', 'conversation'],
      })
    },
  })
}

export function useRejectAgentProposal(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (proposalId: string) =>
      apiFetch<AgentProposal>(
        `/projects/${projectId}/agent/proposals/${proposalId}:reject`,
        {
          method: 'POST',
          body: JSON.stringify({
            idempotency_key: `agent-reject-${proposalId}`,
          }),
        },
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent', 'run'],
      })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent'],
      })
    },
  })
}

/** 可被新 Run 引用的交接单（只列已保存的）。 */
export function useProjectHandoffs(projectId: string) {
  return useQuery({
    queryKey: ['projects', projectId, 'agent', 'handoffs'] as const,
    queryFn: () =>
      apiFetch<AgentHandoffList>(`/projects/${projectId}/agent/handoffs`),
    enabled: Boolean(projectId),
    // 保存交接后要立刻出现在「引用上一轮交接」的下拉里。
    staleTime: 0,
  })
}

/** 某个节点上待确认（或指定状态）的正文提案；节点详情直接可应用。 */
export function useNodeProposals(projectId: string, nodeId: string | null) {
  const queryKey = nodeId
    ? (['projects', projectId, 'agent', 'proposals', nodeId] as const)
    : (['projects', projectId, 'agent', 'proposals'] as const)
  return useQuery({
    queryKey,
    queryFn: () =>
      apiFetch<AgentProposalList>(
        `/projects/${projectId}/agent/proposals?status=proposed&node_id=${nodeId}`,
      ),
    enabled: Boolean(projectId && nodeId),
    // 提案是否过期取决于正文现在是什么，不取决于时间。
    staleTime: 0,
    retry: false,
  })
}

/** 一次 Run 产生的上下文快照（新的在前）；草稿生成后才有数据。 */
export function useRunContextSnapshots(
  projectId: string,
  runId: string | null,
) {
  return useQuery({
    queryKey: runId
      ? agentRunContextKey(projectId, runId)
      : ['projects', projectId, 'agent', 'run', 'context'],
    queryFn: () =>
      apiFetch<AgentContextSnapshotList>(
        `/projects/${projectId}/agent/runs/${runId}/context`,
      ),
    enabled: Boolean(projectId && runId),
    retry: false,
  })
}

/** 单条快照的完整内容；面板展开时按需拉取。 */
export function useContextSnapshot(
  projectId: string,
  snapshotId: string | null,
) {
  return useQuery({
    queryKey: [
      'projects',
      projectId,
      'agent',
      'context',
      snapshotId,
    ] as const,
    queryFn: () =>
      apiFetch<AgentContextSnapshot>(
        `/projects/${projectId}/agent/context/${snapshotId}`,
      ),
    enabled: Boolean(projectId && snapshotId),
    retry: false,
  })
}


/** C3：两次快照对比（块级新增 / 删除 / 变化）。默认比较本轮最后两次。 */
export function useRunSnapshotDiff(
  projectId: string,
  runId: string | null,
  against?: string | null,
) {
  return useQuery({
    queryKey: [
      'projects',
      projectId,
      'agent',
      'run',
      runId,
      'diff',
      against ?? 'auto',
    ] as const,
    queryFn: () =>
      apiFetch<AgentSnapshotDiff>(
        `/projects/${projectId}/agent/runs/${runId}/snapshots/diff` +
          (against ? `?against=${encodeURIComponent(against)}` : ''),
      ),
    enabled: Boolean(projectId && runId),
    // 快照数量随生成变化，且 409 是「快照不够两次」这种正常状态，
    // 不能靠重试解决：每次展开都重新问一次。
    staleTime: 0,
    retry: false,
  })
}

/** C3：已保存的交接；没有则返回 null（不是空对象）。 */
export function useRunHandoff(projectId: string, runId: string | null) {
  return useQuery({
    queryKey: [ 'projects', projectId, 'agent', 'run', runId, 'handoff' ] as const,
    queryFn: () =>
      apiFetch<AgentHandoff | null>(
        `/projects/${projectId}/agent/runs/${runId}/handoff`,
      ),
    enabled: Boolean(projectId && runId),
    // 交接是否失效取决于「正文现在是什么」，不取决于时间：全局 30s 缓存
    // 会让作者改完稿再打开仍显示「来源仍有效」，那是错的。
    staleTime: 0,
    retry: false,
  })
}

/** 生成交接草稿：只返回内容，不落库（作者点保存才写）。 */
export function useGenerateRunHandoff(projectId: string) {
  return useMutation({
    mutationFn: (input: { runId: string; useModel: boolean }) =>
      apiFetch<AgentHandoff>(
        `/projects/${projectId}/agent/runs/${input.runId}:handoff`,
        {
          method: 'POST',
          body: JSON.stringify({ use_model: input.useModel }),
        },
      ),
  })
}

/** 保存作者改过的交接；来源 hash 由后端按当前正文重算。 */
export function useSaveRunHandoff(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: { runId: string; payload: AgentHandoffSave }) =>
      apiFetch<AgentHandoff>(
        `/projects/${projectId}/agent/runs/${input.runId}/handoff`,
        {
          method: 'PUT',
          body: JSON.stringify(input.payload),
        },
      ),
    onSuccess: (handoff, input) => {
      queryClient.setQueryData(
        [ 'projects', projectId, 'agent', 'run', input.runId, 'handoff' ] as const,
        handoff,
      )
      // 下拉里立刻能选到刚保存的这份。
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'agent', 'handoffs'],
      })
    },
  })
}
