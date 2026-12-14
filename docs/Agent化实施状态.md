# 故事编织机 Agent 化实施状态

> **历史快照（2026-12-05）**：本文记录 Agent MVP 纵切收口时的状态，**不再是当前进展**——此后 C1/C2/C3 已在 v1.19.0 收口、§3.11 与 §3.9 的补位已在 v1.18/v1.20/v1.21 落地，本文里的 `510 passed`、`search_cases.jsonl 30 条` 等数字均已过期。
> **当前状态、未完成项与验收基线以 [`HANDOFF.md`](../HANDOFF.md) 为准**（[`交接.md`](../交接.md) 是截至 2026-12-07 的历史记录）；产品模块进展见方案文档的「实施进展总览」。

> 更新日期：2026-12-05
> 主方案：[Agent化改造方案.md](Agent化改造方案.md)
> 本轮范围：正文续写纵切（MVP）
> 当前结论：代码纵切与 fake/自动化验收已完成；真实 DeepSeek 评测和人工文学盲评待完成。

## 已实现

- **项目级 Agent 面板**：AppShell 从任何项目页打开，任务目标默认绑定 `?node=` 或当前活动章节；刷新后按项目恢复最近 Run。
- **持久化运行时**：`agent_conversations`、`agent_messages`、`agent_runs`、`agent_run_steps`、`agent_drafts`、`agent_proposals`；模型协议消息按 sequence 原文保存，步骤表只作时间线。
- **动态动作空间**：快照、关键词检索、范围读取、时点台账、设定卡、单次生成、确定性检查、语义评审、修订、提案。生成、检查、评审和修订为分开的动作；运行器按模型逐轮决定，不调用 `quality_gate.run_gate` 的自动重写环。
- **安全边界**：Run 级工具白名单与粗细分离的写入授权、项目与节点归属校验、10 次工具/8 轮决策/20 次 provider/45,000 tokens/300 秒硬预算、取消标记、重复调用收敛。决策 provider 请求发出前先持久化计数，失败请求也计入；生成和语义评审请求均受 provider 预算约束并按 step 归因。
- **提案**：草稿与检查结果持久化但不写 `Node.content`；提案带 base content hash、上下文指纹和来源。确认时在同一事务写正文、版本、后台台账任务和提案状态；正文变化或生成依据变化返回 `AGENT_PROPOSAL_STALE`，重复 apply 幂等。
- **共享保存**：旧 `PATCH /nodes/{id}` 与 Agent apply 都通过 `services/content_save.py` 写正文；Agent 侧仅由 `services/agent_save.py` 适配 base hash 和 `AGENT_PROPOSAL_STALE`。正文 hash、revision、幂等键、台账 gate/background 与事务边界已统一。
- **前端体验**：执行计划与时间线、状态/用量、目标章节选择器、取消、恢复、用户澄清、提案正文、来源跳转正文页、确认/拒绝；提案应用或拒绝结果（包括失败）都会刷新 Run 并在面板显示错误。
- **断点**：启动时将遗留 `running` 标记 `partial`，自动重新排队 `queued`；显式 resume 保留原预算，最多 3 次。
- **归因与幂等**：`llm_calls.run_id/step_id` nullable 兼容旧库；Agent 的决策、生成和语义评审请求都计入 Run。对话 turn 的幂等键绑定完整目标和节点载荷，同 key 不同载荷返回 `IDEMPOTENCY_KEY_REUSED`。
- **退出错误码**：API 使用 `AGENT_RUN_NOT_FOUND`、`AGENT_PROPOSAL_STALE`、`AGENT_PROVIDER_BUDGET`、`AGENT_TOOL_UNAUTHORIZED` 等稳定错误；`cost_estimate` 恒为 null。
- **评测资产**：`backend/tests/eval/cases.jsonl` 20 个任务案例；`search_cases.jsonl` 30 条中文检索标注样例；资产完整性测试已加入。

## 已验证

- 后端全量：`510 passed, 1 warning`（含本轮新增 Agent、迁移、安全与评测资产测试）。
- 前端：`pnpm build` 通过；`pnpm lint` 通过，仅有历史 warning。
- fake provider 全量自检：任务案例自动结构 `20/20`，检索集 `30/30`，Recall@5 `100%`，关键事实漏召回率 `0%`。报告：`backend/tests/eval/reports/agent-eval-20261204T164045Z.json` 与同名 `.md`。
- HTTP 冒烟（fake provider）：`get_project_snapshot → generate_content_draft → create_content_proposal`，Run `completed`，1 个提案，确认前 `Node.content` 不变；确认后正文写入且只新增 1 个 revision，重复 apply 不重复写版本。
- 浏览器冒烟（Edge/Playwright）：Agent 按钮打开面板、任务完成、提案卡与来源链接可见、确认保存后正文变化；console error 0、失败请求 0。

## 尚未完成 / 下一阶段

- 尚未跑真实 DeepSeek provider 的 20-case 与 30-search 评测；fake 的 `20/20` 只证明协议、状态机和安全结构可运行，不代表真实模型的任务成功率、文风或连续性。
- 20 个任务案例仍需与手动流程做匿名人工盲评，比较连续性、文风符合度、可用性、采纳率、人工步骤、延迟和 tokens；在真实模型与盲评完成前，不能宣称方案第 11 节的 MVP 验收门槛全部通过。
- 断点恢复目前保留协议消息和步骤；对“模型请求已发出但尚未落响应”的中断，按设计不自动重放，需用户显式继续。
- 非活动分支读取通过目标祖先链实现，面板已提供章节/分支节点选择器；仍未提供按“设定、大纲、台账实体”等非正文目标发起的跨功能提案。
- 大纲/故事事实/设定卡的提案型修改、向量检索、SSE/WebSocket 和多 Agent 仍未开放，属于 MVP 之后范围。

## 关键入口

后端：`backend/app/agent/runtime.py`、`backend/app/agent/tools.py`、`backend/app/agent/context.py`、`backend/app/agent/registry.py`、`backend/app/routers/agent.py`、`backend/app/services/content_save.py`、`backend/app/services/agent_save.py`。

前端：`frontend/src/components/agent/agent-panel.tsx`、`run-timeline.tsx`、`proposal-card.tsx`、`frontend/src/api/agent.ts`。

