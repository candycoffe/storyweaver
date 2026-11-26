# AI 写作「去 AI 味」与约束机制调研

- **调研日期**：2026-11-27
- **调研对象**：中文开源 AI 小说/网文工具、英文开源故事生成项目与论文、商业写作产品、约束/护栏框架、中文社区实操
- **方法**：6 路并行检索 → 14 个一手深读（README / 论文 / 官方文档）→ 汇总。每条结论标注来源与置信度。
- **置信度**：**高** = 读到官方一手页面或论文；**中** = 官方页面部分可达 / 二手转载；**低** = 社区经验或厂商单方面声明。
- **原始材料**：`research/ai-writing-raw.json`

---

## 0. 先给结论

1. **「AI 味」是五层问题**：词汇套话、句式节奏、结构模板、叙事视角/信息、情感与细节。只做“禁用词表”只能治最表层。
2. **有效做法高度一致**：把风格偏好编译成**可执行合同**（独立文风字段、正向化规则、真人样例、视角/时态/字数/结构），在**离生成点最近的位置**注入，再用**生成后体检 + 重写**闭环。
3. **结构约束比形容词禁令更有效**：细纲、场景卡、beat、“只写当前段/禁止收尾/禁止预示”，能同时压住套话、跑偏、注水和总结腔。LongWriter、NovelCrafter、AI_NovelGenerator 都靠这一层。
4. **多候选 + 规则过滤 + 重排**比“一次生成取第一个”稳定得多。Re3 每段生成 10 个候选，用连贯性/相关性重排器选优；gpt-author 先生成 10 个 plot 再择优精修。
5. **设定注入要“按需 + 有预算”**：Story Bible / Codex / Lorebook + 关键词/点名触发 + 超预算固定丢弃顺序。全量塞入会污染文风、提前泄底、爆上下文。
6. **商业产品把文风独立成字段**（Sudowrite 的 Style、NovelCrafter 的 System Message），并给 POV/Tense 硬设置；中文产品更多是“整篇检测 + 一键降 AI 味”的后处理（笔灵、蛙蛙工具）。
7. **中文社区的信号更贴近读者**：二元对照句式、三连排比、段末升华、情绪通篇均匀、破折号/冒号密集、比喻模板。但这些阈值多为个人经验，缺公开基线。
8. **检测器只能当参考**：特征不公开、会随模型版本漂移，DIPPER 类改写可以规避；不要把“过检测”当产品目标。
9. **对故事编织机**：现有文风合同是正确方向。下一步优先补 **生成后自动体检**、**样例闭环**、**近场注入**；其次 **多候选过滤/重排**、**场景卡合同**。

---

## 1. 「AI 味」到底是什么

### 1.1 检测器视角

- GPTZero 公开说明其早期核心是 **perplexity（困惑度）+ burstiness（突发性/句长方差）**，后来发展为深度学习多组件；Turnitin、Originality.ai 只公开架构级描述，完整特征不公开。**[高，厂商说明]** [GPTZero: How AI detectors work](https://gptzero.me/news/how-ai-detectors-work)
- 低困惑度 ≈ 用词高度可预测；低 burstiness ≈ 句长节奏均匀、像节拍器。这两点与读者说的“句子顺滑得过于标准”是同一件事的两种描述。
- 检测器不可靠：DIPPER 一类改写可以显著降低被检出率（arXiv:2303.13408，本次未深读）；静态词表会过期——英文 `delve` 在 2024 年被集中点名后频率下降，说明“AI 味”会随模型版本漂移。**[中]**

### 1.2 中文读者的四类可观察信号

| 层 | 典型信号 | 具体例子 | 可量化指标 |
|---|---|---|---|
| 词汇 | 万能过渡词、抽象大词、套话、助手腔 | 首先/其次/总之/值得注意的是；赋能/抓手/闭环；仿佛/不禁/五味杂陈/眼中闪过一丝/嘴角勾起；As an AI language model / 以下是 / 希望对你有帮助 | 每千字命中密度；项目级疲劳词表 |
| 句式 | 二元对照、三连排比、标点密集、句长均匀 | “不是 X，而是 Y”“不仅……还……”；三个并列成分；破折号/冒号/分号密集；连续 4 句都在 15–30 字 | 每千字次数；句长均值/方差；标点每千字频率 |
| 结构 | 总—分—总、三段式、段末升华、信息密度均匀、场景同等详细 | 每段结尾都升华；每个场景都写细、八百字不进正题；起承转合像教科书 | 段落收尾类型；场景字数分布；对话/叙述比例 |
| 叙事/情感 | 全知旁白、剧透腔、情绪直接命名、人物声音趋同、缺具体细节 | “他感到一阵悲伤”；作者知道的秘密人物也知道；所有人说话一个腔调；抽象大词落不到动作 | POV/人称违规；情绪词与动作比例；具体名词密度 |

来源：**[高]** [GPTZero: AI patterns](https://gptzero.me/news/ai-patterns)、arXiv:2412.11385（英文焦点词）；**[中]** CSDN《AI稿一眼假？先删这3类词》、[小红书黑名单（经什么值得买转述）](https://post.smzdm.com/p/a5rdzxxk/)、[今日头条网文 AI 词表](https://www.toutiao.com/article/7660142812301885958/)、[博客园句长实操](https://www.cnblogs.com/huangama/p/20280259)、[博客园“抽象情绪→可拍摄动作”](https://www.cnblogs.com/aigc-reduce-tools/p/23676565)、[新浪“段末升华”讨论](https://k.sina.com.cn/article_7879776356_1d5abd864068019v82.html)。

### 1.3 三条重要限定

1. **中文缺公开基线**。现有阈值（如“不是…而是…”每千字不超过 2 次、对话占比 30%）多来自自媒体经验，没有对照实验；要用 20–30 篇真人/AI 文本自行标定。
2. **“空气仿佛凝固”未必是 AI 专属**。它更像网文通用套话，社区把它当 AI 特征证据较弱；“仿佛/不禁/五味杂陈”更适合作为**疲劳词**而非“AI 检测词”。
3. **证据链要小心**。本次深读的一篇被广泛转引的“AI 味清单”文章，文末自标“本文由 AI 生成”——它只能证明读者观感，不能当作研究结论。**[高，原文核验]**

---

## 2. 去 AI 味的技术谱系（六层）

### L1 提示词与合同层

| 手段 | 代表做法 | 来源 |
|---|---|---|
| 文风独立成字段 | Sudowrite 的 Style 是独立短指令，官方称对 Draft/Write 文风影响最大，且不读取其他设定，避免被剧情稀释 | [Sudowrite 文档](https://docs.sudowrite.com/) **[高]** |
| 禁令正向化 | SillyTavern 官方提示指南明确“模型更容易执行正面指令”，把 `Do not decide what {{user}} says` 改成 `Write {{char}}'s responses in a way that respects {{user}}'s autonomy` | [SillyTavern](https://github.com/SillyTavern/SillyTavern) **[高]** |
| 真人样例 few-shot | Sudowrite Style Examples 最多 1,000 词作者原样段；SillyTavern 用 First Message / Example Messages 当风格锚 | 同上 **[高]** |
| 视角/时态硬设置 | Sudowrite 的 POV/Tense 作为硬设置注入 Draft/Write/Expand；NovelCrafter 用 `{scene.pov}`、`{novel.tense}` 变量；Re3 引号外出现 I/we/you 直接淘汰 | 各官方文档/论文 **[高]** |
| 近场注入 | KoboldAI 的 Author's Note 按深度插到倒数第 3 条 action 前（`andepth` 默认 3）；SillyTavern 的 Post-History Instructions 放在聊天历史之后、生成之前；比只在长 system 开头写一次更有效 | [KoboldAI](https://github.com/KoboldAI/KoboldAI-Client)、SillyTavern **[高]** |
| 只写当前段 | LongWriter 续写只输出当前段、不复述前文；NovelCrafter 只用 `NEVER` 禁止收尾/预示/越界，并要求 `STOP EARLY` | [LongWriter](https://github.com/THUDM/LongWriter)、[NovelCrafter](https://docs.novelcrafter.com/) **[高/中]** |
| 具体主题替代大类 | Sudowrite 官方建议把 `romance` 换成 `friends to lovers romance`，甚至不写 `romance` 这个词，以得到 least tropey 的结果 | Sudowrite 文档 **[高]** |

### L2 上下文与状态层

| 手段 | 代表做法 | 来源 |
|---|---|---|
| 唯一事实源 | Sudowrite Story Bible 固定八字段（Braindump/Genre/Style/Synopsis/Characters/Worldbuilding/Outline/Scenes）；NovelCrafter Codex；NovelAI Memory/Lorebook；KoboldAI World Info | 各文档 **[高/中]** |
| 触发式注入 | KoboldAI World Info 每条有 `key`/`keysecondary`/`selective`/`constant`，命中关键词才注入；Sudowrite Saliency Engine 按当前场景筛选人物/世界观 | KoboldAI、Sudowrite **[高]** |
| 上下文预算与丢弃顺序 | Sudowrite 超预算按固定顺序丢弃：Worldbuilding → Characters → 前章正文 → Outline 摘要 → Genre → Key Details → Tone → Style → 当前文前文 → 高亮文本；KoboldAI 超预算直接 `OverflowError` | Sudowrite、KoboldAI **[高]** |
| 分层摘要 | Re3 用 13B 模型对前几段写摘要，再按“相关设定→前文章节大纲→最近摘要→当前大纲→上一段原文”装配 | Re3 论文 **[高]** |
| 事实台账 | DOC 每个细纲条目绑定人物事实，用 NLI 判断新事实是否被旧描述蕴含，避免人设漂移；AI_NovelGenerator 把“已确认事实 / 未知 / 计划”分开，禁止把未来事件写成前情 | DOC 论文、AI_NovelGenerator **[高]** |
| 计划层级 | AI_NovelGenerator 雪花写作法：创意→全书设定→卷→篇→场景→章（goal/start_state/end_state/beats）；DOC 三层细纲树；LongWriter 段落计划表（main point + word count） | 各 README/论文 **[高]** |

### L3 生成控制层

| 手段 | 代表做法 | 边界 |
|---|---|---|
| 采样参数 | DOC 把 frequency penalty 设为 1，并按 0.98/token 指数衰减；KoboldAI 暴露 temperature/top_p/top_k/tfs/typical/top_a/repetition penalty 全套范围 | 只能降低重复，不能保证风格 |
| 结构化输出 | Outlines 用 Pydantic/JSON Schema/正则/CFG 在解码层把不合法 token 置 -inf；AI_NovelGenerator 用 Pydantic `extra=forbid` + 字段白名单 + 长度上限 | 需要可控解码；闭源 API 只能 JSON mode + 校验 |
| 多候选 + 重排 | Re3 每个大纲点生成 10 个候选，用微调的 coherence/relevance Longformer 重排器选优；gpt-author 生成 10 个 plot 再“挑一个或融合多个精华” | 成本 ×N；重排器需要训练或 LLM judge |
| 解码硬约束 | Outlines / guidance / CFG 能在语法层封死“以下是……”和总结尾巴 | 对 DeepSeek 这类 API 不可用；项目当前 provider 只传 `temperature` / `thinking`，没有 `logit_bias`/penalty（[providers.py:237](../backend/app/llm/providers.py#L237)） |

### L4 后处理与修订层

| 手段 | 代表做法 | 来源 |
|---|---|---|
| 机械清洗 | gpt-author 用正则删掉 `Here is...:` 引导句和代码围栏；LongWriter 清掉 `Paragraph N` 脚手架；KoboldAI 修弯引号、截断半句、压空行 | 各仓库 **[高]** |
| 规则过滤 | Re3 黑名单（`\nComment`、`copyright`、`Summar`、`POV`、`protagonist`）、段落前 10 词含冒号、与 prompt 的 Levenshtein ratio > 0.8、连续 5 词重复加罚 | Re3 论文 **[高]** |
| 审稿 agent / critic-rewrite | Constitutional AI：先按一条原则写 Critique 指出具体违规，再写 Revision；Webnovel Writer 九步流水线含 reviewer 多维审查 + Anti-AI 终检；Oh Story 分 full/lean/solo 三档审稿 | 论文/仓库 **[高]** |
| 生成后体检脚本 | Oh Story `check-ai-patterns.js` 扫 em-dash、trailer-ending、not-is-comparison、negation-parade、voice-contrast、cliche-density-tic；ainovel-cli 机械黑名单 + `anti-ai-tone.md` 语义判据 | 仓库 **[高]** |
| 成对偏好 | Constitutional AI 用 A/B 选择代替绝对打分；DSPy 用 metric 驱动 prompt 优化 | 论文/文档 **[高]** |

### L5 评估层

- **rubric 多维评分**：DOC 人工评估连贯性/相关性/有趣度（论文报告 +22.5% / +28.2% / +20.7%）；Webnovel Writer 从角色记忆、物资连续性、伏笔回收、大纲偏离、叙事节奏、情感弧线记录 observation，而不是只给通过/失败。**[高]**
- **自动指标**：故事编织机已有 `sample_stats`（字数/段落/句数/平均句长/比喻数/第一人称/感叹号/省略号），可直接扩展成全文体检。**[高，代码]**
- **盲评**：W4 计划的 3 个真实故事 + 5 项 rubric + 3 人盲评，是比“检测器分数”更可靠的最终标准。
- **检测器**：可作参考信号，不可作目标；特征不公开、会漂移、可被改写规避。

### L6 训练/偏好层（V1 不做）

- LongWriter 用 4,000 条长文偏好对做 DPO，强化“按字数要求写”。**[高]**
- Sudowrite 的 Muse 模型声称训练阶段“measure AI clichés”并系统性移除；文档没有给度量方法或词表，只能算厂商声明。**[低]**
- Constitutional AI 的 RLAIF 用 AI 反馈替代人类偏好标注，方法可迁移到文风原则，但需要训练管线。**[高，方法]**

---

## 3. 案例研究

### 3.1 中文开源项目

**Oh Story（oh-story-claudecode）** **[高]**
- 把去 AI 味拆成表达、叙事用笔、故事因果三层：先治电报体/套词/统一声口，再查详略失衡，最后核对人物选择与因果依据。
- `check-ai-patterns.js` 扫 em-dash、trailer-ending、not-is-comparison、negation-parade、voice-contrast、cliche-density-tic，输出行号、片段与改写方向。
- `banned-words.md` 维护词句信号索引（深吸一口气、眼中闪过一丝、嘴角勾起一抹、不禁、仿佛），命中后回上下文复核，不机械替换。
- 每章动笔前先补细纲（单元、目标情绪、本章标价、闭环状态、10 个情节点四列表），缺细纲或追踪状态异常先拦截。
- `追踪/_tracking-state.json` 记录作者真相/读者已知双时间线、伏笔、角色状态；写完脚本回写并扫半截断章、大纲词漏入正文与 AI 腔。

**ainovel-cli** **[高]**
- 内置机械黑名单（套句/疲劳词，`rules.SystemDefaults()`，commit 时确定性检查）加语义判据 `anti-ai-tone.md`，分别注入 writer 与 editor。
- 机械层保证“可复现”，语义层补“像不像人”，两层分开，避免把主观判断写成硬规则。

**InkOS** **[高]**
- 连续性审查从角色记忆、物资连续性、伏笔回收、大纲偏离、叙事节奏、情感弧线记录具体 observation，不把章节改成简单的通过/失败。
- 对写作者更有用的是“问题清单 + 原文坐标”，而不是一个分数。

**Webnovel Writer** **[高]**
- 写章流水线固定九步：预检 → 刷新 runtime contract → context-agent 生成写作任务书 → 起草 → reviewer 多维审查 → 润色/排版/Anti-AI 终检 → data-agent 提取事实 → CHAPTER_COMMIT。
- 把“写作任务书”和“事实提取”都做成显式步骤，适合长篇连载的稳定性。

**chinese-novelist skill** **[高]**
- 生成 `03-文风基准.md`，内含文风指纹、基准段落、AI 味负面清单，作为后续章节写作与润色的风格基线。
- 这是“样例 + 禁令”合并成一份可复用资产的典型。

**Novel Writing Framework** **[高]**
- 执行 8 条全局铁律：AI 句式控制、元话语禁令（正文不得出现“卷一/第 X 章/前文/后文”）、场景多样性（至少 5 个场景轮换）、长线钩子管理。

**AI_NovelGenerator** **[高，2026-11 重写版]**
- 先规划后写：雪花写作法把创意扩成约 3,000 字完整故事 → 一句话核心公式 → 全书设定 → 卷 → 篇 → 场景 → 章计划（goal/start_state/end_state/beats），正文阶段只把已定节拍写成具体行动和结果。
- 章计划在生成前钉死内容边界：`must_include`（最多 30 条）、`must_avoid`（最多 30 条）、`pov_character_id`、`target_word_count`。
- 用“按位置的事实”压住全知视角：作者知道的秘密不等于人物已经知道；人物判断只能用当时已知或本章过程获知的信息。
- 严格区分 design_plan / 计划终点 / 已发生事实，未提供的旧动态资料保持未知。
- 所有生成节点用 Pydantic/JSON Schema 收紧字段（`extra=forbid`、字段白名单、长度上限），代码先做候选校验再入库。

**Long-Novel-GPT** **[高]**
- 大纲 → 章节 → 正文自上而下扩写；生成时检索相关正文片段和剧情纲要，修改正文后同步更新纲要。
- 思路正确，但仓库无许可证且约一年未更新，工程参考价值大于直接使用价值。

### 3.2 英文开源与论文

**gpt-author** **[高]**
- 10 个 plot → 选最吸引人的 → `improve_plot`，用多轮筛选降低第一个想到的套路化剧情。
- 第一章走“学生初稿 → 导师重写”两遍：初稿要求开篇即高潮并含对白，第二遍要求远更详细、更长、更抓人、语言更通俗。
- 每章 prompt 都把用户给的 `writing_style` 原文用反引号重新注入；Claude 版还用 Assistant 预填锚定“二十段、词汇简单”。
- `remove_first_line()` 用正则删掉以 `Here` 开头、冒号结尾的引导句，Claude 版用 `split('```')[0]` 截掉围栏后的解释。

**Re3** **[高]**
- Plan → Draft → Rewrite → Edit 四阶段；每段续写按“相关设定（DPR 检索）→ 前文各节大纲 → 最近剧情摘要 → 当前大纲点 → 上一段原文逐字”装配。
- 每个大纲点生成 10 个候选，用 coherence 与 relevance 两个微调 Longformer 重排器选最优。
- 黑名单 + 与 prompt 的 Levenshtein ratio + 连续 5 词重复加罚，专门杀“分析腔/提示词回显/复读”。
- 视角硬约束：引号外出现 I/we/you 即淘汰；大纲格式不合格就重采样（最多 5 次）。

**DOC（Detailed Outline Control）** **[高]**
- 把一句 premise 递归扩成带场景与出场人物的三层细纲，再用 FUDGE 令牌级控制器在起草时把正文压向当前细纲条目。
- 事件强制写成 3–50 token 的陈述句；每个条目绑定 Scene 与 Characters；人物事实用 NLI 去重。
- 重要反例：控制过强会机械重复、`interesting` 之类的评价词被过度使用；DOC v2 已把细节控制器简化掉，说明这条路线工程成本高。**约束不是越硬越好。**

**LongWriter / AgentWrite** **[高]**
- 计划格式硬约束：每行必须是 `Paragraph N - Main Point: ... - Word Count: ...`，每段 200–1,000 词，必须覆盖全部指令。
- 每次续写只输出当前段，不复述前文；prompt 明确 `As this is an ongoing work, omit open-ended conclusions or other rhetorical hooks`，禁止每段总结/反问钩子。
- 串行续写把已写全文回灌；+Parallel 消融显示并行分段会让 Coherence 降 6%。
- 数据后处理清掉 `paragraph 1 / paragraph 2` 之类脚手架；DPO 强化字数要求。

**KoboldAI** **[高，旧版已停止维护，设计被 KoboldCpp 继承]**
- `Memory` 永远置顶（约 200 tokens），写主题/设定/冲突/主角；`World Info` 关键词触发；`Author's Note` 按深度插到最近几条 action 之前。
- 输入先规整成模型熟悉的格式（句末补空格、Adventure 模式 `.lstrip('>')`、Chat 模式统一加 `\n{chatname}: `）。
- 输出硬清洗：弯引号转直引号、截到最后一个句末标点、压空行、删特殊字符。
- `phrase bias` 的 `-inf` 是概率置零的硬禁，`you bias` 只是压低；两者按 token id 配置，换模型要重配。

**SillyTavern** **[高]**
- Author's Note 可指定插入位置与频率；Post-History Instructions 在用户消息之后发送，是模型生成前读到的最后指令，通常比 Main Prompt 优先级更高。
- 官方提示指南明确“模型更容易执行正面指令”；First Message / Example Messages 是 few-shot 风格锚。
- Prompt Manager 把 prompt 拆成可排序的块（role、position、order、triggers），可以只对某类生成发送某块。
- 官方提醒：聊天历史就是模型的 style guide，坏样例会被继续模仿；不满意的回复应重新生成，而不是接着往下写。

**Outlines** **[高]**
- 用 Pydantic/JSON Schema/正则/CFG 在解码阶段把不合法 token 的 logit 置 -inf；JSON 输出必须从 `{` 开始，模型没有位置写“好的，以下是……”或“希望这对你有帮助”。
- `Literal`/`Enum`/`Choice` 把字段收窄为封闭候选集；`constr`/`conlist` 给字段设长度与条数上限。
- 边界：只治格式层机器味，治不了套话、比喻雷同、情绪虚假；闭源 API 用不了解码约束。

**NeMo Guardrails** **[高]**
- 用 YAML + Colang 在 input/output/retrieval/dialog/execution 各阶段挂具名 flow；`self_check_output` 用独立 LLM 调用执行自然语言政策，`self_check_facts` 只准依据检索证据判断。
- 没有专门的“去 AI 味”能力；官方 output rail 只覆盖内容安全、越狱、PII、话题边界、事实性。
- 可借鉴的是**形态**：把“AI 味”做成生成后的独立审稿 rail，规则写成可判定负面清单，命中就拒稿重写或定向替换。

**Constitutional AI** **[高]**
- 把要消除的特征拆成可逐条检查的原则；批判与修订分两次生成（CritiqueRequest 只诊断，RevisionRequest 只重写）。
- 每条原则写成 A/B 选择题，用反馈模型对两个选项的 log probability 做软标签；16 条原则随机集成，比固定一条更稳健。
- 论文 6.1 明确说这套方法同样可用于改变写作风格、语气和人格；原则里可以直接写“不要太说教、不要居高临下、不要过度反应”。

### 3.3 商业产品

**Sudowrite** **[高]**
- Story Bible 固定八字段：Braindump / Genre / Style / Synopsis / Characters / Worldbuilding / Outline / Scenes & Draft；字段有依赖链（Synopsis 空则回退 Braindump）。
- Style 独立、手填，官方称对 Draft/Write 文风影响最大；Style Examples 最多 1,000 词真人样例；Match My Style 从作者已有作品反推 Style prompt。
- POV/Tense 硬设置（3rd limited/objective/omniscient、1st、2nd；past/present/future），第一人称还能指定具体角色。
- Saliency Engine 按当前任务筛选人物/世界观；超预算按固定顺序丢弃；生成卡上有 chiclets 显示本次实际纳入了哪些文档、各多少词。
- Scene 是 Draft 的原子单位：一个 Scene 限定一个地点/时间/视角，章节长度由 Scene 数量决定，不能直接指定字数。
- 硬上限：Write 1–6 张卡、每卡 50–1,500 词、Max Words 2,000；光标前最多 20,000 词；前序文档合计 20,000 词、最多回溯 25 篇。

**NovelCrafter** **[中，部分文档/模板为转载]**
- Codex 管人物、地点、物品与 lore，以 `{context.codex}` 注入；Scene Beats 把场景拆成逐条节拍，一次只准写当前 beat。
- 正文 System Message 内置文笔规则：主动语态、show don't tell、避免副词与陈词滥调、用对白推进事件、长短句交替、删填充词、不用 he/she said 标签而用动作/表情、对白独立成段、减少 trying/maybe。
- 续写模板连写 `NEVER`：不自行收尾、不以预示结尾、不写超出指令的后续、不脑补可能结局；并 `STOP EARLY`，不凑字数。
- 上下文只回灌近文：同场景且 POV 未变时接上一场景最后 650 词，再加当前点之前 2,000 词，不塞整章。
- 场景摘要模板强制 ≤50 词、现在时、第三人称、用名字不用身份代词、只写推动情节的动作。

**NovelAI** **[低，官方文档不可达，仅二手教程]**
- Memory 常驻上下文，用来维持世界观、角色、剧情术语的跨段一致；Lorebook 关键词触发注入；Author's Note 近场注入。
- 具体字段与深度参数未取得一手证据，引用时需以当前官方文档复核。

**中文商业产品**
- **蛙蛙写作** **[高，官方笔记]**：总纲 → 卷纲 → 章纲三级结构；卷纲一次最多规划 10 卷并可挂“前文卷纲”；章纲一次 1–20 章，可填上一章结尾，在补充要求里指定本阶段爽点节奏。
- **笔灵 AI** **[中，官方工具页]**：小说去 AI 味是独立后处理工具：上传 DOCX/TXT/Markdown，单次最多 10 万字，先检测再“一键降低 AI 味”，宣称 3 分钟完成。属于“生成后处理”路线，不是生成期约束。
- **秘塔写作猫** **[中]**：全文写作分阶段：先标题 → 生成 1 条或多条摘要供选择 → 编辑/增删/重组大纲 → 按大纲写正文；长文强制至少 1 条大纲。
- **彩云小梦** **[中]**：世界设定 + 人物词条（名称/性别/关系/描述）+ 小梦百科词条，续写时作为长期设定注入。
- **墨狐 AI / 豆包 / Kimi**：官网或写作功能文档不可达，本次未取得可用证据，不纳入结论。

### 3.4 约束框架的定位

- **NeMo Guardrails**：内容安全/事实性/话题边界强，文风要自定义 action。
- **Guardrails AI / Instructor**：结构 + 字段级质量（类型、范围、正则、语义），文风可写成 validator；适合“输出必须能入库”。
- **Outlines / guidance**：语法/结构硬约束，不约束语义和文风；适合本地模型。
- **DSPy**：不是运行时硬约束，而是用 metric 优化 prompt/示例；适合把“文风 rubric”变成可优化目标。
- **LangGraph evaluator-optimizer**：writer-editor-critic 循环的工程形态；停止条件、最大轮数、评审者偏差、成本上界都要自己加。
- **Constitutional AI**：训练期对齐方法，但“原则 → 批判 → 修订”的流程可以直接借到推理期。

---

## 4. 横向对比矩阵

| 项目 | 文风合同/样例 | 设定注入 | 结构/字数约束 | 多候选/重排 | 审稿/体检 | 硬约束 | 证据 |
|---|---|---|---|---|---|---|---|
| Sudowrite | Style 独立字段；≤1,000 词样例；POV/Tense | Story Bible + Saliency + 预算丢弃 | Scene 原子；1–6 卡；50–1,500 词/卡 | 无公开 | 无公开 | 字段/上限 | 高 |
| NovelCrafter | System Message 文笔规则；Codex | Codex 按 mention 注入 | Scene Beat；约 400 词；STOP EARLY | 无公开 | 无公开 | 模板变量/字数 | 中 |
| NovelAI | Author's Note（二手） | Memory + Lorebook（二手） | 未核实 | 未核实 | 未核实 | 未核实 | 低 |
| KoboldAI | Author's Note 深度注入 | Memory + World Info 关键词 | prompt 预算硬上限 | 无 | 输出清洗 | phrase bias -inf | 高 |
| SillyTavern | Author's Note / PHI / 样例 | World Info / 角色卡 | Prompt Manager 分块 | Swipe/Regenerate | 无 | 停止串/正则 | 高 |
| gpt-author | 每章回注 style；首章重写 | 全量前文回灌 | 章节数/字数下限 | 10 plot 择优 | 首章导师重写 | 格式解析 | 高 |
| Re3 | 上下文骨架 + 视角硬校验 | DPR 检索 + 摘要 | 大纲 3 点/每点 4 段 | 10 候选 + 双重重排 | 规则过滤 | 黑名单/Levenshtein | 高 |
| DOC | 起草 prompt 身份锚 | 三层细纲 + 人物事实 NLI | 树深 3/分支 2–5 | 10 候选 + 重排 | 人工评估 | FUDGE token 控制 | 高 |
| LongWriter | 只写当前段/禁收尾 | 全文回灌 + 计划 | 段落计划 + 字数预算 | 无 | 六维 judge | 格式硬校验 | 高 |
| AI_NovelGenerator | 输出纯正文；事实/计划分离 | 雪花层级 + 按位置事实 | 章计划 must_include/avoid/POV/字数 | 候选校验 | 审稿只出问题清单 | Pydantic/schema | 高 |
| Oh Story | 三层去味 + 词表索引 | 细纲 + 双时间线状态 | 细纲门禁 | 无 | 脚本扫描 + 三档审稿 | 脚本检查 | 高 |
| Webnovel Writer | 文风基准/负面清单 | runtime contract | 九步流水线 | 无 | reviewer + Anti-AI 终检 | 提交检查 | 高 |
| Outlines | 无 | 无 | schema/正则/CFG | 无 | 无 | 解码级 | 高 |
| NeMo | 无内置 | 检索 rail | 无 | 无 | self_check | 输出 rail | 高 |

---

## 5. 对故事编织机的启示

### 5.1 已经做对的

- **文风合同**（`style_contract.py`）：拆禁令、正向化、冲突检测、`render_contract` / `render_final_reminder`，方向与 Constitutional AI、SillyTavern 的“正面指令”一致。
- **三合一 AI 写作设置**：预设/规则/边界/参考文字/参考节点/参考设定卡，且“留空不参与”，符合“上下文按需注入”。
- **direction brief + relaxed_rule_ids**：把“本次方向”和“合同例外”分开，避免临时放宽污染长期合同。
- **`sample_stats`**：字数、段落、句数、平均句长、比喻数、第一人称、感叹号、省略号，已经是体检指标的雏形。
- **正文/旁白分离、故事事实隔离**：避免文学正文和口语旁白互相污染，也避免故事事实混进文风。

### 5.2 缺口与优先级

| 优先级 | 缺口 | 建议做法 | 调研依据 |
|---|---|---|---|
| **P0** | 生成后没有自动体检 | 在 `style_contract.py` 增加 `audit_text(text, contract)`：确定性检查禁用词、二元对照、三连排比、比喻密度、句长方差、段末升华、第一人称/感叹号、元话语、连续重复；在正文生成/润色返回时附带 `audit`，节点详情与正文页显示“命中项 + 原文坐标”，支持“按体检结果重写” | Oh Story `check-ai-patterns.js`、ainovel-cli 机械黑名单、故事编织机 `sample_stats` |
| **P0** | 样例闭环缺失 | 只有人工确认的段落才能进入 `writing_style.sample`；AI 草稿默认不入样例库；增加“设为样例”按钮与来源标记 | Sudowrite Match My Style / “junk in, junk out”；SillyTavern “历史就是 style guide” |
| **P0** | 合同只在 system 开头 + 末尾一句 | 保持 system 合同，但在 user 末尾用 2–3 条“本次最容易犯的规则”复述（现有 `render_final_reminder` 已是雏形）；长文（正文页整章）每 N 段重插一次 | KoboldAI Author's Note depth、SillyTavern PHI |
| **P1** | 候选只有生成，没有过滤/重排 | 生成 3 个候选后先做确定性过滤（禁用词、二元对照、第一人称外泄、prompt 回显、连续重复），再按“与当前路径连贯 / 与节点事件切题”排序；可先用 LLM judge，成本高再换小模型 | Re3 10 候选 + 双重重排；gpt-author 10 plot 择优 |
| **P1** | 节点没有“beat 合同” | 把节点 summary/core 扩展成场景卡：一句事件、地点、出场人物、POV、人物截至本节点已知事实；生成时只写当前 beat，禁止收尾/预示/新增关键物件 | LongWriter “只写当前段”、NovelCrafter Scene Beat、AI_NovelGenerator 章计划 |
| **P1** | 上下文无预算与丢弃顺序 | 定义固定装配顺序（故事事实 > 当前节点 > 当前路径 > 设定卡 > 文风 > 参考），每段设字数上限；超预算按顺序丢弃并在 UI 显示“本次注入了哪些” | Sudowrite 固定丢弃顺序 + chiclets；KoboldAI 预算硬上限 |
| **P2** | 事实台账缺失 | 把“已确认事实 / 未知 / 计划中的未来事件”分开注入；节点生成只用“截至本节点已确认”的事实，避免全知旁白与剧透腔 | AI_NovelGenerator facts/unknown、DOC 人物事实 NLI |
| **P2** | 没有成对偏好/盲评 | W4 的 3 故事 + 5 rubric + 3 人盲评；同一节点生成 A/B 两版，按随机原则做偏好选择并记录理由 | Constitutional AI A/B；DOC 人工评估 |
| **P2** | 没有作者声音锚点 | 除了“像某风格”，增加 1–2 段作者已认可样例作为 voice anchor；不要用抽象形容词 | Constitutional AI 的具体人物锚点；Sudowrite Style Examples |

### 5.3 不建议做的

- **不要把“过检测器”当目标**：特征不公开、会漂移、DIPPER 可规避；盲评与可解释指标更可靠。
- **不要在 DeepSeek API 上做 logit bias / 频率惩罚硬约束**：当前 provider 只传 `temperature` / `thinking`，强行加参数会 400 后回退（[providers.py:258](../backend/app/llm/providers.py#L258)）；禁词只能靠合同 + 体检 + 重写。
- **不要给每个节点都上 writer-editor-critic 多 agent**：成本与延迟不划算；把 critic 留给整章/导出前终检。
- **不要做全量 NLI / 知识图谱**：V1 用规则 + 摘要 + 状态文件足够。

---

## 6. 方法与局限

- 本次共启动 6 个检索 agent、15 个深读 agent；成功回收 6 个检索结果 + 14 个深读结果。**NovelAI 深读 agent 跑偏**（反复 `git clone` 仓库，日志到 1.8 MB），已停止，未取得其结构化结果。
- **没有完成独立的第二轮核实**：原计划的 3 个主题核实 + 1 个完整性批评因上述 agent 卡住而未启动。报告中的“高”置信度指“深读 agent 实际读到一手页面”，不等于“经过第二人复核”。
- **网络限制**：Reddit、知乎正文、NovelAI 官方文档、NovelCrafter 官方文档、docs.sudowrite.com 的部分页面在当前环境不可达；部分结论来自镜像、转载或二手教程，已在置信度中降级。
- **中文社区来源多为 2025–2026 自媒体/工具营销文**，存在商业推广动机；量化阈值（对话占比、破折号上限）没有公开基线，不要写成硬性科学结论。
- **产品文档与额度变化快**：调研时点为 2026-11-27，引用前需以产品当前界面复核。
- 本次未跑生成实测，无法给出“某手段降低 AI 味多少”的因果数字；这是后续 W4 盲评要补的。

---

## 7. 来源

### 中文开源
- [Oh Story（oh-story-claudecode）](https://github.com/zenstory-ai/oh-story-claudecode)
- [ainovel-cli](https://github.com/voocel/ainovel-cli)
- [InkOS](https://github.com/Narcooo/inkos)
- [Webnovel Writer](https://github.com/lingfengQAQ/webnovel-writer)
- [chinese-novelist skill](https://github.com/PenglongHuang/chinese-novelist-skill)
- [Novel Writing Framework](https://github.com/LAY-lgtm/novel-writing-framework)
- [AI_NovelGenerator](https://github.com/YILING0013/AI_NovelGenerator)
- [Long-Novel-GPT](https://github.com/MaoXiaoYuZ/Long-Novel-GPT)

### 英文开源与论文
- [gpt-author](https://github.com/mshumer/gpt-author)
- [Re3 论文](https://arxiv.org/abs/2210.06774) / [代码](https://github.com/yangkevin2/emnlp22-re3-story-generation)
- [DOC 论文](https://arxiv.org/abs/2212.10077) / [代码](https://github.com/yangkevin2/doc-story-generation)
- [LongWriter](https://github.com/THUDM/LongWriter)
- [KoboldAI](https://github.com/KoboldAI/KoboldAI-Client)
- [SillyTavern](https://github.com/SillyTavern/SillyTavern)
- [Outlines](https://github.com/dottxt-ai/outlines)
- [NeMo Guardrails](https://docs.nvidia.com/nemo/guardrails/about-nemo-guardrails-library/overview)
- [Constitutional AI](https://arxiv.org/abs/2212.08073)
- DIPPER：arXiv:2303.13408（未深读，仅用于说明检测器可被改写规避）

### 商业产品
- [Sudowrite 文档](https://docs.sudowrite.com/)
- [NovelCrafter 文档](https://docs.novelcrafter.com/)（部分可达）
- [NovelAI 二手教程](https://www.w3ccoo.com/novelai/novelai-editor.html)
- [蛙蛙写作官方笔记](https://wawawriter.com/notes/article/6ae82904034e9a8221b909f6)
- [笔灵 AI 去 AI 味工具](https://ibiling.cn/story-pass)
- [秘塔写作猫](https://xiezuocat.com/)
- [彩云小梦](https://www.xiaomengai.com/)

### 检测与社区
- [GPTZero: AI patterns](https://gptzero.me/news/ai-patterns)
- [GPTZero: How AI detectors work](https://gptzero.me/news/how-ai-detectors-work)
- [arXiv:2412.11385（英文焦点词）](https://arxiv.org/abs/2412.11385)
- [新浪“AI 味小说信号”](https://k.sina.com.cn/article_7879995964_1d5af323c068018mps.html)（文末自标 AI 生成）
- [CSDN《AI稿一眼假？先删这3类词》](https://blog.csdn.net/weixin_29046035/article/details/167336767)
- [CSDN《三步改掉 AI 味》](https://blog.csdn.net/Z_oioihoii/article/details/167395490)
- [博客园《让 AI 去 AI 味？》](https://www.cnblogs.com/huangama/p/20280259)
- [博客园《小说去 AI 味提示词实测》](https://www.cnblogs.com/aigc-reduce-tools/p/23676565)
- [今日头条《写网文千万别再用这些词》](https://www.toutiao.com/article/7660142812301885958/)
- [什么值得买转述小红书 AI 味黑名单](https://post.smzdm.com/p/a5rdzxxk/)
- [新浪“每段都强行升华”讨论](https://k.sina.com.cn/article_7879776356_1d5abd864068019v82.html)

### 本项目代码
- [style_contract.py](../backend/app/llm/style_contract.py)
- [context.py](../backend/app/llm/context.py)
- [generation_settings.py](../backend/app/llm/generation_settings.py)
- [providers.py](../backend/app/llm/providers.py)