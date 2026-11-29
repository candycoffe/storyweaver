import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiFetch } from './http'
import type {
  ContentAudit,
  Ledger,
  LedgerExtract,
  LedgerExtractRequest,
  LedgerPatch,
  LedgerResolveRequest,
  LedgerSyncJob,
  LedgerSyncJobList,
  LedgerUpdateRequest,
} from './types'

export const ledgerQueryKey = (projectId: string, nodeId?: string | null) =>
  ['projects', projectId, 'ledger', nodeId ?? null] as const

export const ledgerSyncJobsQueryKey = (projectId: string) =>
  ['projects', projectId, 'ledger-sync-jobs'] as const

function useInvalidateLedger(projectId: string) {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({
      queryKey: ['projects', projectId, 'ledger'],
    })
  }
}

/** 三类台账 + 当前节点有效性标记。 */
export function useLedger(
  projectId: string,
  nodeId?: string | null,
  includeSuperseded = false,
) {
  const params = new URLSearchParams()
  if (nodeId) params.set('node_id', nodeId)
  if (includeSuperseded) params.set('include_superseded', 'true')
  const suffix = params.toString() ? `?${params.toString()}` : ''

  return useQuery({
    queryKey: [
      ...ledgerQueryKey(projectId, nodeId),
      includeSuperseded,
    ] as const,
    queryFn: () => apiFetch<Ledger>(`/projects/${projectId}/ledger${suffix}`),
    retry: false,
  })
}

/** 确认正文后自动提取台账（无二次确认）。 */
export function useExtractLedger(projectId: string) {
  const invalidate = useInvalidateLedger(projectId)
  return useMutation({
    mutationFn: (payload: LedgerExtractRequest) =>
      apiFetch<LedgerExtract>(`/projects/${projectId}/ledger:extract`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

/** 手动新增/编辑台账条目。 */
export function useUpdateLedger(projectId: string) {
  const invalidate = useInvalidateLedger(projectId)
  return useMutation({
    mutationFn: (payload: LedgerUpdateRequest) =>
      apiFetch<Ledger>(`/projects/${projectId}/ledger:update`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

/** 作废/恢复/埋设/回收/评估未回收。 */
export function useResolveLedger(projectId: string) {
  const invalidate = useInvalidateLedger(projectId)
  return useMutation({
    mutationFn: (payload: LedgerResolveRequest) =>
      apiFetch<Ledger>(`/projects/${projectId}/ledger:resolve`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: invalidate,
  })
}

/** 每章最新一条台账同步任务；有 pending/running 时自动轮询。 */
export function useLedgerSyncJobs(projectId: string, includeFinished = false) {
  const params = includeFinished ? '?include_finished=true' : ''
  return useQuery({
    queryKey: [
      ...ledgerSyncJobsQueryKey(projectId),
      includeFinished,
    ] as const,
    queryFn: () =>
      apiFetch<LedgerSyncJobList>(
        `/projects/${projectId}/ledger:sync-jobs${params}`,
      ),
    retry: false,
    refetchInterval: (query) => {
      const jobs = query.state.data?.jobs ?? []
      return jobs.some(
        (job) => job.status === 'pending' || job.status === 'running',
      )
        ? 2000
        : false
    },
  })
}

/** 手动重试失败/部分成功的后台同步任务。 */
export function useRetryLedgerSyncJob(projectId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (jobId: string) =>
      apiFetch<LedgerSyncJob>(
        `/projects/${projectId}/ledger:sync-jobs/${jobId}:retry`,
        { method: 'POST' },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ledgerSyncJobsQueryKey(projectId),
      })
      void queryClient.invalidateQueries({
        queryKey: ['projects', projectId, 'ledger'],
      })
    },
  })
}

/** 预览里编辑后的草稿复检；不写库。 */
export function useAuditNodeContent() {
  return useMutation({
    mutationFn: ({
      nodeId,
      content,
      ledgerPatch,
    }: {
      nodeId: string
      content: string
      ledgerPatch?: LedgerPatch | null
    }) =>
      apiFetch<ContentAudit>(`/nodes/${nodeId}/content:audit`, {
        method: 'POST',
        body: JSON.stringify({
          content,
          ...(ledgerPatch ? { ledger_patch: ledgerPatch } : {}),
        }),
      }),
  })
}