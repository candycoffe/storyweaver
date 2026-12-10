# 故事编织机 · 项目协作说明

> 新会话先读 `HANDOFF.md`（当前状态 / 未完成 / 下一步），再读本文件与设计说明第 12 章。

## 这个项目是什么

一个「人机共创故事 → 设定集 → 分镜 → 交接文档」的本地 Web 工作台。  
V1 **不生成音频、图片或视频**；产出是可直接交给豆包/即梦/剪辑的“故事 + 分镜制作包”。

## 唯一设计源

开工前先读 **`故事编织机_V1设计说明.md`**（7 步页面线框、SQLite 表结构、API 清单、4 周里程碑、DoD）。

本文件只记录“为什么”和协作规则；细节以设计说明为准。  
两者冲突时，先停下来问用户，不要自行改设计。

## 用户与约束

- 2027 届，福建师范大学 信息工程；Python 基础语法，C++ 一些，JS 较弱。
- 前端 React 够用即可；后端 Python/FastAPI。
- 4 周开发，每周约 25 小时；预算 100–300 元/月。
- 中文交流；技术名词保留英文。
- 目标：做出能写进简历、能讲 10 分钟的 AI 全栈项目，不是商业产品。
- 偏好：项目驱动、先跑通再优化、不要过度设计、不要一次引入太多库。

## 已确认的关键决策（不要推翻，除非用户明确要求）

1. **V1 只做**：项目设置 + 故事树 + 正文 + 设定集 + 分镜 + 导出；本地优先，无登录、无部署。
2. **V1 不做**：TTS/音色、图片 API 生成、视频合成、字幕/转场、时长、节点数上限、自动评估。
3. **故事树是“可能性树”**：节点 = 标题 + 事件 + 核心；正文可选；点任意节点切换当前路径；只导出当前路径。选中一个 AI 候选后，同父级下未选、无子分支的其他 AI 候选自动清理；人工候选、有子分支的 AI 候选、已选路径与旧分支保留。
4. **写作模式不再由用户选择**：正文始终可手写；每个节点提供 AI 起草与 AI 润色两个独立操作。`nodes.writing_mode` 字段保留兼容，但前端不展示、后端不拦截。
5. **风格卡**：文风 = 预设 + 描述 + 样例；画风 = 预设 + 描述 + 参考图；故事圣经 AI 生成、人编辑、全程注入。
6. **旁白与正文分开**：AI 按镜头把正文改写成口语旁白，人编辑。
7. **设定集**：人物/场景/道具卡；三视图/多视角提示词；参考图上传/删除；分镜必须引用。
8. **分镜按镜头拆**：一镜 = 1 图 + 1 段旁白；标准字段；不算时长；模式 1 只留接口，模式 2/3 做完整。
9. **导出**：Markdown + JSON；只含当前路径；缺正文要标注。
10. **没有目标时长、没有节点数上限**：界面显示当前节点数；AI 收尾提示不阻塞。
11. **评估**：3 个真实故事 + 5 项 rubric + 3 人盲评。
12. **技术栈**：Vite + React + TS + Tailwind + shadcn/ui + React Flow + dagre + Zustand + TanStack Query + RHF/Zod + dnd-kit + MSW + openapi-typescript；后端 FastAPI + SQLite + DeepSeek（provider 可换）。

## 为什么这么定（新会话最缺的部分）

- **为什么是线性规划树，不是分支叙事**：最终产物是一条线性视频故事；分支只是探索记录，不是多个结局。
- **为什么删掉时长/节点上限**：用户要自由探索；硬限制会打断创作；只保留单次请求的成本保护和软收尾提示。
- **为什么正文可选、写作模式每节点可选**：人决定什么时候写、谁来写；AI 不能强制接管。
- **为什么旁白独立**：文学正文和口语旁白是两套语言，直接念正文会像朗诵。
- **为什么做三视图/场景视图**：AI 生图最难的是跨镜头一致性；靠提示词写“保持一致”不可靠，必须有角色/场景设定卡。
- **为什么模式 1 只留接口**：V1 不碰图片 API，避免成本和失败率；但数据模型要预留，V2 直接接。
- **为什么本地优先、无登录**：4 周内先把核心机制跑通；部署/认证是 V2，不要提前做。
- **为什么 React Flow 而不是自己画**：树的平移/缩放/连线/拖拽/选中是商品化能力；你的价值在状态机，不在画布。
- **为什么 Vite 而不是 Next.js**：本地工具不需要 SSR；Next.js 会增加心智负担。
- **为什么 DeepSeek**：中文好、便宜；包一层 provider，后续可换豆包/通义。

## 前端库“一个槽位一个”

| 职责 | 选它 | 不要同时装 |
|---|---|---|
| 构建 | Vite | Next.js、CRA |
| 样式/UI | Tailwind + shadcn/ui | Ant Design、MUI、Chakra |
| 故事树画布 | React Flow | tldraw、Excalidraw、Konva、react-complex-tree |
| 客户端状态 | Zustand | Redux、Jotai、MobX |
| 服务端状态 | TanStack Query | SWR、RTK Query |
| 表单 | react-hook-form + zod | Formik、Yup |
| 拖拽 | dnd-kit | pragmatic-drag-and-drop、react-beautiful-dnd |
| 富文本 | V1 先 `<textarea>`；需要再上 Tiptap | Plate、Novel、Lexical 同装 |
| 表格 | V1 普通 `<table>` + dnd-kit；复杂再上 TanStack Table | AG Grid、MUI DataGrid |
| Mock | MSW | json-server |
| API 类型 | openapi-typescript | 手写接口类型 |

安装后跑 `npm ls` 看 peer 警告；React 19 下优先升级库，不要直接 `--force`。

## 当前进度（更新至 2026-12-07）

- 设计说明完成 v0.1。
- **W1 完成**：项目列表 / 设置 / 故事树可点；SQLite 7 张表；项目、树、节点、候选 mock API 打通；设定集 / 分镜 / 导出为标注 W3 的占位页。
- 验证：后端 `uv run pytest -q` **58 passed**；前端 `pnpm build` / `pnpm lint` 通过；真实 API 端到端覆盖新建项目、10 节点、路径切换、刷新持久化、候选/换一批、标记结束、级联删除。
- **浏览器级验收（2026-11-25，Edge + Playwright 无头）**：项目列表 → 新建 → 设置 → 10 节点 → 3 候选 → 选中 → 标记结束 → 刷新 → 路径切换 → 级联删除 → 占位页；console 错误 0、失败请求 0。
- 验收后修复：树画布 `minZoom` 提到 0.55（10 节点可读）；候选「选中」后右侧详情跟随活动候选。
- 面板增强（2026-11-25）：故事树画布与节点详情之间可拖拽调宽（280–720px）、详情可隐藏；宽度/显隐存 `localStorage`；支持键盘 ←/→、Home/End、双击复位。
- 实现偏差：数据层按设计说明实际为 **7 张表**（此前“8 张”是计数笔误）；TypeScript 因 `openapi-typescript` peer 约束降到 **5.9.3**；画布态使用组件内 `useState`，未引入 Zustand（W1 无跨页画布态，暂不安装）。
- 已知限制：10+ 节点初始取景需平移查看（minimap/缩放可用）；前端包约 786 kB（React Flow），后续按路由拆包。
- **W2 完成（2026-11-25）**：provider 层（fake/deepseek）、`llm_calls`、`/config`、故事圣经/风格卡生成、候选「换一批」替换（`source` / `generation_batch`）、正文 AI 起草/润色、`node_revisions` 最近 10 条 API 全部完成；前端设置页生成预览/应用、节点详情 AI 按钮已接入。后端 **87 passed**。
- 真实模型：官方 DeepSeek `deepseek-flash`（DeepSeek V4.1 Flash），JSON mode + 3000 tokens；真实冒烟与浏览器 E2E 通过（故事圣经/风格卡应用、候选 3 个、换一批 replaced 2、AI 起草 752 字、AI 润色 736 字、mode 持久化、console/网络错误 0）。Key 只在本机 `backend/.env`（gitignore），不提交。
- 已知缺口：`node_revisions` 只有 API，还没有“历史版本”UI；10+ 节点初始取景需平移；前端包约 794 kB。
- **W3 完成（2026-11-25）**：设定集人物/场景/道具 CRUD + AI 生成 + 参考图上传；分镜从当前路径生成、编辑、拖拽排序、拆分/合并、旁白改写、提示词生成；导出检查、Markdown 预览、md/json/zip 下载。后端 **102 passed**。
- 真实 W3 冒烟：10 节点路径 + 2 人物 + 2 场景 → 真实生成 **16 个镜头**（1054/4133 tokens）；设定生成真实调用通过；导出预览完整；console/网络错误 0。
- 已知缺口：项目 JSON 导入未实现；`node_revisions` 无 UI；导出预览是纯文本 `<pre>`；排序用原生 HTML5 drag 而非 dnd-kit；模式 1 `api` 仅占位；前端包约 823 kB。
- 下一步 **W4**：3 个真实故事跑通、5 项 rubric + 3 人盲评、README/架构图/取舍/成本/已知限制、演示视频。
- 本地单端口模式（2026-11-25）：`start-local.bat` / `start-local.sh` 构建 `frontend/dist` 后由 FastAPI 托管，访问 `http://127.0.0.1:8000`，无需 Vite/域名/账号；服务器部署与多用户登录暂缓。
- 树页布局（2026-11-25）：移除右下空白 Minimap；候选分支区从底部全宽移入右侧栏、放在节点详情下方；画布随侧栏高度拉伸；按钮改为“隐藏/显示侧栏”。
- 树页交互（2026-11-25）：画布可隐藏/显示；侧栏最大 75%，画布隐藏时可占满整行；选中 AI 候选后，同父级未选、无子分支的其他 AI 候选自动删除（人工/有子分支保留）。
- 树页侧栏（2026-11-25）：节点详情与候选分支合并为同一张卡片、共用同一个滚动区（一个滚轮翻完整栏）；详情标题吸顶；侧栏高度约 `100vh - 11rem`；候选卡不再单独滚动。
- 文本框（2026-11-25）：共享 `Textarea` 默认随内容自动增高，`rows`/`min-h` 只作最小高度；页面内不出现内部滚动条，弹窗内多行框最高 40vh、超出后自身滚动；单行 `<Input>` 固定高度。内部测高 ref 与 react-hook-form 的 `register()` ref 合并；`reset` / AI 回填后也会重新测量。弹窗整体加 90vh 上限。
- 预设与风格卡 AI（2026-11-25）：文风预设新增叙事方式 6 项；主行 6 个常用 + 「更多」浮层（隐藏内置、已选回显、自定义新增/删除）。自定义预设存 `writing_style.custom_presets` / `visual_style.custom_presets`。`style-cards:generate` 接收当前未保存表单上下文（预设/自定义/描述/样例），保留用户预设、最多追加 2 个；应用时预设合并、AI 新词进自定义库，描述/样例替换。后端 **106 passed**。
- AI 写作设置（2026-11-25）：项目页顶部新增「AI 写作设置」；预设 chips、规则、边界、参考文字、参考节点/设定卡均可选，留空项不参与。可保存为项目默认，也可勾选仅本次（内存覆盖，刷新消失）。`projects` 新增 `generation_settings_json`；所有生成请求可带 `settings`，未带时使用项目默认。生成文风卡/画风卡/故事圣经时都先弹同一个「预设/规则/限制/参考」窗口，预填项目默认值，全部可空，再按本次值生成。后端 **109 passed**。
- 风格卡纯化（2026-11-25）：文风卡只写文笔（叙述声音/句法与节奏/用词与意象/对白/段落收束/禁止文笔习惯+样例）；画风卡只写视觉语言（媒介/光线/色彩/构图/质感/禁止视觉习惯）。人物、剧情、世界规则、生成约束分别归故事圣经与 AI 写作设置。`style-cards:generate` 只提炼风格特征；旧 `description`/`card` 已从现有项目数据清理，界面不再显示旧版提示。
- **正文页（2026-11-25）**：新增第 3 步 `/projects/:id/manuscript`，左目录（序号/标题/字数、吸顶定位）+ 右全篇阅读；单章编辑、手动保存，切章/打开 AI/站内跳转拦截未保存修改（保存并继续/放弃/取消）；AI 重写按节点模式（`polish` 润色、`human` 禁用），可选要求 + 新旧并排预览，替换后仍需手动保存；缺正文占位可写或 AI 起草。后端 `content:generate` / `content:polish` 新增 `preview`，预览不写库/不写 revision，仅记 `llm_calls`。后端 **104 passed**；Playwright 验收 console/失败请求 0。
- **文风合同与三合一设置（2026-11-26）**：新增 `llm/style_contract.py`（拆禁令/正向化/冲突检测/system 合同/末尾复述/故事事实隔离写作句）；正文 prompt 改为合同在 system、user 末尾复述，generate 路径只用摘要、旧稿不回灌，polish 旧稿只出现一次，正文移除画风卡；故事圣经生成不再读文风卡，tone≤30 字、rules 只写世界规则。provider 正文显式 `thinking=disabled` + `temperature=1.2`（400 时去掉参数重试），不发送已失效的 top_p/penalty；`GenerationMeta` 增加 style_hash/temperature/thinking。设置页三合一：第一屏 6 个输入、故事事实折叠、旧字段进高级；样例上限 500；AI 应用不覆盖主风格/3 条禁令/已有样例；`POST /projects/{id}/style-card:audit` 只读体检。P0 修复长样例截断、未保存卡、旧稿回灌、AI 覆盖、设置后置、脏表单、旧字段静默删除。后端 **127 passed**；前端 build/lint 通过；临时项目 E2E 真实生成 98 字/3 句、0 第一人称/0 感叹号；同一「怪物」数据旧稿 539 字 → 新合同 68–113 字。写作方向页已完成：`content:brief` 返回常用 5 条 + 按需 AI 建议 + 冲突；用户选「按合同执行 / 本次放宽 / 改方向」，放宽只传 `relaxed_rule_ids` 并在渲染层临时移除；Playwright E2E 请求带 `direction` + `relaxed_rule_ids=["R0","R3"]`，console/网络 0。生成后自动体检仍后置。
- **使用说明与页面清理（2026-11-26）**：六个页面（设置/树/正文/设定集/分镜/导出）删除解释性小字（卡片标题副文案、页头说明、字段说明段落），只保留错误/计数/冲突/危险/空状态/状态徽标；弹窗内部本轮不动。顶部新增「使用说明」全局弹窗（6 步 + FAQ + 搜索，按当前页定位）；8 个大功能加「?」锚点：故事事实、文风合同、候选分支、导出检查、AI 重写、AI 生成设定、从当前路径生成分镜、生成提示词。新增 `help-content.ts` / `HelpDialog` / `HelpProvider` / `HelpButton` / `help-context.ts`，无后端、无新依赖。前端 build/lint；Playwright 覆盖全局入口、搜索、8 锚点、六页清理，console/网络 0；后端仍 127 passed。
- **空树 AI 开篇（2026-11-27）**：故事树空态并列「AI 生成开篇」与「写第一个节点」；AI 一次给 3/4/5 个开篇候选，可卡片内联编辑、换一批（替换旧候选）、选中后成为根（其余 AI 候选删除）。临时「开端」用 `nodes.is_placeholder` 隐藏，不计节点数、不进正文/导出；项目列表统计同样排除。新增 `opening:candidates:generate` / `opening:select` / `DELETE opening` 三个端点；`build_opening_candidates_prompt` 用故事圣经 + 标题/灵感/主题。后端 **143 passed**；前端 build/lint；Playwright + Edge 覆盖空态、生成、编辑、选中、刷新、放弃后手写，console/失败请求 0。
- **写作方向简化与 JSON thinking（2026-11-27）**：写作方向弹窗只留「AI 建议（按当前正文）」+ 自定义方向 + 冲突裁决；AI 建议改竖直列表、支持多选，选中的多条与自定义方向按换行拼接；常用方向静态 5 条与说明小字删除，挂载不再预加载。`LLMService.generate_json` 默认 `thinking=False`，避免 DeepSeek 思考 token 吃满 `max_tokens` 导致截断；`content:brief` 上限 1200→1600。后端 143 passed；前端 build/lint；Playwright 弹窗检查 console/失败请求 0。
- **写作模式移除（2026-11-27）**：节点详情删除「AI 起草 / 我来写 / AI 润色」三段选择；正文始终可手写；改为「AI 起草/重新起草」+「润色」两个独立按钮。正文页 AI 预览固定为起草/重写。`nodes.writing_mode` 保留兼容，前端不展示、保存不写入；后端不再按 `human` 拦截正文生成/润色。后端 143 passed；Playwright + Edge 验证 human 节点仍可润色/起草，console/失败请求 0。
- **候选区清理与从此分支（2026-11-27）**：候选区删除「?」旁的父节点小字和空态长文案；节点详情「从此分支」改为直接生成 3 个候选（不再打开手动新建），手写仍走「自己写一个」。前端 build/lint；Playwright fake 验证自动生成 3 候选、无弹窗、无旧文案，console/失败请求 0。
- **设置页简化 / AI 写作设置 / 体检闭环（2026-11-27）**：设置页默认屏收敛为「故事 + 正文怎么写」（标题、灵感、主风格单选 chips、样例折叠、5 条禁令 chips）；主题/tone/rules 进「更多故事信息」，粒度/辅风格/5 个文笔字段进「高级文风设置」Dialog；画风整体迁到分镜页（页头按钮 + 未设置提示 + 画风弹窗），设置页保存不再携带 `visual_style`。AI 写作设置弹窗：规则+边界合并为 `constraints`（旧 rules/limits 自动合并兼容），参考资料改折叠行 + 节点/设定卡选择器，生效范围改「项目默认/仅本次」，新增 `generation-settings:preview` 与「本次将注入」预览；生成前 Brief 只显示沿用摘要 + 本次增量。新增 `style_contract.audit_text`（元话语/二元对照/疲劳词/第一人称外泄/比喻/标点/感叹号/句长/重复/段末升华），`NodeContentRead.audit` 随生成返回，节点详情与正文 AI 预览显示体检面板并支持「按体检重写」；`writing_style.sample_source` + 节点「设为样例」闭环。后端 **130 passed**；前端 build/lint；Playwright 8010 覆盖设置页/弹窗/画风保存/刷新回读，console/失败请求 0。V1.1 未做：候选过滤/重排、beat 卡、上下文预算、事实台账、A/B 盲评。
- **文风卡 v2（2026-11-27）**：文风改为 7 板块（类型/基调、视角/人称、语气、句法/节奏、用词/意象、对白、段落/场景）+ 禁止项；每块单选、选项是完整风格包、只显示标签；文风卡默认折叠，标题行显示关键选择 + 已选数量。只有标题/灵感必填，其余全选填。新增 3000 字参考片段（硬上限）+ 500 字可编辑样例；`POST /projects/{id}/style-profile:match` 读片段 + 故事 + 当前选择，返回 7 板块推荐 + 理由 + 禁止项新增 + 逐字样例；后端自检冲突并重试，前端匹配结果逐板块确认、勾选覆盖。合同改为“结构硬（视角/段落/禁止）/文风软（类型/语气/句法/用词/对白）”，新增 `style_options.py` 单一选项字典与 `GET /style-options`，旧项目无 `profile` 时保留 legacy 编译。手动跨板块冲突阻止保存。后端 **133 passed**；前端 build/lint；Playwright 8010 覆盖折叠/7 板块/无片段禁用/匹配逐项应用/PATCH v2/刷新回读/冲突阻止保存，console/失败请求 0。旧 5 段文本与旧写卡生成入口已从 UI 下线；旧数据暂留、legacy 代码与 `style-cards:generate` 写法分支待下一轮清理。
- **方向弹窗按模式区分（2026-11-27）**：节点详情方向步标题按模式为「起草方向 / 润色方向」（后并入 AI 预览弹窗，确认按钮为「生成预览」，预览步标题为「AI 起草 / AI 重新起草 / AI 润色」）；`ContentDirectionFields` 的 AI 建议按钮与自定义方向 placeholder 按 `mode` 切换（起草「帮我想这次怎么写」、润色「按当前正文帮我想」）。`build_content_directions_prompt` 按 `mode` 分两套：两模式都读当前正文（截 1200 字），润色当「待润色正文｜只改语言，不改情节」只给语言层修改，起草当「旧稿｜仅供参考」给重写策略（起草仍喂旧文）；返回值/JSON 结构/3–5 条数量/冲突检查不变。新增 `backend/tests/test_content_prompts.py` 5 条单测。后端 **148 passed**；前端 build/lint 通过。
- **生成后自动取景与候选返回（2026-11-27）**：树画布用 `TreeViewportController` 替换 `FitViewOnTreeChange`：首次挂载 / 切换项目 / 整树替换取景全树；生成分支、换一批、从此分支、手写子节点后只把「新增节点 + 父节点」装进取景框（`padding:0.35`、`maxZoom:1`）；保存、改标题、标记结束等无关 refetch 不移动镜头；不自动选中、不切当前路径。候选节点在详情标题栏显示「返回」按钮回到父节点（父节点已删/占位根时不显示），有未保存修改先确认；吸顶栏 `flex-wrap` 适配 280px 窄侧栏。方向弹窗无方向/跳过按钮按模式显示「直接起草」「跳过方向直接起草」/「直接润色」「跳过方向直接润色」，组件注释同步。生成候选后右侧栏自动平滑滚到「候选分支」区；侧栏隐藏时先展开，`scroll-mt-14` 避开吸顶标题栏；从此分支/换一批/生成分支弹窗三个入口 E2E 通过（scrollTop 0→1499，候选区完整可见，console/失败请求 0）。前端 build/lint 通过。
- **AI 结果先预览再替换（2026-11-27）**：树页节点详情与正文页共用 `AiContentPreviewDialog`：先选写作方向 → 生成预览（`preview:true`，不写库）→ 左旧稿只读、右 AI 新稿可编辑 + 体检面板 → 「替换到正文」只回填编辑草稿，手动保存才落库并产生版本快照。树页删除 `useGenerateNodeContent` / `usePolishNodeContent` 与旧方向 Dialog；正文页替换仍只写本章草稿。`api/tree.ts` 只保留 `usePreviewNodeContent`，`contentBody` 不再发 `writing_mode`；旧 `ai-rewrite-dialog.tsx` 删除。方向步标题按模式为「起草方向 / 润色方向」，预览步为「AI 起草 / AI 重新起草 / AI 润色」，方向步页脚补「取消」（Esc/遮罩仍可关闭）。前端 build/lint 通过（仅既有 warning）；浏览器 E2E（Edge + Playwright，假模型 + 临时库）24 项断言全过（预览不写库、保存后才写库、候选返回、镜头对准新分支、console/网络 0）；未改后端。
- **故事事实预览对比编辑（2026-11-27）**：新增 `GenerationPreviewDialog`，故事事实生成结果按 6 个字段分块，不再用 320px `<pre>` 展示。生成前抓 `oldData`：任一字段非空时左列旧内容只读（`whitespace-pre-wrap`，空显示「（此前为空）」，无任何可编辑控件）、右列 AI 新内容用共享 `Textarea` 可编辑/自动增高；每块仅保留字段标题与左右内容块，不再显示「旧内容（只读）」/「AI 新内容（可编辑）」列标签与字数徽标；旧内容全空时只渲染新内容整行。一句话梗概淡色高亮；顶部「恢复 AI 原文」还原初始值（未改动时禁用）。紧凑版不再显示顶部说明与原始 JSON 折叠，只保留字段对比与恢复 AI 原文。点「应用到表单」才 `onApply(edited)` 写回 `bible*` 表单并展开故事事实折叠区，应用前不改表单、不改「先保存再生成」顺序。前端 build/lint 通过（仅既有 warning）；浏览器 E2E（假模型 + 临时库）10 项断言全过：旧内容 6 字段只读对比、新内容 6 个 textarea 可编辑、编辑后应用生效、应用未保存时数据库仍是旧值、保存后才更新、旧内容全空不显示对比列、console/失败请求 0；未改后端。
- **故事事实生成前弹窗简化（2026-11-27）**：`GenerationBriefDialog` 新增 `compact` 变体，仅故事事实使用（设置页传 `compact`；画风卡弹窗 `visual-style-dialog` 保持完整版）。紧凑版去掉常用约束 chips、参考文字「添加/收起」按钮、两处 `border-t` 分隔线与默认 Badge 块：有默认值时只显示一行 `text-xs text-muted-foreground` 摘要（只列非零项），两个平铺输入框改为「内容边界（可选）」「内容素材（可选）」（`aria-label` 分别为「内容边界」「内容素材」，id 仍为 `brief-delta` / `brief-reference`），始终可见、可留空，外层间距 `space-y-5` 收为 `space-y-4`；顶部「项目默认已自动带上；这里只加本次不同的部分，全部可留空。」说明仅在紧凑版隐藏（`description` 传 `undefined`），画风卡完整版保留。`handleGenerate`、约束合并规则、参考文字回退与 `showPresets=false` 时 `presets=[]` 均未变；后端与生成端点未动。前端 build/lint 通过（仅既有 warning）；浏览器 E2E（假模型 + 临时库）7 项断言全过：无 chips、顶部说明已删除、只剩 2 个可留空输入框（内容边界/内容素材）、无添加/收起按钮、填写后仍能生成并进入预览，console/失败请求 0；两个输入框占位符固定为「不新增主要人物；结局保持开放」/「贴一段梗概或世界观说明」（不加「例如：」）；画风卡弹窗未改动。

- **v0.2 V1 台账纵切（2026-11-29）**：三张台账表（事实/关系/伏笔）落库；`services/ledger.py` 版本化与节点有效性；`llm/context_pack.py` P0–P3 + 前 3 章 + manifest；`services/consistency_audit.py` 5 项冲突；`services/quality_gate.py` 先冲突后 lint、各最多 2 轮、冲突未清零 `blocked`；新增 `content:audit` 与 4 个 ledger 端点；前端第 4 步 `/ledger` 页 + AI 预览冲突区/上下文清单；不做待确认/待裁决队列，确认正文后自动提取并覆盖旧条目。后端 **184 passed**；真实 DeepSeek 冒烟 0 冲突（1386 字/0 warning；顺序复验 1195 字/1 warning），提取 8 事实 + 1 关系 + 1 伏笔；Edge E2E console/失败请求 0。

- **v0.2 V1.1 叙事补全（2026-11-29）**：语义体检（6 类 + 失败降级，与 lint 共用 2 轮）；facade 演戏/揭示上下文（演戏隐藏 true，揭示注入 true）；伏笔到期软提醒 + `review_count`/`defer_reason`；台账页搜索/筛选/详情；修复列表型 JSON 读取。后端 **199 passed**；前端 build/lint；Edge E2E 搜索/筛选/语义面板 console/失败请求 0。
- **v0.2 V1.2 前置 · 方向预检与台账补丁（2026-11-29）**：方向 5 项确定性预检（跳过否定/假设/转述句）+ 理由输入 + 模型 `LedgerPatch`（最多 5 条操作、逐条证据、`allow_conflicts`）；ContextPack、冲突检测、`ledger:extract`、保存事务共用同一 overlay；保存时重算 hash、用最终正文复检、同事务写正文/版本/事件/事实/关系；无 patch 行为不变。后端 **219 passed**；前端 build/lint 通过（warning 与既有持平）；未做浏览器 E2E。
- **v0.2 V1.2 前置 · 台账提取可靠性（2026-11-29）**：AI 替换保存走 gate（先提取，最多 3 次，成功才同事务写正文/版本/台账/补丁，失败 `LEDGER_SYNC_FAILED` 且不写正文）；普通保存走 background（正文 + `ledger_sync_jobs` 同事务，后台同步，状态徽标/失败重试/手动补录）；提取 prompt 增加 `no_changes`/`reason`，长正文空提取需确认；gate strict 整批失败、background 允许 partial；同章新保存取消旧任务，完成前后校验 `content_hash`，幂等键不重复写版本，启动补跑遗留任务。后端 **235 passed**；前端 build/lint 通过（8 条既有 warning，无新增）；浏览器 E2E 与真实冒烟见下条收尾。
- **v0.2 V1.2 前置 · 台账同步收尾（2026-11-29）**：gate 成功、background `succeeded`/`partial` 后同事务清除补丁提交标记，失败/回滚保留供重试；新增 4 条标记测试，后端 **239 passed**；浏览器 E2E（Edge + Playwright，fake provider）**37/37**：gate 成功/三次失败、空提取三选一、background pending→succeeded/failed 与徽标、台账页手动补录+重试、方向页未同步提示，非预期 console/失败请求 0；真实 DeepSeek gate 冒烟 1 次调用通过（7 事实 + 1 关系 + 2 伏笔）。未完成项见设计说明 12.12。
- **v0.2 V1.2 前置 · 二次收尾（2026-11-29）**：补丁 `add_event` 未落到正文时返回 `LEDGER_PATCH_NOT_APPLIED`，前端三选一「仍然登记/丢弃补丁并保存/取消」；`ledger_sync_jobs.patch_hash` 让 stale/cancelled 只清自己的 marker，节点删除/启动补跑清理标记；gate 进度改为「正在同步台账（最多 3 次）」spinner。后端 **250 passed**；收尾 E2E **16/16**（取消/登记/丢弃 + 诚实进度），非预期 console/失败请求 0；未新增依赖。跨请求延迟队列明确不做。
- **v0.2 V1.2 前置 · 故事事实生成/同步/冲突（2026-11-29）**：后端新增 `llm/story_bible.py`（plan/sync/audit prompt + 8000 字路径预算）、`services/story_bible.py`（六字段校验、同步只增补、审计归一化、retcon 台账版本），`story-bible:generate` 增加 `mode="plan"`，新增 `story-bible:sync` / `story-bible:audit`；`projects.story_bible_meta_json` 存 `planned_fields` / `retcon_from_node` / `last_audited_at`，旧 SQLite 自动补列；`render_story_facts` 按计划渲染。前端设置页按当前路径有无正文切换「生成故事事实 / 同步正文」，plan 走 compact Brief，sync 显示章节数/字数；预览左旧右新、逐字段勾选、应用所选；有正文手动保存先 audit，冲突四选一（以正文为准 / retcon / 去改正文 / 这是计划）。不做待裁决队列，不加正文保存门禁。后端 **270 passed**；前端 build/lint 通过；Edge + Playwright 设置页 E2E **29/29**，非预期 console/失败请求 0。实现偏差见设计说明第 11 章。2026-11-29 真实 DeepSeek sync / audit 冒烟 PASS（2 次调用 / 4156 tokens）；retcon UI E2E 32/32（fake provider + 临时库，取消不落库）。
- **v0.2 · AI 文本生成审计与加固（2026-11-29）**：完成 5 面审计并修复 4 批 + 1 热修（6 个本地 commit，未 push）；方向建议 6a/6b 拆分、门禁两阶段与 warning 不 block、预算 20000/输出 8000/失败回退、长文分段润色（真实复测 7579→7552 字，99.6%）、后台看门狗/无变化自动成功/独立执行器、AI 信号量+deadline、保存版本/取消/保存锁、分镜替换追加/设定卡合并/候选部分成功/故事事实审计回退。后端 **336 passed**；前端 build/lint 通过（8 条既有 warning）；真实模型初测 10 次调用 0 失败。无正文 plan 六字段非空；sync 仍允许空。未修：B 组（fake provider 静默、预检 fail-open）、M2、QG-6；新前端流程未跑浏览器 E2E。
- **v0.2 · 叙述粒度与候选分支（2026-11-30）**：AI 写作设置新增叙述粒度（概述/场景/混合，默认场景；概述 400–700、场景 1000–1800、混合 800–1400）；修复 `uses_overview` 使场景/混合不再走 2–5 句短 prompt。候选 summary 改 150–300 字（触发→阻碍→转折→钩子），core 改为状态变化；注入台账 + 当前路径前两章全文；校验 summary ≥80、core ≥5，不合格跳过。后端 **340 passed**；前端 build/lint 通过；真实模型 3 条候选 314/294/303 字，场景正文 1562 字，默认 3001 字（观察项）；粒度开关/候选卡未跑浏览器 E2E。
- **SSE 流式起草与润色（2026-12-10，已发布）**：`/nodes/{id}/content:generate:stream` 与 `content:polish:stream`（meta/status?/delta/done/error）；生成与短润色逐段推，长文润色只发 status 后给 done；预览不写库、门禁结束后 `done` 替换缓冲区；provider 支持 DeepSeek SSE + fake 分块；前端 fetch ReadableStream + 停止生成。后端 **929 passed**；E2E 预览 8/8；线上起草首段 0.50s、润色首段 0.49s。Agent 仍未流式。
- **V2 多用户与管理员页（2026-12-09，工作区未提交）**：`auth_mode=local`（默认，V1 不变）/ `multi_user`（服务器）；`users`+`user_sessions`+`projects.user_id`（schema v6）；scrypt 密码、Cookie 会话、`auth_guard` 归属守卫（越权 404）；注册/登录/游客、管理页（账号/全部项目/站点开关）、站点标题与公告。打包脚本不再覆盖服务器 `.env`。后端 **921 passed**；前端 build/lint 11 warning；E2E `accounts` 19/19。线上已于 2026-12-10 发布（multi_user，管理员已建，历史项目已归属）。SSE 流式未做。
- **大纲（2026-11-30，设计说明 12.14）**：新增第 2 步「大纲」页（步骤条 7 → 8）；`outline_items` 表 + `nodes.outline_item_id`（旧库自动补列）；一条大纲由多个节点共同完成，大纲是方向不是锁死。`POST outline:generate` 只预览（读故事事实 + 当前路径 + AI 写作设置；返回条目与已有节点归属、`warnings`），预览逐条勾选 → 应用回填草稿 → 保存落库；`PUT outline` 整体保存。候选生成注入「大纲块」（全部条目 + 当前条 + 下一条），候选以 `outline_step`（stay / advance）报数并写入归属，越界只提示不阻断；开篇候选归属第一条；手动子节点继承父节点；节点详情「所属大纲」可改；正文 ContextPack 新增「本章所属大纲」P0 块。fake provider 支持 `outline` 任务。后端 **360 passed**；前端 build/lint 通过（8 条既有 warning，无新增）；Edge E2E **30/30**（fake provider + 临时库）；真实 DeepSeek 冒烟 2 次调用通过（15 条大纲；候选围绕当前条）。未做：续写大纲、自动检查偏离、导出带大纲；真实模型下 `advance` 触发比例待复测。

- **v1.0.1 · 故事事实预览就地重新生成（2026-12-01，设计说明 12.15）**：`components/setup/generation-preview-dialog.tsx` 新增可选 `onRegenerate` / `isRegenerating` / `regenerateError`，弹窗底部左侧加「重新生成」（与「取消 / 应用所选」同一行等高）；结果只替换弹窗内容，不写库、不重存表单；新结果以 `previewVersion` 作 key 重挂载，清掉上一轮编辑与勾选；失败留弹窗内提示且不关闭。设置页新增 `handleRegenerateBible`（`story-bible:generate`）与 `handleRegenerateSync`（`story-bible:sync`）。后端无改动，仍 **360 passed**；前端 build/lint 通过（8 条既有 warning，无新增）；Edge E2E 主流程 14/14、同步正文 12/12、失败注入 7/7，console 错误 0、失败请求 0。

- **v1.2.0 · 上下文契约统一 + Agent 快照 + 检索抽取 + 版本恢复（2026-12-05）**：按 `docs/产品优化与Agent上下文实施方案.md` 做可演示纵切（评审 B6：原方案 94–147 PD 与单人项目错配，不按全量排期）。
  - **C0**：新建 `backend/app/llm/context_manifest.py` 作为 `ContextBlock`/`ContextManifest` 唯一实现（manifest v2、`cjk-v1` token 估算、稳定 reason code、清单编解码 + 旧格式升级）；`context_pack.py` 改为复用并给全部块补齐 `kind/source_type/source_id/path_id/source_refs`；新增 `excluded_block_ids`（作者排除只影响本次装配）；`ContextBlockRead` 同步扩展全字段。
  - **C1**：新增 `agent_context_snapshots`（只追加）；草稿与快照**同事务**、`manifest_json` **逐字节相同**；新增 `GET /agent/runs/{run_id}/context` 与 `GET /agent/context/{snapshot_id}`，`stale` 复用提案的 `context_fingerprint`；前端上下文检查面板。
  - **C4**：检索抽为 `backend/app/services/retrieval.py`（可脱离 Agent 单测）；检索集 30 → **41 条**（8 难例 + 3 负样本）；评测校验改「下限 + family 覆盖度 + 难例/负样本下限」，新增 `hard_recall_at_5` / `negative_pass_rate`。
  - **S1**：`POST /nodes/{id}/revisions/{revision_id}:restore`（恢复=再写一次，旧版本保留、可再撤销）；前端版本历史面板。
  - **修掉真实缺陷**：`node_revisions.created_at` 只到秒，同秒内「新的在前」靠随机 UUID 排序会错序 → 新增 `seq` 写入序号 + 旧库补列。
  - 后端 **535 passed**；前端 build 通过、lint 0 error / 11 既有 warning；评测 dry-run Recall@5 / 难例 / 负样本均 100%。

- **真实 DeepSeek 20 例评测：20/20（2026-12-05）**。价值不在通过率，而在**先把「假通过率」拆穿**：
  - **评测失效**：20 条任务原本全按「雾港钟楼」写成（铜铃/雨夜/来客/旧信），跑在《向阳之诗》上这些词出现 0 次，Agent 反问「铜铃是什么」被记成通过。新增 `cases_xiangyang.jsonl` + **案例-故事绑定校验**（`story` 显式声明 + `anchors` 逐词查证原文），写用例时当场抓出把「白头」误写成「白发」。两版启发式（覆盖率、区别性词）已证明不可靠并删除。
  - **根因不是预算，是提示词缺停止条件**：调高到 14 轮/12 万 token 后失败只是转移到 `AGENT_TOOL_BUDGET`（工具数停在 10）。`v1.md` 只写「有 error 冲突时不能建提案」，没写「没有 error 时就该建提案」，Agent 无限清理 warning，甚至重生成草稿绕过修订上限。补进 `v2.md` 后同一 case：10 工具/11 决策/75k token/`partial` → 6 工具/7 决策/32k/`completed`+提案。`v1.md` 逐字保留（`prompt_hash` 要对得上）。
  - **修掉两个真实功能缺陷**：①`final` 答复完全不落库（`waiting_reason` 写成 None），用户点完发送只看到「本轮已完成」→ 新增 `AgentRun.final_answer` + schema v2 迁移 + 前端渲染；②`LLM_INVALID_JSON` 不含原文，无法判断截断与跑偏 → 错误消息带原文尾部，`LLMResult` 增 `finish_reason`。
  - **两处判据写错（不是 Agent 错）**：`retrieve-detail-01` 是检索问答，正确收尾是 `final` 而非 `create_proposal`；`ambiguity-01` 原写「确认白头男人关系」，但原文三句已说清是伯父、无歧义，改为「用她的名字呼唤她」——正典明确她**没有名字**，Agent 正确反问并给三个选项。
  - 预算校准为 `max_tool_calls=16` / `max_agent_decisions=14` / `max_tokens=120000`（四处默认值同步）；实测最大 52,648 token，旧上限 45,000 会砍掉 3 例。后端 **587 passed**。

- **v1.7.0 · 作品库状态与标签（2026-12-09，方案 3.10）**：`projects` 增 `status`（写作中/搁置/已完成/已归档，默认 `writing`）+ `tags_json`；schema **v4** 迁移 `project_status_and_tags`，老库 `ADD COLUMN` 带常量默认值，历史项目一律落 `writing`。**故意不加 CheckConstraint**：SQLite 不能给已有列补约束，加了会出现「新库拦、老库不拦」的假象，取值把关放 API 层（`ProjectStatus` Literal）。
  - 列表接口 `GET /projects` 新增 `status`/`tag`/`q`/`sort`/`include_archived`；**默认不含归档**，`status=archived` 或 `include_archived=true` 才看。`status_counts` 与 `tags` 恒为**全库口径**——否则切筛选后「已完成 3」变 0，用户跳不回去。
  - `ProjectListItem` 新增 `word_count` / `last_node_id` / `last_node_title`，取**当前路径末端**与路径正文总字数（不含分支/候选），三个字段一次批量算完（不在每个项目上调 `compute_active_path`）。
  - **关键词用 casefold 内存匹配而不是 SQL LIKE**：项目量级小，LIKE 在中文大小写/转义上会与前端搜索框不一致；两处语义同源。
  - **归档 ≠ 软删除**：只改 status、数据不动、一键恢复；DELETE 不看状态。做成软删除会让「彻底清掉一个项目」没路径，也让备份的「表清单冻结」语义复杂。永久删除改**手输项目标题**确认（归档与删除在卡片上相邻，误点代价不对称）。
  - 前端 `src/lib/project-status.ts` 是状态文案/颜色/顺序的唯一来源；筛选条、徽标、下拉都从它生成。
  - 后端 **679 passed**（新增 `test_project_status_tags.py` 24 条）；前端 build/lint 通过（11 条既有 warning，无新增）；E2E 新增 `e2e/specs/project-library.cjs` **42 项**，5 个 spec 全绿。

- **v1.7.0 · 专注模式与参考栏（2026-12-09，方案 3.8）**：正文页加「专注」与「参考栏」，前端实现，无后端改动。
  - **专注 ≠ 全屏无 UI**：方案把「隐藏保存状态让用户误以为已保存」列为主要风险，所以专注态保留吸顶状态条（章节名 / 字数 / 未保存草稿｜已保存 / 保存按钮 / 退出）。收起的只是页头、目录与纸张边框。
  - **快捷键**：`Ctrl/Cmd+Shift+F` 切专注（加 Shift 避开浏览器 `Ctrl+F`）、`Ctrl/Cmd+S` 保存（必须 preventDefault）、`Esc` 退专注——**有未保存修改或有弹窗时不接管**，交给已有的确认弹窗链路。
  - **参考栏硬只读**：无输入框、无保存按钮、无一键应用。栏内可编辑就会变成第二份需要同步的故事事实，而项目已明确「设定只有一份，在设置页」。E2E 直接断言栏内 `input/textarea/select/contenteditable` 数为 0，并比对接口读回的故事事实逐字节一致。
  - 参考栏顺序按写作时查看频率：本章在大纲里的位置（前后各一条 + 已写到第几章）→ 故事事实六字段 → **前情标题**（只给本章之前的最后 5 条，故意不剧透后续）。
  - 两个踩过的坑：①`referenceOpen` 与 `focus` 早期耦合，「退出专注」会顺手关掉参考栏，进出一次就要重开一次——改成互不影响；②`saveEditing()` 成功会退出编辑态，参考栏若只认 `editingNode`，保存瞬间整栏变空——改为 `editingNode ?? activeChapterId 对应节点` 兜底。
  - 偏好存 localStorage（`storyweaver.focus-prefs`），跨标签页用 `storage` 事件同步；读失败一律退回默认。宽度可拖拽（260–460px，手柄支持左右键）；窄屏切抽屉。
  - E2E 新增 `e2e/specs/focus-mode.cjs` **32 项**；6 个 spec 全绿。前端 build/lint 通过（11 条 warning，基线持平）。

- **v1.7.0 · 起步入口的作品类型与创作经验（2026-12-09，方案 3.1）**：`projects` 增 `work_type`（`short`/`long`/`''`）与 `guidance`（`guided`/`direct`/`''`），schema **v5** 迁移 `project_work_type_and_guidance`，老库一律落「未表态」——**不推断**（不因为没写大纲就判成短篇）。
  - **「未表态」≠「要引导」**：`shouldShowGuidance()` 只在 `guidance === 'guided'` 时为真。把空串当默认引导，等于每个老项目一打开就被塞一张提示卡，把「没表态」当「同意」。
  - 取值用 **`str | None` + 手工 validator 而非 Literal**：`Literal` 会拒绝空串，而「选了短篇又想回到未表态」是有意义的操作；合法集合仍是那两个枚举值，非法值照样 422。
  - **结构只作引导，不进生成**：`work_type` 不参与任何 prompt 拼装，也不改节点/大纲创建规则。短篇 1 节点、长篇 5 节点都不被拒；项目从短篇改长篇，节点数一字不动——E2E 钉住这两条。
  - **入口两处**：新建弹窗里选（可跳过）+ **项目设置页随时改**。跳过之后反悔是常事，没地方改等于把一次性选择变成永久标签。设置页 `buildUpdatePayload` 对这两个字段**直接透传空串而不是 `|| null`**——`null` 会被后端当成「不改」，那样永远清不掉。
  - **首次进入提示（`StartGuide`）三个条件**：选了 `guided`、有作品类型、**没有正文**。有正文即退场——那时再教「先想清核心人物」是打断。关闭只在本会话生效（`useState`，不落库）：它是提示，不是需要记住的偏好。
  - 文案与方案原文逐字对齐（短/长各三条），E2E 逐词断言，防止以后被顺手改成通用的「起承转合」。短篇的下一步提示明确给出「可以直接写一章正文」的捷径。
  - 后端 **689 passed**（新增 `test_start_entry.py` 10 条）；前端 build/lint 通过（11 条 warning，基线持平）；E2E 新增 `e2e/specs/start-entry.cjs` **36 项**（含「标准任务 ≤5 步」实测 5 步），**7 个 spec 全绿**。

- **v1.8.0 · 盲评材料打包与统计（2026-12-09，方案 §9.2 验收前置）**：两个脚本把「发材料」「收分数」做完，**不打分**。
  - `scripts/build_blind_packet.py` → `tests/eval/盲评包/`：每人一份独立编号（随机三位数，非连续）与独立顺序的稿件、共用的 `前情提要.md`、空白 `评分表.csv`（`utf-8-sig`，Excel 双击不乱码）、`_答案键.json`（编号→来源，**不入库**）。
  - 参与评分的是 `H` + `C1/C2/C3`，**不含 A1/A2/A3/B1**：A 组跑在空台账上（真实产品不存在这种项目），B1 是手写台账的对照实验。放进去只会让评分者读到系统本来不该产生的稿。
  - **前情提要必须与模型当时的依据同源**，否则 R1/R2 无从判分。用 `_valid_at`（`ledger.valid_at_node` 的纯 dict 复刻）按同一规则裁剪，得到 63 条有效事实 + 2 条关系 + 20 条未回收线索。测试钉住「一条不少、被覆盖的旧值不出现、留出章与第十六章零泄漏」。
  - **台账谓词做了中文映射**（`PREDICATE_LABELS`，19 个）：`identity：…` 读起来像日志，评分者会跳读。未收录的保持原文——硬翻可能翻错，而谓词不参与评分。
  - `scripts/analyze_blind_scores.py`：**序数度量**（非等距）的 Krippendorff α，五项分开算。判读按方案第四节四条规则，**有优先级**：全面接近基线（先查泄漏）→ R1/R2 低（上下文缺陷）→ R1/R2 不低但 R3/R5 低（搭骨架，预期结果）→ 多数项不低于（可用草稿）。第一版把「多数项」写成「全部项」，又把 craft_low 排在多数项后面，导致「结构可用、文笔不可用」这个最有解释力的判读永远轮不到——已修。
  - **α 实现与 `krippendorff` 0.9.0 逐位一致**（5 组含缺失数据样例，差 <1e-9，开发期交叉校验后卸载，不进依赖）。序数与等距在偏斜分布下差很多：同一组数据 0.731 vs 0.304，用错会系统性低估一致性。
  - 空表**拒收而非插补**——插补会伪造一致性，而 α 的全部意义就是「是否独立得出同一判断」。
  - 一处没做到字面要求：方案写「评分者不知道共有几份稿」，实际份数可见（每人都是 4 份），隐藏的是**构成**。要给不同子集就得破坏 α 的「同一批评分单元」前提，权衡后保住统计效度。
  - 后端 **699 passed**（新增 `test_blind_review.py` 10 条）；`docs/人工文学盲评方法.md` 新增 §8。

- **v1.8.0 · 可选大纲模板（2026-12-09，方案 3.3 模板部分）**：四个模板 + 选择弹窗，纯前端。
  - `src/lib/outline-templates.ts`：短篇一条线（6 条，`chaptered: false`，不出现「第几章」）、三幕结构（10 条）、悬疑/揭示（9 条）、连载阶段（9 条）。「模板放前端」的理由：固定文案与顺序，无查询/权限/一致性要求；「选中即预览、可撤销」是纯前端行为。等需要按项目动态生成时再搬后端。
  - **「不选模板」是默认路径**：只在 header 与空态各加一个入口，AI 生成与手写两条路一字未改。
  - **已有大纲只追加不覆盖**：`templateInsertMode()` 在 `existingCount > 0` 时返回 `append`。不做成「问一下要不要覆盖」——覆盖会连带清掉节点归属，而这个损失界面上看不出来，误点代价不对称。
  - **风险应对的落法**：弹窗标题「用模板起个骨架」，描述明写「模板只是参考顺序，不是公式……不选也完全没问题」；填入后列表上方出现一次提示条说「不合用的直接删」，保存成功后自动收起（落库后已是作者确认的大纲）。
  - 未做：节拍卡、模板导出、按类型**自动选**模板（目前只做排序，匹配项排前面）。
  - 前端 build/lint 通过（11 条 warning，基线持平）；E2E 新增 `e2e/specs/outline-template.cjs` **28 项**，**8 个 spec 全绿**。
  - 顺手修掉一条新增 warning：新建弹窗原来用 `react-hook-form` 的 `watch()`，被 `react(incompatible-library)` 标记，改成 `useWatch({ control, name })`，告警回到基线 11 条。

- **v1.8.0 收尾（2026-12-06）**：§9.3 附件治理——参考图删除入口、孤儿附件「先预览、再确认」清理、删除项目连带收掉 `uploads/<project_id>/`（不动备份目录）；§3.3 节拍卡——先补方案数据契约（挂在节点上的场景/节拍清单，只规划、不进正文 prompt），再做后端 4 端点 + 节点详情 UI；上下文策略证据——实测 pin/exclude/来源过滤只改清单不改 prompt，且清单标记会被 `fit_context_user` 覆盖，修掉一条恒真断言并用 4 条 `xfail(strict=True)` 记录期望语义；**当时（v1.8.0）决定本期 C1 只做清单级审计、「固定来源」UI 暂不补——该决定已在 v1.19.0 推翻：装配尊重策略（`_policy_allowed` 贯穿装配与 prompt），前端补「固定来源」chips**。
- **v1.12.0–v1.17.0 · 方案剩余部分按计划推进（2026-12-06）**：五阶段计划的前四阶段已落地，每阶段提交 + 同名 tag。
  - **v1.12.0**：§3.9 逐段采纳（16 个未提交文件收口）；**v1.13.0**：R8 越界读按用户选择 A 落地——`read_source` / `get_project_snapshot` / `get_story_state` 越界仍返回内容但必须记 `warnings` 与 `data.cross_scope=true`，原 `xfail` 转正。
  - **v1.14.0**：§3.11 TXT/Markdown 导入（先预览章节映射再落库；不写版本、不排台账同步，并在响应与界面写明）。
  - **v1.15.0 / v1.16.0**：C2 章节摘要。新表 `node_summaries`；同 hash 复用不重复调模型；正文变更在同一事务里标 stale；按长度分档 120–180 / 180–300 / 240–360；故事线三态徽标 + 节点详情生成入口 + 检索命中带摘要（有才带）。
  - **v1.17.0**：C3。快照 `diff` 端点（块按 id 对齐，`content_hash` 判内容、`dropped`/`reason` 单独判；缺 hash 时状态是 `unknown` 而不是 `unchanged`）；`agent_runs.handoff_json` 存交接摘要，`POST :handoff` 只出草稿、`PUT` 保存、`GET` 读回并判失效；模型失败/额度不足/作者选择都退回确定性草稿（`fallback_reason` 写明），失败调用照样进 `llm_calls`。**新 Run 引用交接未做**——按 C1 的决策不碰 prompt 装配。
  - 顺手修掉两个真实缺陷：全局 `staleTime: 30_000` 会让「改完正文再看交接」在 30 秒内仍显示「来源仍有效」（两个新查询改 `staleTime: 0`）；交接弹窗五个字段必然超过 88vh，操作行改 `sticky bottom-0`，按钮不再被推出滚动区。
  - 验证：后端 **836 passed**（+24 条：diff 11 / handoff 11 / 归档 2）；前端 build 通过、lint **11 warning**（基线持平）；E2E **16 spec / 477 断言**全绿（新增 `agent-handoff` 21 项）；截图核对两处界面（对比面板、交接保存/失效）。真实 Provider 的交接质量**未验证**（按用户决定不跑真实评测）。
- **v1.18.0 · §3.9 补齐（2026-12-06）**：诊断模式 + Agent 提案在节点详情可见。§3.9 至此完全落地。
  - `POST /nodes/{id}/content:diagnose`：只给意见、不改稿；**每条意见必须指回原文**（先精确、再按去空白归一；仍对不上就保留并标 `quote_matched=false`），一条都对不上就报 502 而不是回「没什么问题」。不塞进 local-edit 的 mode：那条 `preview=false` 会保存正文。
  - `GET /projects/{id}/agent/proposals?status=proposed&node_id=`：节点详情「待确认提案」区，应用走同一端点；列表 `stale` 与应用判定共用 `_proposal_freshness`，不写第二套。局部编辑造不出提案（`run_id` 非空），所以「打通」= 可见并可应用。
  - 顺手修掉会丢稿的缺陷：应用提案后编辑器仍显示旧正文（表单只在挂载初始化），而干净表单的「保存修改」是禁用的 → 接着写再保存会覆盖刚应用的稿。现在节点数据变化且表单干净时自动同步，有未保存修改则不覆盖。
  - 验证：后端 **849 passed**（+13：诊断 9 / 提案列表 4）；前端 build 通过、lint 11 warning（基线持平）；E2E **18 spec / 500 断言**（新增 `diagnose` 13、`node-proposals` 10）。真实 Provider 下的诊断质量未验证。
- **v1.19.0 · 上下文线收口（C1 / C2 / C3）**：把「清单说一套、prompt 里另一套」这条根修掉了。
  - **C1**：`_policy_allowed()` 把策略翻译成「哪些部件允许进 prompt」，`build_user_for` / `_select_fit` / `_apply_context_fit` 全部以它为准；`fit_context_user` 不再把排除标记翻回「已注入」；pin 只覆盖预算（顶穿标 `degraded`），绕不过来源硬过滤；`included_sources` / `excluded_sources` 可从 Run 接口设。P0 任务块（`current_node` / `intent`）豁免——策略管「读什么材料」，不管「写什么」。3 条 `xfail(strict=True)` 转正，前端补「固定来源」chips。
  - **C2**：`chapter_summaries` 块把「前 3 章全文之外」的章节摘要带进装配（只取 active 且 hash 对得上的），丢弃顺序「最旧全文 → 全部全文 → P3 → 摘要」；正文保存后后台刷新**已有**摘要（不首建）、同节点合并、每项目每日 10 次（`app_config` 计数）。与方案的两处偏差（无 5 分钟延迟、不首建）写进实施状态。
  - **C3**：`POST .../turns` 的 `handoff_run_id` 在创建 Run 时把交接正文固定进 `write_scope_json.handoff`（≤1300 字），草稿工具带进装配成为 `conversation_handoff` 块（P1，不占可删预算）；来源失效时在注入文本前加提示。新端点 `GET /agents/handoffs` + 面板下拉。
  - **顺手修掉的真缺陷**：`latest_summary` 按 `created_at desc, id desc` 取最新，而时间只到秒——同秒内旧摘要与后台刷新的新摘要并排，可能把 stale 当 active 返回。改为按 SQLite rowid 取最新（检索、故事线共用）。
  - 验证：后端 **877 passed / 0 xfailed**；前端 build 通过、lint 11 warning（基线持平）；E2E **19 spec / 509 断言**（新增 `context-policy` 7 项，`agent-handoff` 扩到 23 项）。真实 Provider 下的成本与质量未验证（用户排在最后）。
- **v1.20.0 · §3.11 收尾（导入纳入台账）**：导入的稿子能进台账了，且是作者点第二下才花钱。
  - `POST /projects/{id}/import:text:ledger`（body `{node_ids}`）把导入章节排进 `ledger_sync_jobs`（`mode=background`，与保存正文同一条后台通道），每章一次提取。
  - 显式两步：`apply` 只建节点（`ledger_sync_queued=0`），界面在导入成功后停下来说明「每章一次调用，共 N 次」，由作者点「现在纳入台账」。
  - 幂等键 `import:节点:正文hash`；跳过逐条给原因（空正文 / 旁支不在当前路径 / 外来节点 / 已提取过）；单次上限 100 章；导入仍不写版本。
  - 验证：后端 **883 passed**（+6）；前端 build 通过、lint 11 warning（基线持平）；E2E **19 spec / 512 断言**（`text-import` 扩到 18 项）。
- **v1.21.0 · 首轮盲评问题解决**：报告见 `docs/首轮盲评问题解决报告.md`。除篇幅自适应外还修了三处**产品真缺位**（与评测材料无关）：① `core` 为空时提示词降级，不再要求落在「（未填写）」上；② **正文 prompt 里此前没有人物设定**——新增 P0 块 `character_cards`（只取人物卡）；③ 语义体检此前只对照台账摘要、不对照前文原文——新增 `semantic.unclear_reference` / `semantic.self_contradiction` 两条规则并把前 3 章正文摘录加进对照材料；另给事实块附上「原文证据」。④ 新增冲突规则 `ledger.incapacitated_moves`（台账写明某人卧床不起，正文却让他照常行动）。⑤ **修掉盲评评分锚点的错误**（原稿按「第三人称生涩少女」量一篇第一人称文本，导致作者原文 R2 只给 2 分）。**未做**：篇幅软提示、指代密度的纯规则版检查。
  - `llm/length_target.py`：目标 = 最近 5 章字数**中位数** × 粒度倍率（概述 0.5–0.7 / 场景 0.8–1.2 / 混合 0.7–1.0），下限 250 字、上限 2×；没有前文时回退原档位默认值（400–700 / 800–1400 / 1000–1800）。
  - 提示词：固定「目标 1000–1800 字」换成「目标约 X–Y 字（与前几章体量相当）」，并补停手规则「写不到目标不要注水，超出只允许多节拍冲突」。`GenerationSettings` 新增 `length_mode` / `target_chars`。
  - 评测脚本新增 `--style-profile`（注入文风卡）、`--seed-summaries`（先给前文生成摘要，v1.19 的摘要装配才吃得到）、`--audit`（记录冲突与 lint，不改稿），并把三样输入写进稿件 JSON；评分说明加「填分前核对每行编号」。
  - 验证：后端 **908 passed / 0 xfailed**（本轮 +24：篇幅自适应 10、人物卡 + core 降级 5、语义新规则 3、卧床状态冲突 6）；前端 build 通过、lint 11 warning（基线持平）；E2E **19 spec / 512 断言**全绿。**未做**：生成后的篇幅软提示（要穿过质量门禁）、指代密度的纯规则版检查。
- **v1.22.0 · F1 正文生成尊重上下文策略**：C1 之前只接到 Agent 草稿——`routers/tree.py` 调 `build_content_context` 一直没传 policy，作者排除在正文生成里不生效。
  - `ContentGenerateRequest` 新增可选 `included_sources` / `excluded_sources` / `author_excludes`；`_content_policy()` 默认全来源 + 当前路径（与旧请求等价），非法来源 422 `CONTEXT_POLICY_INVALID`，不静默丢块。
  - **修一个被掩盖的 bug**：`_POLICY_PARTS` 有 `setting_item`，但 `_SOURCE_CLASS` 没映射，而 `source_allowed()` 对未知类型一律拒绝——**Agent 草稿路径早就在静默丢人物卡**。补 `"setting_item": SOURCE_CANON`，并把注释改成与实现一致（未登记即拒绝，不是「视为 Canon」）。
  - 前端预览弹窗的上下文清单可逐块「排除 / 恢复」，重新生成时带 `author_excludes`；重新生成后由后端 reason 接管，显示「作者排除」而不是「下次生效」。
  - 删掉 `services/local_edit.py` 的 `build_edit_context_note` 死函数（全仓无调用者；局部编辑的 prompt 本来只用选区与前后文，不装配台账）。
  - 验证：后端 **914 passed**（+6：默认保留人物卡、摘要/邻近章节排除、included 收窄、422、API 清单落到 reason）；前端 build 通过、lint 11 warning（基线持平）；E2E **20 spec / 519 断言**（新增 `content-policy-preview` 7 项）。
  - 同版本内跑完**真实 Provider 20-case 评测**：报告 `backend/tests/eval/reports/agent-eval-20261207T070018Z.md`（`mode: real`）。自动结构 **20/20**、检索 110 条三层 100%、**465,830 tokens**（输入 444,467 / 输出 21,363，单例最大 53,378）。状态：13 completed / 5 waiting_for_user / 1 partial / 1 cancelled。只覆盖协议与安全结构，文学质量仍待盲评；此前的 20/20 记录没有报告佐证，以本轮为准。
- **可观测性与 CI 门禁（2026-12-10，工作区未提交）**：补「上线后怎么看」与「改动怎么拦」。
  - 请求追踪 `app/observability.py`：纯 ASGI 中间件（不缓冲 SSE），`X-Request-ID` 沿用/生成/校验（≤64、安全字符），响应头带回；一行 JSON 访问日志只记 method/path/status/duration/project/user，不记 query 与 body；进程内请求计数与 p50/p95（样本有上限）。
  - 健康检查分两级：`/health`、`/health/live` 只证存活；`/health/ready` 查库、schema 版本（v6）、上传目录可写，失败 503 并逐项说明；`auth_guard` 公开路径同步。
  - 管理页第 4 个 tab「运行状态」：`GET /api/v1/admin/metrics` 返回本进程指标 + 最近 24h `llm_calls`（调用/成功/失败/p50/p95/tokens/成本）+ 台账任务队列；前端新面板与 `useAdminMetrics`。
  - 安全收口：admin router 挂 `dependencies=[Depends(require_admin)]`。此前 `auth_guard` 对 `/api/v1/admin/` 直接放行，而 `/admin/overview|users|projects` 端点没声明依赖，multi_user 下可匿名读账号与全站项目；已加回归测试。
  - cookie 增加 `auth_cookie_secure`（默认 false；公网 HTTPS 设 true），本地 http 不受影响。
  - CI `.github/workflows/ci.yml`：后端 pytest / 前端 build+lint / OpenAPI 漂移三个 job，生成物落后于后端直接红。
  - 验证：后端 **935 passed / 1 skipped**（+6 `test_observability.py`）；前端 build 通过、lint 11 warning（基线）；`pnpm gen:api` 两次 hash 一致；E2E `accounts` **21/21**（新增运行状态 2 条），console/失败请求 0。
  - 未做：e2e nightly workflow（GitHub runner 的浏览器安装路径未验证）；跨进程观测仍是单进程口径。**提交时应把版本号提到 2.1.0 并重跑 `pnpm gen:api`。**

- **并发压测与连接池修复（2026-12-10，工作区未提交）**：新增 `scripts/load_test.py`（`--spawn` 自起临时后端 + fake provider + 临时库），读 / 生成 / 取消三组指标；报告 `docs/性能压测-2026-12-10.md`，原始数据 `docs/perf/load-ai{2,8}-2026-12-10.json`。
  - 实测（本机 Windows、单 worker、fake 25ms/块）：读 ~100–200 req/s，p95 8–408 ms；AI 上限 2 时 20 并发首字 p95 **5002 ms**，上限 8 时 **1131 ms**；整段 ~0.56 s 与并发无关；取消 204 后 26–29 ms 停。
  - **压测暴露出真问题**：SQLAlchemy 连接池默认 5+10，20 并发 SSE 占满后 30 s 抛 QueuePool timeout（客户端 ReadTimeout）。修法：`db_pool_size` / `db_pool_max_overflow` 可配（默认 10/20）+ 流式路由取完路径后 `session.close()` 提前归还连接。
  - 局限：fake provider、单机回环、未过 nginx；每档 8–20 次生成，p95 是粗粒度参考。

- **前端单测与路由拆包（2026-12-10，工作区未提交）**：补「前端怎么保证质量」与首屏体积。
  - vitest 5 + `src/**/*.test.ts`（node 环境，不引 jsdom）：SSE 增量解析 7 条（跨 chunk 半截 JSON、CRLF、坏 data）、行级 diff 8 条（先删后增、行号归属、degrade 上限）、字数口径 4 条；`pnpm test` **23 passed**。
  - 抽出 `lib/sse-parser.ts`（纯字符串处理），`api/http.ts` 改用它；`StreamEvent` 从 http 再导出，调用方不变。
  - 路由级 `React.lazy` + `Suspense`：首屏 JS **1,229 kB → 327 kB**（gzip 366.64 → **100.69 kB**），树页单独 296 kB（gzip 94.89）。
  - CI 前端 job 增加 `pnpm test`。
  - 验证：`pnpm build` 通过、lint 11 warning（基线）；E2E `accounts` 21/21（顺手修掉站点标题断言的时序竞态）、`node-proposals` 10/10，console/失败请求 0。

- **E2E nightly 与 POSIX 进程组修复（2026-12-10，工作区未提交）**：
  - 新增 `.github/workflows/e2e.yml`：每天 UTC 19:00（北京 03:00）+ 手动触发，跑全套 21 spec；步骤 = 后端 sync → 前端 build → e2e npm install → 中文字体 → 浏览器准备 → run-all。浏览器优先用 runner 自带 Chrome，没有就按 `playwright-core` 的版本装 Chromium。
  - **修 harness 的可移植性 bug**：POSIX 上按进程组杀 uvicorn（`process.kill(-pid)`），但 spawn 没开 `detached`，只能杀掉 `uv`、python 变孤儿并握着管道，CI 里会表现成「测试全过但命令不返回」。已加 `detached: process.platform !== 'win32'`；Windows 走 `taskkill /T` 不受影响。
  - 未验证：workflow 尚未在 GitHub 上真实跑过（本地等价命令全绿：accounts 21/21）。首次建议用 `workflow_dispatch` 手动跑一遍。

- **项目卡与多进程边界（2026-12-10，工作区未提交）**：
  - 新增 `docs/项目卡.md`：一页版问题/三个决策/量化结果/限制/10 分钟讲法，数字全部来自仓库与评测报告。
  - 新增 `docs/多进程边界.md`：五处单进程假设（信号量、取消注册表、台账认领、看门狗、SQLite/上传目录）逐条给证据与改法，附「有 Docker 后怎么验证」与改造顺序（原子认领 → 取消落库 → 信号量外置 → PG → 看门狗租约）。
  - `/admin/metrics` 的 process 增加 `pid`，管理页运行状态显示 PID —— 多 worker 时用来看请求落在哪个进程。

- **监控告警最小闭环（2026-12-10，工作区未提交）**：
  - 新增 `app/services/runtime_metrics.py`：管理页 JSON 与 Prometheus 文本共用一份「24 小时窗口 / 最近秩分位」计算，避免两处漂移。
  - 新增 `GET /api/v1/metrics`（`include_in_schema=False`）：Prometheus 文本，静态 Bearer token；**未配置 `STORYWEAVER_METRICS_TOKEN` 返回 404**，不进 OpenAPI。auth_guard 公开该路径（token 自己把关）。
  - `docs/监控告警.md`：指标清单、scrape 配置、5 条告警规则（5xx 比例 / 请求 p95 / 模型 p95 / 台账失败 / readiness）、无 Prometheus 时的 cron 替代、单进程口径边界。
  - 验证：`test_metrics_endpoint.py` 4 条（404 开关、401、文本格式、multi_user 无会话可抓）与既有 13 条共 17 passed。

- **检索对照实验（2026-12-10，工作区未提交）**：
  - 新增 `scripts/eval_lexical_baseline.py`：char n-gram TF-IDF + 余弦，跑同一批 110 条案例（40/45/25），不下载模型、纯标准库。
  - 结果：tau=0 时标准 **100%**、难例 **95.6%**、负例 **0%**；tau=0.10 时负例 88% 但标准召回掉到 37.5%。2 条关键漏召回都是单字「水」（高词频 / 分支隔离）。
  - 结论写进 `docs/检索对照实验.md`：召回不是瓶颈，「不回答」与分支/版本隔离才是；换 embedding 不会解决这两块，所以暂不引入向量库。
  - 新增 `tests/test_lexical_baseline.py` 锁住口径（标准 100%、难例 ≥90%、tau=0 负例 0%、关键漏召回 2）。

- **任务原子认领（2026-12-10，工作区未提交）**：多 worker 边界第一项。
  - `ledger_sync._claim_job` / `shot_plan_job._claim_job`：一条 `UPDATE ... WHERE status='pending'`，rowcount=1 才执行；替换原来的「读后判断」，消除两个进程同时接手同一任务的窗口。
  - 拆镜只认领 pending：启动补跑前 `recover_interrupted_jobs` 已把 running 重置为 pending；把 running 放进来会重复拆镜。
  - 测试：`test_claim_job_is_atomic`（两会话抢同一任务，第二次 False）、`test_run_job_skips_job_claimed_by_another_process`（被抢先不调模型）。
  - 验证：后端 **943 passed / 1 skipped**；`docs/多进程边界.md` 第 3 处标为已修，改造顺序下一项是取消标记落库。

- **跨进程取消标记与 schema v7（2026-12-10，工作区未提交）**：多 worker 边界第二项。
  - 新增 `ai_cancel_flags` 表（request_id / expires_at / created_at）与 v7 迁移；`CURRENT_SCHEMA_VERSION = 7`。
  - `ai_cancel`：取消先写内存再落库；`is_cancelled` 内存优先，未命中时每 0.5 秒最多查一次库；未 configure 时纯内存（测试与单进程行为不变）；库故障只记警告，不影响取消。lifespan 调 `configure(SessionLocal)`。
  - 归档：`ai_cancel_flags` 进 `GLOBAL_TABLES`（运行时状态，不随备份迁移）。
  - 验证：`test_ai_cancel_db.py` 4 条（跨进程可见、过期忽略、库故障降级、查询节流）；后端 **947 passed / 1 skipped**。

- **跨进程 AI 槽位与 schema v8（2026-12-10，工作区未提交）**：多 worker 边界第三项。
  - 新增 `ai_slots` 表（固定行 + 租约）与 `services/ai_slots.py`；`CURRENT_SCHEMA_VERSION = 8`。
  - 抢槽：`UPDATE ... WHERE holder IS NULL OR expires_at < now` 的 rowcount=1；释放只清自己的行；租约 TTL=请求期限+60s。
  - `LLMService` 改用 ai_slots；未 configure 时退回进程内信号量（单进程行为不变），本地模式也遵守排队超时（`AI_BUSY`）。
  - `ai_slots` 进归档省略表；`test_db` 期望表清单同步。
  - 验证：`test_ai_slots.py` 3 条 + `test_service_limits` 更新；后端 **950 passed / 1 skipped**；E2E 流式 8/8、生成耗时 563 ms（无回归）。

- **多进程实测（2026-12-10，工作区未提交）**：不用 Docker，两个真实 uvicorn 进程共享一个临时 SQLite 库。
  - `scripts/multiworker_check.py`：4 项检查——A/B 各自生成、`ai_max=1` 时并发总耗时 3.46 s ≈ 2×单次（槽位确实跨进程共享）、A 生成时从 B 取消 0.57 s 以 `AI_CANCELLED` 结束。
  - 报告 `docs/多进程实测-2026-12-10.md`：写清「同机、非 PG、看门狗未覆盖、认领靠单测」四条边界。
  - 结论：边界里的前 3 项（槽位/取消/认领）在真实双进程下成立；剩下看门狗与 SQLite 写吞吐仍未修。

- **启动恢复按心跳（2026-12-10，工作区未提交）**：多 worker 边界第 4 项。
  - `ledger_sync`、`shot_plan_job`、`agent_runtime` 的启动恢复不再「重置全部 running」，而是只看 `heartbeat_at` / `started_at`：比阈值新就跳过，留给持有者；阈值分别为 300 s / 960 s / 360 s。
  - 新增 `shot_plan_stale_seconds=960`；判断**不拿 created_at/updated_at 兜底**，否则「刚建好还没开始跑」的 running 会被误判成新鲜。
  - 测试：三处各一条「新鲜心跳不抢」；后端 **953 passed / 1 skipped**。
  - 边界文档现在只剩第 5 项（SQLite/文件部署形态）。

- **最终回归与部署清单（2026-12-10，工作区未提交）**：完整 E2E **21/21** 在最终状态通过；新增 `docs/2.1.0部署清单.md`（备份、构建 loom、重启、`/health/ready` 验 schema 8、浏览器验收、回滚）。部署未执行。

- **P1/P2 收尾（2026-12-10，已提交待 push）**：
  - Web Vitals 基线 `e2e/perf-vitals.cjs`：LCP 616/592 ms、CLS 0.000/0.001、树页 1 次 70 ms 长任务。
  - 备份恢复演练：v6 备份 → 副本校验 → 迁移 v8，integrity/外键/行数全部通过；新增 `scripts/verify_backup.py`。
  - 线上真实模型冒烟：游客 → 新建项目 → AI 开篇，9 秒 3 候选，console/失败 0。
  - nginx 加 Permissions-Policy；CSP 因 add_header 继承规则暂缓。

- **CI 修复（2026-12-10）**：`pyproject.toml` 加 `addopts = "-m 'not perf'"`；首轮 CI 因 2 条 perf 测试在 2 核 runner 上跑而失败。第二轮暴露 `test_remove_project_dir_refuses_symlink` 的复制粘贴残留断言（Windows skip 掩盖），换成 `assert link.is_symlink()` 并在服务器 Linux 验证。**第三轮 CI（077e98d）全绿**。

- **GitHub Actions 全绿（2026-12-10）**：CI 三 job + E2E 21/21（`62956de`）。修了 perf 默认排除、软链接测试残留断言、focus-mode 未等待参考栏数据；`node-proposals` 的「applied 但正文未变」间歇性失败已加日志，根因待 nightly 观察。

## 协作规则

- 版本号（2026-12-01 起）：当前 **v2.1.0**（四处 2.1.0：`pyproject.toml` / `uv.lock` / `package.json` / `openapi.json`；本轮改动待提交；schema v6）。版本号同时写在 `backend/pyproject.toml`、`backend/uv.lock`（改完跑 `uv lock`）和 `frontend/package.json`，三处必须一致。以后每次功能更新都要改版本号再 commit，并打同名 tag：修 bug / 小调整 → 末位 +1（1.1.1）；新功能（如大纲第二版）→ 中间位 +1（1.2.0）；大改且旧数据要迁移 → 首位 +1（2.0.0）。FastAPI 的 `app.version` 由 `app/version.py` 从 `pyproject.toml` 读取，不要另写硬编码；改版本后跑 `pnpm gen:api` 同步 `openapi.json`。
- 版本轨迹：v1.1.0（分镜提示词/辅助建卡）→ v1.2.0（上下文契约统一 + Agent 快照 + 检索抽取 + 版本恢复）→ v1.3.0（方案续做 8 项：WAL、ContextPolicy、确定性检索、标注集扩容、快照保留、共享差异组件、草稿自动恢复、schema_version 迁移）→ v1.4.0（真实评测修复 + 留出法盲评素材：案例绑定校验、prompt v2 停止条件、`final_answer` 落库、预算校准、向阳 fixture/案例集、留出 fixture 与生成脚本）→ v1.5.0（方案 3.7 全文搜索与安全替换、3.11 完整项目备份与恢复：归档格式 1.0、临时库校验、ID/FK 全量 remap、覆盖前自动备份、执行队列不恢复运行态）→ v1.6.0（方案 3.9 局部 AI 编辑：字符偏移锚定选区、按构造保证选区外不变、上下文回显剥离、建议稿比例校验、共享 diff 双栏对照、乐观锁保存）→ v1.7.0（方案 3.10 作品库状态与标签：schema v4 加 `projects.status`/`tags_json`、筛选排序与全库口径计数、归档≠软删除、继续写作直达末章、删除需手输标题；3.8 专注模式与参考栏：只读参考栏、快捷键、窄屏抽屉；3.1 起步入口：schema v5 加 `work_type`/`guidance`、可选可跳过、首次进入提示；E2E 脚本入库）→ v1.8.0（盲评材料打包与 α 统计：去标签随机编号、前情提要同源校验、序数度量 α 与优先级判读、空表拒收；3.3 可选大纲模板：四模板、可改可删、已有大纲只追加不覆盖、短篇不拆章）→ v1.9.0（3.3 节拍卡：`beat_cards` 表、4 个作者端点 + 生成/应用/重排三个 AI 与顺序端点、节点详情两行卡片、AI 生成先预览再应用、md/JSON/交接包三处导出、窄侧栏 280px 适配；顺带修掉正文字段按钮行的既有横向溢出）→ **v1.10.0**（3.2 灵感花园：`inspiration_cards` 表、灵感卡 CRUD/归档/行内编辑、随机组合不调模型不写库、向导问答短篇 5 问长篇 6 问可全跳过、AI 前提候选只预览、前提 → 故事事实六字段草稿复用既有逐字段预览、覆盖作者原文前先确认）→ **v1.11.0**（3.4 长篇故事线只读视图：一个端点复用大纲/路径/台账，不推断时间线，跨分支条目按 `on_path` 标注而非删除，状态分「已确认/推断」「真实关系/演戏中」「计划/已埋」，大纲覆盖面板与 32 条滚动、窄屏列表；步骤条 9 → 10）→ **v1.12.0**（3.9 逐段采纳：原文与建议按空行分段配对、逐段勾选、用后端返回的偏移重拼；有未保存修改时要求先保存——否则偏移错位且其它改动会被静默覆盖）→ **v1.13.0**（R8：三个只读工具按 `policy.all_path_ids()` 判定越界，越界读允许但 `warnings` 必须写明章节与 node_id，`data.cross_scope=true`，与 `search_story` 同口径）→ **v1.14.0**（3.11 外部稿件导入：TXT/Markdown 先预览章节映射再落库，切章规则/截断/编码都留痕；不写版本、不排台账同步）→ **v1.15.0**（C2 章节摘要后端：`node_summaries` 表、按正文 hash 复用、正文一变即 stale、长度分档）→ **v1.16.0**（C2 前端与检索接入：故事线三态徽标、节点详情生成区、检索命中带摘要与状态）。
- 用户确认后才 commit；未确认的改动留在工作区。
- 动手前先读设计说明；先给计划，确认后再改代码。
- 不自行扩大范围；要加功能先问。
- 先跑通一条竖切，再做 polish；不要先做“大而全”。
- 库选型以“能省 2 天以上”为标准；说不清用途的不要装。
- 每次改动后更新设计说明的“进度/决策”，保持单一真相。
- 代码注释、UI 文案用中文；变量/函数名用英文。
- `research/` 只是原始调研，不是设计源；不要把它当需求。该目录已在 `.gitignore` 中，只留在本机，不进存档。