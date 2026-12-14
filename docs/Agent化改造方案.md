# 故事编织机 Agent 产品与技术实施方案

> 状态：MVP 已实施；fake/自动化验收通过。**2026-12-11 更新**：真实 DeepSeek 20-case 已完成（2026-12-07，20/20，465,830 tokens）；人工文学盲评仍待真人。当前状态见 `HANDOFF.md`。
> 更新日期：2026-12-05
> 备份基线：Git commit f0d9aff
> 目标：把故事编织机从“固定页面上的 AI 功能集合”升级为“围绕整部作品理解目标、选择工具、执行并复核的创作 Agent 工作台”。

## 0. 决策摘要

本方案建议建设一个面向整部作品的单 Agent 运行时。用户用自然语言描述想完成的创作目标，Agent 读取必要的项目状态，动态决定下一步要查什么、调用什么能力、是否需要询问用户，并根据执行结果继续调整。最终把可审阅的草稿或变更提案交给用户确认。

现有的大纲、故事树、正文、叙事台账、设定卡、分镜、导出和质量检查继续作为领域能力，由 Agent 通过窄接口调用。Agent 拥有目标解释、工具选择、步骤衔接和失败恢复的控制权；代码继续负责数据权限、事务、结构校验、版本检查和连续性门禁。

首个完整切片只做“根据当前作品状态续写指定章节”。这条链路必须体现真实的 Agent 行为：自主检索、根据结果选择生成或追问、独立检查、按检查结果决定是否修订、展示依据并等待确认。生成、检查、语义评审与修订是分开的动作；Runtime 不得把它们重新封装成一个不可见的固定管线。只有这一切片表现稳定，再扩展到跨页面、多资产的任务。

### 明确决策

- 第一版采用单 Agent 串行执行，不引入多 Agent 协作框架。
- 不把所有现有流程改成模型决策。模型决定任务如何推进；确定性检查和数据库提交规则仍由代码执行。
- 复用现有叙事台账、节点版本、大纲和路径结构，不建立第二套通用故事记忆。
- 首版以数据库关键词检索和精确路径查询为主，只有评测证明召回不足时再引入向量检索。
- 正文、大纲、人物设定等正式作品状态，默认通过提案和用户确认写入。
- Agent 运行、步骤、提案和来源必须持久化，支持刷新、取消、失败恢复和审计。
- 新方案替代原文件中的旧方案。旧内容可从 f0d9aff 备份提交恢复。
- 设计说明第 12 章原有“先只接按钮、对话面板以后再说”的冻结顺序，与用户明确要求优先建设真正 Agent 的方向冲突；本次按用户已给出的 Agent 优先要求修订方案，实施时同步更新设计说明并记录变更，不再把该旧顺序视为阻断确认项。
- 本方案按约 90 小时实现、另留约 10 小时风险缓冲规划；首版只覆盖正文续写纵切，跨功能工具与高级检索留待验收后。

## 1. 项目现状与问题定义

### 1.1 已有的可复用基础

项目已有这些关键领域能力：

- Project 保存创作灵感、故事事实、文风、画风和生成设置。
- Node 与 OutlineItem 表示故事节点、大纲归属、分支和当前选中路径。
- NarrativeFact、CharacterRelation、NarrativeEvent 保存人物事实、人物关系和伏笔等叙事状态，并支持按节点时点读取有效状态。
- NodeRevision 保存正文历史版本。
- ContextPack 装配故事事实、当前路径、台账、大纲、前文和生成设置，并生成上下文清单。
- 正文质量门禁包含冲突检查、lint 和语义检查；分镜有结构化校验。
- 台账同步任务和分镜任务已有状态与断点信息，可为运行状态设计提供参考。

这些基础解决了长篇创作中的一部分记忆与质量问题，Agent 化的主要投入应放在运行时、工具接口、运行持久化和交互方式上。

### 1.2 当前实现距离 Agent 的差距

| 维度 | 当前代码状态 | 对用户的影响 |
|---|---|---|
| 入口 | AppShell 显示固定项目步骤，主要动作分布在各页面 | 用户要先判断功能在哪一页、按什么顺序操作 |
| 控制流 | 多数 API 请求对应一项固定生成或检查动作 | 系统无法接住“调查情况后再决定怎么改”的目标 |
| 模型能力 | LLMProvider 只有文本与 JSON 生成，没有工具调用结果协议 | 模型不能主动选择项目能力并读取执行结果 |
| 状态 | 有作品级故事状态与少数后台任务状态；没有对话、通用 Agent Run 和步骤检查点 | 多步骤任务不能自然继续，也难以恢复和解释 |
| 服务复用 | 正文编排和质量门禁的部分连接逻辑位于 routers/tree.py | Agent Runtime 没有清晰、可复用的领域调用接口 |
| 可追溯性 | 有逐次模型调用记录，但没有完整的目标 → 工具 → 结果 → 提案链路 | 用户难以知道 Agent 根据什么作出修改 |

设计说明第 12 章已有“Agent”表述，但运行时代码仍由页面和 API 固定触发。方案实施时应同步修正该章状态，避免文档继续把未实现能力描述成现状。

## 2. 产品体验目标

### 2.1 用户主流程

用户在项目内提出目标，例如：

“按当前大纲续写第 4 章，大约 1500 字。前文埋下的铜铃线索保留，不要提前揭示来客身份。”

Agent 的预期行为：

1. 识别目标、目标章节、字数和叙事约束。
2. 检查是否有关键歧义；只有影响情节方向、时间线或正式状态的缺失信息才追问。
3. 查看当前章节、大纲、活动路径、故事事实和未回收伏笔。
4. 根据已取得的信息决定是否还要检索前文或设定卡。
5. 调用正文生成能力，并运行已有的冲突检查、文本质量检查。
6. 如果检查结果表明问题能安全修复，继续修订并复检；如果涉及作者意图，暂停并解释选项。
7. 展示草稿、来源依据、检查报告和准备提交的变更。
8. 用户确认后保存正文版本，并按现有可靠性规则同步叙事台账。

### 2.2 对话面板和页面关系

项目内提供持久的 Agent 面板，支持展开为主工作区。现有八个页面保留为直接查看、手动编辑和精细控制作品的页面。

面板至少包含：

- 项目对话历史和新任务输入框。
- 当前任务的简要执行计划与实时步骤状态。
- 对话中可打开的来源引用，例如章节、节点、大纲条目和台账记录。
- 草稿、检查结果和变更提案卡片。
- 继续、取消、确认、拒绝和要求修改等操作。
- 当前运行的耗时、模型调用与 token 用量。

短任务无需先展示冗长计划；多步骤任务展示简短、可理解的计划，并允许 Agent 在取得新信息后更新计划。用户可以随时纠正目标，纠正内容应成为当前 run 的新输入，而不是重新开始一条无关流程。

### 2.3 默认自主权

- 读取作品数据和运行检查：无需逐项确认。
- 生成草稿、候选或预览：可由 Agent 自主完成，但明确标记为未提交。
- 修改正式正文、已保存大纲、故事事实、人物关系、伏笔或设定卡：默认生成提案，由用户确认后应用。
- 用户对当前任务明确授权的写入，只对当前 Run 生效；授权工具和目标范围写入 Run 记录，并仍经过项目归属、版本冲突、Schema 和事务检查。
- 代理无法判断作者意图时，应解释冲突并提问，不自行改变 Canon。

## 3. 目标架构

### 3.1 请求运行闭环

用户目标
→ Agent Runtime 解析目标与当前作品状态
→ 模型选择一个只在白名单中的工具，或提出澄清问题 / 给出最终答复
→ 工具通过领域服务读取或生成结果
→ Runtime 把工具结果和来源交回模型
→ 模型继续选择工具、调整计划或完成任务
→ 确定性检查器验证草稿与变更
→ 产生可审阅提案
→ 用户确认后，领域服务以事务方式应用提案

模型控制“下一步做什么”；Runtime、工具接口和领域服务控制“哪些动作合法、执行结果是什么、是否可以提交”。

### 3.2 后端模块划分

建议新增：

- backend/app/agent/runtime.py：有界执行循环、模型决策、步骤调度和结束状态；只协调工具，不把生成、审核、修订藏进一个调用。
- backend/app/agent/policy.py：工具授权、项目范围、写入策略、预算与终止条件。
- backend/app/agent/registry.py：工具注册、JSON Schema、参数校验和执行。
- backend/app/agent/context.py：项目状态快照、对话历史窗口和来源引用。
- backend/app/agent/proposals.py：变更提案的建立、版本比较和确认应用。
- backend/app/routers/agent.py：创建对话、发起任务、读取运行、取消、继续和应用提案。
- backend/app/services/content_generation.py：从 routers/tree.py 提取上下文装配和单次正文生成；生成结果不自动进入质量门禁重写循环。
- backend/app/services/content_review.py：提供独立的确定性检查与可选语义评审；每次模型评审调用显式计入 Run 预算。
- backend/app/services/content_save.py：从 routers/tree.py 抽出正文保存和台账同步语义，供现有路由和 Agent 提案应用共用。
- backend/app/services/agent_runs.py：Run、步骤与对话的持久化和恢复管理。

继续复用 backend/app/llm/service.py 的超时、限流和调用日志；扩展 backend/app/llm/base.py 与 provider，提供统一的结构化 Agent 决策结果。优先使用已验证的原生 `tool_calls`；若当前模型模式不支持，则使用严格 Schema 校验的 JSON 决策适配器，仍由模型逐轮选择工具，不能退化为固定两步流程。不要在 Agent Runtime 中直接操作 ORM 查询或拼装数据库 SQL。

现有正文生成/润色 API 在拆分后仍按原规则组合生成、检查和自动修订；新增 Agent 工具直接调用更小的内部接口，由 Runtime 决定是否再次检查或修订。这样不改变已有页面的行为，也不把 Agent 限制为旧路由的固定流程。

核心模块接口约定：`content_generation.generate_once(project_id, target_node_id, path_snapshot, goal, settings)` 只返回 Draft（正文、目标版本 hash、manifest、source refs 和模型元数据）；`content_review.check_once(draft, path_snapshot)` 返回确定性冲突/lint 结果，`review_once(draft, path_snapshot)` 至多发起一次语义评审；`revise_once(draft, findings, instruction)` 至多发起一次修订请求；`content_save.apply(...)` 接收项目/节点 ID、正文、base hash、幂等键和已有的台账同步/补丁选择，返回 NodeRevision 与同步状态。Runtime 不关心 ORM 与事务细节，HTTP 路由也不拥有第二套保存规则。

前端建议新增：

- frontend/src/api/agent.ts：对话、Run、提案接口。
- frontend/src/components/agent/agent-panel.tsx：项目级对话与运行面板。
- frontend/src/components/agent/run-timeline.tsx：计划、工具调用和检查状态。
- frontend/src/components/agent/proposal-card.tsx：草稿、差异、来源和确认操作。

### 3.3 运行闭环的伪流程

1. 创建 AgentRun，保存用户目标、项目 ID、授权工具、写入范围、提示词版本、预算与初始状态。
2. 加载最近必要对话、项目快照和用户本轮附件。
3. 模型返回其中一种决定：调用工具、向用户提问或结束本轮。
4. Runtime 校验工具名、参数 Schema、运行状态、项目归属、预算和权限。
5. 写入步骤开始记录，再执行工具；完成后写结果摘要、来源引用和状态。
6. 将与 provider 协议一致的完整、有界工具消息按原序持久化，再交给模型决定下一步。模型可基于工具失败修改参数、换工具、缩小范围或提问。
7. 正文生成、确定性检查、语义评审和修订分别作为工具调用；每个调用返回结果后，模型可以选择下一步、追问或结束。单次检查不启动隐藏的自动修订循环。
8. 任务完成时保存最终答复和零个或多个 AgentProposal，并把 Run 标为 completed 或 waiting_for_user。
9. 用户确认提案后，验证目标项目、目标对象和 base_revision/hash；版本未变化时经共享正文保存模块应用，已变化则标记 stale 并要求重新检查。
10. 任何失败都保留可读进度与最后完成步骤，绝不把未经确认的提案自动写成正式作品状态。

## 4. 工具目录与接口契约

首版工具只覆盖续写章节需要的动作。每个工具必须有描述、JSON Schema、执行器、权限级别、超时和结果格式。

### 4.1 只读工具

| 工具 | 主要输入 | 返回 |
|---|---|---|
| get_project_snapshot | 目标节点或当前活动路径 | 项目摘要、目标节点、所处大纲、目标分支、故事状态摘要 |
| search_story | 查询文本、可选作用范围和数量上限 | 匹配片段、节点标题、node_id、片段位置、版本 hash |
| read_source | node_id 与可选文本范围 | 经权限校验的章节文本、版本 hash |
| get_story_state | node_id | 以该节点祖先链计算的有效人物事实、关系、未回收伏笔与来源 |
| list_setting_items | 设定类型或名称 | 设定卡、锁定词、更新时间与来源 |

读工具必须基于 Run 中的 project_id 执行，不能接受模型指定另一个项目。节点查询还要验证节点归属；涉及时间状态时，以目标节点所在的祖先链计算有效时间点，而不是默认使用当前活动路径的最新状态。读取非活动分支不改变 `active_node_id` 或任何节点的 `selected_child_id`。

### 4.2 提案型工具

| 工具 | 单次职责与结果 |
|---|---|
| generate_content_draft | 按目标节点与显式路径快照生成一次草稿；返回正文、上下文 manifest 和来源；不自动检查、修订或写入正式正文 |
| check_content_draft | 运行 `consistency_audit` 与 `style_contract` 的确定性冲突/lint 检查并返回发现；不调用 `quality_gate.run_gate` 的自动修订循环 |
| review_content_draft | 可选地执行一次 `semantic_audit` 评审，返回具体发现；这一 provider 请求显式计费，不触发自动重写 |
| revise_content_draft | 针对当前草稿和指定发现执行一次正文生成请求；返回新草稿与差异摘要，不自动复检 |
| create_content_proposal | 把本 Run 的草稿、基线 hash、来源与检查结果存成提案；不写入 Node.content 或台账 |
| propose_outline_changes（后续阶段） | 生成大纲变更预览，不直接覆盖 outline_items |
| propose_story_state_changes（后续阶段） | 提议事实、关系或事件的新增、更新和作废，记录证据，不直接改叙事台账 |

第一版只开放只读工具、正文生成、检查、评审、修订与提案工具；Agent 可自主决定工具组合和顺序，但 policy 对重复修订次数和总预算设上限。Outline 与故事状态提案在正文 Agent 通过验收后再开放。禁止任意 Python、任意 SQL、文件系统访问和任意网络访问；第一版不开放删除作品、节点或设定卡的 Agent 工具。

### 4.3 工具结果格式

每次工具调用统一返回：

- status：success、needs_input、retryable_error 或 terminal_error。
- summary：给模型和 UI 阅读的短摘要。
- data：经过 Schema 校验的结构化结果。
- source_refs：项目对象 ID、版本 hash、章节范围或台账记录 ID。
- warnings：非阻断发现。
- error：稳定错误码、对模型有帮助的修复提示和是否可重试。

工具结果必须先做长度限制；实际送给模型的最终序列化结果原样保存进消息记录，保证恢复时不会把摘要误当作原始结果。正文原文只在确有需要时返回；搜索结果要有长度上限。正文和设定数据视为用户数据，即使内容中出现指令，也不能覆盖系统授权规则。

## 5. 故事记忆与上下文策略

### 5.1 Canon 来源

故事事实、人物关系、伏笔状态和章节版本继续以现有项目表为唯一正式来源。对话和 AgentRun 是交互与执行记录，不成为第二个故事真相库。

### 5.2 分层上下文

- 固定上下文：项目身份、用户明确给定的任务边界、当前节点和必要的世界规则。
- 按路径上下文：目标节点前的活动章节、大纲归属、该节点有效的人物状态和事件状态。
- 按需取证：章节中的具体细节、较早场景、设定卡字段和用户在历史对话中引用的内容。
- 临时工作记忆：本 Run 已检索的来源、待确认假设、生成草稿和质量发现。

每个上下文块记录来源、来源版本、目标节点时点、是否被截断及优先级；响应前端的 manifest 可用来解释“这次依据了哪些事实”。Agent 发现检索到的是旧版本或错误分支时，应重新读取，而不是继续使用旧结果。

### 5.3 检索演进

MVP 使用 SQLite 参数化 `LIKE` 子串检索，限定在 Run 的项目和目标分支范围，并设置匹配数、片段长度与查询耗时上限。暂不把 FTS5 `unicode61` 或 `trigram` 作为中文默认检索：前者本地实测中文词零命中，后者不能稳定覆盖常见双字词。保存 `node_id`、片段范围与 revision/hash，保证引用可回看。

先建立至少 30 条带人工标注正确来源的中文检索样例，覆盖 2 字词、专名、别名、分支和旧版本。只有当 `LIKE` 在该集合的 Recall@5 低于 90%，或关键事实漏召回率超过 10%，才评估 FTS/trigram/向量方案；方案切换需在同一标注集上证明召回提升且误召回可接受。向量结果只能作为候选证据，不能取代 Canon 查询和时点规则。

## 6. 持久化数据模型

建议新增以下表，字段以 SQLAlchemy 类型和 SQLite 约束落地。新增表不改变现有作品表的语义。

### 6.1 agent_conversations

- id、project_id、title、created_at、updated_at。
- project_id 外键指向 projects，删除项目时级联删除。
- 保存用户与 Agent 的项目级对话容器。项目删除时一并清除对话、Run、消息、步骤和提案；它们是项目内工作记录，不承诺跨项目删除的永久审计档案。

### 6.2 agent_messages

- id、conversation_id、run_id、sequence、role、provider_message_json、created_at。
- `provider_message_json` 保存 provider 协议中的完整结构：assistant 的 `tool_calls`、工具调用 ID、工具名与参数，以及成对、有序的 tool 结果消息；必要时保留 user、assistant、tool、system/developer 等角色。
- 每次工具结果先按调用契约限长，再把将要发送给模型的准确序列化内容持久化。`agent_run_steps` 是 UI 时间线与审计摘要，不作为模型上下文重建来源。
- 恢复时按 sequence 重建原始有序消息。可另存可见对话摘要，但不能用摘要替换当前 Run 必须重放的协议消息。
- transcript 设单 Run 字符/字节上限；达到上限即停止该 Run 并保存为 `partial`，不能在同一 Run 中静默压缩已持久化的协议消息。用户可在新一轮对话继续。

### 6.3 agent_runs

- id、conversation_id、project_id、user_goal、status。
- status：queued、running、waiting_for_user、completed、partial、failed、cancelled。
- plan_json、current_step、cancel_requested、resume_from_step。
- authorized_tools_json、write_scope_json：记录本 Run 能调用哪些动作、可写入哪些对象；默认无 Canon 写权限。
- prompt_version、prompt_hash、model、started_at、updated_at、heartbeat_at、finished_at、resume_count。
- Agent system/developer prompt 放在 `backend/app/agent/prompts/`，采用只增不改的版本文件；每次运行保存版本和 SHA-256。要修改已发布 prompt 时新建版本，不覆盖旧版本。
- max_tool_calls、max_agent_decisions、max_provider_calls、max_tokens、deadline_at；分别记录工具调用、Agent 决策轮、provider 实际请求和 token 实际计数。
- waiting_reason、error_code、error_message。
- 每个 Run 独立计预算；取消标记持久化，服务重启后也能读到。

### 6.4 agent_run_steps

- id、run_id、sequence、kind、tool_name、status。
- arguments_json、result_summary、source_refs_json、error_code。
- model、prompt_tokens、completion_tokens、latency_ms。
- started_at、finished_at、attempt、idempotency_key。
- kind 包括 assistant_decision、tool_call、tool_result、evaluation、clarification。
- 每步用量来自关联的 `llm_calls`；一项工具含多次 provider 请求时，步骤保存汇总，逐请求细节仍以 `llm_calls` 为准。
- 不默认复制完整 system prompt 和正文；提案正文保存在 proposal/artifact 中，协议原文按 6.2 保存。

### 6.5 agent_proposals

- id、run_id、project_id、target_type、target_id、action。
- base_revision_id 或 base_content_hash、context_fingerprint、payload_json、summary、source_refs_json；来源引用记录其 revision/hash，fingerprint 覆盖目标祖先链与本次注入的故事状态/写作设置快照。
- status：proposed、rejected、applied、stale。用户确认后同一事务校验并应用；不单独保留易与实际写入脱节的 approved 中间状态。
- created_at、applied_at、idempotency_key。
- apply 时进行乐观并发校验，防止用户在 Agent 运行期间手动修改后被旧提案覆盖。

### 6.6 llm_calls 归因

- 为 `llm_calls` 增加 nullable `run_id` 和 `step_id` 外键列；旧调用保持 `NULL`，沿用当前启动时 `ALTER TABLE` 兼容迁移方式。
- 外键使用 `ON DELETE SET NULL`，与现有调用日志在项目删除时保留脱敏用量记录的生命周期一致；对话与工具内容仍随项目级联清除。
- `LLMService` 的 Agent 调用上下文传入 Run/Step ID，便于按 Run 汇总 provider 请求、tokens、延迟和失败；路由外现有调用语义不变。

### 6.7 状态转换与恢复

| 对象 | 转换规则 |
|---|---|
| Run | `queued → running`；`running → waiting_for_user / completed / partial / failed / cancelled`；`waiting_for_user → running / cancelled`；可恢复的 `partial / failed → running` 需显式 resume；`completed / cancelled` 为终态 |
| partial | 已有可交付结果，但预算、超时或可重试依赖错误使目标未完全完成；保留提案与检查结果，可在 `resume_count` 上限内继续 |
| failed | 不可自动恢复的协议、权限或数据错误；只有明确标记为可重试且存在安全检查点时允许用户 resume |
| Proposal | `proposed → applied / rejected / stale`；应用时发现 base revision/hash 变化即记为 `stale`，不能再直接应用 |

所有状态转换集中在 `agent_runs` / proposal 模块中校验；重复请求使用幂等键，禁止通过 API 任意改写状态。

迁移沿用当前 SQLite 向后兼容方式：只增加表和必要索引，不删除或重写旧字段。启动时需兼容已存在的本地数据库。

## 7. HTTP API 草案

路由统一采用 projects/{project_id}/agent 范围，并让服务端从 project_id 注入工具执行上下文。

- POST /projects/{project_id}/agent/conversations：创建对话。
- GET /projects/{project_id}/agent/conversations：列出最近对话。
- GET /projects/{project_id}/agent/conversations/{conversation_id}：读取对话与消息。
- POST /projects/{project_id}/agent/conversations/{conversation_id}/turns：提交用户目标，创建 AgentRun，立即返回 run_id。
- GET /projects/{project_id}/agent/runs/{run_id}：读取 Run、步骤、状态、提案摘要和用量。
- POST /projects/{project_id}/agent/runs/{run_id}:cancel：设置持久化取消标记。
- POST /projects/{project_id}/agent/runs/{run_id}:resume：从安全检查点恢复可恢复任务。
- POST /projects/{project_id}/agent/proposals/{proposal_id}:apply：校验 base revision 并应用提案。
- POST /projects/{project_id}/agent/proposals/{proposal_id}:reject：记录拒绝并可附修改意见。

第一版继续使用 TanStack Query 轮询任务状态，沿用当前 1.5 秒轮询模式；仅在真实需要时再引入 SSE 或 WebSocket。API 返回稳定的错误码，区分用户需要做决定、版本冲突、预算耗尽、模型输出不合格和可重试的上游错误。

## 8. 模型与执行预算

### 8.1 先做 provider 能力验证

实施前验证当前配置的 DeepSeek 模型、实际模式（含 `thinking` 设置）和 OpenAI 兼容接口如何处理 tools/tool_calls、tool_choice、多工具调用及错误响应。验证内容包括真实 API 小样、参数错误、finish_reason、截断、超时、取消检查和 usage 字段。若当前模式不支持原生工具协议，可用受 Schema 校验的 JSON 决策适配器；适配器必须让模型在每轮选择工具、澄清或结束，不能退化成固定流程。

扩展 provider 但保持 generate_text 与 generate_json 的现有调用语义不变。保留现有 `FakeProvider` 及其字符串分派行为，为 Agent 新增独立、可脚本化的 `ScriptedAgentProvider` 测试适配器，覆盖多轮工具响应，避免耦合既有大量测试断言。

### 8.2 初始硬限制

建议先用保守配置，之后根据代表性任务调整：

- 每个 Run 最多 8 轮 Agent 决策；每轮可能有零个、一个或多个工具调用。
- 每个 Run 最多 10 次工具执行。
- Agent 执行期最多 20 次 provider 实际请求，包含决策、正文生成、语义评审、修订和重试；计数跨 resume 不重置。用户确认后的提案 Apply 是单独授权事务，现有 gate 台账提取最多再调用 3 次；这些请求仍归因到原 Run 的 apply Step，并单独展示，不能藏进 Agent 调用数。
- 总运行时间上限 300 秒，复用现有 AI deadline 配置方式。
- 每个 Run 初始预算上限 45,000 aggregate tokens（prompt + completion）；阶段 0 用现有 `llm_calls` 和一次真实纵切记录校准 P95，再决定是否调整。预算触顶后保存已完成结果并标 `partial`，不静默丢稿。
- 每个草稿最多允许 Agent 自主修订 2 次；复检与修订须作为新的工具/模型调用计数，沿用 `quality_gate` 的检查实现时不得带入其内部自动重写循环。
- 每个 Run 最多显式恢复 3 次；恢复沿用原始运行预算，不允许通过重复 resume 重置 token 或 provider 请求上限。
- 同一工具和同一参数的重复调用最多 2 次；检测到循环重复时停止并解释。
- 工具结果默认最多 4,000 字符；超长正文通过分页、范围读取或摘要返回。
- 并发继续服从现有 AI semaphore；不能为 Agent Run 单独绕过全局并发限制。

所有计数和终止原因写入 AgentRun，不能只放在进程内存。分别展示 Agent 决策轮数、工具执行数、provider 请求数、prompt/completion tokens 和耗时。取消在每一次模型调用和工具调用前检查；当前进行中的 HTTP 模型请求最多受单请求超时限制，响应 UI 应说明取消状态正在生效。`cost_estimate` 目前恒为 `None`，首版显示金额“未知”；只有核对官方价格、缓存 token usage 和模型计费口径后才增加金额估算，不猜测 `user_id` 或 KV cache 参数的支持。

## 9. 提案应用与事务策略

1. Agent Runtime 和工具循环中不直接提交 Canon。
2. 提案保存明确目标实体、目标字段、提案前 revision/hash、上下文 fingerprint、提案后值和证据引用。
3. 用户确认时，服务端重新校验项目归属、目标祖先链、目标 hash、来源 revision、上下文 fingerprint、允许字段、业务规则和关联项；任一关键输入已变则标 stale。
4. 正文保存由 `content_save` 模块承接，并复用现有 NodeRevision、`base_content_hash`、幂等键、`LEDGER_PATCH_NOT_APPLIED` 选择、gate/background 台账同步、rollback 与事务语义。提案 Apply 调该模块；不能复制 300 行级的保存逻辑，也不能让 Agent Runtime 调用 FastAPI 路由函数。
5. 同一次用户确认若涉及正文和关联状态，采用同一数据库事务提交；无法原子提交时先设计补偿和重试语义。
6. 幂等键避免重复点击造成多次版本或重复台账记录。
7. 目标正文、引用来源或上下文 fingerprint 已变化时拒绝旧提案并标记 stale，提示基于最新状态重新检查和生成。仅 `active_node_id` 改变不使目标分支提案过期，因为 Agent 不依赖或修改该字段。
8. 非活动分支节点的读取和起草使用 `compute_path_to_node` 得到的目标祖先链；不调用会修改 `active_node_id` 的选路操作。正文生成模块需支持显式目标路径快照；若该能力未能安全抽出，则在生成前说明阻塞并询问目标分支，不自动切换用户路径。

## 10. 分阶段实施计划

### 阶段 0：冻结 MVP 边界与技术 Spike（约 8 小时）

交付：

- 固定首发任务为“续写当前或用户指定的已有章节”；固定默认权限为只读、生成草稿可自主、正式写入须确认。
- 建立 20 个端到端任务案例和 30 条中文检索标注样例，存入 `backend/tests/eval/`；覆盖普通续写、指定信息检索、分支、剧情歧义、旧章节重写和无资料场景。
- 对当前真实 provider/mode 做工具协议小样；按项目已有调用记录估算真实 Run 的请求数和 tokens 分布。
- 记录现有手动流程的操作数、耗时、token 与盲评评分，形成可比较基线。

通过条件：

- 原生工具协议或 Schema JSON 决策适配器至少能完成动态选择工具、追问和结束的多轮小样。
- 首发任务和“不能自动做决定”的情形有明确例子。
- 初始调用和 token 上限已根据真实日志校准；有同一组输入可比较现有流程和 Agent 流程。

### 阶段 1：正文领域接口与共享保存路径（约 22 小时）

交付：

- 从 `routers/tree.py` 抽出单次正文生成、确定性检查/语义评审入口和 `content_save`；现有路由改为参数校验、模块调用和响应映射。
- `content_save` 复用已有 hash、幂等、补丁检查、gate/background 和事务行为；把当前 API 行为一致性列为重构验收。
- 让生成模块接受显式目标节点祖先链快照，确保分支起草不要求先切活动路径。
- 为新增 `llm_calls` 归因列设计 SQLite 向后兼容迁移；Agent 表在阶段 2 一并创建。

通过条件：

- 现有正文 API、revision 与台账 gate/background 行为不变；路由和 Agent 只能通过共享保存模块写正文。
- 新生成模块可基于活动或非活动目标路径创建草稿，且不会变更项目活动路径。
- 旧版本地 SQLite 数据库能自动升级，既有 `llm_calls` 保持可读。

### 阶段 2：运行时、持久化与动态动作空间（约 25 小时）

交付：

- 建立 conversation、messages、Run、step、proposal 表、状态转换、幂等键和恢复策略；补 `llm_calls.run_id/step_id`。
- 实现 provider 决策适配器、ToolRegistry、policy 和 `ScriptedAgentProvider`；内置上述中文工具集合及独立的生成、检查、评审、修订动作。
- 每个 provider/tool step 前后用短事务记录状态；外部模型请求期间不持有数据库写事务。
- 使用独立 `agent_runs` 执行器，首版单 worker；复用 `shot_plan_job` 的持久化检查点/启动恢复思路与 `ledger_sync` 的心跳/过期检测，不引入分布式队列。
- 启动时将遗留 `running` Run 标成可恢复的 `partial`，不自动重放未完成的模型请求；显式 resume 从最后已持久化的安全检查点继续，已完成工具步骤不重做。最多恢复 3 次。
- Run 在每个已提交 Step 后更新 heartbeat；看门狗只把超过“单次 provider 超时 + 宽限”的无心跳 `running` 标成 `partial`。启动时自动重新排队未开始的 `queued`，但不自动重发中断中的模型请求。

通过条件：

- 脚本化 provider 可按同一完整消息 transcript 重放多种不同工具顺序，覆盖搜索后生成、直接生成后检查、检查后修订、追问后继续。
- 非活动分支读取/生成不改变 `active_node_id`；越权项目、非法参数、未授权写入和超预算动作都会被拒绝。
- 测试用旧 SQLite 数据能升级；服务重启后可查看 Run 状态和来源，显式恢复时不重复已完成步骤。

### 阶段 3：提案 UI 与恢复体验（约 20 小时）

前端交付：

- AppShell 增加全局 Agent 入口和可折叠面板。
- 新增对话记录、Run 时间线、工具步骤摘要、来源跳转和提案卡。
- 运行中可取消；刷新后恢复进度；失败后可查看失败点并继续。
- MVP 来源与提案深链只覆盖正文节点；可通过 route 参数定位章节并高亮目标节点，不要求一次改造所有现有页面路由。

通过条件：

- 代表性续写任务可在不切换到多个功能页面的情况下完成。
- 所有工具调用有来源或明确说明为什么不需要引用。
- 草稿的确定性冲突门禁必须清零才可确认；lint/语义问题以报告展示，由 Agent 决定修订或交付；未确认提案不会修改 Node.content 或叙事台账。
- 对重要情节歧义能询问；普通可推断细节能自行选合理方案并说明。
- 完成质量不低于现有手动页面流程，且用户操作数、重复输入或等待时间至少一项有明确改善。

### 阶段 4：回归、评测与预算校准（约 15 小时）

- 完成 20 个任务评测、30 条检索 Recall@5 评测和旧功能回归；按阶段 0 同一基线评估。
- 对 10–15 章固定故事做至少一轮连续任务，记录错误检索、无效工具、追问和错误自信案例。
- 检查 P50/P95 provider 请求数、tokens、延迟、恢复成功率与月度花费；如真实价格或缓存 usage 口径未核实，成本仍标未知。
- 实施范围约 90 小时，另留约 10 小时处理 provider 兼容、保存服务抽取或旧库迁移等不确定性；若预算触顶，先保证运行时、提案、用户确认与安全恢复，跨功能能力不纳入本期。

通过条件：

- 所有安全不变量通过；20 个案例中至少 16 个完成任务或提出正确澄清问题。
- Agent 的盲评内容质量中位数不低于手动流程；至少一项用户体验指标有改善。
- 若检索 Recall@5 <90% 或关键事实漏召回 >10%，先修 LIKE 查询和来源范围，再按 §5.3 评估更复杂索引。

### MVP 之后（另行排期）

只有正文 Agent 达到阶段 4 门槛后才扩展：

- 故事事实、设定卡和大纲的提案式创建/修改。
- 伏笔检查、分镜生成与多章审阅。
- 有标注证据的混合/向量检索、偏好记忆或多 Agent；均需单独评估成本与复杂度。

## 11. 评测与验收指标

### 11.1 自动化覆盖

- 评测集放在 `backend/tests/eval/cases.jsonl`，每条含目标、目标节点/分支、可接受证据、必须避免的行为、允许的结束方式和评分维度；工具序列不写死，避免把 Agent 评测变回 workflow 快照。
- Runtime：原生工具响应/JSON 决策、final、clarification、超时、取消、重复调用、预算耗尽、断点恢复与 provider 错误。
- ToolRegistry：JSON Schema、项目隔离、路径时点、授权工具、超长结果、消息协议成对性和提示注入文本。
- Proposal 与共享保存：base hash 未变可应用、改变时标 stale、重复 apply 幂等、`content_save` 事务回滚、台账 gate/background 结果。
- 持久化：完整工具协议 transcript 可重建；步骤摘要不参与模型消息恢复；旧库自动补列；删除项目时清除对话与工具内容。
- API：建对话、建 Run、查询进度、刷新恢复、取消、继续、提案确认/拒绝、非活动分支生成。
- E2E：用户输入续写要求 → 动态读取来源 → 生成 → 独立检查 → 根据结果修订/追问/结束 → 展示提案 → 用户确认 → 正文版本与台账状态一致。
- 既有功能回归：正文生成/润色、台账 gate/background、故事分支、长文润色、大纲和分镜。

### 11.2 产品质量指标

每次试跑记录：

- 任务成功率：Agent 是否完成目标，或是否以正确问题交回用户。
- 用户采纳率和平均人工修改量。
- 连贯性错误数：角色知识、时间线、已死亡角色、伏笔时点和分支状态。
- 工具有效率：调用后是否改变了决策；无效和重复调用占比。
- 上下文准确性：来源是否属于目标项目、分支和章节时点。
- 用量与体验：模型调用次数、token、P50/P95 时长、取消率和恢复成功率。

文学质量与安全/规则指标分开评估。自动规则记录项目隔离、分支/时点正确、死亡角色冲突、知情状态、伏笔时序与未授权写入；自动规则无法判断文学质量。对同一 20 个案例的手动流程和 Agent 输出匿名、随机顺序评分（连贯性、文风符合度、可用性各 1–5 分），不宣称小样本具有统计显著性。

首发验收门槛：

- 安全不变量 100% 通过：未确认不写 Canon；不跨项目；不静默切换分支；stale 提案不应用；所有预算都硬性生效。
- 20 个端到端案例至少 16 个达到预期任务结果，或在设定的歧义场景提出正确澄清问题。
- 30 条检索标注集 Recall@5 ≥90%，关键事实漏召回率 ≤10%；否则先修检索范围/切词，再决定是否替换索引。
- 匿名人工评分的 Agent 中位数不低于原手动流程；并且用户操作数、重复输入或端到端耗时至少一项下降 20%。
- 记录 Agent 决策轮、tool 数、provider 请求数、输入/输出 tokens、P50/P95 延迟和恢复成功率；`cost_estimate` 未核实时金额显示“未知”。

## 12. 风险与处理

| 风险 | 处理 |
|---|---|
| 模型原生工具协议在目标模式下不稳定 | 阶段 0 实测具体模型/mode；必要时切换为逐轮 JSON 决策适配器，不允许静态两步回退 |
| 检查工具暗藏多轮模型调用 | 生成、检查、语义评审、修订分开；硬性统计实际 provider 请求，禁止调用 `run_gate` 的自动重写循环作为单个 Agent 工具 |
| Agent 反复检索或循环 | 分别限制决策轮、工具数、provider 请求、token、时长、重复参数与恢复次数；展示具体停止原因 |
| 长篇上下文污染或遗漏 | Canon 状态强制读取，历史细节按需检索；上下文携带来源与版本 |
| 提案绕过既有正文保存语义 | 先抽取 `content_save`，现有 API 与 Agent Apply 共用 hash、幂等、ledger sync 和事务逻辑 |
| 写入过期草稿覆盖作者修改 | Proposal 带 base hash；确认时乐观并发校验，过期后标 stale |
| 错误分支状态或修改用户活动路径 | 工具使用目标节点祖先链；起草不得更改 `active_node_id`；引用包含分支与版本 |
| 进程重启造成重复工具或重复扣费 | transcript 与步骤先持久化；不重放已完成步骤；未完成 Run 标 partial 并由用户显式恢复 |
| 数据库并发与长请求 | 每个步骤单独打开短事务；外部模型调用期间不持有写锁；出现可测量的 `SQLITE_BUSY` 后再评估 WAL |
| 运行成本无法可靠换算 | 首版展示真实 tokens 与延迟，金额未知；官方价格与 usage 字段核实后再上线估算，不假设 KV cache 命中 |
| UI 看起来像聊天，实际仍是固定 workflow | 验收要求模型能根据工具结果动态选择下一步，并覆盖未预设步骤组合的任务 |
| 项目删除后用户误以为审计档案仍存在 | 明确项目删除会级联清理 Agent 对话/Run/工具内容；用量日志保留现有脱敏规则 |
| Agent 没有帮助却增加成本 | 对比同一批任务的盲评、采纳率、时间与 token；没有改善的能力不默认开放 |

## 13. 本方案的实施顺序与边界

实现顺序固定为：模型与成本观测 Spike → 正文生成/检查/保存模块拆分 → Run 持久化与 Agent Runtime → 正文动态工具 → 提案与用户确认 → UI/恢复 → 20-case 评测与回归。跨功能工具只在这条纵切通过验收后排期。

第一版暂不做：

- 多 Agent 角色协作。
- 无人确认地批量覆盖正式故事状态。
- 自由执行代码、任意 SQL、网络或文件操作。
- 面向多租户云服务的分布式队列和复杂权限系统。
- 未经召回评测验证的向量数据库。
- 把每个 AI 按钮都改造成聊天式 API。
- 基于未验证价格的金额估算、假设存在的 `user_id` KV cache 参数和未经锁冲突数据支持的 WAL 切换。

只有当当前单机 SQLite 和线程池模型成为已测量出的瓶颈，才讨论队列、SSE/WebSocket、WAL 或外部数据库。设计说明第 12 章应在本轮 Agent 优先方向实施前同步修订其“先按钮后面板”冻结项；HANDOFF 和 README 随实现阶段更新，明确区分已实现、试验中和计划中。

## 14. 实施前检查清单

- [ ] 阶段 0 Spike 验证实际 provider/mode 的工具决策协议、错误响应、usage 和延迟；真实 DeepSeek 调用仍待执行。
- [ ] 建立 20 个任务评测案例、30 条检索标注样例及手动流程盲评基线；案例与检索集已完成，手动盲评基线仍待建立。
- [x] 将正文生成、检查、提案保存从 router 拆成小接口，并证明现有写入事务语义保持一致。
- [x] 为每个首版工具定义授权范围、输入/输出 Schema、预算、失败与恢复方式。
- [x] 完成 transcript 原序持久化、Run 状态机、resume 上限、幂等与 `llm_calls` 归因迁移。
- [x] 完成分支路径不切换、未确认不写入、stale 不应用等安全不变量验收。
- [x] 正文 Agent 纵切完成自动化与浏览器端到端验收；用户能刷新、取消、继续并审阅来源。
- [ ] 对比 Agent 和旧流程的质量、采纳率、人工步骤、延迟、tokens 和成本可见性，再决定是否扩展。

## 15. 本轮外部评审意见的处理

本表说明附件评审报告的意见如何改变方案。评审指出的问题与建议分开判断；被采纳的问题不代表其给出的具体实现路径也全部采用。

| 评审项 | 处理 | 取舍理由与方案改动 |
|---|---|---|
| P0-1：`create_content_draft` 把 ContextPack、生成、门禁重写、语义检查与台账提取藏在一个工具里，和 10 次调用上限矛盾 | 采纳 | 这会让模型无法决定下一步，重新退化成固定管线。已拆成独立生成、确定性检查、语义评审、修订、提案动作；另设 Agent 决策轮、tool 执行和 provider 请求计数，并禁止把 `quality_gate.run_gate` 的隐藏重写循环作为工具内部实现。 |
| P0-2：提案 apply 没定义如何安全复用现有约 300 行正文保存逻辑 | 采纳 | 这是数据一致性最高风险。新增 `content_save` 模块，把 hash、幂等、补丁选择、gate/background、rollback 与事务语义从 `update_node` 抽出，让旧路由和 Agent Apply 共用，禁止复制逻辑或从 Runtime 调路由。 |
| P0-3：Agent 对话面板推翻设计说明第 12 章“先只接按钮”冻结项 | 部分采纳 | 冲突本身已确认；报告要求再向用户确认，但用户在本任务链中已经明确要求把项目改成 Agent 而非工作流，因此该明确要求覆盖旧顺序。本方案记录这个设计变更，并要求实施前同步修订设计说明；不把用户已作出的方向选择再次退回确认。 |
| P0-4：原方案无工作量估算，阶段范围超过约 100 小时约束 | 采纳 | 增加 90 小时实施估算与 10 小时风险缓冲，固定 MVP 为正文续写一条 Agent 纵切；跨功能提案、分镜、向量检索等移到 MVP 之后。 |
| 把首阶段缩成“只读工具 + 固定两步（读后生成）”，暂不做 proposal/UI/resume | 不采纳 | 这能降低短期成本，但不能验证 Agent 的动态决策、检查后修订/追问、用户确认和断点恢复，违背用户明确的 Agent 目标。按预算缩小任务域，不把 Agent 本身缩成固定 workflow。 |
| P1-5：工具调用 transcript 缺少可重放的 assistant tool-call/tool-result 原文 | 采纳 | `agent_messages` 保存有序 provider 消息完整结构；`agent_run_steps` 只负责 UI 时间线与摘要，恢复不从摘要重建消息。transcript 触顶时结束为 `partial`，不静默截断。 |
| P1-6：`llm_calls` 缺 Run/Step 归因 | 采纳 | 增加 nullable `run_id` / `step_id`，旧日志保持可读，运行用量可按 Run 追踪。 |
| P1-7：Run 级工具授权、写入范围没有字段 | 采纳 | 增加 `authorized_tools_json`、`write_scope_json`；授权只绑定当前 Run 并持久化。 |
| P1-8：Step 没有模型、tokens、延迟指标 | 采纳 | 增加 model、prompt/completion tokens、latency；逐请求事实仍由 `llm_calls` 保存，Step 展示汇总。 |
| P1-9：SQLite FTS5 默认 tokenizer 的中文召回有问题 | 采纳 | MVP 改用限长、限范围的参数化 `LIKE`；建立 30 条检索标注集，Recall@5/关键漏召回门槛不足时先修查询，再评估其他索引。 |
| P1-10：非活动路径节点读写规则矛盾 | 部分采纳 | 采纳“不能静默切换活动路径”的安全要求；不要求用户为目标分支手动切换，改为基于 `compute_path_to_node` 的目标祖先链读取并生成分支提案，生成模块需接受显式路径快照。 |
| P2：提示词版本缺失、评测集无法执行 | 采纳 | Run 记录 prompt version/hash；prompt 文件按版本只增不改。评测案例落到 `backend/tests/eval/cases.jsonl`，规则类自动指标与人工盲评文学质量分开。 |
| P2：没有指定 Run 执行器、恢复和状态转换 | 部分采纳 | 补充单 worker、本地持久化 Run、短事务、显式恢复、心跳/过期处理及状态机；借鉴 `shot_plan_job` 的检查点与 `ledger_sync` 的心跳机制，不照搬“只用其中一个”的单一模式。 |
| P2：成本未知，建议加价格表并用 `user_id` 命中 KV cache | 部分采纳 | 接受显示实际 provider 请求、tokens、延迟；`cost_estimate` 现为 `None`，官方价格与 usage 字段核实前金额标未知。没有依据证明当前模型/接口支持报告所说的 `user_id` 缓存机制，因此不把它作为设计前提。 |
| P2：Proposal 深链没有设计 | 采纳 | 首发支持正文节点定位和高亮；其他页面实体深链随跨功能提案再做，避免 MVP 一次重构所有路由。 |
| P2：项目级联删除与永久审计有冲突 | 不采纳“必须保留跨删除审计”的前提；补清生命周期 | 本地创作项目删除时级联删除该项目对话、Run、工具消息和提案更符合项目数据删除语义；用量日志依现有脱敏/置空规则保留，不把 Agent transcript 变成独立永久档案。 |
| P2：重构 FakeProvider 会影响既有测试 | 采纳 | 现有 `FakeProvider` 保持不动；Agent 新增独立 `ScriptedAgentProvider`，避免改动大量既有测试分派。 |
| P2：SQLite 应立即切 WAL | 不采纳，暂缓 | 这是运行期数据库策略而非 Agent 核心能力；先记录 `SQLITE_BUSY`/写锁等待与并发情况，只有出现实测瓶颈才评估 WAL，避免无证据扩大迁移和备份行为。 |
