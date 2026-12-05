import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import type {
  AgentContextSnapshot,
  AgentContextSnapshotList,
  AgentConversation,
  AgentConversationDetail,
  AgentConversationList,
  AgentProposal,
  AgentProposalApply,
  AgentRun,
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

