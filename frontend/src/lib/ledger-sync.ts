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

function sumRejections(raw: unknown): number {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return 0
  return Object.values(raw).reduce<number>((sum, value) =>
    sum + (typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : 0), 0)
}

/** Distinguish a saved manuscript from unconfirmed model-derived ledger items. */
export function ledgerSyncPartialHint(job: LedgerSyncJob): string | undefined {
  if (job.status !== 'partial') return undefined
  const uncertain = sumRejections(job.result?.uncertain_skipped)
  const invalid = sumRejections(job.result?.invalid_evidence_skipped)
  const reasons: string[] = []
  if (uncertain > 0) reasons.push(`${uncertain} 条否定、转述、计划或推测未写入台账`)
  if (invalid > 0) {
    const codes = job.result?.invalid_evidence_reasons
    const labels: Record<string, string> = {
      not_in_text: '找不到原文', position_mismatch: '坐标不符',
      ambiguous_quote: '引文不唯一', literal_mismatch: '具体标记不符',
    }
    const detail = codes && typeof codes === 'object' && !Array.isArray(codes)
      ? Object.entries(codes).filter(([key, n]) => key in labels && typeof n === 'number' && n > 0)
        .map(([key]) => labels[key]).join('、') : ''
    reasons.push(`${invalid} 条引用证据未写入台账${detail ? `（${detail}）` : ''}`)
  }
  return reasons.length > 0 ? `正文已保存；${reasons.join('；')}。` : '正文已保存；部分台账条目尚未同步。'
}

/** A successful HTTP save is not proof that every derived ledger item is synced. */
export function ledgerSaveMessage(job: LedgerSyncJob | null | undefined, content: string | null | undefined): string {
  if (!content) return '正文已清空，原稿已保留在版本历史中'
  if (!job) return '正文已保存'
  if (job.status === 'succeeded') return '正文与台账已同步'
  if (job.status === 'partial') return '正文已保存，台账部分同步' + (job.skipped > 0 ? `（跳过 ${job.skipped} 条）` : '')
  return '正文已保存，' + LEDGER_SYNC_LABELS[job.status]
}
