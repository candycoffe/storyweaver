import type { QualityReport } from '@/api/types'

/** Older snapshots may only record a provider error or a clipped-text note. */
export function isSemanticReviewIncomplete(quality: QualityReport | null | undefined): boolean {
  return Boolean(quality && (quality.semantic === 'error' || quality.review_complete === false ||
    quality.notes?.some((note) => note.startsWith('语义体检仅覆盖前 '))))
}
