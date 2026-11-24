# W1 Loop Progress

> 循环：`sequential` + `safe`
> 分支：`w1/loop`
> 运行手册：`.claude/plans/w1-sequential-loop.md`

## 已确认决策

- D1：假数据走后端 mock provider（`LLM_PROVIDER=mock`），W1 不装 MSW
- D2：React Flow 固定 `@xyflow/react@12.12.1`
- D3：W1 只支持手动根节点；W2 用「开端」占位根承载 3 个开篇候选，不改唯一根约束
- 停止条件：7 轮 / 3 小时 / 连续 2 轮无进展即停；预算不设上限（用户已解除）
- 提交：仅在 `w1/loop` 本地提交，不 push

## Preflight

- [x] 前端 Vite + React + TS 骨架（`pnpm build` / `pnpm lint` 通过）
- [x] 后端 FastAPI + `/api/v1/health`（`uv run pytest` 2 passed）
- [x] git 仓库 + `main` 分支 + 首次提交
- [x] 运行手册 READY
- [x] 创建 `w1/loop` 分支（当前分支）
- [x] `claude -p` 冒烟测试通过（返回 OK；当前模型不支持 `--max-budget-usd`，预算改为人工软上限）

## 轮次

- [x] 1 数据层：7 张表 + `create_all` + SQLite PRAGMA + seed + pytest（设计说明第 4 节实际为 7 张表；runbook 的“8 张表”为计数笔误）
- [x] 2 项目 API：CRUD + 列表统计 + pytest
- [ ] 3 树/节点 API：tree / nodes / select / ending / delete + path service + pytest
- [ ] 4 前端壳：router / AppShell / QueryClient / openapi 类型 / shadcn 基础
- [ ] 5 项目列表页 + 设置页（RHF + Zod）
- [ ] 6 故事树页：React Flow + dagre + 详情面板 + mock 候选
- [ ] 7 收尾：占位页 + de-sloppify + 全量验证 + 文档进度

## W1 验收清单（滚动）

- [x] 构建通过（`pnpm build` / `pnpm lint`）
- [ ] 新建项目（端到端）
- [ ] 手动长 10 个节点
- [ ] 路径切换
- [ ] 刷新不丢数据
- [ ] 级联删除（API + DB 已测，待 UI 确认交互）
- [ ] mock 候选可见
- [ ] 标记结束
- [ ] 保存状态
- [ ] 类型生成

## 每轮记录

### 第 1 轮 · 2026-11-24 · 数据层

- 完成项：7 张表模型（projects / nodes / node_revisions / setting_items / shots / llm_calls / app_config）、SQLite `PRAGMA foreign_keys = ON`、启动时 `create_all`、seed 默认配置（`llm_provider=mock`）、FastAPI lifespan 接线
- 测试：19 passed（表结构、单根唯一索引、CHECK 约束、列默认值、项目/节点级联删除、`SET NULL`、seed 幂等、UUID v4、ISO 8601 UTC 时间）
- 门禁：`uv run pytest -q` 19 passed；`pnpm build` 通过；`pnpm lint` 通过；`git diff --check` 无报错
- 说明：设计说明第 4 节实际列出 7 张表，runbook/CLAUDE.md 的“8 张表”按计数笔误处理，未新增设计范围
- 提交：`ce68ea2`（本地 `w1/loop`，未 push）
- 阻塞：无

### 第 2 轮 · 2026-11-24 · 项目 API

- 完成项：`GET/POST /api/v1/projects`、`GET/PATCH/DELETE /api/v1/projects/{id}`；列表返回 `node_count` / `shot_count`；文风/画风/故事圣经 JSON 列以对象出入库（空值可清空）；统一错误结构（`AppError`、422 校验、404 路由）
- 测试：30 passed（新增 11 项：创建/详情/列表统计/部分更新/清空字段/参数校验/404/级联删除）
- 门禁：`uv run pytest -q` 30 passed；`pnpm build` 通过；`pnpm lint` 通过；`git diff --check` 无空白错误（仅 CRLF 提示）
- 说明：`story-bible:generate`、`style-cards:generate` 等生成类接口按计划留到 W2；未新增设计范围
- 提交：`632070f`（本地 `w1/loop`，未 push）
- 阻塞：无