# 故事编织机产品优化与 Agent 上下文实施方案

> 版本：1.1（评审修订版）  
> 日期：2026-12-05  
> 范围：基于当前代码、既有产品建议与 Agent 上下文 GitHub 调研，制定可分期验收的实施计划。  
> 参考：[Agent 上下文管理 GitHub 调研](../research/agent上下文管理-GitHub调研-2026-12-05.md)、[Agent 化改造方案](Agent化改造方案.md)、[Agent 化实施状态](Agent化实施状态.md)。

## 0. 执行摘要

本方案按用户创作流程组织，不重建已有能力。现有故事事实、故事树、大纲、正文、台账、质量门禁、Agent Run/提案、ContextPack 和导出继续作为产品基础。

核心策略：

1. **先保护作品资产。** 完成草稿恢复、历史版本界面、正文搜索、完整项目备份与恢复。
2. **降低起步门槛。** 增加适配短篇/长篇和新手/熟练作者的入口、灵感整理与可选结构模板。
3. **强化长篇连续性。** 让作者和 Agent 能按分支、章节时点与来源回看关键事实。
4. **把 Agent 上下文管理作为独立但共用底座的工程线。** 不新建第二套故事正史，不直接引入通用记忆平台；先改进可追溯上下文、章节摘要和任务交接，向量检索由评测决定是否实施。
5. **所有 AI 修改都保留作者控制权。** 自动读取与生成草稿可以自主进行；正式正文、设定与大纲变更仍通过提案确认和现有保存事务。

### 优化目标

| 目标 | 目标值/验证方式 |
|---|---|
| 新手能启动 | 标准任务从首次进入到保存故事前提不超过 5 步、5 分钟；3–5 名同学/作者走查只收集定性反馈，不宣称统计显著提升 |
| 保护作者内容 | 草稿恢复、版本恢复、完整备份的安全场景验收 100% 通过；导入失败不得覆盖原项目 |
| 长篇检索可靠 | 标准检索集 Recall@5 ≥90%、难例集 ≥70%、无证据负例全部返回空；关键事实漏召回率按明确分母报告 |
| Agent 上下文透明 | 每个 Agent 草稿可追溯到上下文快照、来源版本和裁剪原因；作者可查看本次读取范围 |
| 保持文学质量 | 同一任务先建立手动基线；采用 5 项、1–5 分 rubric，事实冲突用 consistency_audit error 数并抽样人工校准 |
| 控制资源 | 每周约 25 小时、月预算 100–300 元；真实 Provider 评测单月封顶 100 元，额度耗尽即停；远程 embedding 默认关闭 |

### 优先级与估算口径

- **P0：** 数据安全、可恢复性和高频编辑阻塞。本期必须完成。
- **P1：** 核心体验与长篇连续性补强；P0 稳定后进入，按个人项目节奏分批做。
- **P2：** 增值和效率扩展，依作者自测和小范围定性走查决定。
- 估算采用工程人日（PD，1 PD = 8 小时），含实现与模块内自检；外部参与者和模型费用单列，另留 15% 集成缓冲。
- 按个人开发者每周约 25 小时排期；作者自测产品/设计，邀请 3–5 名同学或作者做无偿定性走查，不假设固定 QA/设计团队。

## 1. 当前基线、范围和边界

| 能力 | 当前状态 | 本方案的增量 |
|---|---|---|
| 项目设置与故事事实 | 已有灵感/主旨、故事事实、文风与生成设置 | 以创作类型与经验分流（**v1.7.0 已落地**）；把问答式构思做成可选路径（**v1.10.0 已落地**：灵感卡、随机组合、向导问答、AI 前提与局部重生成） |
| 大纲与故事树 | 已有 AI 大纲、节点归属、候选分支和路径切换 | 加可选模板（**v1.8.0 已落地**）与节拍卡（**v1.9.0 已落地**）；长篇故事线只读视图（**v1.11.0 已落地**） |
| 正文编辑 | 全篇阅读、单章编辑、手动保存和离开提醒 | 自动草稿恢复（**v1.3.0 已落地**）、专注与参考栏（**v1.7.0 已落地**） |
| 版本 | 最近 10 版数据与 API 已有 | 版本浏览、差异、复制和安全恢复界面（**v1.3.0 已落地**；「复制片段」未做） |
| 检索 | Agent 有限定路径的关键词检索，含历史版本 | 作者可用的全文检索/安全替换（**v1.5.0 已落地**）；上下文检索评测（**C4 已落地，长篇集已实测**） |
| 质量 | 已有冲突、lint、语义体检、AI 预览 | 按编辑目标组织检查与局部修改（**v1.6.0 已落地**；逐段采纳与 Agent 提案打通未做） |
| Agent | 正文续写纵切、Run/步骤/提案/来源已实现；当前 ContextPack 与 Agent context 有两条装配路径 | 统一 ContextBlock/Assembler，快照和来源可见（**C1 已落地**；「固定来源」UI 未做），按评测扩展检索 |
| 导出 | Markdown、JSON、交接 ZIP，面向当前路径 | 新增完整项目归档与导入恢复（**备份恢复 v1.5.0 已落地**；TXT/Markdown 导入未做），不与交接包混淆 |
| 项目列表 | 新建、打开、删除，显示节点/镜头数和更新时间 | 状态、标签、筛选、继续上次创作（**v1.7.0 已落地**） |

本期不做：账号/云同步/协作编辑、多 Agent、全面替换 Agent Runtime、强制叙事公式、AI 自动写入正式设定、独立图库/Redis/Postgres。四周约束下只交付选定纵切，不承诺本路线全部完成。

## 2. 总体实施阶段

| 阶段 | 范围 | 优先级 | 工程量 | 里程碑 |
|---|---|---:|---:|---|
| S0 基线与数据契约 | 用户自测基线、项目备份清单、schema 迁移版本、上下文与隐私契约 | P0 | 6–9 PD | M0：冻结验收集和数据语义 |
| S1 内容安全 | IndexedDB 草稿恢复、共享差异视图、版本 UI、搜索/安全替换、完整备份与临时库恢复 | P0 | 23–35 PD | M1：作品可找回、可搜索、可迁移 |
| S2 创作起步 | 类型/经验入口、灵感花园、故事构思向导、可选模板 | P1 | 13–21 PD | M2：从点子进入可编辑大纲 |
| S3 写作与长篇 | 专注/参考栏、局部 AI 编辑、故事线/节拍视图 | P1 | 17–27 PD | M3：长篇创作上下文可见、可定位 |
| S4 Agent 上下文线 | C0–C4：评测、统一契约/快照、摘要、handoff、检索治理 | P0/P1；M1 做 C0/C1/C4 | 27–42 PD | M1：上下文可见；M3：摘要与续接；向量另设门槛 |
| S5 管理与增值 | 标签/归档、导入、项目模板、目标/朗读、日度净字数快照 | P2 | 14–23 PD | M5：管理与习惯功能按需交付 |
| 集成与发布准备 | 迁移、仓库内回归脚本、限额模型评测、数据恢复验收 | P0 | 12–18 PD | M6：达到发布门槛 |

评审修订后的全量增强路线为 **112–175 PD**；按每周约 25 小时、含 15% 缓冲约 **41–64 周**。首个可讲版本 M1 包含 S0、S1、C0、C1、C4 和首轮集成，约 52–80 PD，含缓冲约 19–30 个实际工作周。向量召回另计 8–12 PD，只有达到评测门槛才启动。

## 3. 产品流程模块

### 3.1 起步入口：作品类型与创作经验

- **优先级/依赖/估算：** P1；依赖 S0；3–5 PD。
- **输入：** 标题、灵感、主旨，以及可选的作品类型（短篇/长篇或连载）和创作经验（引导/直接开始）。
- **步骤：** 定义两条可跳过的入口；短篇入口只提示核心人物、核心冲突、变化/结尾；长篇入口提示主线、阶段目标、支线；经验作者可直接进入现有页面。
- **输出/交付物：** 新建项目入口选项、默认流程配置、首次进入的下一步提示。
- **资源：** 1 名前端/全栈工程师，产品设计约 0.5 PD。
- **风险与应对：** 用户被类型标签限制；全部选项可跳过，结构只作引导，不影响底层数据。
- **验收：** 标准任务从首次进入到保存前提 ≤5 步、≤5 分钟；熟练作者可跳过向导；短篇用户可直接进入单节点/单稿并导出。

- **实施状态（v1.7.0 落地，v1.8.0 补盲评材料）：已落地。**
  - **两个字段，都可以是空串**：`projects.work_type`（`short` / `long` / `''`）+ `guidance`（`guided` / `direct` / `''`）。schema v5 迁移 `project_work_type_and_guidance`，`ALTER TABLE ADD COLUMN ... NOT NULL DEFAULT ''`——老项目一律落到「未表态」，**不推断**「没写大纲就是短篇」这类结论。
  - **「未表态」不是「要引导」**：`shouldShowGuidance()` 只在 `guidance === 'guided'` 时为真。方案要求熟练作者能跳过，若把空串当默认引导，每个老项目一打开就被塞一张提示卡，等于拿「没表态」当「同意」。
  - **取值用 `str | None` + 手工 validator，而不是 Literal**：`Literal` 会拒绝空串，而「选了短篇又想回到未表态」是有意义的操作。合法集合仍是那两个枚举值，非法值照样 422。
  - **结构只作引导，不进生成**：`work_type` 不参与任何 prompt 拼装，也不改节点/大纲的创建规则。短篇建 1 个节点、长篇建 5 个节点都不被拒；把一条项目从短篇改成长篇，节点数一字不动——E2E 直接钉住这两条。
  - **入口两处而非一处**：新建弹窗里选（可跳过），**项目设置页也能随时改**。跳过之后反悔是常事，没有地方改就等于把一次性选择变成永久标签。设置页的 `buildUpdatePayload` 对这两个字段直接透传空串而不是 `|| null`——`null` 会被后端当成「不改」，那样就永远清不掉。
  - **首次进入提示（`StartGuide`）的显示条件有三个**：选了 `guided`、有作品类型、**没有正文**。有正文之后自动退场——那时作者已经在写了，再教「先想清核心人物」是打断。关闭只是本会话不再出现（`useState`，不落库）：它是提示，不是需要记住的偏好。
  - **文案与方案原文逐字对齐**：短篇 = 核心人物 / 核心冲突 / 变化或结尾；长篇 = 主线 / 阶段目标 / 支线。E2E 直接断言这六个词各自出现，防止以后被顺手改成通用的「起承转合」。
  - **短篇的下一步提示里给了捷径**：「可以直接写一章正文；也可以先在大纲里列三五行」。方案验收要求「短篇用户可直接进入单节点/单稿并导出」，而导出检查对单章、零分镜不阻断——这条也在 E2E 里验了。
  - **测试**：`backend/tests/test_start_entry.py` 10 条（默认未表态、可跳过、设置/清空/非法值 422、类型不约束节点数、类型不进生成请求、老库补列）；浏览器 E2E `e2e/specs/start-entry.cjs` **36 项**（含「标准任务 ≤5 步」实测 5 步、「选了直接开始不出现提示」、「关闭提示不改项目设置」）。
  - **未做**：类型影响文风预设。（§3.2 灵感花园已在 v1.10.0 单独落地；按类型预置大纲模板已在 v1.8.0 的 §3.3 补上。）
  - **v1.8.0 补的盲评材料**（属 §9.2 验收前置，不是本节功能）：`scripts/build_blind_packet.py` 生成 `tests/eval/盲评包/`（每人独立编号、共用前情提要、空白评分表、答案键），`scripts/analyze_blind_scores.py` 读回分数算 Krippendorff α。**脚本不打分**，评测仍待真人。详见 `docs/人工文学盲评方法.md` §8。

### 3.2 灵感花园与故事事实向导

- **优先级/依赖/估算：** P1；依赖 3.1 和现有故事事实预览/保存流程；6–9 PD。
- **输入：** 一句话灵感、关键词、人物/场景碎片、可选类型和作者回答。
- **步骤：** 保存灵感卡；提供随机组合和“如果……会怎样”探索；向导每轮不超过 5–7 个问题；AI 生成 2–4 个不同方向的故事前提和人物目标/阻碍/代价草稿。
- **输出/交付物：** 可编辑、可归档的灵感卡；被作者选中的前提可预填故事事实草稿。
- **资源：** 1 全栈工程师 6–9 PD；邀请 3–5 名同学/作者做定性走查，不做统计显著性声明。
- **风险与应对：** AI 输出套路化或覆盖原始点子；保留输入原文、并列展示多个选项、支持局部重生成；未经作者选择不写入正式故事事实。
- **验收：** 可跳过 AI；中断后灵感仍保存；从任一候选进入现有逐字段预览/应用/保存流程；用户可以查看原始点子和 AI 改写的差异。

- **实施状态（v1.10.0 及之后）：四条验收全部通过——①可跳过 AI（记卡不碰模型）②中断后灵感仍保存（保存即落库）③从任一候选进入现有逐字段预览/应用/保存流程（前提 → 六字段草稿 → 复用 `GenerationPreviewDialog`）④原始点子和 AI 改写并列可见（原文在卡上、候选另开一份）。**
  - **数据契约**：`inspiration_cards`（`kind` = seed 灵感 / what_if 如果 / combo 组合；`content` 原文；`note`；`derived_from_json` 组合来源；`source` human|ai；`status` active|archived）。新表登记进 `PROJECT_TABLES`，由 `init_db` 的 `create_all` 自动建出，不动 `schema_version`。
  - **三条硬规则**（代码里都守着）：①**原文不动**——AI 前提候选另开一份，卡上的句子永远是作者写的；②**归档而非删除**——灵感的价值在于「当时想到过」，归档后不进默认列表与随机组合，数据留着可恢复；③**只有作者的选择才进故事事实**——这里不写项目的一句话故事、不写故事事实，采用只回填表单。
  - **随机组合不用 AI**（`POST inspirations:combo`）：把两张卡并置成「如果「A」，又遇上「B」——会怎样？」，纯确定性拼接，不调模型、**不写库**；作者觉得有用再自己存成一张 `combo` 卡。理由：模型介入只会把它改写成「一个完整的故事」，正是方案里「AI 输出套路化」的风险。`seed` 参数只给测试用，保证可复现。
  - **AI 前提候选**（`POST inspirations:premises`）：读故事事实 + 标题/灵感/主题/作品类型 + 最多 20 张 active 卡，给 2–4 条方向不同的前提（每条含 goal / obstacle / cost / uses），**只返回候选不写库**；不合格条目跳过并记进 `warnings`。
  - **局部重生成**（方案「支持局部重生成」）：候选里每条都有「换这条」——把**要换的那条 + 其余候选**作为 `avoid` 传回去，prompt 改成「只给 1 条新的、方向不得重复」，返回的单条原地替换。整批重来会把作者已经满意的几条一起冲掉，所以不做「全部重来」。
  - **前端**：设置页「故事」卡片里、「灵感 / 一句话故事」下方直接放灵感花园（不新增步骤）——记卡、行内编辑、随机组合（可存成卡）、AI 前提、归档；「设为灵感 / 填进一句话故事」都只回填上面的输入框，仍需作者点保存。
  - **前提 → 故事事实走既有流程**（`POST inspirations:premise:draft`）：把选中的前提展开成六字段草稿，直接塞进现有的「左旧右新、逐字段勾选」预览弹窗（`GenerationPreviewDialog`），点「应用所选」只回填表单。**不为灵感花园另造确认界面**——两套勾选语义迟早会不一致；这条对应验收里的「从任一候选进入现有逐字段预览/应用/保存流程」。
  - **向导问答**（方案「每轮不超过 5–7 个问题」）：`components/setup/inspiration-guide-dialog.tsx` + `lib/inspiration-guide.ts`。短篇 5 问、长篇 6 问（多问一次「阶段目标」——长线最容易塌的地方），未表态按短篇问，不逼作者先选类型。**全部可以不答**：只把非空答案存成卡，一条都不答时提交按钮禁用；答案的 `note` 记着「来自问题：…」。问题清单放前端，与大纲模板同一决策依据（固定文案、无查询/权限/一致性要求）。
  - **答案一次落库**（`POST inspirations:batch`）：整批一个事务，要么全成要么全不成——部分成功会让作者的问答缺一块而看不出来；上限 10 条（一轮 5–7 问留余量）。
  - **覆盖要确认**：`设为灵感` / `填进一句话故事` 会替换作者已写的一句话故事，因此不一致时先弹确认；取消则原文不动。方案把「AI 覆盖原始点子」列为本节首要风险，这里是它最直接的落点。
  - 测试：`backend/tests/test_inspirations.py` 19 条（新建即落库、空白拒收、归档隐藏但保留可恢复、跨项目 404、组合需两张且同 seed 一致且不写库、前提生成不写卡不改项目灵感、无卡时 422、前提草稿六字段且不写库、空白前提 422、规范化留痕、旧库补建、冻结表清单）；浏览器 E2E `e2e/specs/inspirations.cjs` 35 项（含向导 5–7 问与「先不问」、答案一次落库、覆盖确认、行内编辑、前提 → 六字段预览 → 应用回填、未保存前服务端不变）。
  - **未做**：灵感卡与前提进交接包、向导按已有故事事实出题。

### 3.3 可选大纲模板与节拍规划

- **优先级/依赖/估算：** 模板 P1；节拍卡 P1；依赖现有 OutlineItem/Node 归属；S3 依赖 S2 的大纲数据契约；4–7 PD。
- **输入：** 类型、作品长度倾向、现有故事前提；用户可选模板或空白。
- **步骤：** 首批只提供短篇、三幕、悬疑/揭示、连载阶段模板；模板生成的是可删改的提示条目；后续再为章节增加场景/节拍清单。
- **输出/交付物：** 结构模板数据、选择弹窗、按模板预填的大纲草稿；节拍字段先做轻量数据结构并支持导出。
- **资源：** 全栈 4–7 PD；作者自审模板措辞，可邀请同伴定性反馈。
- **风险与应对：** 模板被误认为成功公式；入口标注“参考骨架”，不自动判定违背模板为错误；允许自由大纲。
- **验收：** 用户可不选模板；模板可增删重排；已有大纲/节点归属不被覆盖；短篇模板不强制扩成章节树。

- **实施状态（v1.8.0）：已完成（模板部分）。**
  - 四个模板在 `frontend/src/lib/outline-templates.ts`：短篇一条线（6 条，`chaptered: false`）、三幕结构（10 条）、悬疑/揭示（9 条）、连载阶段（9 条）。选择弹窗 `components/outline/outline-template-dialog.tsx`，条目在弹窗内可直接改、删，再填入草稿。
  - **模板放前端而非后端**：它是固定文案与顺序，没有查询、权限或一致性要求；「选中即预览、可撤销」是纯前端行为。等模板需要按项目动态生成（读故事事实自动选模板）时再搬后端。
  - **「不选模板」是默认路径**：模板只在大纲页 header 与空态各加一个入口，AI 生成与手写两条路一字未改。E2E 单独验证了空态三入口并存。
  - **已有大纲只追加、不覆盖**：`templateInsertMode()` 在 `existingCount > 0` 时返回 `append`。不做成「问一下要不要覆盖」，是因为误点的代价不对称——覆盖会连带清掉节点归属（`node_assignments`），而这个损失在界面上看不出来。E2E 给第一条挂了真实节点，验证追加后归属仍在。
  - **短篇模板不拆章**：`chaptered: false`，条目里不出现「第几章」；弹窗对 chaptered 模板才显示「按章节推进」的说明。
  - **风险应对的落法**：弹窗标题是「用模板起个骨架」、描述写明「模板只是参考顺序，不是公式……不选也完全没问题」；填入后列表上方出现一次提示条，明说「不合用的直接删」。保存成功后提示条自动收起——落库后它已是作者确认过的大纲，不再需要这句提醒。
  - **未做**：模板导出、按作品类型自动推荐（目前只做排序，把匹配项排前面）。E2E `e2e/specs/outline-template.cjs` **28 项**。
  - **节拍卡数据契约（2026-12-06 补齐方案 S2 缺口）**：原方案只写「后续再为章节增加场景/节拍清单」，没有字段定义与验收标准——先补契约，再实现。
    - **实体**：`beat_cards`，挂在**节点**上（章节 = 节点）。一张卡 = 一行：**类型 + 一句话 + 可选补充 + 状态**。
    - **字段**：`id` / `project_id` / `node_id` / `order_index`（追加时排末尾）/ `kind`（scene 场景 / beat 节拍 / info 信息 / turn 转折 / conflict 冲突 / hook 钩子）/ `title`（≤60 字）/ `detail`（≤300 字）/ `status`（planned 计划 / done 已写 / skipped 略过）/ `source`（ai / human）/ `created_at` / `updated_at`。
    - **边界**：①节拍卡**不进正文 prompt**，不参与冲突检测与质量门禁——它是作者自己的规划视图，**不把规划变成约束**；②节点删除 → 外键级联删卡，项目删除同理；③新表必须登记进备份的冻结表清单 `PROJECT_TABLES`，否则备份静默漏数据；④不改 `schema_version`：新表由 `init_db` 里的 `Base.metadata.create_all` 自动建出，版本号只记需要搬数据或改约束的迁移——旧库打开后 `beat_cards` 会直接出现，无需 ALTER。
    - **接口**：`GET/POST /projects/{id}/nodes/{node_id}/beats`、`PATCH/DELETE /projects/{id}/beats/{beat_id}`；跨项目的节点或卡片一律 404。
    - **验收**：①手写可增删改，刷新后仍在；②顺序按 `order_index`，追加在末尾；③标题留空或超长 → 422；④节点删除后卡一起没了；⑤卡出现在项目备份里（冻结表清单断言）；⑥**节拍卡不影响正文生成结果**（本期只规划，不进 prompt）。
  - **实施状态（v1.9.0）：节拍卡完整落地。** 手写链路随 v1.8.0 发布，其余（导出、`detail` 编辑、AI 生成、顺序调整、窄侧栏适配）在 v1.9.0 补齐。
    - 后端：`models.BeatCard`、`schemas`（`BeatCardCreate/Update/Read`、`BeatList`、生成与应用契约）、`services/beats.py`、`routers/beats.py`（4 个作者端点 + 2 个 AI 端点）、`llm/beats.py`（提示词）；新表登记进 `PROJECT_TABLES`（顺序与 `Base.metadata.sorted_tables` 一致）。
    - 前端：`api/beats.ts` + `components/tree/beat-cards.tsx` + `components/tree/beat-generate-dialog.tsx`；节点详情里紧跟「所属大纲」下方——加卡（含补充）、改状态、编辑标题与补充、删卡、AI 生成，空态有提示。
    - **导出（方案 §3.3「支持导出」）**：Markdown 导出与 JSON 导出（`story.beats`）都带上节拍卡，交接包 `story.md` 同样带，`manifest.counts.beats` 记张数；口径与「只导当前路径」一致——不在当前路径上的节点，它的卡不进包。
    - **AI 生成按「先预览、再应用」**：`beats:generate` 只返回预览，一条都不写库；`beats:apply` 落作者勾选的条目，**来源不由客户端决定**——单卡创建端点固定 `human`，应用端点固定 `ai`；注意应用端点收的是客户端提交的条目，它标的是「经 AI 生成流程落库」，不是内容来源的证明。模型返回的不合格条目（类型不认识、标题为空、超长）跳过并记进 `warnings`，不静默吞掉。
    - **顺序可调（2026-12-06 补）**：`POST .../beats:reorder` 收**整份顺序**（必须恰好是该节点当前全部卡的 id）。传整份而不是「上移一位」：幂等、可重试，也不怕两端对当前顺序理解不一致。少传一个 id 会让那张卡掉到末尾、多传一个说明前端拿的是过期列表——两种都直接拒绝（409 `BEAT_ORDER_STALE`），重复 id 报 422 `BEAT_ORDER_INVALID`。落库后 `order_index` 归一化为 0..n-1，不留空洞；导出跟着新顺序走。界面每张卡有「上移 / 下移」，首末位按钮各自禁用。
    - **窄侧栏适配（2026-12-06 走查发现）**：节点详情侧栏最窄 280px，节拍卡原来把「徽标 + 标题 + 状态 + 编辑 + 删除」挤在一行，标题被压成一个字、补充文字溢出 93px。改成两行结构（标题独占一行可换行、状态与操作另起一行 `flex-wrap`）；同一次走查还发现**正文字段那排按钮**（设为样例 / AI 起草 / 润色 / 改选中段）在 280px 下横向溢出 93px 且是既有缺陷，一并加 `flex-wrap` 修掉。E2E 固化了「280px 下无横向溢出 + 标题仍完整」两条断言。
    - 测试：`backend/tests/test_beats.py` 9 条 + `test_beats_export.py` 5 条 + `test_beats_generate.py` 7 条 + `test_beats_reorder.py` 6 条 + `test_beats_legacy.py` 1 条（drop 表后实测 `init_db` 会补建）；浏览器 E2E `e2e/specs/beats.cjs` 29 项。
    - **未做**：节拍卡进交接包的故事线视图、跨章节移动节拍、节拍卡与大纲条目的联动、AI 生成前的写作方向选择。

### 3.4 长篇故事线与连续性视图

- **优先级/依赖/估算：** P1；依赖 3.3、大纲/树/台账只读接口；8–12 PD。
- **输入：** 当前分支路径、大纲归属、人物事实/关系、伏笔状态及来源节点。
- **步骤：** 先做只读列表/泳道视图；本期只按角色、大纲条目、节点或伏笔筛选，每项跳转正文证据。时间轴/故事线实体后续再建；推断时间必须标注推断。
- **输出/交付物：** 长篇故事地图、未回收伏笔与节点覆盖面板。
- **资源：** 全栈工程师 8–12 PD；交互由作者自测，邀请同学做定性走查。
- **风险与应对：** 自动推断时间线造成错误确定性；先展示来源和状态，推断标成待核对，视图本期只读。
- **验收：** 分支过滤无串线；事实可跳转来源；计划/推断/已确认状态可区分；30 条以上大纲可滚动使用，窄屏提供列表替代。

- **实施状态（v1.11.0）：只读故事线已落地；时间轴实体仍未建。**
  - **数据**：复用现有大纲 / 路径 / 台账，**不新建表、不调模型、不写库**。一个端点 `GET /projects/{id}/storyline` 返回路径、大纲覆盖、有效事实/关系、未回收伏笔与计数。
  - **不推断时间线**（方案列的首要风险）：每条事实/伏笔只显示它自己记录的来源节点与「第几章」；没有来源就写「来源未知」，不替模型补。
  - **分支不串线，但标注而非删除**：`ledger.valid_at_node` 有一条既定设计——「边界节点不在当前路径上时不限制：分支切换不应让旧事实凭空失效」。所以视图给每条算 `on_path`，**默认只显示当前路径的**，并提供「显示其他分支的条目」开关。为一个只读视图去改全局失效语义会连带影响正文生成的上下文，不值得。
  - **状态可区分**：事实按 `confidence` 显示「已确认 / 推断」（注意取值是 `fact` / `inferred`，不是 confirmed）；关系显示「真实关系 / 演戏中」；伏笔显示「计划 / 已埋」，到计划回收点的额外标「到期」。
  - **覆盖面板**：路径节点数、缺正文数、大纲未覆盖数、未回收伏笔数与到期数；大纲列表 32 条实测可滚动，窄屏（480px）无横向溢出。
  - **跳来源**：节点标题即链接，指向 `/tree?node=<id>`。
  - **按角色筛选**（方案原文列为筛选维度之一）：`characters` 来自当前路径上的事实主体与关系两端，**只收 `on_path` 的条目**——跨分支仍有效的旧事实不算「这个分支上的角色」，否则默认视图藏了事实、却给出一个只为岔路存在的名字 chip，等于从筛选维度串线。名称排序输出：`created_at` 只精确到秒，同秒多条的顺序由随机 uuid 决定，不排序会让 chips 每次刷新都换位置。
  - 测试：`backend/tests/test_storyline.py` 11 条（路径顺序、缺正文、跨分支 `on_path`、角色清单不含岔路、事件带关联人物、来源节点与序号、推断可区分、大纲覆盖、伏笔到期、空项目、404）；浏览器 E2E `e2e/specs/storyline.cjs` 29 项。
  - **未做**：时间轴/故事线实体（方案明确「后续再建」）、泳道按时间排序（本期不推断时间，所以不做）。

### 3.5 正文草稿自动恢复

- **优先级/依赖/估算：** P0；依赖正文编辑器和 base hash；4–6 PD。
- **输入：** IndexedDB 草稿、project_id、node_id、tab_session_id、开始编辑时正文 hash 和保存状态。
- **步骤：** 停顿后写入 IndexedDB，key 含 project_id、node_id、tab_session_id；加载节点时比对正式正文 hash；未完成草稿可恢复、用共享差异组件比较或丢弃；同节点多标签草稿分开保留，配额异常时提示；手动保存仍经共享内容保存服务。
- **输出/交付物：** 草稿恢复提示、冲突比较、按项目/节点隔离的本地草稿。
- **资源：** 1 名前端/全栈工程师 4–6 PD；作者按浏览器重启/崩溃恢复清单自验。
- **风险与应对：** 自动草稿绕过台账/版本事务；草稿只作临时恢复层，不写正式 Node.content；异步写入失败要显示状态。
- **验收：** 重启后可恢复最后一次落盘草稿；正文已变化时不覆盖；多项目/多标签草稿互不串用；删除节点/项目后清理孤儿草稿。

- **实施状态（v1.3.0）：已落地；浏览器级验收有缺口，见末条。**
  - 存储：`frontend/src/lib/draft-store.ts`，IndexedDB，主键是 `project_id + node_id + tab_session_id` 的确定性拼接。`tab_session_id` 放进 key，是为了让同一节点在两个标签页各写一半时两边都留得住——方案要求「冲突时都保留供作者选择」，所以不做自动合并，也不按时间取最新（那等于替作者丢稿）。
  - 草稿记录里存 `baseHash`（开始编辑时服务端正式正文的 hash），保存时作为 `base_content_hash` 交给共享保存服务；与正式正文完全一致时不写新草稿，草稿真正过时才清。
  - **恢复 = 填回编辑器，不是覆盖服务端**：`components/tree/draft-recovery.tsx` 从不调用保存接口，只 `onRecover(content)`，由上层走自己的保存通道。恢复本身不写库——但「正文已变化时不覆盖」不能只靠这一条：落库时用的 `base_content_hash` 取自页面当前加载的正文，草稿若基于更早的版本，保存会**通过**乐观锁并盖掉较新的正文。这正是下面第 2 条要补的。
  - 差异比较复用 §3.6 的共享 `TextDiffView`；丢弃要二次确认并说明「草稿不在服务端留存」。多标签草稿并列列出，不自动选边。
  - 配额异常（`QuotaExceededError` / `NS_ERROR_DOM_QUOTA_REACHED`）降级为提示条而不是静默失败；节点/项目删除后由 `pruneOrphanDrafts()` 清理孤儿草稿（`pages/tree-page.tsx` 在路径变化时调用）。
  - **2026-12-06 补 E2E 时发现并修掉的三处**（`e2e/specs/draft-recovery.cjs`，用持久化上下文做**真浏览器重启**）：
    1. **跨项目丢稿**：孤儿清理原先只传「当前项目 id + 当前项目节点 id」，`pruneOrphanDrafts` 把「节点不在清单里」一律判成孤儿——打开任意项目的树页都会把**其他项目**的草稿删掉。现在节点清单按项目分开给（`liveNodeIdsByProject`），没给清单的项目只按「项目还在不在」判断；树页传全部项目 id + 当前项目的节点清单。
    2. **基于旧版本无提示**：草稿里的 `baseContentHash` 一直存着却没人用。正文在草稿之后被改过时，恢复再保存会盖掉较新版本，而界面只显示「有草稿可恢复」。现在恢复组件比对 hash，出现「正式正文在这份草稿之后被修改过」提示，恢复要二次确认；被覆盖的版本仍在版本历史里。
    3. **重启后没有恢复入口**：浏览器重启后 `sessionStorage` 清空，旧标签页的草稿落到「另一个标签页」栏，而那一栏原先只显示时间与字数、没有恢复按钮——验收「重启后可恢复最后一次落盘草稿」实际不成立。现在每条都带「恢复到编辑器」（只填编辑器，不删任何一份）。
  - **未做**：无（本节四条验收均已有浏览器级断言）。

### 3.6 正文版本浏览、比较和恢复

- **优先级/依赖/估算：** P0；依赖已有最近 10 版 API；3–5 PD。
- **输入：** NodeRevision 列表、当前正文、目标章节。
- **步骤：** 先提供共享文本差异组件；显示时间、字数和首句预览；比较旧版与当前版；复制片段或将旧版恢复为新的正式版本。
- **输出/交付物：** 版本历史面板、逐段差异、恢复确认。
- **资源：** 前端工程师 3–5 PD。
- **风险与应对：** “恢复”误删新稿；恢复永远产生新版本，不删除历史；恢复前显示差异和目标版本日期。
- **验收：** 最多 10 版正确排序；版本内容与 API 一致；恢复会新增一版且原版仍可查看；空正文/长正文差异渲染稳定。

- **实施状态（v1.3.0）：已落地。**
  - 面板 `components/tree/revision-history.tsx`：最近 10 版按时间排序，每条显示版本号、时间、字数、首句预览与「相对当前正文」的增删行数；与当前正文相同的版本单独标出并禁用恢复，避免「看起来都能恢复」。
  - 差异复用共享组件 `components/common/text-diff-view.tsx` + `lib/text-diff.ts`。确认框里的增删行数、列表徽标与差异视图用的是同一个 `diffLines`，不会出现「提示说改了 3 行、展开是 5 行」。只比「这一版 → 当前正文」，不做任意两版互比（10 个条目会有 90 种组合）。
  - **恢复是「再写一次」**：`useRestoreRevision` → 共享 `content_save`，当前正文变成新版本，旧版本仍留在列表里，所以恢复本身可再撤销；恢复前先显示差异与目标版本日期。
  - **未做**：方案里的「复制片段」入口（只做了恢复）；空正文/长正文的差异渲染没有专门用例。

### 3.7 作者全文搜索与安全替换

- **优先级/依赖/估算：** P0；可复用现有节点与修订查询，依赖统一项目/分支范围；4–6 PD。
- **输入：** 关键词、当前路径/所有分支/历史版本筛选。
- **步骤：** 返回章节、上下文片段、版本和分支；替换预览后按节点保存并生成 batch_id。纯字面替换跳过同步 gate，后台限并发同步台账；发生冲突则停止后续项并给出部分成功报告，一键撤销成功项。
- **输出/交付物：** 全文搜索面板、匹配定位、替换预览和逐节点保存报告。
- **资源：** 全栈工程师 4–6 PD。
- **风险与应对：** 子串误替换、误改非活动分支；默认只搜索当前路径；替换必须预览，避免跨版本静默改写；逐节点复用版本保存服务。
- **验收：** 中文专名、标点和多命中正确；取消不写库；每项有 revision/hash/ledger 状态；一键撤销通过共享保存服务创建新 revision；10 万行级 fixture 下当前路径 P95 <1 秒、全分支+历史 <3 秒。

- **实施状态（v1.5.0）：已落地。**
  - 检索：`services/text_search.py` + `routers/search.py` + `pages/search-page.tsx`。范围三选一（当前路径 / 所有分支 / 全部含历史版本），**默认当前路径**——方案把「误改非活动分支」列为主要风险，默认值就是那道闸。
  - 替换：`services/batch_replace.py` 先 `preview_replace` 出预览，再 `apply_replace` 逐节点保存并生成 `batch_id`；每项记前后 hash、revision 与 `ledger_job_id`，任一节点冲突即停止后续项并给出部分成功报告。
  - 一键撤销 `revert_batch` 走同一条 `save_content` 写回 `before_content`、创建新 revision、不删历史；撤销前逐项校验 `after_hash` 仍是当前正文——作者在替换后又改过这一章时，该项标失败要求人工确认，不替他丢改动。
  - 台账：纯字面替换用 `ledger_sync_mode="background"` 而不是 `gate`（gate 会为每一章阻塞等待，20 章的替换会像卡死）；`ledger_job_id` 落库，界面能显示每章同步状态并可重试。**跳过 gate 不等于「台账已验证」**，这一点写在模块头。
  - 性能：`tests/test_search_perf.py` 用 10 万行 fixture 断言当前路径 P95 < 1 秒、全分支+历史 P95 < 3 秒；`tests/test_text_search.py` 覆盖中文专名、标点与多命中。
  - **未做**：无（方案本节交付项均已落地）。

### 3.8 专注模式与参考栏

- **优先级/依赖/估算：** P1；依赖正文草稿状态稳定；4–7 PD。
- **输入：** 当前章节、关联大纲、故事事实和作者选择的参考项。
- **步骤：** 切换低干扰布局；提供可折叠只读参考栏；保留字数、自动草稿状态和保存入口。
- **输出/交付物：** 专注布局、参考面板和快捷键。
- **资源：** 前端工程师 4–7 PD。
- **风险与应对：** 隐藏保存状态使用户误以为已正式保存；始终保留明确的“草稿/已保存”状态和退出入口。
- **验收：** 键盘可进入/退出；编辑/切章/保存行为不变；参考栏不能误改 Canon；窄屏可切换为抽屉模式。

- **实施状态（v1.7.0）：桌面端已落地。**
  - **专注模式不是「全屏无 UI」**：方案把「隐藏保存状态让用户误以为已保存」列为主要风险，所以专注态保留一条吸顶状态条——章节名、字数、「未保存的草稿 / 已保存」、保存按钮、退出入口都在。收起的只是页头、目录与纸张边框。
  - **快捷键三键分工**：`Ctrl/Cmd+Shift+F` 切专注（加 Shift 避开浏览器自带 `Ctrl+F`）；`Ctrl/Cmd+S` 保存本章（必须 `preventDefault`，否则弹「保存网页」）；`Esc` 退专注——但**有未保存修改或有弹窗时不接管**，交给已有的确认弹窗链路，避免两个机制抢同一个键。
  - **参考栏是硬只读**：没有输入框、没有保存按钮、没有「一键应用」。栏内一旦可编辑，它就成了第二份需要同步的故事事实，而项目已明确「设定只有一份，在设置页」。E2E 直接断言栏内 `input/textarea/select/contenteditable` 数为 0、无「保存」按钮，并比对接口读回的故事事实与写入时逐字节一致。
  - **参考栏内容按写作时的查看频率排序**：①本章在大纲里的位置（当前条 + 前后各一条，标注「本章」与「已写到第几章」）；②故事事实六字段；③**前情标题**（只给本章之前的，最后 5 条）。第三条故意不给后续章节——参考栏不该剧透。
  - **`referenceOpen` 与 `focus` 是两个独立开关**：早期实现里「退出专注」会顺手关掉参考栏，结果每次进出都要重新打开一次。现在互不影响。
  - **保存后参考栏不空**：`saveEditing()` 成功会退出编辑态，若参考栏只认 `editingNode`，保存瞬间整栏会变空——作者正看着设定，一保存就没了。改为 `editingNode ?? activeChapterId 对应节点`兜底。
  - **偏好存 localStorage**（`storyweaver.focus-prefs`）：专注开关、参考栏开关、参考栏宽度。存本地而不是后端，是因为这是「这个人希望屏幕长什么样」，不是项目数据；跨标签页用 `storage` 事件同步。读失败（隐私模式、写坏的 JSON）一律退回默认，不让正文页白屏。
  - **宽度可拖拽**（260–460px，手柄支持 `←`/`→` 键）；**窄屏切成抽屉**（带遮罩的全屏侧栏），方案验收的这一条由 E2E 在 480px 视口验证。
  - 布局从「固定两列 grid」改成 flex：参考栏宽度是用户拖出来的像素值，grid 的 fr 单位要在模板串里拼变量，flex 直接吃 `style.width`。
  - **测试**：浏览器 E2E `e2e/specs/focus-mode.cjs` **32 项**（含「参考栏内没有可编辑控件」「故事事实未被参考栏改动」「参考栏不剧透后续章节」「窄屏切抽屉」）。无后端改动。
  - **未做**：参考栏里不能过滤/搜索故事事实（只按六字段顺序列出）；不能自己选「参考哪几条大纲」；不做打字机模式与背景色；移动端软键盘弹出时抽屉高度未专门适配。

### 3.9 局部 AI 编辑与编辑任务

- **优先级/依赖/估算：** P1；复用 AI 预览、复检、Agent 提案；5–8 PD。
- **输入：** 选中文本范围或章节、编辑目标、当前文风/约束。
- **步骤：** 先让作者选“诊断/改写”；生成局部建议；展示原文与建议差异；逐段采纳/忽略；执行既有冲突检查和保存。
- **输出/交付物：** 视角、对白、节奏、重复等编辑任务入口及局部提案卡。
- **资源：** 全栈工程师 5–8 PD；文学编辑意见以作者自评和无偿同伴反馈为主，不假设外聘资源。
- **风险与应对：** 修改边界漂移或稀释作者声音；始终保留原文、限制选区外改动、让作者提供文风示例；不通过高采纳率单一指标优化。
- **验收：** 未确认不写正式正文；使用 selectionStart/selectionEnd 锚定 textarea 选区；确定性 diff 发现选区外变化即拒绝采纳；提案保留来源和 base hash；作者可撤回或恢复版本。

- **实施状态（v1.6.0）：桌面端已落地；"逐段采纳/忽略"与 Agent 提案打通未做。**
  - 端点 `POST /nodes/{node_id}/content:local-edit`，请求带 `selection_start`/`selection_end`（字符偏移，对应 textarea 的 `selectionStart`/`selectionEnd`，不用行号——行号在软换行和 CRLF 下会漂移）+ `intent`（润色/精简/展开/对白/节奏）+ 可选 `instruction`。
  - **「选区外不许变」是构造上成立的，不是靠校验**：建议稿由 `content[:start] + suggestion + content[end:]` 拼回，选区外那两段就是原文切片。原先写的「拼回后比对前后缀」是同义反复（必然通过），已删掉——那种校验只会给人虚假的安全感。
  - 真正需要校验的是**建议稿自身**：空的、只有原文 30% 以下（截断或只回了说明）、超过原文 3 倍的（已经算整章扩写），一律拒绝并说明原因（`LOCAL_EDIT_OUT_OF_SELECTION`）。范围非法/选中空白/超过 2000 字另给专门错误码。
  - **上下文回显**是这类功能最常见的失效：提示词给了上文，模型就把上文一起抄进输出。`strip_context_echo()` 做**精确匹配**剥离（开头逐字等于上文末尾、或结尾逐字等于下文开头才剥），剥掉的部分本来就会被拼接原样还原，不丢作者的字；剥过会在响应里标 `echoed_context` 并在界面提示，免得作者以为被截断。提示词里另把上下文明确标成「仅供理解语境，不要重写」。
  - `preview=true`（默认）只回建议稿不写库；采纳走 `content_save.save_content` 并带 `base_content_hash` 乐观锁，与手动保存、版本记录、台账同步同一条通道。
  - 前端 `LocalEditDialog`：五种改法 + 补充要求 + 双栏 `TextDiffView`（复用 §3.6 的共享组件，只比**选中那段**——整篇 diff 会把选区外等长内容也画出来，反而看不出改了什么）。采纳只回填编辑器，仍需点「保存修改」才落库。
  - textarea 的 ref 要与 react-hook-form 共用：合并成一个 callback ref，否则任一方被覆盖——RHF 读不到值或选区读不到。
  - 未做：逐段采纳/忽略（当前是整段替换）、与 Agent 提案（`target_type=node_content`）打通、诊断模式（只给意见不改稿）、`selection` 之外的跨行范围语义（当前是纯字符区间，跨段落也能改）。
  - 测试：`backend/tests/test_local_edit.py` 16 条；浏览器 E2E 21 项（含「保存后选区外仍然一字未改」这条不变量）。

### 3.10 项目列表、归档和分类

- **优先级/依赖/估算：** P1；依赖项目列表 API；3–5 PD。
- **输入：** 项目状态、标签、最近编辑章节/时间、字数统计。
- **步骤：** 添加写作中/搁置/已完成状态和用户标签；筛选排序；卡片提供继续上次创作入口；归档与永久删除区分。
- **输出/交付物：** 可筛选的作品库、归档视图、最近位置跳转。
- **资源：** 全栈工程师 3–5 PD。
- **风险与应对：** 标签/状态成为额外负担；字段可空、默认自动提供“继续写作”，不强制分类。
- **验收：** 原有项目可迁移且默认状态明确；筛选组合稳定；归档项目可恢复；永久删除仍需二次确认。

- **实施状态（v1.7.0）：已落地。**
  - **数据**：`projects` 增 `status`（`writing` / `paused` / `done` / `archived`，默认 `writing`）+ `tags_json`（JSON 数组）；schema v4 迁移 `project_status_and_tags`。老库走 `ALTER TABLE ADD COLUMN` 带常量默认值，**已有项目一律落到 `writing`**——不猜、不因为三个月没动就自动归档。
  - **没加 CheckConstraint**：SQLite 不支持给已有列补约束，加了会出现「新库有约束、老库没有」的假象——测试在新库通过、线上老库不拦。取值的把关放在 API 层（`ProjectStatus` Literal），状态是纯展示分类，不值得为它冒整表重建的风险。
  - **筛选语义**：`status` 精确筛选；默认**不含归档**（归档的用途就是从列表收起），看归档需显式 `status=archived` 或 `include_archived=true`；`tag` 单标签精确匹配（大小写不敏感）；`q` 对标题/灵感/主旨做 casefold 包含匹配；`sort` 支持最近编辑/最近创建/字数最多/标题。
  - **`status_counts` 与 `tags` 永远是全库口径**，不受当次筛选影响。否则「切到写作中之后，筛选条上的『已完成 3』变成 0」，用户再也跳不回去——这是筛选条最常见的实现错误。
  - **关键词在内存里匹配而不是 SQL LIKE**：项目量级只有几十个，LIKE 在中文大小写与转义上会引入与前端搜索框不一致的行为；读出来统一 casefold 比对，两处语义完全同源。
  - **「继续上次创作」的落点**：`last_node_id`/`last_node_title` 取**当前路径末端**（不是最近修改的节点），`word_count` 是当前路径正文总字数（不含分支与候选）。三个字段一次批量算完：把全部节点读出来按项目分组在内存走链，而不是对每个项目调 `compute_active_path`（那是 N 次查询 × 每层一次 `session.get`）。
  - **归档 ≠ 软删除**：归档只改 status，数据一字未动，可一键恢复；DELETE 不看状态。若把归档做成软删除，DELETE 就变成「切成已删除」，用户想彻底清掉一个项目反而没路径，备份/恢复的「表清单冻结」语义也会跟着复杂。
  - **永久删除要手输项目标题**：归档与删除在卡片上相邻，误点代价不对称，多一道闸。取消则什么都不发生。
  - **测试**：`backend/tests/test_project_status_tags.py` 24 条（默认值与老库迁移、标签清洗、状态×标签×关键词筛选组合、字数与末章落点、归档恢复、删除不看状态）；浏览器 E2E `e2e/specs/project-library.cjs` **42 项**（含「切筛选后其他计数不变」「归档只改状态」「取消删除后项目仍在」）。
  - **未做**：批量改状态/批量打标签、标签重命名与合并、按标签建视图（收藏夹）、跨项目的全局搜索。

### 3.11 完整项目备份、恢复和外部稿件导入

- **优先级/依赖/估算：** 全项目备份恢复 P0（8–12 PD）；TXT/Markdown 导入 P2（另计 4–6 PD，纳入 S5）。
- **输入：** 项目数据库对象及冻结的表清单、所有分支、保留窗口内历史版本、设定/台账、Agent 会话/Run/提案/上下文快照、项目引用附件；外部 TXT/Markdown 文件。
- **步骤：** 定义带 schema 版本的完整归档格式；导出前校验关联完整；导入先解析、预览冲突和新旧版本；恢复写入临时 SQLite 文件，迁移并校验外键、checksum、附件映射后原子替换；失败保留原项目；TXT/Markdown 导入先按标题/分隔符预览章节映射。
- **输出/交付物：** 完整备份 ZIP/JSON、恢复流程、格式说明；P2 再交付 TXT/Markdown 导入预览。
- **资源：** 后端/全栈 8–12 PD 完成备份恢复；TXT/Markdown 解析另需 4–6 PD；作者用仓库内迁移清单和损坏包 fixture 自验。
- **风险与应对：** 导入部分成功造成项目损坏；采用临时 SQLite 文件完成迁移与分阶段校验，校验通过后原子切换，失败删除临时文件并保留原库；版本不兼容时禁止静默忽略字段，附件路径做安全校验。
- **验收：** Manifest 表级行数/checksum 往返一致；损坏/未知 schema 备份不改原库；默认另存为新项目并 remap 全部 ID/FK；交接包与完整备份有清楚区分。

- **实施状态（v1.5.0）：备份恢复已落地，TXT/Markdown 导入未做。**
  - 归档格式 `archive_version = "1.0"`：`manifest.json` + `data/<table>.jsonl` + `attachments/<相对路径>`。manifest 记 `format`（与交接包的 `storyweaver-handoff` 不同）、`schema_version`、`app_version`、`exported_at`、逐表 `rows`/`checksum`/`columns`、`omitted_tables`、附件统计。**表清单冻结在 `PROJECT_TABLES`（21 张）**，不随 `Base.metadata` 自动扩大——新表必须显式加进去，否则备份会静默漏数据；顺序断言等于 `Base.metadata.sorted_tables`。全局表 `app_config` / `applied_migrations` 记入 `GLOBAL_TABLES` 并写明省略理由。
  - **checksum 在 ID remap 之前校验**：恢复会把所有主键换新，remap 之后 hash 必然不同，所以比对只能发生在写入前。
  - **恢复流程**：解析 → 版本/列校验（只接受加列式演进）→ 附件完整性 → 灌进临时 SQLite 并 `PRAGMA foreign_key_check` → 通过后才动真实库。临时库故意 `foreign_keys = OFF` 再统一检查：开着外键插入时第一行坏数据就抛 `FOREIGN KEY constraint failed`，没有行级信息；关掉后能给出 `by_table` 分布和前 10 条 violations。
  - **插入顺序而非延迟外键**：`PRAGMA defer_foreign_keys` 在 pysqlite 的惰性事务下不可靠。改成按 BFS 父先子后插入；`nodes.parent_id` **不能**先留空再回填（`ux_nodes_one_root` 是 `(project_id) WHERE parent_id IS NULL` 的部分唯一索引），只有 `selected_child_id` 这类向下的自引用先写 NULL 再 UPDATE。
  - **ID remap 覆盖隐式外键**：`projects.active_node_id`、`narrative_facts.subject_id`、`llm_calls.run_id/step_id`、`ledger_sync_jobs.revision_id`、`batch_replace_items.*`、`agent_proposals.base_revision_id`、`revision_pins.ref_id`（多态，按 `reason` 判断指向），以及 JSON 内嵌 ID（`reference_images_json`、`character_ids_json`、`reference_bindings_json`、`source_refs_json`、`payload_json.draft_id`）和附件磁盘路径。漏掉任何一个，恢复出来的项目都会指向已不存在的行。
  - **§9.3 两条硬要求**：①覆盖式恢复**先自动备份**当前状态到 `backups/<project_id>/auto-<stamp>.zip`，备份成功才写入；②`ledger_sync_jobs`/`shot_plan_jobs`/`agent_runs` 的 pending|running|queued 等运行态**不恢复**，一律标为 cancelled 并写明 `LEDGER_SYNC_NOT_RESTORED` / `AGENT_RUN_NOT_RESTORED`，响应里的 `queue_resets` 如实回报条数并在界面提示。理由：旧 job 指向的执行上下文（进程、token 计数、重试计数）不随归档走，把它们标成 running 会让前端永远转圈。
  - 交接包与完整备份**不共用代码路径**：`load_archive()` 遇到交接包直接返回 `BACKUP_FORMAT_MISMATCH` 并说明「交接包是给人读的，不能恢复」。两者在导出页并列展示并附对照表，避免用户拿错。
  - 未做：TXT/Markdown 导入（方案后半段 P2，归入 S5）。当前 3.11 交付范围是备份与恢复。
  - **§9.3 两项附件治理已做（2026-12-06）**：
    - 参考图删除入口：`DELETE /setting-items/{id}/references/{filename}`（`routers/settings.py`）。三道护栏：被镜头引用时默认 409 `REFERENCE_IN_USE` 并列出镜头，`?force=true` 才连绑定一起解除（并把 `order` 补齐）；已锁定（`approved_at`）的镜头即使 `force` 也拒绝；**先提交数据库、再删磁盘**——反过来一旦回滚就会留下指向已删文件的引用。
    - 孤儿附件「先预览、再确认」：`GET /projects/{id}/attachments:orphans`（只读）与 `POST /projects/{id}/attachments:orphans:cleanup`（必须 `confirm=true`，且只删请求里列出的路径）。执行时**重算一次引用集**，预览之后被重新引用的文件跳过并报 `NOW_REFERENCED`；路径穿越、绝对路径、符号链接一律拒绝；删完收掉空目录（不动上传根目录）。
    - 「什么算被引用」只有一处实现（`services/attachments.py`），归一化规则与 `project_archive._referenced_attachment_paths` 一致并有交叉断言测试——备份按引用打包、清理按引用删除，两边漂移就会静默丢文件。
    - 前端：设定集页每张参考图右上角删除按钮（被引用时二次确认）；页头「清理孤儿附件」弹窗（预览 → 勾选 → 确认删除两步）。
    - 测试：`backend/tests/test_attachment_cleanup.py` 16 条；浏览器 E2E `e2e/specs/attachment-cleanup.cjs` 35 项。
  - **§9.3 第三项「项目删除级联清理磁盘附件」已做（2026-12-06）**：
    - `routers/projects.py` 的 `delete_project` 在数据库提交成功后收掉 `uploads/<project_id>/`（实现放在 `services/attachments.py` 的 `remove_project_dir`）。顺序是「先提交数据库、再删磁盘」——先删盘后提交失败，数据库里的引用会指向不存在的文件；反过来最坏只是留一个孤儿目录，还有孤儿清理兜底。
    - 三道护栏：`project_id` 只能是单个目录名（含 `/`、`\`、`.`、`..` 一律拒绝）；resolve 之后目标必须是上传根目录的**直接子目录**（挡掉软链接与嵌套路径）；**不动** `uploads/../backups/<project_id>/`——自动备份是删掉项目后唯一的找回途径。
    - 磁盘清理失败只记日志、仍返回 204：项目在数据库里已经没了，卡住删除只会让人以为项目还在。
    - 测试：`backend/tests/test_attachment_cleanup.py` 新增 5 条（删除后目录消失、别的项目与备份不受影响、清理失败仍 204、越界/空 id 拒绝、软链接拒绝）。
  - 测试：`backend/tests/test_project_archive.py` 33 条（manifest 往返、checksum 稳定性、导出确定性、损坏/篡改/坏外键/未知字段均不改原库、remap 全量覆盖、附件路径重写、zip slip 拒绝、覆盖前自动备份内容为覆盖前状态、执行队列不恢复运行态、冻结清单与 `sorted_tables` 一致）；浏览器 E2E 32 项。

### 3.12 P2 增值：目标、朗读、模板克隆与看板

- **优先级/依赖/估算：** P2；依赖保存、项目统计 API 稳定；5–9 PD。
- **输入：** 用户可选日/章/全书字数目标；正文；可复用项目配置。
- **步骤：** 提供可关闭的进度目标；浏览器朗读当前章；从项目复制配置但可选择不复制正文；按日度净字数快照展示每周作品净长度变化。
- **输出/交付物：** 目标进度、朗读控件、项目模板、轻量统计面板。
- **资源：** 前端/全栈工程师 7–12 PD，含独立日度净字数快照；统计图表按已选库实现。
- **风险与应对：** 游戏化指标增加压力、朗读语音质量因系统不同；全部可选，明确语音依赖浏览器/系统；先按作者自测和定性走查决定看板数据。
- **验收：** 目标可关闭；日度净字数变化来自独立快照，不从滚动保留的 revisions 推算；模板导入不覆盖现有作品；朗读支持暂停/继续，不上传正文。

## 4. Agent 上下文管理：独立实施方案

### 4.1 核心思路与调研结论

调研将上下文问题拆成四层，本项目分别处理：

| 层 | 问题 | 本项目策略 |
|---|---|---|
| L1 窗口内选择/压缩 | 单次输入超预算或重要事实被裁掉 | 继续复用 ContextPack 优先级和可追溯 manifest；先做章节摘要和渐进展开，不压缩文学正文 |
| L2 跨 Run / 跨会话记忆 | 新任务忘记已确认决定 | 正式作品事实继续以 Project/Outline/台账/Node 为 Canon；另存可审核的章节摘要/交接摘要，不自动写 Canon |
| L3 Run 状态恢复 | 多轮工具过程需要续跑/回放 | 保留现有 Agent Runtime、Run/步骤/消息；增加上下文快照和可解释交接，不迁移 LangGraph |
| L4 会话交接 | 新 Run 需要接着上一任务 | 使用带来源的 handoff 摘要和渐进披露，Agent 先读索引再按需展开 |

RAG 是 L1/L2 的取证机制，不是独立的故事记忆系统。检索只提供证据，不能把模型推断变成正史。现有 ContextPack 与 Agent context 是两条装配路径；C1 将 Agent 迁到统一 ContextAssembler。

**明确选型：**当前维持 SQLite + 自研 ContextPack/Agent 工具；暂不引入 mem0、cognee、Graphiti、LangGraph 或需要独立服务的通用 Memory Hub。先复用既有台账的有效期语义和 ContextPack。中文检索先以现有 LIKE/结构化过滤和人工标注集为基线；不假设 FTS5 默认适合中文，也不因流行度直接引入向量存储。

### 4.2 模块职责

| 模块 | 职责 | 输入 | 输出 |
|---|---|---|---|
| Context Policy | 规范本次项目/分支/目标节点、来源范围、权限与预算 | AgentRun、用户任务、目标节点 | 有版本的 ContextPolicy |
| Canon Resolver | 确定有效事实、关系、伏笔、计划、节点时点 | project、目标祖先链、台账、大纲 | 不含失效内容的结构化块 |
| Retrieval Service | 按范围查设定、正文、版本、摘要；保留来源定位 | 查询词/任务意图、policy | 排序后的证据块和 SourceRef |
| Summary Service | 生成节点状态摘要、较早章节索引和任务交接摘要 | 正文 revision、Run transcript、来源 | 版本化 derived summary |
| Context Assembler | 固定规则 + 正史 + 检索证据 + 当前对话，按预算组装 | 各模块结果、token/字符预算 | 实际上下文、ContextManifest、hash |
| Snapshot Store | 持久化上下文选择和精确版本证据，支持 diff/审计 | Assembler 输出 | AgentContextSnapshot |
| Agent Runtime | 决策、调用工具、恢复和预算控制 | Snapshot、消息序列、工具目录 | RunStep、草稿、提案 |
| Context UI | 展示本次读取范围、证据、压缩/丢弃项与旧上下文变化 | Manifest/Snapshot/SourceRef | 作者检查、固定或排除来源的选择 |

### 4.3 数据结构与兼容策略

新结构只保存派生上下文和审计信息，不替代正式故事数据：

**ContextPolicy（每次 Run 的不可变策略快照）**

- project_id、target_node_id、target_branch/path_ids。
- scope：默认 target_path；selected_branches 或 project_search 必须单次显式开启并记录授权。
- included_sources：canon、outline、settings、node_content、revision、summary、conversation_handoff。
- excluded_sources、retrieval_mode、top_k、budget_profile、policy_version。
- author_pins / author_excludes：作者固定/排除的来源 ID；本 Run 固定，不隐式跨 Run 延续。

**ContextBlock（唯一上下文块；Manifest 是其序列化形式）**

- block_id、kind、priority、label、source_type/source_id/source_revision。
- validity_from / validity_to 或对应节点时点；branch/path_id。
- included、dropped、truncated、reason、chars、estimated_tokens、content_hash。
- source_refs：正文 node_id、revision_id、start/end；台账/大纲条目 ID。
- temporary 标记区分一次性补丁、计划和正式 Canon。

**AgentContextSnapshot（建议新增表）**

- id、run_id、sequence、target_node_id、policy_json、manifest_json、context_fingerprint、prompt_version、created_at。
- 记录每次实际送给 Agent 的上下文选择与版本差异；不重复保存整本正文。
- 恢复需要的协议序列仍保存在 agent_messages；该快照不替代原始消息。

**ContextDocument（建议新增表，存派生摘要）**

- id、project_id、scope_type/scope_id、kind（chapter_state / arc_index / handoff）。
- source_revision_hash、content_json、source_refs_json、evidence_excerpt_json（每条摘要结论对应的不可变正文摘录，单文档最多 8 KiB）、status（current / stale / draft）、created_at。
- 派生摘要始终指回原始节点/版本；节点 revision 改变后标 stale 并异步重建。摘要不作为独立 Canon。

**RetrievalIndex（后续可选）**

- 只为检索候选建立 revision 绑定的 chunk 索引：project_id、node_id、revision_id、branch ancestry、chunk_no、text_hash、source offsets、index_version。
- 首版无向量列、无新服务；若评测门槛触发，再加可重建的本地向量侧车。索引可删除重建，不作为事实唯一存储。

旧表兼容：继续使用 AgentConversation/Run/Message/Step/Draft/Proposal、NodeRevision、NarrativeFact/Relation/Event、OutlineItem。数据库升级采用新增表/列，保留旧数据；Agent 提案仍使用 base_content_hash/context_fingerprint 做 apply 前并发检查。

### 4.4 上下文组织与运行流转

1. **启动 Run：** 固定 project、target node 和目标祖先链；若目标不明确，调用现有追问流程，不猜测其他分支。
2. **解析 Canon：** 固定用户任务、文风/禁令、目标节点、大纲归属，以及目标时点有效的事实、关系和事件；失效/计划条目明确标记。
3. **检索索引优先：** 先返回短索引：相关人物、章节状态摘要、命中关键词、伏笔和来源位置；对重要细节再调用 read_source 展开原文。
4. **混合取证：** 结构化台账/大纲查询 → 精确关键词/作者别名搜索 →（达到评测门槛后）语义向量候选 → 元数据/时点/分支重排。任何语义命中仍需回看源文片段。
5. **预算组装：** ledger_facts/relations 为 P0，open_events/style_contract 为 P1；当前 P0/P1 不进入可删预算。新增 P2 才走全文→摘要→不纳入的可解释降级链，每次降级写入 reason。
6. **持久化快照：** 保存唯一 ContextBlock Manifest、来源 revision/hash、included/dropped 理由和 context_fingerprint；AgentMessages 继续保存准确的模型协议序列，保证当前 Run 恢复可重放。
7. **Agent 执行：** 工具返回短摘要和来源；超长原文先落为可回取 source，不让工具输出淹没后续上下文；需要细节时按引用展开。
8. **运行内上下文变化：** 新事实或用户澄清进入当前 Run 的临时 overlay；明确标记 temporary，不悄悄覆盖 Canon。
9. **提案与提交：** 草稿/提案保存 base hash、context fingerprint、manifest snapshot、source refs；应用前重验目标正文与有效上下文；失效时标 stale 并指出变化来源。
10. **跨 Run 交接：** 预算预留 1 次 Provider 调用和 2000 tokens；额度不足时生成确定性 handoff 草稿，分列已确认决定、待定假设、已拒绝方向、来源与下一步。新 Run 引用前重验来源 revision hash；旧协议 transcript 不被覆盖或压缩。

### 4.5 裁剪、摘要与 RAG 规则

- **不压缩正式正文原文。** 章节摘要只供索引/粗筛；需要确认事实、语气、精确事件时必须展开原始正文。
- 摘要按章节体量分档：≤1500 字 120–180 字；1501–4000 字 180–300 字；>4000 字按 beat 分段并给章节索引。需标注台账/正文来源，摘要只用于导航。
- 较旧章节摘要不能覆盖新版本；作者修正文稿后自动 stale，重建完成前标明“摘要基于旧版”。
- 优先逐块选择和渐进展开，不先使用 token 级有损压缩。LLMLingua 不用于中文文学正文。若后期采用压缩器，只能对可恢复的参考材料块做离线对比，并保留原文和回取路径。
- 不将用户对话原文自动抽取成长期“偏好记忆”；明确的文风约束仍存现有 writing_style/generation_settings，角色事实仍进故事台账。
- 对历史版本、其他分支和模型推断必须给出可见标签；冲突不由相似度分数解决。
- 单次 Run 的工具调用、决策轮、provider 请求、token、延迟与总轮次数分别记录；不仅看某次 prompt 的长度，还看任务完成总成本。

### 4.6 性能与资源边界

- SQLite 开启 WAL 和 5000ms busy_timeout；新增表/索引不引入 PostgreSQL、图数据库、Redis 或外部向量 SaaS。
- 首版只对节点摘要做增量生成；以 source revision hash 判断是否复用，不对每次对话重复摘要整本作品。
- 首版检索结果默认 top 5，每条正文摘录限长；上下文完整阅读由 Agent 按需调用工具。
- 候选索引必须可重建；不影响项目 CRUD、保存和导出。索引重建后台运行，限并发，不与正文写事务长时间共锁。
- 向量阶段若启动，先评估本地 embedding 模型磁盘、内存和 CPU；默认离线/本地优先。需远程 embedding 时必须明确告知本次项目文本会离开本机，并提供关闭选项。
- AgentContextSnapshot 元数据及来源摘录保留 90 天；超出窗口后保留 hash-only 引用；每快照摘录最多 64 KiB；stale 摘要 30 天清理，完整正文不重复复制。
- 仅当真实评测证明关键词/结构化检索不达标时，再加入语义向量召回；向量分数不能绕过项目、分支、时态和 Canon 状态过滤。

### 4.7 独立阶段、里程碑与验收

#### C0：基线与中文标注集（5–8 PD，P0）

- **输入：** 现有 30 条 search_cases、Agent 20 个任务案例、真实故事样本。
- **步骤：** 补足改写/别名、跨分支、旧版、事实冲突、时点、长篇细节问题；检索 Recall@5 用确定性检索层单独计算；真实 Provider 只评工具选择、read_source、引用范围、成本和延迟。
- **输出：** 有人工证据标注的检索/上下文基线报告。
- **交付物：** 固定测试 fixture、盲评表、质量与成本基线。
- **验收：** 至少 60 条 case：标准 ≥20、难例 ≥25、负例 ≥15；每条标注允许/禁止来源和命中或空结果，放宽脚本固定数量校验。

- **实施状态（v1.4.0 建集；2026-12-06 补长篇实测与绑定校验）：标注集、数量/覆盖度校验与 fake 报告已落地；真实 Provider 与人工盲评未做。**
  - 资产：`tests/eval/search_cases.jsonl` 84 条（标准 30 / 难例 39 / 负例 15）、`search_cases_xiangyang.jsonl` 110 条（标准 40 / 难例 45 / 负例 25）、`cases.jsonl` 与 `cases_xiangyang.jsonl` 各 20 例、`story_fixture*.json`（向阳为作者真实成稿 12896 字 / 16 章）。
  - 数量与覆盖度下限由 `scripts/eval_agent_cases.py` 的 `validate_search_cases` 把关（60 / 20 / 25 / 15 + 必覆盖场景），`tests/test_agent_eval_assets.py` 对**两份**检索集都调用。
  - 另补两道绑定校验（2026-12-06）：检索案例的 `context_node`/`expected_node` 必须存在于它自己的 fixture；声明 `historical_revision` 的案例，其目标节点必须真有 revision。任务案例早就有「锚点必须在原文里」的绑定校验，检索案例此前没有——把雾港的 `node-29` 拿去跑向阳之诗，只会在评测时安静地记成一条 `context_missing`，报告照样写「门槛通过」。
  - 报告：`tests/eval/reports/` 现有 2026-12-06 的两份 fake 报告（protocol 84 条、向阳 110 条）。此前两份 12-04 报告是 30 条的旧集，已过期，不要再当基线引用。
  - **未做**：真实 Provider 评测（报告写明「真实 provider：未执行」）；人工文学盲评（材料与 α 统计脚本已备，见 `docs/人工文学盲评方法.md` §8，需真人评分，AI 不能代打）。

#### C1：统一 ContextBlock、快照和检查面板（6–9 PD，P0，纳入 M1）

- **输入：** 当前 ContextPack blocks、AgentDraft manifest、proposal fingerprint。
- **步骤：** 定义统一 ContextBlock schema；保存快照；面板展示来源范围/版本/裁剪原因；用户可在 Run 前固定或排除来源。
- **输出：** 可审阅、可比较的本次上下文。
- **交付物：** ContextPolicy、AgentContextSnapshot 表/API、上下文检查面板。
- **依赖：** C0、现有 Agent Run/提案接口。
- **验收：** 同一来源的 ID/hash 可回查；错误分支和过期事实无法被 pin 后绕过硬过滤；恢复 Run 使用相同 snapshot；P0/P1 块数量和 hash 在快照前后一致；P2 降级必须在 Manifest 写明 reason。

- **实施状态（v1.2.0 / v1.3.0）：契约、快照与检查面板已落地；「固定来源」只做了一半。**
  - 统一契约：`llm/context_manifest.py` 的 ContextBlock/Manifest（内容 hash、source refs、revision、分支/路径、included/dropped/truncated 与稳定 reason code）；`agent/schemas.py` 的 ContextPolicy（scope 默认 `target_path`、allowed_sources、`author_pins` / `author_excludes`）。
  - 快照：`models.AgentContextSnapshot` + `services/snapshot_retention.py`——每快照来源摘录累计 ≤64 KiB，超限标 `excerpt_incomplete`；元数据保留 90 天后降为 hash-only（清空摘录、manifest 一行不动），被引用的 revision 被滚动清理后展示「原版本已过保留窗口」。
  - 面板：`components/agent/context-snapshot-panel.tsx` 展示本次读取范围、来源版本、是否过期、被排除项，与草稿预览共用同一份清单渲染。
  - **未做**：`author_pins` 全链路（schema → `routers/agent.py` → `context_manifest.py` → `api/agent.ts`）都在，但 `components/agent/agent-panel.tsx` 只传 `authorExcludes`——验收要求「固定**或**排除」，「固定」这一半用户够不着。另外 `agent/context.py` 仍是 `context_fingerprint` 的唯一实现，尚未降为纯兼容适配。
  - **2026-12-06 实测（执行级证据）：pin/exclude 与来源硬过滤目前只改清单，不改发给模型的 prompt；连清单标记本身也会被覆盖。** 用探针同时量了「装配刚结束（before）」与「`fit_context_user` 之后（after）」两边：
    - `author_excludes=["adjacent_chapters"]`：`before` 块被标成 `excluded_by_author`、文本清空；但**章节正文仍在 user 里**，`after` 块被重新标成「已注入」（`dropped=False`）、文本填回，reason 与 dropped 自相矛盾。
    - `author_pins=["adjacent_chapters"]`（预算不足时）：`before` 块虽被 pin 恢复成「已注入」，但文本在装配阶段就已为空（预算裁剪先把内容丢了），`after` 又被标回 `dropped_by_budget`——**pin 救不回内容**。
    - 来源硬过滤（`included_sources=["canon"]`）：邻近章节、大纲、参考材料在清单里都被标成 `out_of_policy_scope`，但三者的正文**全都还在 prompt 里**。
    - 根因：`build_content_context` 的 `user` 由 `build_user_for(keep, include_settings)` 从 `ledger_block`（含大纲）/ `adjacent_block`（章节 + 事件）/ 设置文本直接拼装，`apply_policy` 只标注并清空 `blocks`；`fit_context_user` 之后 `_apply_context_fit` 又按预算把 `adjacent_chapters` 与 `generation_settings` 的 `dropped` 重新写回，与策略无关。
    - **真正生效的只有检索层**：`services/retrieval.py` 与 `agent/tools.py` 的 `search` 按 `policy.all_path_ids()` / `policy.source_allowed()` 过滤，跨分支读正文走的是那里；`read_source` / `get_project_snapshot` / `get_story_state` 只校验节点属于本项目，不校验是否在策略允许的路径内（另一处待决策的越界读）。
    - 测试现状修正：`test_context_policy.py` 原先那条断言（`assert "第一章正文" not in context.user or excluded.text == ""`）是恒真式——右操作数恒为 True，且标记串用错了章节（那章根本不在邻近章节里），等于没有断言。已改为清单级断言，并新增三条 `xfail(strict=True)` 记录期望语义（排除 / 固定 / 来源过滤应改变 prompt）；实现修好后它们会 XPASS(strict) 提醒摘标记。
    - **只有 Agent 草稿路径带策略**：`routers/tree.py`（正文生成 / 润色）与 `services/local_edit.py`（局部编辑）调用 `build_content_context` 时**不传 policy**，那条路径上连清单都不会被标记——只有 Agent 草稿这条路带着清单走。
    - **来源过滤目前是潜在缺口**：`included_sources` / `excluded_sources` 无法从 Agent Run 接口设置（只能设 `scope` / `author_pins` / `author_excludes`），默认放行全部来源；因此「来源硬过滤不影响 prompt」这条结论今天还打不到真实用户路径，但机制上的缺口是真的。
    - **另一处越界读（执行级证据）**：Run 策略固定为 `scope=target_path`（`path_ids` 只含目标分支）时，Agent 工具 `read_source` 指定范围外分支的节点，**直接把那份正文读了出来，`warnings` 为空**；同一层级的 `search_story` 遇到同样的越界会记一条「显式越界」的 warning。两个工具口径不一致，审计里看不出这次读越了界；`get_project_snapshot` / `get_story_state` 同理（只校验节点属于本项目）。
    - 后果：面板上已有的「排除来源」也是清单级——被排除的来源仍会进 prompt；此时补「固定来源」UI 只会再增加一个空操作。
    - **决策（2026-12-06，用户确认）**：本期**只做清单级审计**，不让 prompt 装配尊重策略；「固定来源」UI 因此暂不补（补了也是空操作）。要动装配（`build_user_for` / `fit_context_user` 按 policy 决定 `keep` 与 `include_settings`）是设计级改动，另行立项；届时上面 4 条 `xfail(strict=True)` 会转正，作为验收信号。
    - 要让策略真正生效，需要让 prompt 装配尊重策略（`build_user_for` / `fit_context_user` 按 policy 决定 `keep` 与 `include_settings`，并让清单与 user 同源）。这会改动正文生成、润色、局部编辑与 Agent 共用的核心路径，属于设计级变更，需先决策。

#### C2：章节状态摘要与渐进披露（8–12 PD，P1，M3）

- **输入：** NodeRevision 正文、台账证据、已有大纲和节点状态。
- **步骤：** 按章节长度分档生成摘要；手动或停止编辑 5 分钟后排队，同节点任务合并到最新 revision，每项目每日最多 10 次；含台账来源标记。
- **输出：** 可用于检索导航的章节状态摘要。
- **交付物：** ContextDocument 表/API、后台摘要任务、前端摘要来源查看。
- **依赖：** C1、已有版本 API。
- **验收：** 正文变化后摘要变 stale；精确细节 trace 必须含 read_source 且 revision 正确；计入摘要生成/重试/维护成本后完整任务费用或 token 改善 ≥20%，盲评质量和事实一致性不退化。

#### C3：Run 快照 Diff 与任务交接（4–6 PD，P1）

- **输入：** AgentMessage、RunStep、context snapshots、source refs。
- **步骤：** 对比相邻快照；预算中预留 1 次 Provider 调用和 2000 tokens 生成 handoff；预算不足或 Provider 失败时生成确定性草稿；新 Run 显式引用摘要与来源。
- **输出：** “本轮上下文变化”和可编辑交接摘要。
- **交付物：** snapshot diff UI、handoff payload、Run 创建时的交接来源链接。
- **依赖：** C1；不替换现有 transcript 持久化和恢复机制。
- **验收：** 旧协议原文仍可审计；交接摘要不能伪装成 Canon；通过 ToolResult/idempotency key 证明已完成工具不重做；来源失效显示 stale；作者可编辑摘要或从空白新 Run 开始。

#### C4：RetrievalService 与分层评测（4–7 PD，P0，纳入 M1）

- **输入：** LIKE 检索、台账/大纲查询、人工标注集。
- **步骤：** 复用 S1 的最小 RetrievalService；统一 project/branch/time/source filters；加别名、相邻片段去重、来源/hash 和难例评测，不另建查询层。
- **输出：** 有确定范围和日志的混合候选检索。
- **交付物：** RetrievalService、检索报告、查询延迟与误召回面板。
- **依赖：** C0/C1，和作者全文搜索模块共享服务但不共享 UI。
- **验收：** 标准集 Recall@5 ≥90%、难例集 ≥70%、关键 positive 漏召回 ≤10%、负例全部 matches=[]；Agent 越出 Policy.allowed_sources 引用为 0。

- **实施状态（v1.3.0）：RetrievalService 与分层门槛已落地并通过；长篇实测于 2026-12-06 补上。**
  - `services/retrieval.py` + `agent/tools.py` 的 `search_story`：project / branch / time / source 过滤在服务端，UI 过滤不作安全边界；与作者全文搜索共用查询层，不另建一套。
  - 门槛按方案 §7 / §9.2 分开报告分子分母（标准集、难例集、负例空返回、关键事实漏召回）。`tests/test_agent_retrieval_eval.py` 对 protocol 集断言，并新增 `test_xiangyang_long_form_retrieval_meets_plan_gate`——复用评测脚本的 `_retrieval_metrics` 钉住长篇门槛与数量下限，避免测试与脚本各写一份播种与计分而漂移。
  - 实测（fake provider + 确定性检索层，不消耗额度）：protocol 84 条——标准 30/30、难例 39/39、负例 15/15、关键漏召回 0/35；向阳 110 条——标准 40/40、难例 45/45、负例 25/25、关键漏召回 0/70。**C5 向量门槛未触发**（难例远高于 70%）。
  - **未做**：真实 Provider 评测（只评工具选择、`read_source`、引用范围、成本与延迟）；误召回面板。

#### C5：向量语义召回（可选，8–12 PD，P2，门槛触发）

- **触发条件：** C4 难例 Recall@5 <70%，且已排除过滤、别名、元数据和切分问题，主要误差确由语义改写导致。
- **输入：** 版本化章节片段和标注查询；可选本地 embedding 模型。
- **步骤：** 先离线计算召回与质量；采用可重建 sidecar；结构化与关键词先过滤，向量只补候选，再按分支/时间/CANON 规则重排。
- **输出：** hybrid retrieval 候选及对照评测。
- **交付物：** VectorIndexAdapter、模型/索引版本记录、开关和迁移说明。
- **依赖：** C4 达到门槛、隐私/性能检查通过。
- **验收：** 难例 Recall@5 至少绝对提升 10 个百分点，负例仍 100% 为空且越权引用为 0；索引缺失时仍可用现有 LIKE；禁用/删除索引不会损坏作品；远程 embedding 有明确告知与 opt-in。

### 4.8 资源预算与不采用方案

| 方案 | 决策 | 原因/替代 |
|---|---|---|
| Mem0 / supermemory | 暂不引入 | 通用事实记忆与现有叙事时态/分支模型不匹配；托管/闭源成分和新增依赖超出本地单机收益 |
| Cognee / Graphiti | 暂不引入 | 需要新的图/向量基础设施；当前台账已具备有效期语义，先用现有 SQLite 查询验证问题是否存在 |
| LangGraph | 暂不迁移 | 当前自研 Run、步骤、取消/恢复已落地；迁移会重写运行时，不直接解决上下文证据质量 |
| LLMLingua | 不用于中文正文 | token 删除会破坏文学句法；用摘要索引和按需回取替代 |
| Headroom | 暂缓 | 只有参考块压缩出现明确收益且可回取验证后，再对 P3 做小规模 Spike |
| 向量库/云端记忆平台 | 门槛式评估 | 本地索引、混合召回和人工证据集先行；不给无证据的“向量化提升”承诺 |

## 5. 依赖图与发布顺序

依赖关系：

- S0 基线/验收 → S1 内容安全：草稿恢复 → 版本 UI → 搜索/替换 → 完整备份/恢复。
- S0 → S2 创作起步：入口 → 灵感花园/向导 → 大纲模板。
- S0 → S2 → S3：先冻结大纲数据契约，再做故事线视图、参考栏和局部 AI 编辑。
- S0 → S4 Agent 上下文：C0 → C1；C4 与 C1 同属 M1、复用 S1 RetrievalService；C2/C3 在 M3；达门槛才做 C5。
- S1 项目数据契约稳定后 → S5 管理增值：项目状态 → 导入/模板/目标/朗读/看板。

关键约束：

- 自动草稿先于专注模式，避免新布局遮蔽保存状态。
- 版本恢复与安全替换共用正文保存接口，不能各自写数据库。
- 灵感向导必须接入现有故事事实预览/保存契约。
- 节拍图和上下文检索只读现有大纲/台账/树；新增状态先标为计划或派生摘要。
- 3.7 先实现最小 RetrievalService，C4 在其上治理；C1 的统一契约先于 C2/C3/C4；向量召回不阻塞任何发布。
- schema_version、完整归档表清单、附件相对路径和 ID remap 规则需先冻结；导入使用临时 SQLite 校验后原子替换。

## 6. 端到端风险清单

| 风险 | 影响 | 应对 |
|---|---|---|
| 自动草稿与正式保存混为一谈 | 绕过版本/台账或误覆盖 | 临时草稿和 Canon 分层，按 base hash 恢复 |
| AI 点子污染正史 | 后续续写引用错误设定 | 灵感卡/摘要/计划始终标记非 Canon；确认后走现有正式保存入口 |
| 分支/时点过滤失效 | 用错角色认知、事件顺序 | 所有检索先做服务端 project/path/time 过滤，UI 过滤不作为安全边界 |
| 摘要遗漏精确细节 | 编造时间/物件细节 | 摘要只用于导航，精确信息必须回取原文并引用 |
| 向量召回增加噪声与延迟 | Agent 成本升高、错引证据 | 评测门槛触发、可关可删、只补候选不替换 Canon |
| 长 transcript 触顶 | 任务无法继续 | 现有 Run 明确 partial；生成可编辑 handoff，创建新 Run，不静默改写原 transcript |
| 完整导入格式变更 | 旧备份不可恢复 | schema version、迁移器、往返兼容样例；不支持时明确阻断 |
| 估时低估 UI/迁移细节 | 里程碑滑期 | 每阶段 15% 缓冲；先做 API/UI Spike，风险模块独立验收 |
| 真实模型样本过少 | 对质量做过度承诺 | fake、真实自动评测和人工盲评分层报告；发布门槛只使用实测结果 |

## 7. 全局验收与发布门槛

### 功能验收

- P0：草稿崩溃恢复、版本比较/恢复、全文搜索/替换、全项目备份/恢复完整闭环。
- M1：Agent 上下文可见面板与来源快照；M2：短篇/新手入口及至少两种可选大纲模板；M3：摘要与来源跳转。
- P2：逐项按作者自测和小范围定性走查决定，不作为主版本发布阻塞项。

### 数据与权限不变量

- 未确认提案不修改正文/正式设定/大纲。
- 正文保存只通过共享保存服务，保留 base hash、版本、幂等与台账同步语义。
- 用户当前活动分支不被 Agent 检索/恢复路径静默改变。
- 所有检索受项目、分支、时点和来源状态过滤；错误项目引用数必须为 0。
- 备份恢复失败必须原子回滚；草稿、恢复和 AI 提案不得覆盖较新的作者版本。

### Agent 上下文门槛

- 标准集至少 20 条、Recall@5 ≥90%；难例至少 25 条、Recall@5 ≥70%；无证据负例至少 15 条且全部 matches=[]，报告分子/分母。
- 关键引用必须属于 ContextPolicy.allowed_sources；越界引用为 0。跨项目 SQL 隔离单独断言，错误分支按 Policy 范围定义。
- 现有 P0/P1 不进入可删预算；新增 P2 降级链每项都有 reason，快照前后 P0/P1 块数量/hash 一致。
- 长篇真实/脱敏作者样本：比较旧策略与“分档章节摘要 + 最近章节原文”；将摘要生成、重试和维护成本摊入完整任务总费用/token，至少改善 20% 且盲评质量与事实一致性不退化后才默认注入。
- 新旧 Run 的决策轮、工具调用、provider 请求、prompt/completion tokens、P50/P95 延迟分开记录；总成本未知时不展示虚构金额。
- Fake Provider 通过只证明协议与安全结构；真实模型任务评测与匿名人工盲评通过前，不宣称 Agent 文学质量已达标。

## 8. 建议的执行清单

1. 建立 S0 标注集、短篇/长篇任务脚本和保存/备份基线。
2. 完成 S1 P0：草稿恢复、版本 UI、搜索/替换、全项目备份/恢复；分别发布。
3. M1 纳入 C0/C1/C4；统一 ContextBlock 与 RetrievalService，不等向量选型。
4. M2 完成新手/短篇精简入口、灵感花园和可选大纲模板。
5. M3 用真实/脱敏作者长篇样本验证摘要与 handoff；未过门槛时回退无摘要/结构化检索。
6. 完成故事线视图、同页参考栏和局部 AI 编辑。
7. M4 按作者自测和小范围定性走查决定标签/归档、导入、目标、朗读和统计。
8. 每个里程碑更新本文件实际耗时、数据迁移影响、评测结果和未决风险。

## 9. 评审修订决策（本节优先于前文冲突口径）

以下内容是对评审报告的采纳结果；如与前文旧描述冲突，以本节为准。方向不变，修正数据契约、资源模型、验收方法和边界条件。

### 9.1 范围、资源与发布列车

- 项目定位按个人作品集项目处理，不假设商业产品团队、固定 QA 或付费用户招募。作者本人执行产品/设计自测，邀请 3–5 名同学或作者做定性走查；样本不足时不宣称统计显著性。
- 既有 CLAUDE.md 的 4 周开发目标不等于本增强路线的交付期限。严格四周时只交付 M0 规格与一个可演示纵切，不把完整 M1 作为四周承诺。
- 修订后的阶段估算：S0 6–9 PD、S1 23–35 PD、S2 13–21 PD、S3 17–27 PD、S4 C0–C4 27–42 PD、S5 14–23 PD、集成 12–18 PD；合计 112–175 PD，另留 15% 缓冲。每周 25 小时约 41–64 周。C5 向量实验另加 8–12 PD。
- M1 首个可讲版本由 S0 + S1 + C0 + C1 + C4 + 首轮集成组成，估算 52–80 PD；含缓冲按每周 25 小时约 19–30 周。M1 必须带上下文检查面板；摘要和 handoff 不阻塞 M1。M2 创作起步，M3 长篇辅助与按需摘要/handoff，M4 管理增值，M5 全量增强版。
- 真实 Provider 评测每月封顶 100 元。启动前记录当期单价，统计 prompt/completion token、摘要生成和重试费用；达到上限自动停测。禁止以未查价的 token 数虚构人民币成本。

### 9.2 版本保留、上下文契约与 RAG

- 不修改现有最近 10 版正文历史策略作为唯一审计手段。快照对实际引用的来源保存摘录副本，每个快照累计最多 64 KiB，并同时存 node/revision ID、hash、偏移和过期状态；超限设置 excerpt_incomplete。被引用的 revision 被滚动清理后，展示“原版本已过保留窗口”，不能宣称可恢复整版正文。统计功能不读 revision 推导，改用独立日度净字数快照。
- 扩展现有 ContextBlock，不另建第二套 Manifest。ContextPack/ContextAssembler 是唯一上下文装配路径，逐步迁移 Agent；agent/context.py 降为兼容适配和 context_fingerprint 计算。ContextPolicy、快照、提案统一用 context_fingerprint，避免 context_hash/fingerprint 两套语义。
- Manifest 必须包含内容 hash、source refs、revision、分支/路径、有效时点、included/dropped/truncated 和稳定 reason code。中文 token 估算先按 CJK 1.5 token/字、ASCII 0.33 token/字符、其他字符 1 token/字符，再加 10% 安全余量；按 provider usage 校准，95 分位低估超过 15% 时降低可删预算并记录估算器版本。
- 按当前实现修正优先级：ledger_facts、ledger_relations 是 P0；open_events、style_contract 是 P1；现有 P0/P1 不进入可删预算。验收聚焦新建的 P2 全文→摘要→不纳入降级链有无 reason，以及快照前后 P0/P1 块数/hash 一致。
- Policy 默认只允许 target_path；project_search 默认关闭，开启必须显式授权并标注非活动分支。错误分支定义为超出本次 ContextPolicy.allowed_sources/path 范围的分支。pin 不能绕过 project/path/time/source 硬过滤。
- 检索层与 Agent 层指标分开：LIKE/结构化检索是确定性的，不用 Provider 重跑 Recall@5。标注集至少 60 条：标准集 ≥20、难例集 ≥25、无证据负例 ≥15。标准集 Recall@5 ≥90%，难例集 ≥70%，负例必须全部 matches=[]；每项报告分子/分母。修评测脚本固定 20/30 条数量断言，改成最低数量与覆盖度断言。
- 真实 Provider 只评 Agent 是否选对工具、精确问题是否调用 read_source、引用是否落在允许来源、费用和延迟。精确细节 case 必须在 trace 里出现成功 read_source，revision ID 正确；只依赖摘要即失败。向量只在难例仍低于 70%、并已排除过滤/别名/切分问题时触发；离线难例 Recall@5 至少提升 10 个百分点，且负例空结果和允许来源边界不退化。
- 摘要按章节长度分档：≤1500 字 120–180 字；1501–4000 字 180–300 字；>4000 字按 beat 分段并另给 200–300 字索引。摘要需区分台账证据与正文证据。只在手动触发或停止编辑 5 分钟后生成；同一节点任务合并到最新 revision；每项目每天最多 10 次。台账同步未完成/失败时不生成可用于 Canon 导航的摘要；body-only 草稿必须标未核验且不自动注入。摘要成本按生成、重试、维护摊销到完整任务，含摘要后总费用或总 token 改善至少 20% 且质量不退化才默认启用。
- 文学盲评采用 5 项 rubric、1–5 分，同 case 先有手动基线；目标 3 名评分者，Krippendorff α ≥0.6 才汇总结论。招募不足只报告探索性结果。consistency_audit error 数是 LLM 代理指标，需人工抽样校准。

### 9.3 保存、批量替换、备份与导入

- 批量替换采用逐节点保存 + batch_id + 显式部分成功报告 + 一键批量撤销。每项记录前后 hash、revision ID、ledger 状态；任一节点冲突停止后续项并报告。撤销仍走共享保存服务，创建新 revision，不删历史。
- 纯字面替换通过共享保存服务的 background ledger-sync 模式保存，保留版本、base hash 和幂等语义但不执行同步 gate；改动后低并发同步台账并暴露失败状态。不能因为跳过 gate 就把待同步台账当成已验证 Canon。
- 完整归档 Manifest 冻结表清单和省略策略：必含项目设置、所有分支/节点、大纲/台账、保留窗口内 revisions、项目引用附件、Agent conversations/runs/messages/steps/drafts/proposals、ContextSnapshot/ContextDocument/handoff。provider 原始调试日志默认排除，可由用户显式选择纳入；ledger_sync_jobs 等执行队列导入后重建，不恢复旧执行状态。Manifest 记录行数/checksum、附件相对路径、源 schema_version 和省略字段。
- 附件按项目引用关系打包，不存绝对路径；导入重写 project_id 前缀和全部外键。补参考图删除入口；孤儿附件清理先列预览，再确认执行。
- 数据库用 AppConfig.schema_version 执行有版本、幂等迁移；归档记录格式版本和源 schema_version。默认导入为“另存为新项目”，全量 remap ID/FK；同 ID 冲突默认拒绝。覆盖已有项目必须二次确认且先自动备份。
- 导入不采用把大项目放进一个超长 SQLite 事务的方式：写入临时 SQLite 文件，迁移、外键、checksum、附件路径全部校验通过后原子替换/挂载；失败删临时文件，原库保持不变。
- 开启 SQLite WAL 与 5000ms busy_timeout；摘要/索引任务限并发、短事务。同节点并发按 base_content_hash 乐观锁处理：先提交者胜，后续返回 stale/409 供比较/另存，禁止静默覆盖。
- 草稿存 IndexedDB，key 为 project_id + node_id + tab_session_id；多标签页草稿隔离，冲突时都保留供作者选择；配额异常要提示并降级，节点/项目删除时清理孤儿草稿。草稿恢复与版本比较共用一个差异组件。
- 搜索验收加入 10 万行级 fixture 的 P95：当前路径 <1 秒，全分支+历史 <3 秒。局部 AI 编辑在 textarea 上以 selectionStart/selectionEnd 作锚，建议稿按确定性 diff 检查；选区外任何变化都拒绝采纳，采用原文/建议双栏呈现。
- 项目删除级联派生数据与磁盘附件。Snapshot metadata 留 90 天、每快照摘录最多 64 KiB、stale 摘要 30 天清理；导出的备份不由应用托管。Provider 调用、远程 embedding、用户另存到外部位置的归档分别列明离机内容与关闭方式。

### 9.4 产品流程与失败降级

- 短篇入口不仅改问题文案：提供“项目设置→单节点/单稿→编辑→直接导出”的精简路径，不要求创建长篇支线、故事线、分镜或 handoff；旧式长篇路径继续可选。首个前提任务按 ≤5 步、≤5 分钟验收。
- 故事线视图本期筛选只用已有数据：角色、outline_items、大纲节点/正文节点、伏笔。时间线和故事线实体需要数据契约，移到后续；未来若用节点顺序或 valid_from_node 推断时间，必须标为推断。
- 每日统计不基于只保留 10 版的 NodeRevision；后续 S5 新增 daily_word_count，按保存时项目/节点正文长度写日度快照，界面报告“作品净长度变化”，不伪装成精确键入字数。
- 新后台任务结构化记录 queued/running/succeeded/failed、耗时和失败原因。摘要失败回退无摘要；handoff 失败保留 transcript 并提供确定性步骤清单；检索失败回退结构化台账；Provider timeout/429/坏 JSON 不得写正文。
- handoff 预算预留 1 次 Provider 调用和 2000 tokens；若预算/时限不够或调用失败，生成不依赖模型的确定性草稿。新 Run 引用 handoff 前核验 source_revision_hash；失效项标 stale。工具是否完成以持久化成功 ToolResult、tool_call_id 和 idempotency key 判断，不靠模型自述。
- 每阶段将可重复的回归脚本放入仓库，并同步 schema/API/OpenAPI 生成物和版本 tag。M1 若构成破坏性大改，按仓库规则升 2.0.0；未达到 M1 门槛不发布正式版本。
