import { describe, expect, it } from 'vitest'
import type { LedgerSyncJob } from '@/api/types'
import { ledgerSaveMessage, ledgerSyncFailureHint, ledgerSyncPartialHint } from './ledger-sync'

const job = (status: LedgerSyncJob['status'], skipped = 0): LedgerSyncJob => ({
  id: 'synthetic', project_id: 'test', node_id: 'chapter', revision_id: 'revision', content_hash: 'hash',
  status, mode: 'gate', attempts: 1, skipped, created_at: '2026-01-01',
})

describe('saved manuscript and ledger status stay distinct', () => {
  it('reports partial instead of full success, regardless of gate mode', () => {
    const item = { ...job('partial', 3), result: { uncertain_skipped: { facts: 2, events: 1 } } }
    expect(ledgerSaveMessage(item, '正文')).toBe('正文已保存，台账部分同步（跳过 3 条）')
    expect(ledgerSyncPartialHint(item)).toContain('3 条否定、转述、计划或推测未写入台账')
  })
  it('reports all invalid evidence reasons without presenting claims as facts', () => {
    const item = { ...job('partial', 5), result: {
      uncertain_skipped: { facts: 1 }, invalid_evidence_skipped: { facts: 3, relations: 1 },
      invalid_evidence_reasons: { not_in_text: 1, position_mismatch: 1, ambiguous_quote: 1, literal_mismatch: 1 },
    } }
    expect(ledgerSaveMessage(item, '正文')).toBe('正文已保存，台账部分同步（跳过 5 条）')
    const detail = ledgerSyncPartialHint(item)
    expect(detail).toContain('4 条引用证据未写入台账')
    for (const label of ['找不到原文', '坐标不符', '引文不唯一', '具体标记不符']) expect(detail).toContain(label)
  })
  it('reports complete synchronization only for an actual succeeded job', () => {
    expect(ledgerSaveMessage(job('succeeded'), '正文')).toBe('正文与台账已同步')
    expect(ledgerSaveMessage(job('failed'), '正文')).toBe('正文已保存，台账同步失败')
    expect(ledgerSaveMessage(job('pending'), '正文')).toBe('正文已保存，台账待同步')
    expect(ledgerSaveMessage(null, '正文')).toBe('正文已保存')
  })
  it('tells evidence failures apart from API configuration errors', () => {
    expect(ledgerSyncFailureHint('LEDGER_EVIDENCE_INVALID', false)).toBe(' · 请核对原文证据')
    expect(ledgerSyncFailureHint('LEDGER_EVIDENCE_UNCERTAIN', false)).not.toContain('模型配置')
    expect(ledgerSyncFailureHint('LLM_AUTH_ERROR', false)).toContain('模型配置')
  })
})
