/**
 * 可选大纲模板（方案 §3.3）。
 *
 * 模板只是**参考骨架**：选它之后会生成一批可删可改可重排的提示条目，填进
 * 大纲页的草稿里，等你点「保存」才落库。它不参与任何校验——不按模板写不是
 * 错误，也不会有任何提示说「你偏离了模板」。这条边界必须守住：一旦系统开始
 * 判定「违背模板」，模板就变成了公式，而故事恰恰不是按公式写出来的。
 *
 * 为什么不放后端：
 * - 模板是固定的文案与顺序，没有查询、没有权限、没有一致性要求；
 * - 「填进草稿」是前端行为，选中即预览、可撤销，走后端反而要加一个只读接口；
 * - 以后要加「按类型推荐模板」时，类型已经在 `work-type.ts` 里，前端判断足够。
 *
 * 一旦模板需要按项目动态生成（比如读故事事实自动选模板），就该搬到后端。
 */

export interface OutlineBeat {
  /** 这一拍要解决的事，一句话。写进大纲时会作为条目文本的正文。 */
  text: string
  /** 可选的补充提示，只在选择弹窗里显示，不写进大纲条目。 */
  hint?: string
}

export interface OutlineTemplate {
  id: string
  label: string
  /** 一句话说明它适合什么，显示在按钮下面。 */
  summary: string
  /**
   * 模板条目。`{title}` 会被替换成项目标题，让条目读起来像这一部作品的故事
   * 而不是通用范文——通用范文最容易被直接照抄。
   */
  beats: OutlineBeat[]
  /**
   * 是否按「章节树」组织。短篇为 false：方案明确要求「短篇模板不强制扩成
   * 章节树」，所以它只给一条完整弧线，不暗示要拆成很多章。
   */
  chaptered: boolean
  /** 推荐的作品类型。与 `work-type.ts` 的 id 对应，用于在弹窗里排在前面。 */
  forWorkType?: 'short' | 'long'
}

/**
 * 首批四个模板（方案指定）：短篇、三幕、悬疑/揭示、连载阶段。
 *
 * 措辞上刻意不写「第一幕」「第二幕」这类术语当条目正文——术语是给分析用的，
 * 不是给写作用的。每条都写成「发生什么」，作者能直接判断要不要。
 */
export const OUTLINE_TEMPLATES: OutlineTemplate[] = [
  {
    id: 'short',
    label: '短篇一条线',
    summary: '一件事、一个人、一个变化。适合 5000 字以内。',
    chaptered: false,
    forWorkType: 'short',
    beats: [
      { text: '开场：主角在做什么，日常里露出一个不对劲的地方' },
      { text: '扰动：那件不对劲的事找上门，主角不得不应对' },
      { text: '第一次尝试：用老办法处理，看似有效但留下了代价' },
      { text: '代价显现：老办法不管用了，主角必须改变做法' },
      { text: '转折：主角做出与开头不同的选择，故事由此定局' },
      { text: '收束：变化落地，最后一句回到开场那个日常' },
    ],
  },
  {
    id: 'three-act',
    label: '三幕结构',
    summary: '建立—对抗—解决。适合有明确对手或目标的故事。',
    chaptered: true,
    forWorkType: 'long',
    beats: [
      { text: '日常：主角所处的世界与它的规则，用一件小事演示' },
      { text: '裂缝：规则开始不成立，主角察觉到但还能应付' },
      { text: '第一幕转折：主角跨过无法回头的门槛，目标确立' },
      { text: '新世界的规则：主角学习在这里生存，结识或失去同伴' },
      { text: '中点：一次胜利或一次失败，让主角看清真正的对手' },
      { text: '代价累积：盟友动摇，主角的旧方法接连失效' },
      { text: '最低点：主角失去最重要的东西，旧身份彻底崩掉' },
      { text: '第二幕转折：主角带着新的认识做出决定' },
      { text: '终局对抗：用学到的东西正面对上对手' },
      { text: '解决：新秩序建立，代价被记住' },
    ],
  },
  {
    id: 'mystery',
    label: '悬疑 / 揭示',
    summary: '藏一个真相，让读者比主角早一点或晚一点知道。',
    chaptered: true,
    beats: [
      { text: '异常：一件不该发生的事发生了，被当作偶然' },
      { text: '第一处矛盾：两件小事对不上，主角记下了但没深究' },
      { text: '介入：主角有理由必须弄清，主动开始查' },
      { text: '错误的答案：主角得出一个能自圆其说的解释，读者未必信' },
      { text: '第二处矛盾：新证据打破上一步的解释' },
      { text: '代价：查下去会失去某样东西，主角仍然继续' },
      { text: '近在眼前：真相的线索早已出现过，此时才被重新理解' },
      { text: '揭示：真相比主角想的更接近他自己' },
      { text: '余波：知道真相之后，主角与身边人的关系变了' },
    ],
  },
  {
    id: 'serial',
    label: '连载阶段',
    summary: '分阶段推进，每一阶段都要能独立收尾又留钩子。',
    chaptered: true,
    forWorkType: 'long',
    beats: [
      { text: '第一阶段｜入场：主角进入新处境，规则与人物关系铺开' },
      { text: '第一阶段｜第一个目标：主角想要一件具体的东西' },
      { text: '第一阶段｜阶段收尾：目标以意外的方式达成或落空，留下第一个钩子' },
      { text: '第二阶段｜升级：赌注变高，原来的盟友变成变量' },
      { text: '第二阶段｜失控：主角的一次胜利带来更大的麻烦' },
      { text: '第二阶段｜阶段收尾：主角付出代价换来新的位置，钩子指向更大的对手' },
      { text: '第三阶段｜转向：主角发现自己一直理解错了一件事' },
      { text: '第三阶段｜总攻：把前两阶段积累的东西全部用上' },
      { text: '第三阶段｜收尾：主线结束，留下一到两条可以继续的线' },
    ],
  },
]

export function findTemplate(id: string): OutlineTemplate | undefined {
  return OUTLINE_TEMPLATES.find((template) => template.id === id)
}

/**
 * 把模板渲染成待填入大纲的文本。
 *
 * `{title}` 替换用项目标题；标题为空时退回「这个故事」，避免出现
 * 「《》的第一幕」这种残缺句子。
 */
export function renderTemplateBeats(
  template: OutlineTemplate,
  title: string,
): string[] {
  const name = title.trim()
  return template.beats.map((beat) =>
    beat.text.replaceAll('{title}', name || '这个故事'),
  )
}

/**
 * 判断模板与现有大纲的关系，供弹窗给出恰当的提示。
 *
 * 关键区分「空大纲」与「已有内容」：已有内容时绝不清空覆盖，只做追加，
 * 因为方案验收里写了「已有大纲/节点归属不被覆盖」。这条不能靠界面文案
 * 提醒，必须在数据层就不提供覆盖路径。
 */
export function templateInsertMode(existingCount: number): 'replace' | 'append' {
  return existingCount === 0 ? 'replace' : 'append'
}