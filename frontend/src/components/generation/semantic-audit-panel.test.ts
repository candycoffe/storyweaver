import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { QualityReport } from '@/api/types'
import { SemanticAuditPanel } from './semantic-audit-panel'

const normal: QualityReport = {
  passed: true, blocked: false, errors: 0, warnings: 0, infos: 0, conflict_count: 0,
  conflict_rounds: 0, lint_rounds: 0, rewrite_rounds: 0, semantic: 'pass',
  degraded: false, semantic_failures: 0, semantic_findings: [], notes: [],
}
const show = (q: Partial<QualityReport>) =>
  renderToStaticMarkup(createElement(SemanticAuditPanel, { quality: { ...normal, ...q } }))

describe('final draft review scope', () => {
  it('renders an unchanged old snapshot without an extra interruption', () => {
    expect(show({})).toContain('语义体检：通过')
    expect(show({})).not.toContain('本稿审核范围')
    expect(show({ semantic: 'skipped' })).toBe('')
  })
  it('keeps a history gap separate from a text review gap and does not infer hidden material', () => {
    const html = show({ history_partial: true, review_complete: true })
    expect(html).toContain('部分历史依据尚未核实')
    expect(html).not.toMatch(/语义体检：通过|本次审核未完成|秘密|[0-9]+%/)
    const clipped = show({ review_complete: false, history_partial: false })
    expect(clipped).toContain('本次审核未完成')
    expect(clipped).not.toMatch(/语义体检：通过|部分历史依据尚未核实/)
  })
  it('does not present an error or an old clipped report as a complete pass', () => {
    expect(show({ semantic: 'error' })).not.toContain('语义体检：通过')
    expect(show({ notes: ['语义体检仅覆盖前 20000 字（全稿 21000 字）'] })).not.toContain('语义体检：通过')
    expect(show({ window_verified: false })).toContain('模型输入窗口未核实')
    expect(show({ window_verified: false })).not.toContain('<details open')
    expect(show({ window_verified: false })).not.toContain('语义体检：通过')
  })
  it('never promotes absent findings in a failed or unknown legacy report to a pass', () => {
    expect(show({ semantic: 'fail', semantic_findings: [], review_complete: true })).toContain('语义体检未通过')
    expect(show({ semantic: 'fail', semantic_findings: [], review_complete: true })).not.toContain('语义体检：通过')
    expect(show({ semantic: 'future-state', semantic_findings: [] })).not.toContain('语义体检：通过')
  })
})

describe('honest scope for an interrupted semantic review', () => {
  it('discloses a semantic error as an incomplete review even when an older server omits review_complete', () => {
    expect(show({semantic:'error'})).toContain('本次审核未完成')
  })
  it('never presents an empty deterministic style report as an all-clear', async () => {
    const { ContentAuditPanel } = await import('../tree/content-audit-panel')
    const html = renderToStaticMarkup(createElement(ContentAuditPanel, {
      audit: {issues: [], stats: {}, counts: {}},
    }))
    expect(html).not.toContain('体检：未发现明显问题')
    expect(html).toContain('文风规则')
  })
})
