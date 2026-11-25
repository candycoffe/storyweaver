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
- [x] `claude -p` 冒烟测试通过（返回 OK；当前模型不支持 `--max-budget-usd`，预算不设上限）

## 轮次

- [x] 1 数据层：7 张表 + `create_all` + SQLite PRAGMA + seed + pytest（设计说明第 4 节实际为 7 张表；runbook 的“8 张表”为计数笔误）
- [x] 2 项目 API：CRUD + 列表统计 + pytest
- [x] 3 树/节点 API：tree / nodes / select / ending / delete + path service + pytest
- [x] 4 前端壳：router / AppShell / QueryClient / openapi 类型 / shadcn 基础
- [x] 5 项目列表页 + 设置页（RHF + Zod）
- [x] 6 故事树页：React Flow + dagre + 详情面板 + mock 候选
- [x] 7 收尾：占位页 + de-sloppify + 全量验证 + 文档进度

## W1 验收清单（滚动）

- [x] 构建通过（`pnpm build` / `pnpm lint`）
- [x] 新建项目（端到端；真实 API 冒烟，载荷与新建弹窗一致）
- [x] 手动长 10 个节点（真实 API 冒烟：根 + 9 子节点逐级选中，路径长度 10）
- [x] 路径切换（后端 API + 19 项测试；第 7 轮真实 API 复核旧分支往返）
- [x] 刷新不丢数据（新客户端重新 GET，节点/路径/编辑/结束标记均在）
- [x] 级联删除（树页二次确认 → DELETE；API/DB 测试 + 真实后端冒烟）
- [x] mock 候选可见（浏览器点击级验证：3 候选渲染、选中、详情跟随、结束标记）
- [x] 标记结束（顶栏/详情面板按钮 + API 测试）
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

### 第 6 轮 · 2026-11-25 · 故事树页

- 完成项（后端，D1 mock provider）：`POST /api/v1/nodes/{id}/candidates:generate`，一次 3–5 个候选并直接落库为 `candidate` 子节点（可编辑、可选中、未选保留）；新增 `app/mock_llm.py` 固定模板轮换，按同级已有标题偏移实现「换一批」不重复；`instruction` 接收但 mock 不参与内容
- 完成项（前端）：安装 `@xyflow/react@12.12.1` + `@dagrejs/dagre@3.1.3`（第 6 轮计划明确要求，其余依赖未动）；树页 = React Flow + dagre 自上而下自动布局、当前路径高亮/未选分支灰显、minimap/缩放控件、节点数与 >500 节点提示；右侧节点详情（标题/事件/核心必填校验、正文、写作模式 ai/human/polish、保存、选中、从此分支、标记/取消结束、删除）；底部候选区（候选卡片、编辑、选中、换一批、自己写一个）；生成分支弹窗（3/4/5 + 指令）；空树引导手动根节点；删除二次确认；`src/api/tree.ts` 统一树查询与 6 个 mutation，成功后失效树/项目/列表缓存
- 测试：58 passed（新增 9 项候选 API：落库字段/换一批不重复/order_index 续排/3–5 校验/404/选中入路径/候选可编辑/旧分支生成不改当前路径）
- 门禁：`uv run pytest -q` 58 passed；`pnpm build` 通过（仅 React Flow 体积警告，783 kB）；`pnpm lint` 无警告；`git diff --check` 退出码 0（仅 CRLF 提示）
- 真实后端冒烟（临时 SQLite，已删除）：建项目 → 根 + 9 个子节点逐个创建并选中（10 节点，path 长度 10）→ 生成 3 候选 → 中间节点再生成 3 个未选分支（共 17 节点）→ 标记结束 → 重新 GET 数据仍在 → 删除根节点级联清空（204，node_count 0）→ 删除项目；Vite 开发服务器对本轮 8 个新模块均返回 200
- 说明：浏览器 MCP 仍不在循环白名单，未做点击级视觉验证，UI 证据为类型检查 + 构建 + Vite 编译 + 真实 API 冒烟；真实模型候选、`llm_calls` 日志、正文生成/润色仍属 W2；分支折叠/节点搜索未做（W1 只需 minimap + 节点数）；画布按 dagre 自动布局、暂不允许拖拽，`position_x/y` 保留给后续
- 提交：`9b27272`（本地 `w1/loop`，未 push）
- 阻塞：无

### 第 7 轮 · 2026-11-25 · 收尾

- 完成项（占位页）：设定集 / 分镜 / 导出三页升级为带步骤徽标、里程碑（W3）与计划内容的占位页，并加入「上一步 / 下一步」导航，5 步流程不再有死路
- 完成项（de-sloppify）：`readableError` 从 5 处私有副本收敛到 `src/lib/errors.ts`；删除 `tree-page` 的冗余 `targetNode` 别名；UI 文案去掉 `mock provider` 等实现术语；更新 `Dialog` 与 `routers/tree.py` 的过期注释
- 测试/验证：`uv run pytest -q` 58 passed；`pnpm build` 通过（仅 React Flow 体积警告 786 kB）；`pnpm lint` 无警告；`git diff --check` 退出码 0（仅 CRLF 提示）
- 真实 API E2E（临时 SQLite，已删除）：新建项目 → 保存文风/画风/故事圣经（中文 JSON，未知字段保留）→ 根 + 9 子节点逐个选中（10 节点，路径长度 10）→ 编辑正文/写作模式 → 旧分支选中往返（路径 6 ↔ 10，旧路径转 `branch`）→ 生成 4 候选 + 换一批 4 个不重复 → 候选编辑后选中（路径 11）→ 标记结束 → 新客户端重新 GET 全部保留 → 删除选中候选后活动节点复位到路径末端 → 删除根级联清空 → 删除项目 404；Vite 对本轮 12 个模块与 5 个路由均返回 200
- 说明：浏览器 MCP 未获授权，未做点击级视觉验证；UI 证据为类型检查、构建、lint、Vite 编译与真实 API 冒烟。W1 验收清单 10 项全部通过
- 提交：`fba5457`（本地 `w1/loop`，未 push）
- 阻塞：无

---

## 浏览器级验收 · 2026-11-25

- 工具：Playwright 1.65.1 + 本机 Edge（无头），1440×1000；脚本与截图在临时目录，未进项目依赖。
- 流程：项目列表 → 新建项目 → 设置页填写并保存 → 根节点 + 9 子节点（逐个选中，路径 10）→ 生成 3 候选 → 选中首个（节点总数 13 / 路径 11）→ 标记结束 → 刷新（13/11 保持）→ 点旧分支 04 切换路径（路径 4）→ 删除 04 分支（级联后 3 节点 / 路径 3）→ 设定集 / 分镜 / 导出占位页。
- 断言：console 错误 0；失败请求 0；各阶段 API 状态与 UI 节点数一致。
- 验收中发现并修复：
  - 树画布 `minZoom` 0.2 → 0.55，10 节点时文字可读。
  - 候选「选中」后右侧详情未跟随 → `handleSelectNode` 成功后写入 `selectedNodeId`。
- 剩余体验项：10+ 节点初始取景需平移；minimap 截图偏空。
- 截图：临时目录 `C:/Users/22284/AppData/Local/Temp/storyweaver-e2e/screenshots/`（不随仓库提交）。

## 面板增强 · 2026-11-25

- 树画布与节点详情之间新增拖拽分隔条：宽度 280–720px，`localStorage` 持久化。
- 详情面板可隐藏/显示；隐藏后画布占满整行；节点、候选、新建节点聚焦时自动展开。
- 键盘 ←/→ 调 16px（Shift 48px），Home 复位，End 最大，双击分隔条复位。
- Playwright + Edge 验证：360 → 480 → 隐藏（画布 1366）→ 恢复 480 → 键盘 496 → 复位 360；console/网络错误 0。

## W2 进度 · 2026-11-25

- provider 层：`fake` + DeepSeek OpenAI 兼容 `/chat/completions`，`LLMService` 统一重试、JSON 解析与 `llm_calls` 日志；`/api/v1/config` 暴露非敏感配置。
- 生成接口：`story-bible:generate`、`style-cards:generate`（预览，不自动保存）。
- 候选：切换到 provider；新增 `nodes.source` / `generation_batch`，SQLite `init_db` 自动补列；「换一批」先成功生成新批次，再删除未选中、无子分支的 AI 候选；人工/已选/有子分支候选保留。
- 验证：后端 79 passed；真实 HTTP 冒烟（fake）：故事圣经 6 字段、风格卡 writing/visual、首批 3 候选 batch 1、换一批 replaced 3、选中后 replaced 2、节点数 5 / 路径 2。
- 后续已完成：前端 AI 按钮、正文三模式 + revisions API、浏览器 E2E（见下节）。

## W2 真实模型冒烟 · 2026-11-25

- 官方 DeepSeek Key 写入本机 `backend/.env`（gitignore），`/models` 返回 `deepseek-flash`、`deepseek-v4-pro`；`deepseek-v4.1-flash-1017` 不是有效 ID，已改为 `deepseek-flash`。
- JSON mode（`response_format=json_object`）+ `finish_reason=length` 截断保护 + 输出上限 3000。
- 真实冒烟：故事圣经 6 字段（250/647 tokens）；风格卡 writing/visual（276/1237 tokens）；3 个候选（真实标题、source=ai、batch=1）。
- 真实换一批：首批 3 个 → 选中首个 → 再生成 3 个；`replaced=2`，已选候选仍 `selected`，节点数 5 / 路径 2。
- 测试隔离：`tests/conftest.py` 在导入 app 前强制 fake provider，避免测试误打真实 API；80 passed。

## W2 前端 AI 验收 · 2026-11-25

- 设置页：故事圣经/文风卡「生成 → 预览 → 应用到表单 → 保存」已接通；生成结果不直接覆盖，需确认。
- 节点详情：`ai` 模式显示「AI 起草/重新起草」，`polish` 模式显示「AI 润色」，`human` 模式不调用模型；AI 结果自动保存并写回正文。
- 写作模式随正文保存：切换「AI 润色」后调用，节点 mode 持久化，不会被重置回 `ai`。
- 正文版本：`PATCH` / AI 生成/润色前快照旧正文，`GET /nodes/{id}/revisions` 返回最近 10 条（暂无 UI）。
- 浏览器 E2E（Edge + Playwright，真实模型）：故事圣经 logline 89 字、文风卡描述 401 字、AI 起草 752 字、AI 润色 736 字且内容变化，mode 为「AI 润色」；console/网络错误 0。
- 后端 87 passed；W2 验收完成。下一步 W3：设定集、分镜、导出。

## W3 完成 · 2026-11-25

- 设定集：CRUD + AI 生成 + 参考图上传；设定页左列表/右编辑卡；真实生成林默卡通过（description 133 字、三视图 front/side/back、14 个一致性标签）。
- 分镜：从当前路径生成、编辑、HTML5 拖拽排序、拆分/合并、旁白改写、单镜提示词；分镜页表格 + 详情。
- 导出：检查、Markdown 预览、md/json/zip；只导出当前路径；ZIP 含 md/json/参考图。
- 真实 W3 冒烟：10 节点路径 + 2 人物 + 2 场景 → 16 镜头（1054/4133 tokens）；导出预览含项目标题；console/网络错误 0。
- 后端 102 passed；W3 验收完成。下一步 W4：3 个真实故事、rubric 盲评、README/演示。

## 本地单端口 · 2026-11-25

- `start-local.bat` / `start-local.sh`：构建 `frontend/dist` 后启动 uvicorn，FastAPI 托管 SPA。
- 访问 `http://127.0.0.1:8000`；`/api/v1/*`、`/uploads/*` 不被 SPA fallback 抢占。
- 浏览器验证：首页/SPA 路由 200、API 200、未知 API 404、静态资源 200、console 错误 0。
- 暂不做账号/游客/服务器部署；等国内 ECS + 域名/ICP 方案确定后再做多用户。

## 树页布局调整 · 2026-11-25

- 删除右下空白 Minimap（`react-flow__minimap` 为 0）；保留 React Flow attribution。
- 候选分支区移入右侧栏，位于节点详情下方；候选卡最多 2 列、内部滚动。
- 画布在侧栏展开时随其高度拉伸（实测 934px），隐藏侧栏时恢复 520px。
- 侧栏按钮改为“隐藏侧栏/显示侧栏”；浏览器验证 console 错误 0。

## 树页交互调整 · 2026-11-25

- 画布可隐藏/显示；画布隐藏时侧栏占满整行，显示时侧栏可拖到 75%。
- 候选区仍在侧栏详情下方；候选卡最多 2 列。
- 选中一个 AI 候选后，后端删除同父级未选、无子分支的其他 AI 候选；人工候选与有子分支的 AI 候选保留。
- 验证：侧栏比例 0.750；画布隐藏后 `.react-flow` 数量 0；选中后节点数 2、剩余候选 0；隐藏侧栏后画布恢复；console 错误 0。

## 树页侧栏合并 · 2026-11-25

- 节点详情与候选分支合并为同一张卡片，共用同一个 `overflow-y-auto` 滚动区；详情标题吸顶，候选区去掉独立滚动条。
- 侧栏高度 `calc(100vh - 11rem)`（最小 420px，xl 最小 520px），画布随之等高拉伸。
- 验证：候选区位于 `#node-inspector` 内；侧栏内可滚动元素 1 个（scrollHeight 1102 / clientHeight 722）；滚轮后 scrollTop 0 → 380，候选区仍可见；console 错误 0。

## 正文页 · 2026-11-25

- 新增第 3 步 `/projects/:id/manuscript`，原设定集/分镜/导出顺延为 4/5/6；`PROJECT_STEPS` 与 AppShell 步骤显示改为动态总数。
- 页面：左目录（序号/标题/字数，标题自带序号不重复；吸顶定位、滚动高亮）+ 右全篇阅读；目录项与章标题均可触发 AI 预览。
- 编辑：默认阅读态，单章「编辑」→「保存本章」；切章、打开 AI、站内跳转弹未保存三选一（保存并继续/放弃/取消）；浏览器关闭用 `beforeunload`。
- AI：`content:generate` / `content:polish` 新增 `preview`；预览只返回文本并记 `llm_calls`，不写节点/revision；可选重写要求、新旧并排对比，替换后进入草稿、仍需手动保存；`human` 模式禁用，`polish` 走润色。
- 后端：`backend/app/schemas.py` 加 `preview`，`tree.py` 两个正文接口在 preview 时提前返回；新增 2 条 preview 测试，**104 passed**。
- 浏览器验收（Playwright + Edge，1440×1000，临时项目已删）：6 步导航、目录 3 章、目录定位高亮、单章保存与字数更新、未保存拦截取消/放弃、human 章 AI 禁用、缺正文占位、AI 预览 `preview:true` + 替换保存、刷新持久化、站内路由拦截；console 错误 0、失败 API 0。
- 截图：`24-manuscript-page.png`、`25-manuscript-ai-preview.png`、`26-manuscript-unsaved.png`（临时目录）。

## 文本框自动增高 · 2026-11-25

- 共享 `frontend/src/components/ui/textarea.tsx` 默认 `autoResize`：按 `scrollHeight + 边框` 回写高度，`rows`/`min-h` 作为最小高度；页面内去掉内部滚动条和拖拽手柄。
- 修复 RHF ref 覆盖：`register()` 传入的 `ref` 现在与内部测高 ref 合并；此前设置页所有 RHF 文本框只隐藏了滚动条、没有增高，正文/样例被裁字。
- 每次父组件重渲染、`onInput`、窗口 resize 都重新测量；挂载后补一帧测量，覆盖 RHF 默认值与 `reset` / AI 回填不触发 input 的情况。
- 弹窗策略：多行框 `maxHeight="40vh"`，超过后自身滚动；`Dialog` 整体 `max-h-[90vh] overflow-y-auto`，按钮不会被顶出屏幕。单行 `<Input>` 固定高度。
- 全页审计（Playwright + Edge，长文测试项目已删）：
  - setup 10 个、tree 3 个、bible 6 个、shots 5 个、manuscript 1 个多行框均 `scrollHeight == clientHeight`，无裁字、无内部滚动条；
  - 弹窗文本框粘 3000 字：高度 398px（40vh=400）、`scrollHeight` 1576、`overflow-y: auto`；
  - console 错误 0。
- 截图：`27-setup-textareas-fixed.png`、`28-textarea-audit.png`（临时目录）。

## 预设与风格卡 AI · 2026-11-25

- 文风预设新增：第一人称 / 多视角 / 书信体 / 意识流 / 冷硬派 / 抒情；原有 6 个保留。主行显示前 6 个，其余进「更多」。
- 新组件 `components/setup/preset-chips.tsx`：主行 6 个内置 + 已选隐藏/自定义回显 + 右对齐「更多」浮层；浮层内含隐藏内置、自定义列表（可删除）、内联输入新增（Enter 添加，最多 20 字）。Escape/点击遮罩关闭。
- 自定义预设持久化到 `writing_style.custom_presets` / `visual_style.custom_presets`；取消勾选仍保留，可再次勾选或删除；保存后刷新仍在。
- 后端 `StyleCardsGenerateRequest` 新增 `writing` / `visual`（`StyleCardContext`：presets、custom_presets、description、sample）；`build_style_cards_prompt` 优先使用当前未保存表单，提示词要求保留用户预设、最多追加 2 个、描述/样例参考用户输入。
- 前端生成请求带当前表单；应用结果用 `mergePresetState` 取并集，AI 新词自动进自定义库，描述/样例替换。
- 测试：后端 106 passed（新增上下文 prompt 与 API 载荷测试）；Playwright + Edge 覆盖隐藏预设、更多浮层、自定义新增/取消/删除、AI 载荷、预设合并、保存与刷新持久化；console/失败 API 0。
- 截图：`29-presets-more.png`、`30-presets-applied.png`（临时目录）。

## AI 写作设置 · 2026-11-25

- 项目页顶部新增「AI 写作设置」入口；预设、说明、边界、参考文字、参考节点/设定卡均可选，留空项不参与。
- 支持项目默认保存与「仅本次使用」；临时值存在内存，刷新后消失。
- `projects` 新增 `generation_settings_json`；所有生成请求可选携带 `settings`，未携带时使用项目默认。
- 后端 109 passed；Playwright 覆盖保存、刷新、临时覆盖、清除后回退与生成请求载荷；console/失败 API 0。
- 生成文风卡/画风卡新增生成前弹窗：预设 chips、规则、限制、参考均可空；预填项目默认值，本次修改随 `style-cards:generate` 的 `settings` 发出，不写回项目。
- 截图：`31-generation-settings.png`、`32-generation-settings-dialog.png`、`33-style-card-dialog.png`（临时目录）。

## 风格卡纯化 · 2026-11-25

- 文风卡改为分区字段：`narrative_voice` / `syntax` / `diction` / `dialogue` / `paragraph` / `prohibitions` + `sample`；画风卡：`medium` / `lighting` / `palette` / `composition` / `texture` / `visual_prohibitions`。
- `style-cards:generate` 提示词改为只提炼风格特征：可读故事圣经，但禁止复制人物、剧情、怪物规则、世界观、主题、生成约束。
- 保存时删除旧 `description` / `card`；保存前界面折叠展示旧描述以便复制到故事圣经/AI 设置。预设、自定义预设、样例保留。
- Fake provider 与测试更新；后端 109 passed。Playwright 覆盖旧版警告、AI 生成应用分区字段、保存删除旧字段与刷新持久化；console/失败 API 0。
- 截图：`34-style-card-pure.png`（临时目录）。
- 故事圣经生成也接入同款生成前窗口：`GenerationBriefDialog` 共用；预设预填当前文风预设/项目设置，规则、限制、参考本次生效，`story-bible:generate` 请求携带 `settings`。
- 验证：`bible-dialog-check.cjs` 覆盖预填、本次三个字段、预设、请求载荷与预览；console/失败 API 0。截图 `35-bible-generate-dialog.png`。