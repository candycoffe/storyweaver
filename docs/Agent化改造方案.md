# 故事编织机 · Agent 化改造方案

> 版本：v1.0（2026-12-04）
> 目标读者：实现者、评审者
> 前置结论：当前系统是**工作流**（确定性编排 + LLM 受限内容生成 + 局部 Evaluator-Optimizer 回环），不是 Agent。判定依据见本文 §1.2。
> 相关模块：`backend/app/llm/`、`backend/app/services/`、`backend/app/routers/`

---

## 0. 先说结论：不建议全面 Agent 化

这份方案会详细给出改造路径，但必须先把主张讲清楚，否则下面所有内容都会被误读成「照着做就对了」。

**不建议把现有链路整体改造成 Agent。** 理由不是「改不动」，而是**改了会变差**：

1. **本项目的核心矛盾是一致性，不是灵活性。** 跨镜头不能换脸、跨章不能死人复活、伏笔不能提前揭——这些恰恰是 LLM 最不可靠的能力。现有代码把一致性下沉到确定性代码（`prompt_assembler` 同输入逐字相同、`consistency_audit` 用词典匹配、`shot_check` 用枚举校验），换来的是可复现和可单测。改成 Agent 意味着把「要不要再查一次设定卡」「提示词怎么拼」交给模型，每个决策点都是一个不可复现的自由度，外加一次 token 开销。

2. **现有的「工作流+回环」已经覆盖了 Agent 的收益区间。** 三条 Evaluator-Optimizer 回环（拆镜修复、正文三段门禁、台账提取重试）已经实现了 Agent 模式库中 `Evaluator-Optimizer` 的核心价值：生成 → 确定性评估 → 定向反馈 → 重生成。缺的只是「模型主动决定下一步」，而恰恰是这个能力在当前场景是负收益。

3. **改造的真实成本被严重低估。** 后端 40 个测试文件、467 个用例几乎全部围绕现有确定性行为编写。Agent 化会让其中相当一部分（尤其 `test_context_pack`、`test_consistency_audit`、`test_shot_*`）的断言前提失效，因为它们依赖「输入相同 → 输出相同」。

**真正值得做的 Agent 化只有两处**（详见 §6）：

- **正文生成的「按需取证」子链**（收益高、风险可控）：让模型在写之前自主调用 `read_source` / `search_sources` 补齐细节，而不是无条件塞前 3 章全文。这正好命中设计文档 §12.5 已冻结但从未实现的工具语义。
- **全书结构规划**（收益中、风险中）：跨章伏笔布局本质是全局规划问题，现有「逐节点生成 + 事后检测」结构上做不到。

其余部分（拆镜、提示词装配、门禁）应**保持工作流**，只补可观测性。把工作流硬包装成 Agent 对用户没有任何价值——它跑得更慢、更贵、更不可控，而且看起来像 Agent 并不能让分镜更好看。

**如果你真正想要的是「更少人工干预」，有个比 Agent 化更便宜的做法**：现有三条回环的修复轮次上限都是 2，`needs_review` 只是计数、不驱动任何后续动作。把「修复 2 轮仍有 ERROR」的批次自动收集成一个**待处理队列**，让用户一键重跑而不是逐镜手改——这个改动的收益可能大于整个 Agent 化，工作量却不到一天。建议先做这个，再评估是否还需要 Agent。

下面的内容是**给「确实要改」的场景准备的完整方案**，包含复用判断、组件映射、依赖变更、迁移步骤和风险。如果你认同上面的结论，只需要读 §6。

---

## 1. 现状盘点

### 1.1 技术栈与代码规模

| 层 | 技术 | 关键约束 |
|---|---|---|
| 后端 | FastAPI ≥0.165 + SQLAlchemy ≥2.1 + SQLite | 单进程、无 Celery/Redis；后台任务靠 `ThreadPoolExecutor` |
| 前端 | Vite + React 19 + TanStack Query | 任务进度靠 1.5s 轮询，无 WebSocket |
| 模型 | 自研 `DeepSeekProvider`（httpx 直连 `/chat/completions`） | **无 SDK 依赖**，只有 `generate_text` / `generate_json` |
| 配置 | pydantic-settings，前缀 `STORYWEAVER_` | 全部从 `.env` 读，无配置中心 |
| 测试 | pytest，40 文件 / 467 用例 | 假模型 `FakeProvider` 驱动，大量断言确定性输出 |

依赖清单极简（`pyproject.toml`）：`fastapi`、`httpx`、`pydantic-settings`、`python-multipart`、`sqlalchemy`、`uvicorn`。**没有任何 LLM 框架、没有向量库、没有消息队列。** 这是改造的起点，也是改造的主要摩擦来源。

### 1.2 为什么现在不是 Agent

三条硬判据，全部不满足：

| 判据 | Agent 要求 | 现状 | 证据 |
|---|---|---|---|
| 工具调用 | 模型选择并调用工具 | provider 只有 text/json 两个方法，无 `tools` 参数 | `llm/base.py` `LLMProvider` 协议 |
| 控制流归属 | 模型决定下一步 | 所有分支与循环由 Python 常量决定 | `shot_plan_job.py:49-53`、`quality_gate.py:21` |
| 循环终止 | 模型判断完成 | 硬编码 `MAX_REPAIR_ROUNDS=2` 等 | `shot_plan_job.py:484`、`ledger_extraction.py:212` |

已具备的 Agent 特征（说明改造不是从零开始）：

- **Evaluator-Optimizer 回环** 三条（`shot_plan_job._run_batch`、`quality_gate.run_gate`、`llm/ledger_extraction.run_ledger_extraction`）
- **跨轮状态** 叙事台账三表（`NarrativeFact` / `CharacterRelation` / `NarrativeEvent`），按活动路径版本化
- **上下文工程** `ContextPack` 已实现 P0–P3 优先级与预算裁剪（`context_pack.py`）
- **人工接管点** proposal → canon 两态，写入必须用户确认

### 1.3 设计文档与实现的漂移（改造前必须澄清）

设计说明 §12 声称「六层架构（UI / Agent Runtime / ContextPack / **ToolRegistry** / LLMService / 状态层）」「12 个 AI 按钮背后统一走 Agent Runtime」。但代码中：

```
find app -iname "*tool*" -o -iname "*runtime*" -o -iname "*registry*"   # 空
grep -rn "ToolRegistry|AgentRuntime" app/ --include=*.py                # 空
```

实际只落地了该章强调的两个重心：**叙事记忆**与**质量门禁**。「统一编排层」从未实现。§12.5 定义的两个工具（`read_source` / `search_sources`）也从未写过。

**这反而是好消息**：工具语义已经设计好了，改造不需要重新设计动作空间。坏消息是：文档会误导后续实现者以为已有基础设施，动手前应先把 §12 的表述改成「叙事记忆与质量门禁」，把 Runtime/ToolRegistry 标注为未落地。

---

## 2. 模块级复用与重构判断

按「改动代价 × 收益」分为四档。

### 2.1 直接复用（不动一行代码）

| 模块 | 为什么能复用 |
|---|---|
| `services/consistency_audit.py` | 纯确定性词典匹配，是 Agent 的**评估器**，与 LLM 无关。5 项检查（死亡出场/知情矛盾/伏笔状态/位置跳跃/设定硬字段）直接作为 Agent 的 guardrail 工具 |
| `services/shot_check.py` | 同上，E01–E09 校验；`legacy=True` 参数已支持「提示词未装配」场景 |
| `services/direction_audit.py` | 方向补丁的分句审计，纯代码 |
| `llm/prompt_assembler.py` | 8 块装配 + 截断顺序。**即使 Agent 化也绝不能让模型写提示词**，这条防线要保留 |
| `llm/shot_options.py` | 受控词表枚举，是工具的 JSON Schema 直接来源 |
| `services/ledger.py` | `collect_valid()` 已实现「按路径取有效状态」，是记忆层的读接口 |
| `services/ledger_patch.py` | overlay 机制支持「一次性台账基线」，是 Agent 沙盒试算的现成基础 |
| `db.py` / `models.py` | 数据模型完整，Agent 需要的状态基本都有落点 |
| `errors.py` | `AppError(status, code, message, retryable, details)`  пяти元组已足够表达 Agent 的工具失败分类 |

`ledger.py:174` 的 `collect_valid(session, project_id, path, current_node_id)` 是记忆层最关键的一个签名——它已经把「时间有效性」封装好了，Agent 不需要自己算哪个事实在哪个节点有效。

### 2.2 小幅改造即可作为 Agent 组件

| 模块 | 改造点 | 工作量 |
|---|---|---|
| `llm/base.py` | `LLMProvider` 协议增加 `chat_with_tools(messages, tools, ...) -> ToolCallResult`；保留原有两方法不动 | 小 |
| `llm/providers.py` | `_chat()` 增加 `tools` / `tool_choice` 透传与 `tool_calls` 解析；`FakeProvider` 增加脚本化工具响应 | 中 |
| `llm/service.py` | `LLMService` 增加工具调用日志（`tool_name`、`args_hash`），复用现有 semaphore 与 deadline | 小 |
| `models.LLMCall` | 增加 `trace_id`、`step_index`、`tool_name` 三列 | 小（SQLite 加列需迁移） |
| `config.py` | 增加 `agent_max_steps`、`agent_token_budget`、`agent_wall_clock_seconds`、`agent_allowed_tools` | 小 |
| `services/ai_cancel.py` | 现有 request_id 取消机制可扩展为「跨 step 取消」，`keep_going()` 模式已在 `ledger_sync` 验证过 | 小 |

`llm/base.py` 的协议设计很干净（provider 只管发请求，解析/重试/日志在 service），这个分层在 Agent 化后依然成立：新增的工具调用只是协议上的第三个方法，不破坏现有两个。

### 2.3 需要重构

| 模块 | 问题 | 重构方向 |
|---|---|---|
| `routers/tree.py` (1830 行) | 生成编排、门禁、补丁、审计全部塞在路由里；`generate_node_content` 一个函数两百多行 | 抽出 `services/content_service.py`，路由只做参数校验；这是 Agent 化的前置条件，否则 Agent 无处安放 |
| `services/shot_plan_job.py` | 批次循环与控制流深度耦合，`_run_batch` 同时管数据加载、调模型、门禁、修复、装配 | 拆出 `_load_batch_context()` / `_generate_batch()` / `_validate_batch()` 三段，便于把中间段替换成 Agent |
| `llm/context_pack.py` | P0–P3 是**静态预算**，无条件注入前 3 章全文 | 增加 `on_demand` 模式：P2 不预注入，改为工具可检索；需保留 `rebuild_user` 回调以兼容旧路径 |

`ContextPack` 的重构是 Agent 化收益最直接的落点。现状是「先塞满 20000 字预算，超了再按 keep 从大到小砍」——这意味着无论模型需不需要，前 3 章全文都会进上下文。改成按需检索后，同一章生成的 token 消耗可以显著下降，且有证据表明按需取证的质量不低于全文灌注。

### 2.4 不建议改动（改造的「禁区」）

| 模块 | 为什么不能动 |
|---|---|
| `prompt_assembler.py` 的装配逻辑 | 模型写提示词会导致「同一条改一个词就换了张脸」。文件头已写明这是血泪教训 |
| `consistency_audit` 的判定规则 | 一旦让模型参与判断，「确定性优先于模型自审」原则就破了，且无法回归测试 |
| `shot_check` 的 E01–E09 | 导出门禁必须是确定性的，否则导出包质量不可控 |

---

## 3. Agent 五大组件在现有代码中的对应

这一节回答「如果要改，每个组件落在哪」。表格里的路径都是真实存在或明确新增的。

### 3.1 任务规划（Planning）

**现状**：没有规划层。每个请求对应一个固定动作，`steps.ts` 的 8 步是**用户导航**，不是任务分解。

**改造落点**：

- 新增 `services/agent/planner.py`。规划**不要让模型自由生成计划**，而是从**白名单计划模板**里选：

```python
# 计划模板：每个模板是一串固定的 step 类型，模型只能选模板 + 填参数
PLAN_TEMPLATES = {
    "content.generate": [
        {"step": "gather", "tool": "read_source", "optional": True},
        {"step": "gather", "tool": "search_sources", "optional": True},
        {"step": "draft", "mode": "generate"},
        {"step": "gate", "chain": ["conflict", "lint", "semantic"]},
    ],
    "content.polish": [
        {"step": "gather", "tool": "read_source", "optional": True},
        {"step": "draft", "mode": "polish"},
        {"step": "gate", "chain": ["conflict", "lint"]},
    ],
}
```

模型的作用仅限于：在 `gather` 阶段决定「要不要调工具、调哪个、传什么参数」，以及最多 3 轮的取证循环。**它不能发明 step、不能跳过 gate、不能改 chain 顺序。**

这与 §12 冻结的「单 agent 串行」一致，也是成本最低的规划实现——不需要 plan-and-execute 的两段式，不需要反思，直接复用现有 `run_gate` 作为固定后段。

- **闸门**：`run_gate` 的调用点从 `tree.py:396` 移入 `agent/executor.py`，但 `run_gate` 函数本身不改。这样门禁依然是确定性的，Agent 只是它的调用方。

### 3.2 工具调用（Tool Use）

**现状**：无。`LLMProvider` 只有 text/json。

**改造落点**：

- 新增 `services/agent/registry.py`，实现设计文档 §12.5 已冻结但从未落地的两个工具，并补充真正需要的新工具：

| 工具 | 签名 | 实现 | 权限 |
|---|---|---|---|
| `read_source` | `(node_id: str, start: int, end: int)` | 读 `nodes.content` 并切片，校验 node 属于当前项目 | 只读 |
| `search_sources` | `(query: str, limit: int)` | SQLite `LIKE` 全文检索 `nodes.content`；接口预留向量替换位 | 只读 |
| `get_ledger_state` | `(node_id: str)` | 包装 `ledger.collect_valid()` | 只读 |
| `list_setting_items` | `(type: str \| None)` | 查 `SettingItem`，按 `lock_words_json` 一并返回 | 只读 |
| `propose_content` | `(text: str)` | **不写库**，返回 proposal 对象交由上层决定 | 写（需确认） |

**关键设计**：所有写操作**不作为工具暴露**。Agent 只能产出 proposal，落库仍由外层 Python 完成——这是现有 proposal/canon 两态的直接延续（`Shot.approved_at`、Node 的 revision 机制）。这样即使 Agent 跑飞，最坏结果是一份没被采纳的草稿。

工具的 JSON Schema 直接从 `shot_options.py` 的 `SLOTS` 生成，避免手写枚举与代码脱节。

### 3.3 状态与记忆管理

**现状**：**这是现有代码最强的一块，几乎不用改。**

| 记忆类型 | 现有实现 | 说明 |
|---|---|---|
| 长期事实记忆 | `NarrativeFact`（带 `valid_from_node` / `valid_to_node` / `status`） | 已实现版本化，新值覆盖旧值时旧条目标 `superseded` |
| 关系记忆 | `CharacterRelation`（`surface` / `true_relation` / `known_by_json` / `facade`） | 支持「演戏关系」，`render_relation_block` 只在揭示场景注入真实关系 |
| 情节记忆 | `NarrativeEvent`（`planned` / `planted` / `recovered`） | 伏笔状态机 |
| 短期会话记忆 | `NodeRevision`（最近 10 版） | 已有 |
| 工作记忆 | `ContextPack` 的 P0–P3 块清单 | 已有 `context_manifest` 可追溯 |
| 任务状态 | `LedgerSyncJob` / `ShotPlanJob`（`completed_batches` 断点续跑） | 已有 |

**Agent 化需要补的只有两样**：

1. **step 级检查点**：现有 job 表只记 `completed_batches`，粒度是「批」。Agent 需要「第 3 步 gather 已调完 read_source，下一步是 draft」这种粒度。方案：给 `ShotPlanJob` 同级新增 `AgentRun` 表，字段 `run_id` / `status` / `current_step` / `steps_json`（已完成步骤序列）/ `tokens_used` / `deadline_at`。
2. **工具观察结果的缓存**：同一 run 内 `read_source(node_id, 0, 500)` 不应重复调用。放在内存 dict 即可（单进程），键为 `(tool, args_hash)`。

**不要做的事**：不要新建一套「Agent Memory」抽象。现有三张台账表已经把「时间有效的事实」这个问题解得很干净，再包一层只会制造两套真相源。

### 3.4 执行循环（Execution Loop）

**现状**：三条硬编码上限的回环（见 §1.2），无自主循环。

**改造落点**：新增 `services/agent/executor.py`，实现**有界**的取证循环：

```python
def run_agent(run: AgentRun, ctx: AgentContext) -> AgentOutcome:
    steps = 0
    while steps < ctx.max_steps:                      # 硬上限，默认 6
        if time.monotonic() > ctx.deadline:            # 墙钟上限，复用 300s
            return _partial(run, "AGENT_DEADLINE")
        if run.tokens_used >= ctx.token_budget:        # token 预算
            return _partial(run, "AGENT_BUDGET")
        if not ctx.should_continue():                  # 复用 ai_cancel 机制
            return _partial(run, "AGENT_CANCELLED")
        action = ctx.llm.chat_with_tools(...)          # 模型只在这一步有决策权
        if action.kind == "final":
            break
        result = ctx.registry.call(action.tool, action.args)   # 确定性执行
        run.record(action, result)                     # 落 steps_json
        steps += 1
    return _finish(run)
```

四个上限缺一不可，且**都必须能从 `AgentRun` 表里读出来**（不能只放内存），否则进程重启后循环会失去上界。这个模式在 `ledger_sync._run_job` 里已经验证过（`keep_going()` + `_sync_semaphore()` + `MAX_SYNC_ATTEMPTS`），可以直接照搬结构。

关键约束：**循环体内只能调只读工具**。`propose_content` 在循环外调用，这样循环次数与副作用解耦。

### 3.5 可观测性

**现状**：有 `llm_calls` 表（endpoint/model/tokens/latency/status），但**没有 trace_id**，且 `cost_estimate` 永远为 `None`。

**改造落点**：

| 项 | 改法 | 优先级 |
|---|---|---|
| trace 贯穿 | `LLMCall` 加 `trace_id`（= `run_id`）、`step_index`、`tool_name` | P0 |
| 成本 | 给 `LLMCall.cost_estimate` 赋真实值；按 provider 的单价表算，单价进配置 | P1 |
| 工具调用日志 | 新增 `AgentToolCall` 表或复用 `LLMCall`（`tool_name` 非空即为工具调用） | P1 |
| 指标 | 新增 `GET /projects/{id}/agent-runs/{run_id}` 返回 steps 序列、token、耗时、失败点 | P1 |
| 前端 | 复用 `usePlanJob` 的 1.5s 轮询模式，新增 `useAgentRun` | P2 |

不要在初期引入 OpenTelemetry。单进程 SQLite 应用加 OTel 是过度工程——一张 `llm_calls` 表加 `trace_id` 已经能回答「这次为什么花了 12 次调用」。

---

## 4. 依赖与接口变更

### 4.1 依赖

**建议不加任何 LLM 框架。** 理由：

- 现有 `DeepSeekProvider` 是 160 行 httpx 直连，已处理好 400 降级、429/5xx 分类、`finish_reason=length` 截断检测。换 LangChain / LlamaIndex 要重写这一层，且它们的抽象会与现有 `LLMService`（semaphore + deadline + 日志）冲突。
- 框架版本的 API 漂移是本项目的主要外部风险，引入框架等于把风险面扩大一倍。
- Agent 需要的循环（§3.4）是 40 行代码，不值得为它引入依赖。

新增依赖仅一个，且是可选：

```toml
# 可选：仅在启用 search_sources 的向量检索时引入（P2 阶段）
# 注意：具体包版本需在实施时按官方文档核实，不要照抄
# "numpy>=2.0"  # 本地向量相似度计算
```

**如果确实要用框架**，唯一合理选择是把 `services/agent/executor.py` 的循环换成 LangGraph 的 `StateGraph`——但前提是循环真的复杂到需要条件边和子图。以当前 6 步上限的规模，这是负收益。

### 4.2 接口（provider 层）

```python
# llm/base.py 新增，原有的 generate_text / generate_json 保持不变
@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]      # 已解析；解析失败时置 None 并标 raw

@dataclass(frozen=True)
class ToolCallResult:
    text: str | None
    tool_calls: list[ToolCall]
    finish_reason: str             # "stop" | "tool_calls" | "length"
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None

class LLMProvider(Protocol):
    def chat_with_tools(
        self, *, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
        max_tokens: int, tool_choice: str = "auto",
        temperature: float | None = None,
    ) -> ToolCallResult: ...
```

`DeepSeekProvider._chat` 的改动集中在 payload 组装与 response 解析两处：

- 请求侧：`tools` 直接透传，`tool_choice` 仅支持 `"auto"` / `"none"` / 指定函数名
- 响应侧：`choice["message"]["tool_calls"]` 解析；`finish_reason == "tool_calls"` 时 `text` 为空是正常的，**不能走现有的 `LLM_EMPTY_RESPONSE` 分支**（`providers.py:613`）——这是个容易踩的坑，测试必须覆盖
- 错误侧：工具调用参数 JSON 解析失败要单列错误码 `LLM_TOOL_ARGS_INVALID`，可重试且带原始字符串

### 4.3 接口（HTTP 层）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/projects/{id}/agent-runs` | 创建 run，body 含 `intent`（模板名）+ `params`，返回 202 + `run_id` |
| GET | `/agent-runs/{run_id}` | 查询进度，返回 `status` / `current_step` / `steps` / `tokens_used` |
| POST | `/agent-runs/{run_id}/cancel` | 取消；复用 `ai_cancel` 的标记机制 |
| POST | `/agent-runs/{run_id}/apply` | **采纳 proposal**，此时才写库；需二次确认 |

沿用 `shots:plan` 的 202 + 轮询模式（`shots.py:265`），前端 `useAgentRun` 复用 `usePlanJob` 的实现结构（1.5s 轮询、终态停止）。

**不新增 SSE / WebSocket**。现有轮询已经够用，引入流式推送会牵动前端架构且对「后台任务」场景无实质收益。

---

## 5. 配置、权限与错误处理

### 5.1 配置项（追加到 `config.py`）

```python
# Agent 预算（全部必须有默认值，且默认值要保守）
agent_enabled: bool = False                        # 总开关，默认关闭
agent_max_steps: int = 6                           # 取证循环步数上限
agent_token_budget: int = 40_000                   # 单 run token 上限
agent_wall_clock_seconds: int = 300                # 与 ai_request_deadline 对齐
agent_max_tool_calls: int = 12                     # 防止单步内连环调工具
agent_allowed_tools: str = "read_source,search_sources,get_ledger_state,list_setting_items"
agent_tool_result_max_chars: int = 4000            # 单次工具结果截断，防上下文爆炸
```

`agent_enabled` 默认 `False` 是关键——改造期间生产路径完全不受影响，可以灰度打开。

`agent_allowed_tools` 用逗号分隔字符串而非 list，与现有 pydantic-settings 的 `extra="ignore"` 风格一致，避免 env 解析踩坑。

### 5.2 权限与安全

| 风险 | 措施 |
|---|---|
| 工具越权访问其他项目 | 每个工具执行的第一个动作是校验 `project_id` 与当前 run 一致；`read_source` 必须验 `node.project_id == run.project_id` |
| 模型构造非法 node_id | 白名单校验：只接受 `Path` 内节点 id（`compute_active_path` 的结果） |
| 工具结果污染（提示注入） | 检索到的故事正文可能含指令性文字。工具结果统一包在 `<<<TOOL_RESULT>>>` 分隔符内，system prompt 声明其中内容为数据而非指令；`sanitize.py` 已有清洗函数可复用 |
| 凭据泄漏 | 沿用现状：只从 `Settings.deepseek_api_key` 读，禁止进日志。`LLMCall` 不记录 prompt 原文（现在也没记），工具调用日志只记 `args_hash` |
| 无限循环烧钱 | §3.4 四重上限；另外 `agent_max_tool_calls` 限制单步内工具连调 |
| 未确认写入 | 所有写操作在 `/apply` 端点，且需前端二次确认；Agent 循环内无写工具 |

**PII**：本项目是小说创作，正文即虚构内容，不涉及真实个人信息。但若未来支持导入真实人物素材，检索结果进日志前需脱敏——当前不做，记录为已知边界。

### 5.3 错误处理矩阵

现有 `AppError(retryable=True/False)` 二分法在 Agent 场景不够用，需要三分类：

| 类别 | 例子 | 处理 |
|---|---|---|
| 可重试（瞬时） | `LLM_TIMEOUT`、`LLM_RATE_LIMITED`、`LLM_UPSTREAM_ERROR` | 退避重试，计入 `step` 预算 |
| 需修正（模型输出问题） | `LLM_TOOL_ARGS_INVALID`、`LLM_INVALID_JSON` | **回注错误给模型重试一次**，而不是直接失败。这是 Agent 相对工作流的核心优势 |
| 终止（不可恢复） | `LLM_AUTH_ERROR`、`PROJECT_NOT_FOUND`、`AGENT_BUDGET` | 立即终止，标 `failed` / `partial`，保留已完成步骤 |

`LLM_TOOL_ARGS_INVALID` 的处理要特别小心：不能简单重试同一请求（模型大概率再错），应把 schema 与实际参数一起回注。这与 `shot_plan.build_repair_prompt` 的思路一致（只回注出错字段）。

工具执行失败（非 LLM 失败）单独归类：`TOOL_NOT_FOUND`（模型调了不存在的工具）应回注可用工具清单并重试；`TOOL_EXEC_ERROR`（SQLite 异常等）终止。

---

## 6. 分阶段迁移

### 阶段 0：止血与澄清（0.5 天，无代码风险）

1. 修正设计文档 §12 的表述：把「统一走 Agent Runtime」「六层架构」改为实际实现状态，把 `ToolRegistry` / `AgentRuntime` 标注为未落地。**这一步不做，后面所有人都按错的地图施工。**
2. 给 `LLMCall` 加 `trace_id` / `step_index` / `tool_name` 三列（SQLite `ALTER TABLE ADD COLUMN`，可空，向后兼容）。
3. 把 `cost_estimate` 填上真实值。

**验收**：`select trace_id, count(*) from llm_calls group by 1` 能按任务聚合出调用次数。

### 阶段 1：可观测性先行（1–2 天，仍不改任何生成逻辑）

先让现有链路可观测，再谈 Agent。这一步的收益独立于 Agent 化：

1. `shot_plan_job` 与 `ledger_sync` 在创建时生成 `run_id`，贯穿所有子调用。
2. 新增 `GET /agent-runs/{id}`（此时只是 job 的统一视图，不含 Agent 语义）。
3. 前端复用现有轮询展示 steps。

**验收**：一次拆镜任务的完整调用链（批次数 × 修复轮次）能在一条查询里还原，P95 延迟与总 token 可见。

### 阶段 2：工具层（2–3 天，纯新增）

1. 实现 `services/agent/registry.py`，四个只读工具。
2. **先不接模型**：写一个同步端点 `POST /projects/{id}/tools:probe` 手工触发工具，验证权限校验、结果截断、项目隔离。
3. 补齐单元测试：越权访问、不存在的 node_id、超长结果截断。

**验收**：`read_source` / `search_sources` 可独立调用；跨项目访问返回 403；单测覆盖 ≥ 8 条。

### 阶段 3：竖切片（3–5 天，最高风险）

只做一个场景：**正文生成的按需取证**（`content.generate` 模板）。

1. `LLMProvider` 加 `chat_with_tools`；`FakeProvider` 支持脚本化工具响应（否则测试无法稳定）。
2. `services/agent/executor.py` 实现 §3.4 循环，上限全部生效。
3. `ContextPack` 增加 `on_demand` 模式：P2 不预注入，改为工具可检索。**旧路径必须保留**，用 `agent_enabled` 开关切换。
4. 接 `run_gate` 作为固定后段——门禁逻辑一行不改。

**验收**（必须有量化对比，否则这一步等于没做）：

| 指标 | 基线（现状） | 目标 |
|---|---|---|
| 单章 token 消耗 | 现有均值 | ≤ 基线 |
| 冲突检测 error 数 | 现有均值 | 不劣于基线 +10% |
| P95 端到端延迟 | 现有均值 | ≤ 基线 × 1.3 |
| 人工采纳率（10 章盲评） | 现有草稿 | 不低于基线 |

**如果 token 或采纳率任一项不达标，这个阶段就应该回滚，而不是继续往下做。** 这是本方案最关键的决策点。

### 阶段 4：扩展（按需，不建议默认进行）

只有当阶段 3 的量化指标显著优于基线时，才考虑：

1. 把拆镜的修复回环改成 Agent 取证（收益存疑：拆镜的上下文需求是「整批节点 + 设定卡」，不像正文那样需要按需检索）
2. 全书结构规划（需要新的 `OutlinePlan` 数据模型，工作量 ≥ 2 周）

**拆镜不建议 Agent 化。** 它的输入是确定的一批节点，输出是结构化字段，`build_plan_prompt` 已经把该说的都说清楚了。加 Agent 只会让它慢。

---

## 7. 潜在风险

按「概率 × 影响」排序。

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| **测试大面积失效** | 高 | 高 | 467 个用例中依赖确定性输出的部分会失败。缓解：新旧路径并存（`agent_enabled` 开关），旧测试继续跑旧路径；新路径单独建测试目录 |
| **成本失控** | 中 | 高 | 四重上限 + `agent_max_tool_calls`；上线前用固定 30 章回归测出单章成本区间 |
| **质量下降** | 中 | 高 | 阶段 3 的量化验收门；不达标即回滚，不允许「先上线再看看」 |
| **工具结果污染上下文** | 中 | 中 | 分隔符包裹 + system 声明；`agent_tool_result_max_chars` 截断 |
| **模型不调工具**（能力问题） | 中 | 中 | `tool_choice` 支持强制；模板里 `optional: True` 的 gather 步骤允许跳过，不阻塞主流程 |
| **SQLite 并发** | 低 | 中 | 现有 `BoundedSemaphore(2)` 已限制并发；Agent 循环内不新开事务 |
| **文档继续漂移** | 高 | 低 | 阶段 0 修文档；此后每个阶段的产出必须同步更新本文档的状态列 |

**最大的风险不是技术，是「改到一半」**：新旧两套路径并存期间，任何 bug 都要先判断走的是哪条路径。缓解办法是让开关显式出现在日志与 `AgentRun` 记录里，而不是靠猜。

---

## 8. 落地检查清单

改造完成前逐条核对：

1. `agent_enabled=False` 时，所有现有行为与测试结果完全不变
2. 每个 Agent 循环都能回答：max_steps 是多少？token 预算多少？墙钟上限多少？谁触发人工接管？
3. 所有工具执行的第一个语句是项目归属校验
4. `LLMCall` 能按 `trace_id` 聚合出完整调用链与总成本
5. 阶段 3 的量化对比表已产出，且指标达标
6. 设计文档已修正，不再声称存在 `AgentRuntime` / `ToolRegistry`
7. 回滚步骤写清楚：关开关 + 保留哪些数据 + 是否需要清 `AgentRun` 表

---

## 附录：与现有设计文档的差异

| 设计文档 §12 的表述 | 实际代码 | 本方案处理 |
|---|---|---|
| 「统一走 Agent Runtime」 | 无 Runtime，路由直连 service | 阶段 0 改为实际状态；若实施 Agent，新增 `agent/executor.py` |
| 「六层架构含 ToolRegistry」 | 无 ToolRegistry | 阶段 2 新建 `agent/registry.py` |
| 「工具 2 个：read_source / search_sources」 | 从未实现 | 阶段 2 实现，并补 2 个只读工具 |
| 「单 agent 串行」 | 无 agent | 阶段 3 落实，且保持串行 |
| 「三态 draft → proposal → canon」 | proposal/canon 已实现（`approved_at`、revision） | 复用，不重建 |
| 「P0–P3 上下文预算」 | 已实现（`context_pack.py`） | 阶段 3 增加 `on_demand` 模式 |