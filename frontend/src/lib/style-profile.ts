import type { StyleConflict } from '@/api/types'

export const STYLE_REFERENCE_LIMIT = 3000
export const STYLE_SAMPLE_LIMIT = 500

/** 后端未返回选项时的兜底默认；正常以 GET /style-options 为准。 */
export const DEFAULT_PROHIBITIONS = [
  '形容词堆叠',
  '连续比喻',
  '成段内心戏',
  '二元对照句式',
  '段末升华',
] as const

export function selectedBoardCount(profile: Record<string, string>): number {
  return Object.values(profile).filter(Boolean).length
}

/** 折叠摘要：类型 · 视角 · 已选 X/8（7 板块 + 禁止项）。 */
export function profileSummary(
  profile: Record<string, string>,
  prohibitions: string[],
): string {
  if (selectedBoardCount(profile) === 0) {
    return '未设置'
  }
  const parts = [profile.genre_tone, profile.pov].filter(Boolean)
  const count = selectedBoardCount(profile) + (prohibitions.length > 0 ? 1 : 0)
  return `${parts.join(' · ')} · 已选 ${count}/8`
}

/** 跨板块冲突：只检查手选组合；AI 结果由后端自检。 */
export function conflictMessages(
  profile: Record<string, string>,
  conflicts: StyleConflict[],
): string[] {
  const selected = new Set(
    Object.entries(profile)
      .filter(([, label]) => Boolean(label))
      .map(([boardId, label]) => `${boardId}:${label}`),
  )
  return conflicts
    .filter((conflict) => selected.has(conflict.a) && selected.has(conflict.b))
    .map((conflict) => conflict.reason.replace(/[。；，\s]+$/, ''))
}