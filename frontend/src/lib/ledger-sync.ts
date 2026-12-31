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

export function ledgerSyncFailureHint(code: string, retryable: boolean): string {
  if (retryable) return ' · 可重试'
  if (['LLM_NOT_CONFIGURED', 'LLM_AUTH_ERROR', 'LLM_PROVIDER_INVALID', 'LLM_REQUEST_ERROR'].includes(code)) {
    return ' · 请检查模型配置'
  }
  if (code === 'LEDGER_EVIDENCE_INVALID' || code === 'LEDGER_EVIDENCE_UNCERTAIN') {
    return ' · 请核对原文证据'
  }
  return ' · 请查看失败原因'
}

/** Distinguish a saved manuscript from unconfirmed model-derived ledger items. */
export function ledgerSyncPartialHint(job: LedgerSyncJob): string | undefined {
  if (job.status !== 'partial') return undefined
  const raw = job.result?.uncertain_skipped
  let uncertain = 0
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    for (const value of Object.values(raw)) {
      if (typeof value === 'number' && Number.isInteger(value) && value > 0) uncertain += value
    }
  }
  if (uncertain > 0) return `正文已保存；${uncertain} 条否定、转述、计划或推测未写入台账。`
  return '正文已保存；部分台账条目尚未同步。'
}

/** A successful HTTP save is not proof that every derived ledger item is synced. */
export function ledgerSaveMessage(job: LedgerSyncJob | null | undefined, content: string | null | undefined): string {
  if (!content) return '正文已清空，原稿已保留在版本历史中'
  if (!job) return '正文已保存'
  if (job.status === 'succeeded') return '正文与台账已同步'
  if (job.status === 'partial') return '正文已保存，台账部分同步' + (job.skipped > 0 ? `（跳过 ${job.skipped} 条）` : '')
  return '正文已保存，' + LEDGER_SYNC_LABELS[job.status]
}
