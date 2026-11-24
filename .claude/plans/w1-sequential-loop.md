# W1 Sequential Loop Runbook

> 状态：**COMPLETED — W1 验收通过（2026-11-25）**
> 生成日期：2026-11-24（preflight 完成）
> 模式：`sequential` + `safe`
> 分支：`w1/loop`（由 `main` 创建）
> 依据：`故事编织机_V1设计说明.md` 第 8 节、`CLAUDE.md`

---

## 1. 预检结果

| 安全检查 | 结果 | 证据 / 说明 |
|---|---|---|
| 仓库状态 | ✅ git 仓库 | `git init -b main`，首次提交完成 |
| 分支策略 | ✅ `main` + `w1/loop` | 循环只在 `w1/loop` 提交，不 push |
| 测试通过 | ✅ 2 passed | 后端 `uv run pytest -q`：2 passed；前端 `pnpm build`、`pnpm lint` 通过 |
| ECC hooks | ✅ 未被禁用 | `ECC_HOOK_PROFILE` 未设置 → 默认 `standard`；循环 shell 内设 `strict` |
| 停止条件 | ✅ 已确认 | 见第 6 节 |
| W1 决策 | ✅ 已确认 | D1 后端 mock provider；D2 React Flow 12.12.1；D3 W1 仅手动根节点 |
| 循环计划目录 | ✅ 已创建 | `.claude/plans/` |

**结论**：3 项安全检查全部通过；循环已执行 7 轮，W1 验收清单全部通过；2026-11-25 补充浏览器级验收通过（Edge + Playwright，console/网络错误 0）。

---

## 2. 模式选择

选择 **sequential（默认）+ safe**：

| 候选 | 是否适用 | 原因 |
|---|---|---|
| sequential | ✅ 选用 | W1 是单线竖切，7 个步骤有明确前后依赖；无并行收益 |
| continuous-pr | ❌ | 无 git 仓库、无 GitHub 远端/CI，`gh` 未安装 |
| rfc-dag | ❌ | 只有一份设计说明，拆 DAG 属于过度设计 |
| infinite | ❌ | 这是确定性实现任务，不是批量生成变体 |

**模型层级策略**（如 CLI 支持多模型路由）：

- 计划 / 评审：opus
- 实现：sonnet
- 机械校验、文档更新：haiku
- 若当前 CLI 走单一模型（本会话为 `deepseek-v4.1-flash-1017`），沿用会话模型，不强行切换。

---

## 3. 分支与提交策略（待确认）

提议：

```bash
git init -b main
git add .
git commit -m "chore: bootstrap W1 skeleton"
git switch -c w1/loop
```

- 循环只在 `w1/loop` 分支提交，每轮一个 conventional commit。
- `main` 只在 W1 验收全部通过后合并。
- **未得到用户明确同意，不执行 `git init`、不提交。**

---

## 4. 迭代计划（预检通过后）

**第 0 步：Preflight（人工/会话完成，不计入循环轮次）**

- [x] 用户确认 D1–D3（后端 mock / React Flow 12.12.1 / W1 仅手动根）
- [x] `git init -b main` + 首次提交
- [x] 后端脚手架 + `/api/v1/health` + `pytest` 2 passed
- [x] `pnpm build`、`pnpm lint` 通过
- [x] 写好 `SHARED_TASK_NOTES.md`

**第 1–7 轮（每轮独立 `claude -p`，fresh context）**

1. 数据层：7 张表模型 + `create_all` + SQLite PRAGMA + seed；pytest
2. 项目 API：CRUD + 列表统计；pytest
3. 树/节点 API：tree/nodes/select/ending/delete + path service；pytest
4. 前端壳：router / AppShell / QueryClient / openapi 类型 / shadcn 基础
5. 项目列表页 + 设置页（RHF + Zod）
6. 故事树页：React Flow + dagre + 详情面板 + mock 候选
7. 收尾：占位页 + de-sloppify + 全量验证 + 文档进度

每轮固定顺序：

```text
实现 → de-sloppify → 质量门禁 → 本地提交 → 更新 SHARED_TASK_NOTES.md
```

---

## 5. 质量门禁（每轮必须全绿）

```bash
cd "d:/故事编织机/backend" && uv run pytest -q
cd "d:/故事编织机/frontend" && pnpm build
cd "d:/故事编织机/frontend" && pnpm lint
cd "d:/故事编织机" && git diff --check
```

附加条件：

- W1 验收清单至少新增一项从 ❌ 变为 ✅（否则视为无进展）
- 不新增未经确认的设计范围
- 不删除或跳过失败测试

失败处理：修复后重跑；同一失败连续 2 轮 → 停止并报告。

---

## 6. 停止条件（任一触发即停）

1. **成功**：W1 验收 10 项全部通过（新建项目、10 节点、路径切换、刷新不丢、级联删除、mock 候选可见、标记结束、保存状态、类型生成、构建通过）
2. **轮次上限**：7 轮
3. **时间上限**：3 小时
4. **无进展**：连续 2 轮没有新增通过项
5. **阻塞**：出现未决设计冲突、权限拒绝或网络阻塞

**预算**：不设上限（用户已解除）。成本只由 7 轮 / 3 小时间接约束；随时可 `Ctrl-C` 手动停止。

---

## 7. 启动命令（仅在预检全部通过后执行）

在项目根目录、新终端中运行；使用 Git Bash。已提供启动脚本：

```bash
bash .claude/plans/start-w1-loop.sh
```

下面是脚本的展开逻辑（便于审阅/修改）：

```bash
cd "d:/故事编织机"
export ECC_HOOK_PROFILE=strict
mkdir -p .claude/plans
LOG=".claude/plans/w1-loop.log"
: > "$LOG"
START=$(date +%s)
MAX_SECONDS=10800

for i in 1 2 3 4 5 6 7; do
  NOW=$(date +%s)
  if [ $((NOW - START)) -ge $MAX_SECONDS ]; then
    echo "LOOP_STOP 时间上限 3 小时" | tee -a "$LOG"; break
  fi
  echo "===== W1 LOOP ROUND $i =====" | tee -a "$LOG"
  OUT=$(timeout 2700 claude -p \
    --permission-mode acceptEdits \
    --allowedTools Read Write Edit Bash Glob Grep \
    --output-format text \
    "读取 .claude/plans/w1-sequential-loop.md、SHARED_TASK_NOTES.md 和故事编织机_V1设计说明.md。只执行 SHARED_TASK_NOTES.md 中下一个未完成轮次。完成后运行第 5 节全部质量门禁；全绿才允许在 w1/loop 分支提交，并更新 SHARED_TASK_NOTES.md。若触发第 6 节任一停止条件，只输出一行 LOOP_STOP 和原因，不要继续。不要扩大到 W1 之外。") || { echo "claude -p 失败或单轮超时，停止" | tee -a "$LOG"; break; }
  printf '%s\n' "$OUT" | tee -a "$LOG"
  printf '%s\n' "$OUT" | grep -q "LOOP_STOP" && break
done
```

注意：

- 当前自定义模型 `deepseek-v4.1-flash-1017` 会输出 `[claude-code:unrecognized_model]` 警告，但实测**不影响** `claude -p` 执行；该警告在 stderr，不进入 `$OUT`。
- `--max-budget-usd` 已移除：该参数对当前自定义模型会直接报 `Exceeded USD budget`。按用户要求**不设预算上限**，成本只受轮次与时间约束。
- 每轮 `timeout 2700`（45 分钟），外层总计 3 小时；`timeout` 在 Git Bash 中已确认可用。
- `--permission-mode acceptEdits` 自动接受编辑；Bash 通过 `--allowedTools` 放行。若仍出现权限提示，说明当前 CLI 不接受该组合，需要人工在终端确认。
- 循环不会 push、不会合并 `main`、不会安装新依赖、不会改设计说明的既定范围。

---

## 8. 监控命令

```bash
# ECC 内置循环状态（当前会话）
/ecc:loop-status

# 跨终端查看本地循环/卡死信号
npx --package ecc-universal ecc loop-status --json

# 查看每轮输出
tail -f "d:/故事编织机/.claude/plans/w1-loop.log"

# 查看提交与门禁结果
git -C "d:/故事编织机" log --oneline --decorate -10
```

---

## 9. 恢复流程

1. 冻结循环（Ctrl-C 或终止终端进程）。
2. 查看 `.claude/plans/w1-loop.log` 与 `SHARED_TASK_NOTES.md` 的最后一项。
3. 只对失败单元重跑门禁，不重跑整个循环。
4. 同一根因连续失败 2 次 → 缩小范围、改验收标准，或回到会话内人工修复。
5. 需要回滚提交时先征得确认（`git reset --hard` 属于破坏性操作，不自动执行）。

---

## 10. 启动前必须由用户确认

- [x] 采用 `sequential` + `safe`
- [x] 允许 `git init` 并在 `w1/loop` 每轮本地提交（不 push）
- [x] D1：后端 mock provider（`LLM_PROVIDER=mock`），W1 不装 MSW
- [x] D2：React Flow 固定 `12.12.1`
- [x] D3：W1 仅手动根节点，W2 用「开端」占位根承载 3 个开篇候选（不改唯一根约束）
- [x] 接受停止条件：7 轮 / 3 小时 / 连续 2 轮无进展即停；预算不设上限