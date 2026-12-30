import { describe, expect, it } from 'vitest'

import { draftReviewScope, reviewScopeBody } from './draft-review-scope'

describe('audit scope follows the actual successful generation, not pending form state', () => {
  it('preserves missing versus an explicit empty allowlist', () => {
    expect(reviewScopeBody(undefined)).toEqual({})
    expect(draftReviewScope({})).not.toHaveProperty('included_sources')
    expect(reviewScopeBody(draftReviewScope({ includedSources: [] })).included_sources).toEqual([])
  })
  it('freezes exclusions, the original direction, settings and relaxed rules independently', () => {
    const ids = ['adjacent_chapters'], rules = ['some-rule']
    const settings = { granularity: 'scene' as const, length_mode: 'auto' as const, constraints: '不要透露信笺上的署名', reference_node_ids: ['n1'] }
    const old = draftReviewScope({ roundSettings: settings, authorExcludes: ids, relaxedRuleIds: rules,
      includedSources: ['chapters'], excludedSources: ['facts'], direction: '  原方向  ' })
    ids.splice(0); rules.push('other'); settings.reference_node_ids.push('n2'); settings.constraints = 'next'
    expect(reviewScopeBody(old)).toMatchObject({ author_excludes: ['adjacent_chapters'],
      included_sources: ['chapters'], excluded_sources: ['facts'], direction: '原方向', relaxed_rule_ids: ['some-rule'],
      settings: { constraints: '不要透露信笺上的署名', reference_node_ids: ['n1'] } })
    expect(reviewScopeBody(old)).not.toBe(old)
  })
  it('does not echo extra properties from a stored client-side snapshot', () => {
    const old = { ...draftReviewScope({}), content: '旧草稿', bypass_audit: true }
    expect(reviewScopeBody(old)).not.toHaveProperty('content')
    expect(reviewScopeBody(old)).not.toHaveProperty('bypass_audit')
  })
})
