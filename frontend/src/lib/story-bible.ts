/** 故事事实六字段与审计裁决的中文标签（设计说明 12.13）。 */

export const STORY_BIBLE_FIELD_LABELS: Record<string, string> = {
  logline: '一句话梗概',
  characters: '人物与关系',
  world: '世界 / 环境',
  tone: '情绪基调',
  rules: '世界规则',
  ending_direction: '结局方向',
}

export const VERDICT_LABELS: Record<string, string> = {
  no_conflict: '无冲突',
  text_wins: '正文优先',
  retcon: '只影响后续',
  plan: '这是计划',
  uncertain: '需要确认',
}

export const STORY_BIBLE_FIELD_KEYS = [
  'logline',
  'characters',
  'world',
  'tone',
  'rules',
  'ending_direction',
] as const

export type StoryBibleFieldKey = (typeof STORY_BIBLE_FIELD_KEYS)[number]