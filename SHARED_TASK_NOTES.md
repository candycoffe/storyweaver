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
- [x] 3 树/节点 API：tree / nodes / select / ending / delete + path service + pytest
- [x] 4 前端壳：router / AppShell / QueryClient / openapi 类型 / shadcn 基础
- [x] 5 项目列表页 + 设置页（RHF + Zod）
- [ ] 6 故事树页：React Flow + dagre + 详情面板 + mock 候选
- [ ] 7 收尾：占位页 + de-sloppify + 全量验证 + 文档进度

## W1 验收清单（滚动）

- [x] 构建通过（`pnpm build` / `pnpm lint`）
- [ ] 新建项目（端到端）
- [ ] 手动长 10 个节点
- [x] 路径切换（后端 API + 19 项测试；UI 待第 6 轮接线后做端到端复核）
- [ ] 刷新不丢数据
- [ ] 级联删除（API + DB 已测，待 UI 确认交互）
- [ ] mock 候选可见
- [ ] 标记结束
- [x] 保存状态（设置页显示未保存/保存中/已保存；AppShell 保留服务端同步徽标）
- [x] 类型生成（`pnpm gen:api` 从 FastAPI OpenAPI 生成 `src/api/schema.d.ts`）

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

### 第 3 轮 · 2026-11-24 · 树/节点 API

- 完成项：`GET /projects/{id}/tree`；`POST /projects/{id}/nodes`（根节点唯一、根自动进入当前路径、子节点默认候选、同级 `order_index` 自增）；`PATCH /nodes/{id}`（标题/摘要/核心/正文/写作模式/排序/画布位置）；`DELETE /nodes/{id}`（级联子分支）；`POST /nodes/{id}/select`（路径切换）；`POST /nodes/{id}/ending`（标记/取消结尾）
- 路径服务：新增 `app/path_service.py`，从根沿 `selected_child_id` 计算当前路径；选中任意节点时补齐「根 → 节点」整条祖先链，并让路径以该节点为末端；旧路径节点回到 `branch`，未选候选保持 `candidate`；删除后修复 `active_node_id` 与状态
- 测试：49 passed（新增 19 项：空树/未知项目/创建根/唯一根/子节点排序/创建校验/路径切换/深层祖先链/选中根/结尾开关/节点编辑/编辑校验/删除叶子/删除分支/删除活动子树/删除根/删除未知节点/节点计数）
- 门禁：`uv run pytest -q` 49 passed；`pnpm build` 通过；`pnpm lint` 通过；`git diff --check` 退出码 0（仅 CRLF 提示）
- 说明：设计说明 3.1 只写“父节点 `selected_child_id` 指向它”，未明确后继；按 5.6 示例（`active_node_id` 即路径末端）实现为“选中节点即路径末端”，旧后继保留为 `branch`，可再次选中恢复。`core` 在 2.2 写“必填”但第 4 节表结构为 nullable，本轮按表结构实现为可选，前端可在第 6 轮做必填校验
- 范围：候选生成、正文生成/润色、`GET /nodes/{id}/revisions` 属于 W2，本轮未实现
- 提交：`5e472cc`（本地 `w1/loop`，未 push）
- 阻塞：无

### 第 4 轮 · 2026-11-25 · 前端壳

- 完成项：React Router 7 路由表（`/`、`/projects/:id/{setup,tree,bible,shots,export}`，`/projects/:id` 重定向到 setup）；AppShell（返回项目列表、项目名、当前步骤、保存状态徽标、5 步导航）；QueryClientProvider + TanStack Query；`useProject` 与 `apiFetch`（统一 `ApiError`）；Tailwind v4 + shadcn 基础组件（button / input / textarea / label / card / badge）与 `@/` 别名；openapi-typescript 生成 `src/api/schema.d.ts`，`pnpm gen:api` 一键刷新；Vite `/api` 代理到 8000；删除 Vite demo 资源
- 测试/验证：`uv run pytest -q` 49 passed；`pnpm build` 通过；`pnpm lint` 无警告；`git diff --check` 退出码 0；开发服务器冒烟：`/api/v1/health` 与 `/` 均 200，`/src/main.tsx`、`App.tsx`、`router.tsx`、`app-shell.tsx`、`index.css` 由 Vite 编译返回 200
- 说明：`openapi-typescript@7.13.0` 的 peer 为 TypeScript ^5.x，TS 7.0.2 下其编译 API（`ts.factory`）不可用，故将前端 TypeScript 降到 5.9.3；符合“API 类型必须由 openapi-typescript 生成”的约束，未手写接口类型。浏览器 MCP 不在循环白名单，本轮未做浏览器级视觉验证；各步骤页暂为占位骨架，由第 5–7 轮接入
- 提交：`c3c9e99`（本地 `w1/loop`，未 push）
- 阻塞：无

### 第 5 轮 · 2026-11-25 · 项目列表页 + 设置页

- 完成项：项目列表页（加载骨架、空态、错误重试；卡片显示标题/灵感或主旨/节点数/镜头数/更新时间；新建项目弹窗；打开；删除二次确认并调用级联删除）；`src/api/projects.ts` 增加列表/新建/更新/删除 hooks 与缓存失效；项目设置页（RHF + Zod）：基本信息、文风卡（预设 chips/描述/样例字数）、画风卡（预设 chips/描述/参考图占位）、故事圣经六个可编辑字段；“保存并进入故事树”；未保存修改在站内路由与关闭页面时提示；原生 `<dialog>` 组件与文风/画风预设常量
- 测试/验证：`uv run pytest -q` 49 passed；`pnpm build` 通过；`pnpm lint` 无警告；`git diff --check` 退出码 0；Vite 开发服务器对本轮 6 个模块均返回 200；用临时 SQLite 启动真实后端，按前端载荷完成创建 → PATCH 风格卡/故事圣经（中文 JSON）→ 列表统计 → 删除（204），临时库已清理
- 说明：浏览器 MCP 工具未获授权，未做浏览器点击级验证；列表页与设置页的端到端点击验证留到第 6/7 轮。导入/导出 JSON、参考图上传、AI 生成风格卡/故事圣经属于后续周次，本轮未实现，也未新增设计范围
- 提交：`5d51140`（本地 `w1/loop`，未 push）
- 阻塞：无