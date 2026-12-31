import { describe, expect, it } from 'vitest'
import { canAdoptPreviewQuality } from './preview-adoption'

describe('SW01 degraded previews', () => {
  const degraded = { blocked: false, degraded: true }
  const checked = { blocked: false, degraded: false }
  it('never adopts the degraded original even if unchanged text passes an audit', () => {
    expect(canAdoptPreviewQuality(degraded, degraded, false, false)).toBe(false)
    expect(canAdoptPreviewQuality(degraded, checked, false, true)).toBe(false)
  })
  it('requires author-corrected text and a fresh successful non-degraded audit', () => {
    expect(canAdoptPreviewQuality(degraded, null, true, false)).toBe(false)
    expect(canAdoptPreviewQuality(degraded, degraded, true, true)).toBe(false)
    expect(canAdoptPreviewQuality(degraded, { blocked: true }, true, true)).toBe(false)
    expect(canAdoptPreviewQuality(degraded, checked, true, true)).toBe(true)
  })
  it('keeps warnings nonblocking in a normal preview; actual blocks remain blocking', () => {
    expect(canAdoptPreviewQuality(checked, checked, false, false)).toBe(true)
    expect(canAdoptPreviewQuality(checked, { blocked: true }, false, true)).toBe(false)
  })
})
