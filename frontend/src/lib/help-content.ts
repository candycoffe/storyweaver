/** 使用说明：页面上的解释小字删掉后，统一放在这里。任务导向，不逐字段解释。 */

export interface HelpBlock {
  id: string
  title: string
  points: string[]
}

export interface HelpSection {
  id: string
  title: string
  intro?: string
  blocks: HelpBlock[]
}

export const HELP_SECTIONS: HelpSection[] = [
  {
    id: 'start',
    title: '第一次使用',
    intro: '按步骤顺序走一遍；每页只填最少的东西，其余可以后面补。',
    blocks: [
      {
        id: 'flow',
        title: '推荐顺序',
        points: [
          '项目设置：标题、灵感、一段语感样例、3 条绝对不要。',
          '大纲：先列出整个故事的走向（AI 生成或自己写），故事树会按它走。',
          '故事树：写开场节点，生成分支，选一条当前路径。',
          '正文：按当前路径读全文，单章编辑或 AI 重写。',
          '叙事台账：确认正文后自动记录事实、关系与伏笔。',
          '视觉设定：给主要人物/场景建视觉卡（长相、服装、三视图），分镜只引用这里。',
          '分镜：从当前路径拆镜头，改画面、旁白、提示词。',
          '导出：检查缺失项，下载 Markdown / JSON / zip。',
        ],
      },
      {
        id: 'minimal',
        title: '最少要填什么',
        points: [
          '标题必填；灵感可以只写一句话。',
          '语感样例贴一段目标正文，不要贴故事梗概。',
          '3 条绝对不要写你最不能忍的文笔习惯。',
          '故事事实、视觉设定都可以先空着，AI 生成后再改；先有人物再补视觉卡更省事。',
        ],
      },
    ],
  },
  {
    id: 'setup',
    title: '项目设置',
    intro: '这一页只决定「故事从哪来」和「文字什么感觉」。',
    blocks: [
      {
        id: 'story-facts',
        title: '故事事实',
        points: [
          '故事梗概、人物、世界、结局方向可以由 AI 生成，也可以手改。',
          '故事事实只写「故事里有什么」，不写句法、视角、标点、描写方式。',
          '没有正文时，「生成故事事实」只按标题、灵感、本次内容边界和素材重新规划。',
          '有正文时按钮变「同步正文」，只追加正文里有证据的新事实；没有新内容会直接提示。',
          '手动改故事事实保存前会先查正文冲突：以正文为准 / 只影响后续 / 去改正文 / 这是计划。',
          '故事事实折叠在「故事」卡片里，不用一次填完。',
        ],
      },
      {
        id: 'style-contract',
        title: '文风',
        points: [
          '文风默认折叠；只有标题和灵感必填，文风全部选填。',
          '7 个板块：类型/基调、视角/人称、语气、句法/节奏、用词/意象、对白、段落/场景；每块单选，禁止项多选。',
          '视角、段落、禁止项是硬约束；类型、语气、句法、用词、对白是软倾向。',
          '参考片段贴 3000 字以内；AI 匹配只从这里提文风，并截取 500 字样例。',
          'AI 匹配结果逐板块确认；确认后覆盖勾选板块，未勾选的保留当前。',
          '手动选出跨板块冲突会阻止保存；按提示改掉其中一个。',
          '语感样例可手改；AI 只在样例为空时填入。',
        ],
      },
    ],
  },
  {
    id: 'outline',
    title: '大纲',
    intro: '大纲是计划，故事树是实际写的；一条大纲由多个节点共同完成。',
    blocks: [
      {
        id: 'outline-generate',
        title: 'AI 生成大纲',
        points: [
          '「AI 生成大纲」读故事事实和已写内容，列出整部故事的走向，每条一句话。',
          '结果先预览、可以改；点「应用所选」回填草稿，再点「保存」才落库。',
          '已有的节点会顺便分到各条下面；每条显示已写几个节点，点节点名跳到故事树。',
          '故事树生成分支时会参考「当前条」和「下一条」；候选卡会标它属于第几条。',
          '节点详情里的「所属大纲」可以随时改；大纲是方向不是锁死，写偏了只提示，不拦你。',
        ],
      },
    ],
  },
  {
    id: 'tree',
    title: '故事树',
    intro: '树是可能性；当前路径才是会变成作品的那条线。',
    blocks: [
      {
        id: 'opening',
        title: 'AI 生成开篇',
        points: [
          '空树时可以「AI 生成开篇」，一次得到 3–5 个开场方案；也可以自己写第一个节点。',
          '开篇候选可以编辑、换一批；选中一个后它会成为根节点，其余 AI 候选自动删除。',
          '临时开端不计入节点数，也不会出现在正文或导出里。',
          '生成会参考故事圣经与标题/灵感；故事圣经还没生成也能用。',
          '已有开篇候选时点「自己写一个」，会先确认放弃这些候选。',
        ],
      },
      {
        id: 'candidates',
        title: '候选分支',
        points: [
          '生成分支：以当前节点为父节点，给出 3–5 个候选；顶栏可配置数量与附加要求。',
          '「从此分支」会直接为该节点生成 3 个候选，不再打开手动新建；想手写用「自己写一个」。',
          '选中一个 AI 候选后，同父级下未选、且没有子分支的其他 AI 候选会自动清理。',
          '人工候选、有子分支的 AI 候选、旧分支都会保留。',
          '旧分支可以随时再选中切回去；只有当前路径会进入导出。',
          '「标记结束」只是告诉 AI 这里可以收尾，不会锁死节点。',
          '一句话事件可以写 2–3 个节拍；正文会按这个事件链写。',
          '有大纲时，候选围绕大纲的「当前条」展开；选中后节点自动记住属于第几条。',
        ],
      },
    ],
  },
  {
    id: 'manuscript',
    title: '正文',
    intro: '只显示当前路径；编辑要手动保存，AI 结果先预览再替换。',
    blocks: [
      {
        id: 'ai-rewrite',
        title: 'AI 重写与写作方向',
        points: [
          '点 AI 重写会先打开「写作方向」：可以让 AI 按当前正文建议方向（可多选），也可以自己写或直接生成。',
          '方向与文风合同冲突时，你选：按合同执行 / 本次放宽 / 改方向。',
          '「本次放宽」只影响这一次生成，不修改项目设置。',
          '生成结果先预览；点「替换到正文」后仍需手动保存本章。',
          '树页的 AI 生成/润色会自动保存，并把旧正文记入历史版本；正文页是预览后再手动保存。',
        ],
      },
    ],
  },
  {
    id: 'bible',
    title: '视觉设定',
    intro: '只管「长什么样」：人物/场景/道具的视觉制作卡，分镜靠它保证跨镜头一致。',
    blocks: [
      {
        id: 'ai-generate',
        title: 'AI 生成设定',
        points: [
          '先建一张卡（类型 + 名字），再让 AI 补外貌、服装、三视图/多视角提示词。',
          'AI 只补画面可见特征；人物身世、性格、关系写在故事事实里，不在这里重复。',
          '参考图每张卡最多 3 张，jpg / png / webp，单张 ≤5MB。',
          '分镜里的角色/场景只能引用这里确认过的卡。',
          '连戏锁：给一套服装/标志物起个锁定词，提示词里原样粘贴，跨镜头才不会变形。',
        ],
      },
    ],
  },
  {
    id: 'shots',
    title: '分镜',
    intro: '把当前路径拆成一镜一图一段旁白；V1 不生成图片、视频或音频。',
    blocks: [
      {
        id: 'generate',
        title: '从当前路径生成分镜',
        points: [
          '一个镜头 = 1 张图 + 1 段旁白；没有时长字段。',
          '重新生成会替换现有全部镜头，操作前会二次确认。',
          '镜头可以手动新增、编辑、拖拽排序、拆分/合并。',
          '角色/场景引用来自视觉设定；空引用会降低跨镜头一致性。',
        ],
      },
      {
        id: 'visual-style',
        title: '画风',
        points: [
          '画风在分镜页设置，是项目级视觉语言；项目设置页不再编辑画风。',
          '预设 + 6 个字段：媒介/技法、光线/曝光、色彩/色调、构图/镜头、质感/后期、禁止的视觉习惯。',
          '画风会被分镜、设定卡生成与提示词读取；未设置时生成分镜会提示，但不阻塞。',
          'AI 生成画风卡只覆盖 AI 实际返回的字段；已有预设与参考图保留。',
        ],
      },
      {
        id: 'prompt',
        title: '镜头提示词',
        points: [
          '单个镜头可以生成正向/负向生图提示词。',
          '正向提示词包含画面、景别、光线、角色/场景一致性约束。',
          '负向提示词覆盖文字水印、畸形手指、低清晰度、画风不一致。',
          '模式 2/3 完整；模式 1 API 仅占位。',
        ],
      },
    ],
  },
  {
    id: 'export',
    title: '导出',
    intro: '只导出当前路径；Markdown + JSON；缺正文会标注。',
    blocks: [
      {
        id: 'check',
        title: '导出检查',
        points: [
          '检查故事事实、设定集数量、镜头数、缺正文节点、缺提示词镜头。',
          '缺正文不会阻塞导出，但会在 Markdown/JSON 里标注。',
          '可以先预览 Markdown，再下载 md / json / zip。',
          'zip 会包含设定集参考图。',
        ],
      },
    ],
  },
  {
    id: 'faq',
    title: '常见问题',
    blocks: [
      {
        id: 'faq-style',
        title: 'AI 不按文风卡写怎么办？',
        points: [
          '先看文风卡有没有冲突提示；手动组合冲突会阻止保存。',
          '再看参考片段或样例是否像梗概：样例只模仿粒度/句长/语气，不抄内容。',
          '再看这次的「写作方向」有没有和合同冲突；冲突时选按合同执行或本次放宽。',
        ],
      },
      {
        id: 'faq-direction',
        title: '方向冲突时选哪个？',
        points: [
          '按合同执行：方向中冲突的部分会被忽略，文字保持合同风格。',
          '本次放宽：只这一次临时放宽命中的规则，其他规则仍生效。',
          '改方向：回到方向输入，换一个不冲突的说法。',
        ],
      },
      {
        id: 'faq-candidates',
        title: '候选、旧分支、结束标记是什么？',
        points: [
          '候选：还没选的方向，不进当前路径。',
          '旧分支：走过但没选，保留作探索记录。',
          '结束：软提示，告诉 AI 这里可以收尾，不阻止继续加节点。',
        ],
      },
      {
        id: 'faq-bible',
        title: '故事事实、视觉设定、叙事台账怎么分工？',
        points: [
          '故事事实：人物是谁、人物关系、世界规则、结局方向——正文生成读它。',
          '视觉设定：单个角色/场景/道具长什么样（外观、服装、三视图、参考图）——分镜与导出读它。',
          '叙事台账：此刻谁在哪、持有什么、关系变化如何——正文与分镜都读它，且按节点生效。',
          '判断口诀：写「他是谁」进故事事实，写「他长什么样」进视觉设定，写「他现在在哪」进台账。',
        ],
      },
      {
        id: 'faq-export',
        title: '为什么导出提示缺正文？',
        points: [
          '当前路径上有节点正文为空；导出不会阻塞，但会标注。',
          '先在正文页补写，或回故事树用 AI 起草。',
        ],
      },
      {
        id: 'faq-duration',
        title: '为什么分镜没有时长？',
        points: [
          'V1 只做镜头拆分、画面、旁白和提示词；时长、转场、字幕、音频不在范围内。',
        ],
      },
    ],
  },
]

export function sectionForPath(pathname: string): string {
  if (pathname.endsWith('/setup')) return 'setup'
  if (pathname.endsWith('/outline')) return 'outline'
  if (pathname.endsWith('/tree')) return 'tree'
  if (pathname.endsWith('/manuscript')) return 'manuscript'
  // 叙事台账属于正文链路，帮助暂时复用「正文」章节。
  if (pathname.endsWith('/ledger')) return 'manuscript'
  if (pathname.endsWith('/bible')) return 'bible'
  if (pathname.endsWith('/shots')) return 'shots'
  if (pathname.endsWith('/export')) return 'export'
  return 'start'
}

export function searchHelp(query: string): HelpSection[] {
  const keyword = query.trim().toLowerCase()
  if (!keyword) {
    return HELP_SECTIONS
  }
  return HELP_SECTIONS.map((section) => {
    const sectionMatches = section.title.toLowerCase().includes(keyword)
    const blocks = section.blocks.filter(
      (block) =>
        sectionMatches ||
        block.title.toLowerCase().includes(keyword) ||
        block.points.some((point) => point.toLowerCase().includes(keyword)),
    )
    return { ...section, blocks }
  }).filter((section) => section.blocks.length > 0)
}