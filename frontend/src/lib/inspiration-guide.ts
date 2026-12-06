import type { InspirationKind } from '@/api/types'

export interface GuideQuestion {
  id: string
  /** 问题本身；一句话，问一件事。 */
  label: string
  /** 输入框占位符：给一个像样但不需要照抄的例子。 */
  placeholder: string
  /** 答案存成哪种卡。 */
  kind: InspirationKind
}

/**
 * 灵感向导的问题清单（方案 §3.2「每轮不超过 5–7 个问题」）。
 *
 * 放前端的理由与大纲模板一致：固定文案、无查询/权限/一致性要求。
 * 短篇 5 问、长篇 6 问——长篇多问一次「阶段目标」，因为那是长线最容易塌的地方。
 * 全部可以不答：向导是提示，不是必填表。
 */
export const GUIDE_QUESTIONS: GuideQuestion[] = [
  {
    id: 'who',
    label: '主角是谁？他现在最在意什么？',
    placeholder: '一个修表匠，最在意父亲留下的手艺',
    kind: 'seed',
  },
  {
    id: 'want',
    label: '他最想要的东西，具体是什么？',
    placeholder: '把那块慢了七分钟的表修回原样',
    kind: 'seed',
  },
  {
    id: 'block',
    label: '什么挡着他？',
    placeholder: '镇上没人愿意提那七分钟',
    kind: 'seed',
  },
  {
    id: 'cost',
    label: '如果他失败，会失去什么？',
    placeholder: '父亲留下的店和自己的名字',
    kind: 'seed',
  },
  {
    id: 'turn',
    label: '能用一个「如果……」开头描述这个故事吗？',
    placeholder: '如果钟楼停摆那晚，全镇都做了同一个梦',
    kind: 'what_if',
  },
]

/** 长篇追加一问：长线故事最常见的塌点是「写了十章的阶段目标在哪」。 */
export const GUIDE_QUESTION_LONG: GuideQuestion = {
  id: 'stage',
  label: '如果这个故事要写很长，它大概会分成几个阶段？',
  placeholder: '先修表、再查旧案、最后离开或留下',
  kind: 'seed',
}

/** 按作品类型给出这一轮的问题；未表态时按短篇问，不逼作者先选类型。 */
export function guideQuestionsFor(workType: string): GuideQuestion[] {
  return workType === 'long'
    ? [...GUIDE_QUESTIONS, GUIDE_QUESTION_LONG]
    : GUIDE_QUESTIONS
}
