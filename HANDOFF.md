# 故事编织机 · 会话交接（2026-12-05）

> 新会话先读本文件，再读 `CLAUDE.md` 和 `故事编织机_V1设计说明.md` 第 12 章。
> 设计细节以设计说明为准；本文件只记录“现在在哪、还剩什么、下一步做什么”。

## 0. 这是什么

本地 Web 工作台：人机共创故事 → 设定集 → 分镜 → 交接文档。
V1 不生成音频、图片或视频；产出是交给豆包/即梦/剪辑的故事 + 分镜包。
技术栈、协作规则、用户偏好见 `CLAUDE.md`。

## 1. 当前状态（2026-12-05）

- **2026-12-05 Agent MVP 纵切收尾**：项目级 Agent 面板、动态工具运行时、持久化 Run/步骤/提案、提案确认与拒绝、取消/恢复、来源深链已实现。补充了上下文指纹、粗细分离写入授权、provider 预算预扣、turn 幂等载荷绑定和 proposal 刷新/错误反馈。fake 自检任务案例自动结构 `20/20`、检索 `41/41`（Recall@5 `100%`）；真实 DeepSeek 20-case 与人工文学盲评仍未执行。实施状态与遗留项见 `docs/Agent化实施状态.md`。

- **后端**：`cd D:\故事编织机\backend && uv run pytest -q` → **535 passed**，1 条既有 Starlette/httpx 弃用 warning。
- **前端**：`cd D:\故事编织机\frontend && pnpm build` 通过；`pnpm lint` 通过，仅有既有 warning。
- **浏览器 E2E（fake provider + 临时库）**：
  - 12.12 回归 37/37；
  - 12.12 收尾 16/16；
  - 12.13 设置页 29/29；
  - 12.13 retcon UI E2E 32/32（fake provider + 临时库；取消不发 PATCH、不写库）；
  - 12.14 大纲 30/30（fake provider + 临时库；脚本 `D:\tmp\storyweaver-e2e\outline-e2e.cjs`）；
  - 12.15 故事事实预览重新生成 14/14 + 同步正文 12/12 + 失败注入 7/7（脚本 `regen-e2e.cjs` / `regen-sync-e2e.cjs` / `regen-error-e2e.cjs`，端口 8015）；
  - 非预期 console 错误 0、非预期失败请求 0。
- **真实 DeepSeek**：12.12 gate 保存冒烟通过（1 次调用，7 事实 + 1 关系 + 2 伏笔）；12.13 的 sync / audit **已跑真实 DeepSeek 冒烟**（deepseek-flash，2 次调用 / 4156 tokens，均 success 无重试；限制见 §4）；12.14 大纲 **已跑真实冒烟**（deepseek-flash，真实库副本的「怪物」项目，2 次调用 / 6978 tokens：15 条大纲 + 带大纲候选 3 条；限制见 §4）。
- **真实模型小矩阵（AI 文本生成加固后，2026-11-29）**：10 次调用、0 失败；prompt 22,641 / completion 5,249 tokens。短章起草 PASS（548 字 / 4.41s / 1 warning / 0 冲突）；长文润色修复前 7579→3519 字（46.4%），修复后 7579→7552 字（99.6%）；6a/6b 方向各 5 条 PASS；输出净化 PASS；无变化台账任务 succeeded，但样本仍提取出事实，`no_changes=true` 未被真实样本覆盖。限制见 §4。
- **真实模型验证（叙述粒度 + 候选分支，2026-11-30）**：3 条候选 summary **314 / 294 / 303 字**，core 84 / 92 / 105 字；选中一条场景式正文 **1562 字**；默认设置正文 **3001 字**（≥1000，但超过 1800 软上限）；5 次调用、0 失败、13,338 tokens；无围栏/标题/自检旁白。
- **工作区**：分支 `w1/loop`，无远程仓库（只存在本地）。**v1.0.0** = tag `v1.0.0`（2026-12-01），包含大纲功能 commit `ac90c8e` 与随后文档 commit；**v1.0.1**（2026-12-01）为故事事实预览「重新生成」按钮（设计说明 12.15，仅前端）。此前的 AI 文本生成加固 6 个 commit + 故事事实非空 + 叙述粒度/候选分支（`ea41ae6` / `17a74e9` / `8e4564a` / `ed7a48a` / `007a407` / `8f856ba` / `acc7846` / `3ffd611`）都在其下。版本号规则见 `CLAUDE.md` 协作规则（三处一致 + 同名 tag）。`research/` 已加入 `.gitignore`（2026-12-02），调研原文只留本机、不进存档。
- **PPT**：`D:\Agent\diagrams\storyweaver-context-matrix-ppt.html` 已 5 页（封面 / 矩阵 / 详细流程 / 大白话流程 / 口径页）；第 3 页「12.12 保存门禁」已标为已落地。另有一份 12 按钮 deck：`D:\Agent\diagrams\storyweaver-ai-buttons-ppt.html`。

## 2. 已完成（按时间）

- **V1 样板间**：三张台账表（事实/关系/伏笔）、ContextPack P0–P3、5 项冲突检测、lint/语义门禁、`/ledger` 页、确认正文后自动提取。
- **V1.1 叙事补全**：facade 演戏/揭示、伏笔到期软提醒、语义体检（6 类，失败降级）、台账页筛选/搜索。
- **12.11 方向预检与台账补丁**：方向 5 项预检（否定/假设/转述跳过）、理由 → 模型 `LedgerPatch`（≤5 条操作、逐条证据）、生成与审核共用临时 overlay、保存时同事务写正文/版本/补丁。
- **12.12 台账提取可靠性**：
  - AI 生成保存走 `ledger_sync=gate`：最多 3 次提取，成功才同事务落库；失败 `LEDGER_SYNC_FAILED`，不写正文、草稿保留。
  - 手动保存走 `background`：正文 + `ledger_sync_jobs` 同事务，后台重试，状态可见，失败可重试/手动补录。
  - 空提取 `no_changes` / `reason`；长正文空提取需确认；gate strict、background partial；幂等键、stale hash 丢弃、启动补跑、孤儿标记清理。
  - 12.11「补丁未落到正文」三选一：仍然登记 / 丢弃补丁并保存 / 取消。
  - gate 进度是诚实的「正在同步台账（最多 3 次）」spinner；跨请求延迟队列明确不做。
- **12.13 故事事实生成/同步/冲突**：
  - 无正文：手动直接保存；AI「生成故事事实」只读标题、灵感、内容边界、内容素材，重新规划，不读主题/旧故事事实/正文。
  - 有正文：按钮「同步正文」，只从当前路径增补；旧值保留，没新内容 `no_changes`，不整份重写，`ending_direction` 不凭空补。
  - 有正文手动改：只审计改动字段，冲突四选一：以正文为准 / 只影响后续（retcon）/ 去改正文 / 这是计划；计划存 `planned_fields`，retcon 写台账版本。
  - 预览：左旧右新、逐字段「采用」、默认只勾变化字段、全选/全不选、应用所选（N/M），应用后回表单，页面保存才落库。
  - 不做“正文保存前查故事事实”的额外门禁（用户明确要求忽略）。
- **12.13 验证（2026-11-29）**：
  - 真实 DeepSeek（deepseek-flash + 临时库）sync / audit 各 1 次、均 success 无重试，合计 4156 tokens：sync 仅增补 characters / world / rules（均带 evidence，3 章 / 1519 字，`no_changes=false`）；audit 只审计 characters / tone（characters 判 `text_wins`，证据节点落在 ch1，id 稳定）；retcon 台账旧值 `superseded` + `valid_to_node=ch3`、新值 `active` + `valid_from_node=ch3`；planned `rules` 按「计划中」渲染。
  - retcon UI E2E（fake provider + 临时库）**32/32**：冲突弹窗四选一、PATCH `retcon_fields=["characters"]`、刷新保留新值、取消不发 PATCH 也不写库；非预期 console 错误 0、失败请求 0。
  - 非阻塞观察：tone 被判 `text_wins`（期望 `no_conflict`），可后续收紧 audit 对“基调”类字段的判定口径；sync 的 characters / world 追加段复述旧值语句，可考虑 prompt 明确“不要复述旧值”或近似句去重。
  - 剩余：`planned_fields` 仍缺「取消计划」入口；12.11 完整方向链路 E2E 未跑。限制：仅一次真实采样，未覆盖非法 JSON、超时、可重试错误与服务端重试，未在真实模型下验证前端保存交互，planned 仅验证 rules，未验证多分支 retcon 边界。
- **AI 文本生成审计与加固（2026-11-29）**：6 个本地 commit 覆盖生成主链路、台账后台任务、前端并发/保存锁与其他 AI 按钮；后端 336 passed，前端 build/lint 通过。方向建议拆为 6a 起草（故事事实/路径/完整台账/AI 写作设置 + ≤300 字旧稿）与 6b 润色（全文/合同/体检）；门禁冲突两阶段各 2 轮、warning 不 block、放宽贯通 lint；可删预算 20000（P0/P1 不计，逐章裁剪）；起草输出 8000、截断重试、失败回退上一版；长文润色分段且每段 ≥80%；后台看门狗/无变化自动成功/取消检查点/幂等载荷/独立执行器；AI 信号量 2 + 300s deadline；保存带 `base_content_hash`、AI 请求可取消、保存锁；其他按钮分镜替换/追加、设定卡合并、候选部分成功、故事事实审计回退。**无正文 plan 六字段非空**（空字段补全一次，仍空 502 `STORY_BIBLE_EMPTY_FIELDS`；有正文 sync 仍允许空）。真实模型见 §1；明确未修见 §4。
- **叙述粒度与候选分支（2026-11-30）**：AI 写作设置新增叙述粒度（概述/场景/混合，默认**场景式**）；概述 400–700 字、场景 **1000–1800 字**、混合 800–1400 字；修复 `uses_overview`，场景/混合不再被 2–5 句短 prompt 压短。候选 `summary` 改为 **150–300 字、4–6 句**（触发→阻碍/代价→转折/新信息→结尾钩子），`core` 改为「节点结束时的状态变化」；候选注入叙事台账 + 父节点路径**前两章正文全文**；校验 summary ≥80 字、core ≥5 字，不合格跳过并计入 `skipped`。后端 **340 passed**；前端 build/lint 通过；真实模型 3 条候选 314/294/303 字，场景正文 1562 字，默认 3001 字（观察项）。粒度开关/候选卡未跑浏览器 E2E。
- **12.14 大纲（2026-11-30）**：新增第 2 步「大纲」页（步骤条 7 → 8）。`outline_items` 表 + `nodes.outline_item_id`（旧库自动补列并建索引）；一条大纲由多个节点共同完成，大纲是方向不是锁死。
  - `POST outline:generate` 只预览不落库：读故事事实 + 当前路径 + AI 写作设置，返回条目与已有节点的归属、`warnings`；条目 <3 补全一次，仍不足 502 `OUTLINE_TOO_FEW`；输出上限 4000 token、全局 AI 时限、可取消。预览逐条勾选 → 应用回填草稿 → `PUT outline` 整体保存。
  - 候选生成注入「大纲块」（全部条目 + 已写节点数 + 当前条 + 下一条）；候选用 `outline_step`（stay / advance）报数并写入归属，越界 / 非法只提示不阻断；开篇候选归属第一条并在选中后并入正式根；手动子节点继承父节点、根节点取第一条；节点详情「所属大纲」可改。
  - 正文 ContextPack 新增 P0 块 `outline`「本章所属大纲」；无大纲时所有 prompt 与行为逐字不变。
  - 验证：后端 **360 passed**；前端 build/lint 通过（无新增 warning）；Edge E2E **30/30**；真实库副本自动迁移通过；真实 DeepSeek 冒烟 2 次调用通过（15 条大纲，已写 3 章被准确概括并续写到结局；带大纲的候选 3 条都围绕当前条）。
  - 冒烟处理：同一章节被分给两条 → 只保留第一条并计入 warnings；候选倾向一直 stay → 当前条已写 ≥3 个节点时提示优先 advance。

- **上下文契约统一 + Agent 快照 + 检索抽取 + 版本恢复（v1.2.0，2026-12-05）**：按 `docs/产品优化与Agent上下文实施方案.md` 只做可演示纵切，未按原方案 94–147 PD 全量排期（评审 B6：与单人项目错配）。四块落地：
  - **C0 数据契约**：新建 `backend/app/llm/context_manifest.py`，成为 `ContextBlock`/`ContextManifest` 的唯一实现（`MANIFEST_VERSION=v2`、`ESTIMATOR_VERSION=cjk-v1`、稳定 reason code、`estimate_tokens` 字符分档 + 10% 余量、`path_id_of`、`build_manifest`/`encode_manifest`/`decode_manifest`/`upgrade_legacy_manifest`）。`context_pack.py` 删除本地块定义改为复用，10+ 个块补齐 `kind/source_type/source_id/path_id/source_refs`；`ContentContext` 新增 `path_id`/`target_node_id`/`total_estimated_tokens`/`block()`；`build_content_context` 新增 `excluded_block_ids`（作者排除只影响本次装配，块仍留在清单里并标 `excluded_by_author`）；空块标 `empty_source`。`schemas.py::ContextBlockRead` 同步扩展到全字段，否则新字段会被 Pydantic 静默丢弃。
  - **C1 上下文快照**：新增 `agent_context_snapshots` 表（`run_id/project_id/node_id/context_fingerprint/manifest_json/policy_json/trigger/created_at`，只追加）。`generate_content_draft` 与 `AgentDraft` **同事务**写快照，`manifest_json` 与草稿**逐字节相同**，避免"草稿说删了、快照说没删"。新增 `GET /projects/{id}/agent/runs/{run_id}/context` 与 `GET /projects/{id}/agent/context/{snapshot_id}`；`stale` 复用提案的 `context_fingerprint`（同一口径，不会一边过期一边有效）；目标节点已删时返回 `null` 而不是谎报有效。
  - **C4 检索抽取**：`search_story` 的检索逻辑抽到 `backend/app/services/retrieval.py`（`search_paths` / `RetrievalMatch` / `RetrievalResult`），工具只负责范围解析与响应映射，评测可脱离 Agent 直接重放。检索集 30 → **41 条**：新增 8 条难例（一字/两字高频词、分支隔离、历史版本、同词多命中）与 3 条负样本（`expected_empty`，其中 1 条专门验证"支线词不得越界"）。`eval_agent_cases.py` 的硬校验改为 `≥N` + `family` 覆盖度 + `MIN_HARD_CASES`/`MIN_NEGATIVE_CASES`，指标新增 `hard_recall_at_5`、`negative_pass_rate`、`positive_cases`。
  - **S1 版本恢复**：`POST /nodes/{id}/revisions/{revision_id}:restore`，走同一条 `content_save` 路径（台账同步/版本/门禁语义与手动保存一致）；恢复是"再写一次"，被恢复的旧版本保持不变，当前正文成为新版本，因此恢复可再撤销。只回退正文，标题/摘要/核心保持当前值。前端 `RevisionHistory` 面板（展开全文、标出"与当前正文相同"、恢复后回填表单）。
  - **顺带修掉的真实缺陷**：`node_revisions.created_at` 只精确到秒，同一秒内连续保存的"新的在前"靠随机 UUID 排序，**实测会错序**（单跑通过、全量失败暴露）。新增 `seq` 写入序号（`record_revision` 取 `max(seq)+1`），读取/裁剪统一走 `revision_order()`；`db.py` 给旧库补列，旧数据 `seq=0` 回退到 `created_at`。
  - **歧义处理记录**：方案要求"新建 `ContextManifest`"，按评审 B2 改为**扩展现有 `ContextBlock`**（不新建并行结构），避免两套装配路径；统一用 `context_fingerprint`，不引入 `context_hash`；`agent/context.py` 降级为"指纹计算 + 统一编码入口"。
  - 验证：后端 **535 passed**（510 既有 + 25 新增）；前端 `pnpm build` 通过、`pnpm lint` 0 error / 11 warning（全部既有）；评测 dry-run `Recall@5 100%`、难例 `100%`、负样本 `100%`。

## 3. 不能推翻的关键决策

- **不做待确认/待裁决队列**；确认后的正文是真相源，旧台账条目自动标 `superseded`。
- **台账冲突（error）必须清零**；lint/语义最多 2 轮；冲突分两阶段（各最多 2 轮），未清零 `blocked`，不能替换/确认。
- **方向冲突不能只给“继续”**：必须补理由，模型生成 `LedgerPatch`，用临时 overlay 生成/审核；取消丢弃。
- **AI 保存是提交前门禁**：提取失败不落正文；手动保存可先存，但台账状态必须可见。
- **故事事实四种情况**：无正文手动随意保存；无正文 AI 严格重规划；有正文只做增补同步；有正文手动改走四选一。
- **预览逐字段勾选**，应用所选后回表单再保存，不在预览里直接落库。
- **warning 不再计入 `blocked`（2026-11-29 加固）**：只有 error 级冲突 block；warning 只提示、允许替换。此前“warning 仍计入 blocked”的旧状态已被本轮明确修改。

## 4. 未完成 / 风险

- **本轮（v1.2.0）未做 / 需人工确认**：
  - 方案 C2（提案 diff）、C3（handoff 载荷重排）、C5（跨 Run 摘要）**未实施**；原方案 S0–S5 只落地 S1 的版本恢复，S2 起未动。
  - 上下文检查面板只有 Agent 侧；正文预览弹窗复用同一清单组件但**未提供**"手动排除某块再重生成"的入口——后端 `excluded_block_ids` 已就绪，前端控件未做（方案 §4.3 的 pin/exclude 交互）。
  - 快照保留策略未做清理：每条草稿写一条快照且不自动回收，长期会涨。方案 §9.2 的"每快照最多 64 KiB 摘录"目前只在 `build_manifest(excerpt_budget>0)` 提供能力，草稿路径**未启用**摘录（只存块元数据），因此单条快照很小，但条数无上限。
  - 难例是**确定性 LIKE 检索**下的难例，不代表向量/混合检索表现；负样本只有 3 条，"范围内确实没有"的覆盖仍偏薄。
  - 版本恢复未跑浏览器 E2E；版本列表仍是 `MAX_REVISIONS=10`（评审 B1 的"被快照/提案引用的 revision 钉住"未做，仍可能删掉提案引用的版本）。
  - `agent_context_snapshots` 与 `AgentProposal` 未建立外键关联，只能靠 `context_fingerprint` 对齐。

- **叙述粒度/候选（2026-11-30）**：默认正文可能超过 1800 软上限（真实观察到 3001 字）；候选 prompt 注入前两章全文，超长章节的 prompt 体积未压测；粒度开关与候选卡未跑浏览器 E2E。
- **AI 加固未修/未验（2026-11-29）**：B 组按用户决定未修——默认 fake provider 仍静默返回假内容、方向预检/合同冲突检测在错误时仍 fail-open；M2（AI 写作设置透传）与 QG-6（预览手改后重写从已保存正文开始）暂缓；新前端流程未跑浏览器 E2E；429/超时/坏 JSON/截断的真实故障注入未做（仅单测）；执行器/信号量/取消注册表为进程内机制，多进程部署需换 DB 锁；长文样本为 30 段合成文本，压缩比例可能被放大。
- 12.13 的 sync / audit **已跑真实 DeepSeek 冒烟**（deepseek-flash，2 次调用 / 4156 tokens，JSON 字段与证据节点 id 稳定）；限制：仅一次采样，未覆盖非法 JSON、超时、可重试错误与服务端重试，未在真实模型下验证前端保存交互，planned 仅验证 rules，未验证多分支 retcon 边界。
- retcon 的 UI E2E **已跑 32/32**（fake provider + 临时库；取消不落库）；`planned_fields` 没有“取消计划”入口。
- retcon 用 `NarrativeFact` 落地，subject 是「故事事实·字段标签」、predicate 是「设定」；这是实现偏差，后续可考虑独立表/字段。
- 12.11 完整方向链路浏览器 E2E 未跑（收尾 E2E 已覆盖补丁未落地三选一）。
- 跨请求延迟重试队列不做（本地单用户）；gate 进度不是服务端事件。
- 工作区：已打 tag `v1.0.0`（最新 `v1.0.1`）；`research/` 与早期循环脚本已移出存档（2026-12-02），工作区只剩功能改动；节点删除/启动清理孤儿 marker 暂无日志。
- 正文保存时**不**检查故事事实（这是用户明确要求忽略的），不要自行加回。
- **大纲（12.14，2026-11-30）**：真实模型只采样 1 次（2 次调用），候选 3 条全部 `stay`、未观察到 `advance`——「当前条写完是否自动进入下一条」需要多写几章后复测；防卡住提示的阈值 `OUTLINE_STALL_NODE_COUNT=3` 未校准；一个已写章节只能归属一条大纲（模型把一章分给两条时只保留第一条）；第二版未做：续写大纲、自动检查偏离、导出带大纲、每分支一份大纲；大纲页未做移动端与超长大纲（>30 条）的浏览器测试。

## 5. 关键入口

**设计**

- `故事编织机_V1设计说明.md`：2.1 设置页、3.7 台账与门禁、12.6–12.14。
- `CLAUDE.md`：协作规则、技术栈、进度。

**后端**

- `backend/app/routers/tree.py`：正文生成/润色/复检、保存 gate/background。
- `backend/app/routers/ledger.py`：台账读写、提取、同步任务。
- `backend/app/routers/projects.py`：故事事实 generate/sync/audit。
- `backend/app/routers/outline.py`：大纲 GET / PUT / `outline:generate`（12.14）；`services/outline.py`（校验、当前条、归属、整体保存）；`llm/outline.py`（生成 prompt、大纲块）。
- `backend/app/services/ledger.py` / `ledger_sync.py` / `ledger_patch.py` / `story_bible.py` / `consistency_audit.py` / `quality_gate.py`。
- `backend/app/llm/context_manifest.py`（v1.2.0）：`ContextBlock`/`ContextManifest` 唯一实现、token 估算、reason code、清单编解码。
- `backend/app/llm/context_pack.py` / `story_bible.py` / `ledger_extraction.py` / `direction_patch.py` / `style_contract.py` / `long_polish.py` / `sanitize.py`。
- `backend/app/services/retrieval.py`（v1.2.0）：`search_paths`，可脱离 Agent 单测的确定性检索。
- `backend/app/agent/context.py`（v1.2.0 起只管指纹 + 清单编码转发）；`routers/agent.py` 的上下文快照端点；`app/revisions.py` 的 `seq`/`revision_order`/`list_revisions`。
- `backend/app/services/ai_cancel.py`：AI 请求取消注册表（`request_id` / TTL / 上限）。
- `backend/app/models.py`：台账三表、`ledger_sync_jobs`、`projects.story_bible_meta_json`。
- `backend/tests/test_long_polish.py` / `test_sanitize_content.py` / `test_ai_cancel.py` / `test_ledger_sync_hardening.py` / `test_service_limits.py`。

**前端**

- `frontend/src/pages/setup-page.tsx`：故事事实四种情况、按钮切换、冲突四选一。
- `frontend/src/pages/outline-page.tsx`（12.14）：大纲列表编辑/保存/进度；`components/outline/outline-preview-dialog.tsx`、`components/tree/node-outline-select.tsx`、`api/outline.ts`。
- `frontend/src/pages/manuscript-page.tsx`、`pages/ledger-page.tsx`。
- `frontend/src/components/setup/generation-preview-dialog.tsx`：逐字段勾选。
- `frontend/src/components/generation/context-manifest-list.tsx`（v1.2.0）：上下文清单展示（reason/来源/token/摘录），正文预览与 Agent 快照共用。
- `frontend/src/components/agent/context-snapshot-panel.tsx`（v1.2.0）：Agent 上下文检查面板（快照切换、过期提示、只看未注入）。
- `frontend/src/components/tree/revision-history.tsx`（v1.2.0）：正文版本历史与恢复。
- `frontend/src/components/setup/story-bible-conflict-dialog.tsx`。
- `frontend/src/components/generation/ai-content-preview-dialog.tsx`、`content-direction-fields.tsx`、`patch-not-applied-dialog.tsx`。
- `frontend/src/api/generation.ts` / `tree.ts` / `ledger.ts` / `types.ts`。

**PPT**

- `D:\Agent\diagrams\storyweaver-context-matrix-ppt.html`（5 页）。
- `D:\Agent\diagrams\storyweaver-ai-buttons-ppt.html`（12 按钮）。

## 6. 怎么跑

```bash
cd D:\故事编织机\backend && uv run pytest -q
cd D:\故事编织机\frontend && pnpm build && pnpm lint
```

- 本地单端口模式：`start-local.bat` / `start-local.sh`（见 `README.md` / `CLAUDE.md`）。
- 真实模型 Key 只在 `backend/.env`，不要提交。
- 浏览器 E2E 的临时脚本在 `D:\tmp\storyweaver-e2e` 与系统 Temp，未进仓库；新会话可复用，不要当项目依赖。

## 7. 下一步（建议顺序）

已完成（2026-11-29/30）：工作区确认、真实 DeepSeek sync / audit 冒烟、retcon UI E2E、AI 文本生成审计与 4 批加固 + 长文润色热修、故事事实 plan 非空、叙述粒度与候选分支、12.14 大纲第一版（后端 360 passed、E2E 30/30、真实冒烟通过）。当前顺序：

1. 大纲真实使用验证：用一个真实项目多写几章，观察当前条写完后候选是否 `advance`，再校准 `OUTLINE_STALL_NODE_COUNT`。
2. 重开服务后验证粒度开关与候选卡（浏览器 E2E）。
3. 决定是否给正文加 1800–2200 上限（默认 3001 为观察项）。
4. 前端 E2E：保存锁、AI 取消、分镜替换/追加、设定卡合并、故事事实审计回退。
5. B 组：fake provider 显式提示/拒绝、方向预检与合同冲突 fail-open 改 fail-closed 或明确警告。
6. 真实故障注入：429/超时/坏 JSON/截断，验证失败回退。
7. 大纲第二版（按需）：续写大纲、自动检查偏离、导出带大纲。
8. 其余 medium/low 与 V1.2 推广（其余 10 个 AI 按钮、检索增强、4 套 profile）。

## 8. 新会话开场白（复制即用）

```text
先读 D:\故事编织机\HANDOFF.md、D:\故事编织机\CLAUDE.md，
再读 故事编织机_V1设计说明.md 的 12.11–12.14。
先跑 backend 的 uv run pytest -q 和 frontend 的 pnpm build / pnpm lint，
确认当前状态后，按 HANDOFF.md 的“下一步”继续；先给计划，不要直接改代码。
```
