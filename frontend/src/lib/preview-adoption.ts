type Quality = { blocked?: boolean; degraded?: boolean } | null | undefined

/** A downgraded original is never adoptable as delivered, even after an audit
 * of the unchanged text. Author correction plus a fresh clean audit is required. */
export function canAdoptPreviewQuality(
  original: Quality, current: Quality, edited: boolean, freshlyChecked: boolean,
): boolean {
  if (current?.blocked || current?.degraded) return false
  if (original?.degraded) {
    return edited && freshlyChecked && current != null
  }
  return true
}
