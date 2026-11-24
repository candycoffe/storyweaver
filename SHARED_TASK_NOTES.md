# W1 Loop Progress

> 循环：`sequential` + `safe`
> 分支：`w1/loop`
> 运行手册：`.claude/plans/w1-sequential-loop.md`

## 已确认决策

- D1：假数据走后端 mock provider（`LLM_PROVIDER=mock`），W1 不装 MSW
- D2：React Flow 固定 `@xyflow/react@12.12.1`
- D3：W1 只支持手动根节点；W2 用「开端」占位根承载 3 个开篇候选，不改唯一根约束
- 停止条件：7 轮 / $12 软上限（人工核对供应商用量）/ 3 小时 / 连续 2 轮无进展即停
- 提交：仅在 `w1/loop` 本地提交，不 push

## Preflight

- [x] 前端 Vite + React + TS 骨架（`pnpm build` / `pnpm lint` 通过）
- [x] 后端 FastAPI + `/api/v1/health`（`uv run pytest` 2 passed）
- [x] git 仓库 + `main` 分支 + 首次提交
- [x] 运行手册 READY
- [x] 创建 `w1/loop` 分支（当前分支）
- [x] `claude -p` 冒烟测试通过（返回 OK；当前模型不支持 `--max-budget-usd`，预算改为人工软上限）

## 轮次

- [ ] 1 数据层：8 张表 + `create_all` + SQLite PRAGMA + seed + pytest
- [ ] 2 项目 API：CRUD + 列表统计 + pytest
- [ ] 3 树/节点 API：tree / nodes / select / ending / delete + path service + pytest
- [ ] 4 前端壳：router / AppShell / QueryClient / openapi 类型 / shadcn 基础
- [ ] 5 项目列表页 + 设置页（RHF + Zod）
- [ ] 6 故事树页：React Flow + dagre + 详情面板 + mock 候选
- [ ] 7 收尾：占位页 + de-sloppify + 全量验证 + 文档进度

## 每轮记录

（每轮结束后追加：日期 / 完成项 / 门禁结果 / 提交 SHA / 阻塞）