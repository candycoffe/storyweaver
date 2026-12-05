# 故事编织机 · 会话交接（2026-12-05）

> 新会话先读本文件，再读 `CLAUDE.md` 和 `故事编织机_V1设计说明.md` 第 12 章。
> 设计细节以设计说明为准；本文件只记录“现在在哪、还剩什么、下一步做什么”。

## 0. 这是什么

本地 Web 工作台：人机共创故事 → 设定集 → 分镜 → 交接文档。
V1 不生成音频、图片或视频；产出是交给豆包/即梦/剪辑的故事 + 分镜包。
技术栈、协作规则、用户偏好见 `CLAUDE.md`。

## 1. 当前状态（2026-12-05）

- **2026-12-05 Agent MVP 纵切收尾**：项目级 Agent 面板、动态工具运行时、持久化 Run/步骤/提案、提案确认与拒绝、取消/恢复、来源深链已实现。补充了上下文指纹、粗细分离写入授权、provider 预算预扣、turn 幂等载荷绑定和 proposal 刷新/错误反馈。实施状态与遗留项见 `docs/Agent化实施状态.md`。

- **2026-12-05 方案续做 8 项**（见 §2 末条）：SQLite WAL、ContextPolicy、检索确定性排序、标注集扩到 84 条 + 反构造性通过、快照 90 天/64 KiB 保留、共享差异组件、草稿自动恢复、schema_version 迁移。**工作区当前为未提交状态**（在 `cd739e6` / tag `v1.2.0` 之后）。

- **后端**：`cd D:\故事编织机\backend && uv run pytest -q` → **578 passed**，1 条既有 Starlette/httpx 弃用 warning。
- **前端**：`cd D:\故事编织机\frontend && pnpm build` 通过；`pnpm lint` 0 error / 11 条既有 warning。
- **评测**：84 条检索用例（标准 30 / 难例 39 / 负例 15），fake provider 下三层均 100%、关键漏召回 0%、门槛通过；20 个任务案例结构检查 20/20。**真实 DeepSeek 未跑**。
- **评测（fake provider）**：标准集 Recall@5 100%、难例集 100%、负例空返回 100%、关键漏召回 0%、门槛通过；20 个任务案例自动结构检查 20/20。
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

- **方案续做：WAL / ContextPolicy / 检索排序 / 标注集 / 快照保留 / 差异组件 / 草稿恢复 / schema 迁移（2026-12-05 续）**：按依赖顺序补齐方案中最关键、且与已完成链路同源的 8 项。
  - **§4.6 §9.3 SQLite WAL**：`create_engine_for` 的连接事件统一设 `foreign_keys=ON`、`journal_mode=WAL`、`busy_timeout=5000`、`synchronous=NORMAL`。后台任务（台账同步、摘要、索引）与正文保存并发的前提。
  - **§4.3 §9.2 ContextPolicy**：`context_manifest.py` 新增 `ContextPolicy`（`scope`/`included_sources`/`excluded_sources`/`author_pins`/`author_excludes`/`top_k`/`scope_authorized_by`）+ 实体→来源类别的映射 `source_class()`（`node`→`node_content`、`narrative_fact`→`canon`……未知类型**默认拒绝**而非放行）。`apply_policy()` 的顺序不可调换：**来源硬过滤 → 作者排除 → pin 恢复预算丢弃项**，让"pin 绕过项目/分支/时点过滤"在实现上不可能。策略随 Run 固化进 `write_scope_json`，快照 `policy_json` 同步留痕。
  - **§4.5 §9.2 检索排序**：修掉一个真缺陷——LIKE 检索无排序，`LIMIT` 在排序前截断会让高频词目标永不进前 5（评测里 `一`/`章`/`线` 三条失败即此）。改为候选池（`limit*8`，至少 50）+ 确定性 `_relevance()` 排序（标题命中 > 词更长 > 出现次数 > 当前优先于历史 > 是否检索范围所有者）后截断；新增 `expand_terms()` 别名一次性展开、`_dedupe()` 窗口重叠合并（`DEDUPE_GAP=120`）。Recall@5 94.5% → 100%。
  - **§9.2 标注集与评测诚实性**：检索集 41 → **84 条**（标准 30 / 难例 39 / 负例 15），门槛从"总数"改为**三层各自下限 + 跨节点下限 + area 覆盖度**。发现并修掉"构造性通过"：原 84% 难例是「在哪章搜那章」，兜底规则即可满足，故新增 `MIN_HARD_CROSS_SCOPE=12` 强制难例中 `context_node != expected_node` 的数量，并补 14 条「后章回查前章线索」真实场景。校验脚本另抓出 4 条前提不成立的用例（标题不含目标词、自身节点含目标词）与 4 条链结构误判（支线链挂 root 下、祖先不含 node-01），逐条改用真实不命中词或换节点。
  - **§4.6 §9.2 §9.3 快照保留**：原先 `build_manifest(excerpt_budget>0)` 按**字符**算 64 KiB——一个汉字 3 字节，实际会写出 3 倍于方案上限的副本；改为按 UTF-8 字节并新增 `_fit_bytes()` 保证不切断多字节字符。摘录**不写进 `manifest_json`** 而另立 `excerpt_json` 列，保住「快照与草稿共用同一份清单」这条审计不变式（两者保留期不同）。新增 `services/snapshot_retention.py`：90 天后只清摘录、置 `excerpt_state=purged`、记 `excerpt_purged_at`，manifest 一行不动（hash/来源/reason 是审计骨架）；清理幂等且不刷新首次过期时间。摘录只存**真正注入**的块。
  - **§3.6 §9.3 共享差异组件**：`lib/text-diff.ts` 自写 LCS 行级 diff（不引依赖），理由不是省包而是 §9.3 要求"草稿恢复与版本比较共用一个组件"，而 3.5 的选区校验需要**可重放**结果。按段比较（中文一段一行）、空行保留（否则"删掉一个空行"漏检）、末尾换行不造假差异、超 800 段退化并标 `degraded`（不让浏览器卡死）、相邻"删+增"合并使改句相邻。`components/common/text-diff-view.tsx` 供版本面板与草稿恢复共用。版本面板新增「比较差异」与「+N/−M 行」徽标；恢复确认框带上差异与版本日期（§3.6 风险应对）。
  - **§3.5 §9.3 草稿自动恢复**：`lib/draft-store.ts` + `lib/use-node-draft.tsx` + `components/tree/draft-recovery.tsx`。IndexedDB（正文几千字，localStorage 同步阻塞主线程）；key = `project_id + node_id + tab_session_id`，多标签页**并存不覆盖**、UI 列出别标签页的草稿；`sessionStorage` 存 tab id 使刷新后仍是同一标签页。四个自查出的缺陷：① `draft` 在写盘 effect 依赖里 → 写盘成功 `setDraft` → 重跑 effect，**停手也会每 800ms 无限写库**，改用 ref；② 稿件页进编辑态 `setDraft(node.content)` 等于正式正文，原"内容==正文即清草稿"会**删掉要保护的草稿**，抽出 `isDraftStale()` 并写成回归用例；③ 快速切节点丢字，用 `pendingRef` 在清理函数补写；④ 四种降级态（`saved`/`unavailable`/`too-large`/`quota`）不抛错。恢复 = 填回编辑器，不直接覆盖服务端。孤儿清理必须由调用方传"真实存在的 id"，树未加载时传 `null`（否则一次加载失败清空全部草稿）。覆盖树页与稿件页两个写作入口。
  - **§9.3 schema_version 迁移**：新增 `backend/app/migrations.py`：`AppConfig.schema_version` + `applied_migrations` 记账表 + 版本连续的迁移列表（v1 = 基线）。三条不变式：版本只增不减、每条只执行一次、**失败即停但已成功的迁移不回滚**（每条用独立 SAVEPOINT；否则基线会因后续迁移失败一起消失）。版本值损坏按 0 处理（宁可重跑幂等迁移也不卡死启动）；库版本高于代码时**不降级**（降级会让下次升级重跑已跑过的迁移）。`init_db` 在 `create_all` 后、补列前执行迁移。是 3.11 完整备份/恢复的前置。
  - **验证**：后端 **578 passed**（基线 535 → 本轮 +43）；前端 build 通过、lint 0 error / 11 条既有 warning（本轮引入的 2 条已修回基线）；评测 84 条三层 100% 且门槛通过；**真实开发库副本升级验证**：19 张表 / 1 项目 / 4 节点的老库（无 `applied_migrations`、无 `schema_version`、无 `agent_context_snapshots`）连续跑 3 次 `init_db` 后版本=1、记账正确、节点数据逐条一致、快照表与摘录三列齐备、WAL 生效。验证过程中另发现 `cp` 在 WAL 模式下会漏掉未 checkpoint 的数据，改用 SQLite backup API 取一致性快照。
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
  - 方案 C2（提案 diff）、C3（handoff 载荷重排）、C5（跨 Run 摘要）**未实施**；原方案 S0–S5 只落地 S1 的版本恢复与版本比较，S2 起未动。
  - 上下文检查面板与 Agent 面板都已提供 pin/exclude 与 scope 控件（`agent-panel.tsx` 折叠区）；正文预览弹窗仍只有清单展示，**未提供**"手动排除某块再重生成"的入口（后端 `excluded_block_ids` 与 ContextPolicy 均已就绪）。
  - 难例是**确定性 LIKE 检索**下的难例，不代表向量/混合检索表现。
  - 版本列表仍是 `MAX_REVISIONS=10`（评审 B1 的"被快照/提案引用的 revision 钉住"未做，仍可能删掉提案引用的版本）；版本比较未跑浏览器 E2E。
  - `agent_context_snapshots` 与 `AgentProposal` 未建立外键关联，只能靠 `context_fingerprint` 对齐。
  - **3.5 / 3.6 / 3.11 / 9.3 的一部分仍未做**：3.7 全文搜索与安全替换、3.11 完整备份/恢复（`schema_version` 机制已就绪，是其前置）、S2/S3 全部。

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

已完成（2026-11-29/30）：工作区确认、真实 DeepSeek sync / audit 冒烟、retcon UI E2E、AI 文本生成审计与 4 批加固 + 长文润色热修、故事事实 plan 非空、叙述粒度与候选分支、12.14 大纲第一版。
已完成（2026-12-05）：v1.2.0 提交与 tag（`cd739e6` / `v1.2.0`）、WAL、ContextPolicy、检索排序与标注集、快照保留、共享差异组件、草稿自动恢复、schema_version 迁移（后端 578 passed）。当前顺序：

1. **真实 DeepSeek 20-case 评测 + 人工文学盲评**：这是从 v1.2.0 起就一直挂着的验收项，fake provider 只能验结构不能验质量。
2. **浏览器 E2E（本轮新增功能全未跑）**：版本比较、草稿恢复（含刷新后恢复、双标签页并存、配额满降级）、快照摘录与过期提示。本地已有 E2E 脚本可复用。
3. **3.7 全文搜索与安全替换**：方案 §9.3 要求"10 万行级 fixture 的 P95：当前路径 <1 秒，全分支+历史 <3 秒"，以及局部 AI 编辑按 `selectionStart/selectionEnd` 锚定、选区外任何变化拒绝采纳——差异组件已就绪，可直接复用。
4. **3.11 完整备份/恢复**：`schema_version` 机制已就绪，方案要求"写入临时 SQLite 文件 → 校验 → 原子替换"，默认另存为新项目、全量 remap ID/FK。
5. **C2 提案 diff**：复用 `text-diff-view` 展示"提案正文 vs 当前正文"，是目前最容易见效的一项。
6. `MAX_REVISIONS=10` 与"被引用的 revision 需钉住"（评审 B1 的另一半）；`AgentProposal.base_revision_id` 声明但从未赋值。
7. 大纲真实使用验证：多写几章观察 `advance`，校准 `OUTLINE_STALL_NODE_COUNT=3`。
8. 决定是否给正文加 1800–2200 上限（默认 3001 为观察项）。
9. 前端 E2E：保存锁、AI 取消、分镜替换/追加、设定卡合并、故事事实审计回退。
10. B 组：fake provider 显式提示/拒绝、方向预检与合同冲突 fail-open 改 fail-closed 或明确警告。
11. 真实故障注入：429/超时/坏 JSON/截断，验证失败回退。
12. 大纲第二版（按需）：续写大纲、自动检查偏离、导出带大纲。
13. 其余 medium/low 与 V1.2 推广（其余 10 个 AI 按钮、检索增强、4 套 profile）。

## 8. 新会话开场白（复制即用）

```text
先读 D:\故事编织机\HANDOFF.md、D:\故事编织机\CLAUDE.md，
再读 故事编织机_V1设计说明.md 的 12.11–12.14。
先跑 backend 的 uv run pytest -q 和 frontend 的 pnpm build / pnpm lint，
确认当前状态后，按 HANDOFF.md 的“下一步”继续；先给计划，不要直接改代码。
```
