import type { LedgerSyncJob, LedgerSyncStatus } from '@/api/types'

export const LEDGER_SYNC_LABELS: Record<LedgerSyncStatus, string> = {
  pending: '台账待同步',
  running: '台账同步中',
  succeeded: '台账已同步',
  failed: '台账同步失败',
  partial: '台账部分同步',
  cancelled: '台账同步已取消',
}

/** 徽标只展示需要作者注意的未同步状态。 */
export const UNSYNCED_LABELS: Partial<Record<LedgerSyncStatus, string>> = {
  pending: '台账待同步',
  running: '台账同步中',
  failed: '台账同步失败',
  partial: '台账部分同步',
}

export function findNodeJob(
  jobs: LedgerSyncJob[] | undefined,
  nodeId: string | undefined,
): LedgerSyncJob | undefined {
  if (!nodeId) {
    return undefined
  }
  return jobs?.find((job) => job.node_id === nodeId)
}
