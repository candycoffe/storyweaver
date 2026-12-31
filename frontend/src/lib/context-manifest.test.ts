import { describe, expect, it } from 'vitest'
import { contextBlockTone, contextManifestStats } from './context-manifest'

describe('SW10 context manifest count', () => {
  it('counts only actually injected blocks, even if empty sources are not marked dropped', () => {
    const blocks = [
      ...Array.from({ length: 9 }, () => ({ dropped: false, reason: 'included', chars: 30, estimated_tokens: 20 })),
      { dropped: false, reason: 'empty_source', chars: 0, estimated_tokens: 0 },
      { dropped: false, reason: 'excluded_by_author', chars: 100, estimated_tokens: 50 },
      { dropped: true, reason: 'dropped_by_budget', chars: 100, estimated_tokens: 50 },
    ]
    expect(contextManifestStats(blocks)).toEqual({ total: 12, included: 9, dropped: 3, tokens: 180, chars: 270 })
    expect(contextBlockTone(blocks[9])).toBe('empty')
    expect(contextBlockTone(blocks[10])).toBe('author')
    expect(contextBlockTone(blocks[11])).toBe('budget')
  })
  it('counts truncated material if actually injected', () => {
    expect(contextManifestStats([{ dropped: false, reason: 'truncated_by_limit', chars: 8, estimated_tokens: 5 }]).included).toBe(1)
  })
})
