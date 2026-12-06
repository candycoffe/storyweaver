/**
 * 3.1 起步入口：作品类型与创作经验的前端单一真相。
 *
 * 两条设计约束（来自方案的风险条）：
 *
 * 1. **全部选项可跳过**。所以这里没有默认选中项——`work_type` 与
 *    `guidance` 都可以是空串，界面上表现为「先不选」。
 * 2. **结构只作引导，不影响底层数据**。短篇与长篇共用同一套节点/大纲/
 *    分镜；类型只改变「首次进入时提示你看哪几件事」。
 *
 * 因此这里是**纯展示数据**：写几行提示文案，不生成任何表单字段。
 */

export type WorkType = 'short' | 'long'
export type Guidance = 'guided' | 'direct'

export interface WorkTypeMeta {
  value: WorkType
  label: string
  /** 一句话说清两种类型的差别，不要写成定义。 */
  hint: string
  /** 首屏提示的几件事。短篇 3 条、长篇 3 条，与方案原文一致。 */
  checklist: readonly string[]
  /** 进入大纲页时的下一步提示。 */
  nextStep: string
}

export const WORK_TYPES: readonly WorkTypeMeta[] = [
  {
    value: 'short',
    label: '短篇',
    hint: '一篇写完，几千到一两万字。',
    checklist: ['核心人物', '核心冲突', '变化或结尾'],
    // 短篇不该被推去搭多层大纲——方案验收要求「短篇用户可直接进入
    // 单节点/单稿并导出」，所以下一步提示里要明确给出这条捷径。
    nextStep: '可以直接写一章正文；也可以先在「大纲」里列三五行。',
  },
  {
    value: 'long',
    label: '长篇 / 连载',
    hint: '会写很多章，需要一路记住前面发生过什么。',
    checklist: ['主线', '阶段目标', '支线'],
    nextStep: '建议先在「大纲」里列出主要节点，再逐章推进。',
  },
] as const

const WORK_TYPE_BY_VALUE = new Map(WORK_TYPES.map((meta) => [meta.value, meta]))

/** 空串/未知值一律返回 undefined，表示「未表态」。 */
export function workTypeMeta(value: string | null | undefined): WorkTypeMeta | undefined {
  if (!value) {
    return undefined
  }
  return WORK_TYPE_BY_VALUE.get(value as WorkType)
}

export interface GuidanceMeta {
  value: Guidance
  label: string
  hint: string
}

export const GUIDANCES: readonly GuidanceMeta[] = [
  {
    value: 'guided',
    label: '带我走一遍',
    hint: '首次进入时按上面的清单提示，可以随时跳过。',
  },
  {
    value: 'direct',
    label: '直接开始',
    hint: '不显示提示，进来就是你现在熟悉的样子。',
  },
] as const

/** 该不该显示引导提示：只有明确选了 guided 才显示。 */
export function shouldShowGuidance(
  guidance: string | null | undefined,
): boolean {
  return guidance === 'guided'
}