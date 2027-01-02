# 故事编织机 · 会话交接（2026-12-09）

> 新会话先读本文件，再读 `CLAUDE.md` 和 `故事编织机_V1设计说明.md` 第 12 章。
> 设计细节以设计说明为准；本文件只记录“现在在哪、还剩什么、下一步做什么”。

## 2027-01-02 v3.1.14 推送 GitHub 与部署

- **GitHub**：推送分支 `dot/online-bugs-20261231`（origin `https://github.com/candycoffe/storyweaver.git`）与 tags `v3.1.1`–`v3.1.14`；`origin/main` 未改（与当前分支已分叉 1 个提交）。由于全局 `.gitconfig` 里的 GitHub helper 指向不存在的 `D:\游戏\.tools\gh\gh.exe`，本次推送用 `git -c credential.https://github.com.helper= -c credential.https://github.com.helper=manager push ...` 通过系统 Git 凭据管理器完成；未改用户全局 git 配置。
- **部署**：`pnpm --dir frontend build --mode loom`（`index-Ri8oSOPH.js`，341,629 字节）→ `_pack_loom.py`（232 文件、1.17 MB，不含 `.env`/DB/uploads）→ 部署前备份（DB / data / code，DB integrity ok）→ `scp` 上传 → 解包 `/opt/storyweaver` → chown/chmod → `systemctl restart storyweaver`（MainPID 93448，active）。
- **线上核验**：`/loom/api/v1/health/ready` schema 11（db/schema/uploads 均 true）；`/loom/api/v1/openapi.json` 版本 `3.1.14`；`/loom/` 200 引用 `index-Ri8oSOPH.js`（JS 200，341,629 字节）；`/loom/login` 200；`/loom/api/v1/config` 返回 `deepseek` / `deepseek-flash`；服务器 `.env` SHA256 未变（`7fae3e9f…17e2`）、权限 600；数据库 integrity ok，projects/users/nodes = 28/16/52 不变；未登录生产账号、未调用真实模型。详见 `docs/3.1.14部署记录.md`。
- **状态**：已推送并部署；工作区仍仅剩既有未跟踪文件 `.resume_text.txt`。

## 2027-01-02 长文分段润色进度状态（v3.1.14，本地提交 + tag，当时未推送未部署）

- **触发**：HANDOFF §4 已知限制「>6000 字长文润色只发一条初始状态，整篇完成才出 done」，长章节等待期间无进度反馈。
- **改动**：`_run_long_polish_pipeline` 增加可选 `on_progress(done, total)` 回调，每段开始时触发；SSE 长文润色 worker 传入回调，发送 `{"type":"status","message":"长文分段润色中：正在处理第 X/N 段…"}`。事件类型 / 结构不变（仍为既有 `status` 通道，前端现有处理直接显示），最终结果仍只在 `done` 返回，非流式调用不受影响；未改业务逻辑或模型调用次数。
- **测试**：扩展 `backend/tests/test_content_stream.py` 的 `test_stream_long_polish_sends_status_then_done`，断言至少 2 条进度状态且都带「长文分段润色中」；`test_content_stream.py` + `test_long_polish.py` 19 项通过。
- **验证**：后端全量 `uv run pytest -q` → **2082 passed / 1 skipped / 2 deselected**（213.31 s，无新增测试函数，扩展既有断言）；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`EA22209070C55BD30D2BFF7170CCA1BA28EB298EA4AE502C6010BCA0BBA447B2`），四处版本 3.1.14，schema 仍 v11。
- **状态**：已按规则升至 v3.1.14，本地提交（tag `v3.1.14`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：长文润色仍不逐段输出正文（段落级进度已可见，整篇完成才出 done）；选材器约 250 ms、真实模型耗时未测；Agent Run 仍为后台轮询。

## 2027-01-02 项目列表进度未提交可见性修复（v3.1.13，本地提交 + tag，未推送未部署）

- **触发**：v3.1.12 后的最后一处同类列查询：`app/routers/projects.py` 的 `_collect_progress` 用结构列 / 正文列 / 标题列查询批量算路径进度，会绕过 SQLAlchemy identity map。同一 Session 内未提交修改 / 删除 Node（路径切换、标题、正文）时，项目列表进度读到旧值。
- **改动**：检测 `session.dirty / deleted` 中的 `Node` 时，`_collect_progress` 改用 ORM `select(Node)` 取项目节点并用其结构 / 正文 / 标题属性（走链规则不变）；正常路径仍走原列查询，无性能回退。`session.new` 与旧 ORM SELECT 语义一致不被返回。
- **新增测试**（`backend/tests/test_projects_api.py`）：`test_collect_progress_sees_unflushed_node_changes`——未提交切换 `selected_child_id`、改末章标题与正文后，`_collect_progress` 的 `last_node_id / last_node_title / word_count` 必须反映新值。
- **验证**：后端全量 `uv run pytest -q` → **2082 passed / 1 skipped / 2 deselected**（216.42 s，含新增 1 项）；`test_projects_api.py` + `test_project_status_tags.py` 36 项通过；`project-library` E2E 42/42 定向通过（上次全量 v3.1.11 后 41/41、803 断言）；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`77D60426D5E44AFDD69B00E3D262D02AD78C875AAC9A1A3C59AF9B884ED0AFAB`），四处版本 3.1.13，schema 仍 v11。
- **状态**：已按规则升至 v3.1.13，本地提交（tag `v3.1.13`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：本轮已覆盖 `context_pack` 摘要、`outline.item_nodes`、`setting_derive`（structure / node_rows / node_titles）、`projects._collect_progress` 与 `storyline` 路径/摘要；`storyline.py` 的叶子结构查询（`select(Node.id, Node.parent_id)`）与 `continuation_flow.py` 的输入指纹列查询仍为只读列查询，正常独立 Session API 请求不受未提交脏数据影响，未改；`session.new` 本身不被 SELECT 返回；其余同 v3.1.12（选材器约 250 ms、长文润色 >6000 字仅 status、真实模型耗时未测）。

## 2027-01-02 建卡推导未提交节点可见性修复（v3.1.12，本地提交 + tag，未推送未部署）

- **触发**：v3.1.11 后的同类列查询复查：`app/services/setting_derive.py` 的 `structure`（按 path_ids 判定路径叶子）、`node_rows`（路径 / 叶子与标题）、`node_titles` 两处列查询会绕过 SQLAlchemy identity map。同一 Session 内未提交修改 / 删除 Node 时，建卡推导会读到库中旧标题与旧结构。
- **改动**：`derive_candidates` 检测 `session.dirty / deleted` 中的 `Node` 后，上述三处改用 ORM `select(Node)`（过滤 `project_id`、排序不变）；正常路径仍走列查询，无性能回退。`session.new` 与旧 ORM SELECT 语义一致不被返回，未声称支持。
- **新增测试**（`backend/tests/test_setting_derive.py`）：`test_derive_sees_unflushed_node_title`——未提交修改作为台账来源的节点标题后，`derive_candidates` 的 `sources.first_node_title` 必须返回新标题。
- **验证**：后端全量 `uv run pytest -q` → **2081 passed / 1 skipped / 2 deselected**（210.64 s，含新增 1 项）；`test_setting_derive.py` + `test_ledger_leaf_equivalence.py` 28 项通过；覆盖建卡推导的 `quick-writing` E2E 21/21 通过；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`930984D1B03A71F6BBBDD09D6EDEC73BD6D7745F62B39C226D589C8218C1AA7E`），四处版本 3.1.12，schema 仍 v11。
- **状态**：已按规则升至 v3.1.12，本地提交（tag `v3.1.12`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：`projects._collect_progress` 的结构 / 正文列查询仅在 `list_projects` 独立 Session API 请求中使用，不受未提交脏数据影响、未改；`session.new` 仍不被 SELECT 返回；其余同 v3.1.11（选材器约 250 ms、长文润色 >6000 字仅 status、真实模型耗时未测）。

## 2027-01-02 未提交可见性回退修正（v3.1.11，本地提交 + tag，未推送未部署）

- **问题（复核发现）**：v3.1.9 / v3.1.10 的 ORM 回退查询仍把可变列放进 SQL `WHERE`（`NodeSummary.status`、`Node.outline_item_id`）。生产 Session 为 `autoflush=False`，未提交的 `active↔stale` 摘要状态变化、改挂大纲（DB 中 `outline_item_id` 仍为 NULL）会被 SQL 旧值错误过滤；另外 `session.new` 对象本来不会被 SELECT 返回（与旧 ORM 查询语义一致，不声称支持新行）。
- **修正**：
  - `backend/app/services/outline.py`：`item_nodes` 回退分支只按不可变 `project_id` 查询，`outline_item_id is not None` 改在 Python 里按 ORM 属性过滤；条件只看 `session.dirty / deleted` 中的 `Node`。
  - `backend/app/llm/context_pack.py`：摘要回退查询只按不可变 `project_id + node_id` 过滤，`status == "active"` 改在 Python 里判断；列查询分支同时选出 `status` 并统一按状态过滤；条件只看 `session.dirty / deleted` 中的 `NodeSummary`。
- **测试**：强化 `test_read_outline_sees_unflushed_node_changes`（先 commit 使 DB `outline_item_id` 为 NULL，再未提交挂到大纲）；新增 `test_unflushed_summary_status_excludes_stale`（active→stale 未提交必须排除）与 `test_unflushed_summary_status_includes_active`（stale→active 未提交必须可见）。反向验证：临时恢复旧 SQL 过滤逻辑时这 3 项全部失败，修正后全通过。
- **验证**：后端全量 `uv run pytest -q` → **2080 passed / 1 skipped / 2 deselected**（211.39 s）；全量浏览器 E2E（v3.1.11 后，真实 Edge + fake provider + 临时库前台 `e2e/run-all.cjs`）→ **41/41 spec、803 条 PASS、0 FAIL**（另 `outline` + `outline-template` 28/28、29/29 与 `storyline` 37/37 定向复跑通过）；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`9EE62DE6A2667F7AFA543EBC79951559D527480EF21BDB05C93C456D48A4E96B`），四处版本 3.1.11，schema 仍 v11。
- **状态**：已按规则升至 v3.1.11，本地提交（tag `v3.1.11`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：`session.new` 未提交新行不会被 ORM SELECT 返回（与旧查询语义一致，仅承诺 dirty / deleted 可见）；`setting_derive` 的 node_rows 与 `projects._collect_progress` 列查询在正常独立 Session API 请求下不受影响，未改。

## 2027-01-02 大纲节点未提交可见性修复（v3.1.10，本地提交 + tag，未推送未部署）

- **触发**：v3.1.9 摘要列查询修复后的同模式复查：`app/services/outline.py` 的 `item_nodes` 只取列（id / outline_item_id / created_at / title / status）避免加载千章 Node 正文，但会绕过 SQLAlchemy identity map。同一 Session 内未提交修改 Node 标题 / 大纲归属 / 状态或未提交新建 / 删除 Node 时，`read_outline` 与故事线的条目节点信息会读到库中旧值。
- **改动**：`outline.item_nodes` 当 `session.dirty / new / deleted` 含 `Node` 时回退原 ORM 查询（过滤与排序不变，调用方按同名字段读取）；正常路径仍走列查询，无性能回退。
- **新增测试**（`backend/tests/test_outline_api.py`）：`test_read_outline_sees_unflushed_node_changes`——未提交地改节点标题并挂到大纲条目后，`read_outline` 必须返回新标题与归属。
- **验证**：后端全量 `uv run pytest -q` → **2078 passed / 1 skipped / 2 deselected**（216.73 s，含新增 1 项）；`outline` + `outline-template` E2E 28/28、29/29 与 `storyline` E2E 37/37 定向复跑通过；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`3EAD61443FB753CE83526531F4F5DCF9480B2A0BB3F7941746FD7DCA506FDC3E`），四处版本 3.1.10，schema 仍 v11。
- **状态**：已按规则升至 v3.1.10，本地提交（tag `v3.1.10`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：同类列查询（`setting_derive` 的 node_rows、`projects._collect_progress` 的结构 / 内容读取）在正常 API 请求（每请求独立 Session、写后提交）下不受未提交脏数据影响；如未来在写事务内复用这些读函数需按同样方式回退。其余同 v3.1.9（选材器约 250 ms、长文润色 >6000 字仅 status、真实模型耗时未测）。

## 2027-01-02 正确性复查与摘要未提交可见性修复（v3.1.9，本地提交 + tag，未推送未部署）

- **范围**：v3.1.4–v3.1.8 性能优化后的正确性复查；不改接口 / schema（仍 v11）/ 默认行为，无性能回退。
  - 修复潜在缺陷（v3.1.4 引入）：`backend/app/llm/context_pack.py` 候选模式章节摘要的列查询会绕过 SQLAlchemy identity map。若同一 Session 中 `NodeSummary` 已修改 / 新增 / 删除但未 flush / commit（例如刚生成摘要、标 stale 或改文案后立刻装配上下文），列查询会读到库中旧行。现在 `session.dirty / new / deleted` 含 `NodeSummary` 时回退原 ORM 查询（与 v3.1.7 故事线回退口径一致）；正常路径仍走列查询。
  - 复查其余优化：`path_service` 轻量引用（`_ancestor_links` 保留原校验；`ledger` 默认与 `include_superseded=true` 响应哈希一致）、`setting_derive` 跳过叶子重放（返回行 id ⊆ entry_ids，顺序与 `row_filter` 语义不变，等价性 / 24 种子随机差分通过）、`storyline` / `outline` 列查询与未提交回退、`keep()/restore()` 浅快照、`Visibility` 空 forbidden 快路径、`review_state` 共享台账快照与路径——未发现其他问题。
- **新增测试**（`backend/tests/test_continuation_default.py`）：`test_unflushed_summary_change_is_visible_to_candidate_context`——摘要先落库，再在会话内未提交改为新文案，候选策略 `build_content_context` 必须包含新文案（列查询不回退时会读到旧值而失败）。
- **验证**：
  - 后端全量 `uv run pytest -q` → **2065 passed / 1 skipped / 2 deselected**（208.44 s，含新增 1 项）。
  - 全量浏览器 E2E（v3.1.8 代码 + 本次修复后，真实 Edge + fake provider + 临时库前台 `e2e/run-all.cjs`）→ **41/41 spec、803 条 PASS、0 FAIL**（覆盖 v3.1.6 台账、v3.1.7 故事线、v3.1.8 大纲与上下文改动）；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）。
  - `uv lock` + `pnpm gen:api` 两次 hash 一致（`5CA4389B82E9DF1F94A0AB69E408B55782E4BC120F7B45ABE031E1B4574EC612`），四处版本 3.1.9。
  - 追加（未升版本）：B 组 AI 安全项复查（见 §4），补 provider 错误映射 12 个参数化用例（429 四入口、HTTP 401/403/500/400、坏 JSON / 缺 choices / 空内容 / 截断）；后端全量 **2077 passed / 1 skipped / 2 deselected**（211.45 s）。
- **状态**：已按规则升至 v3.1.9，本地提交（tag `v3.1.9`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：千章只读端点保持 v3.1.8 水平（node_detail 6 ms、大纲 28 ms、台账约 40 ms、项目列表 ~50 ms、故事线 84–87 ms、搜索 70–98 ms、导出 75–82 ms、树 96–100 ms、建卡 80–98 ms、续写预览 303–397 ms 主要受选材器约 250 ms 限制）；长文润色 >6000 字只发 `status` 属已记录的 v2 限制（未改）；真实模型耗时与文学质量未测。

## 2027-01-02 大纲读取轻量路径（v3.1.8，本地提交 + tag，未推送未部署）

- **触发**：千章 `GET /projects/{id}/outline` 52–59 ms / 6 SQL（50 KB 响应）。`read_outline` 调 `compute_active_path` 加载 1000 个 Node 实体，但 `outline_to_list` 只消费路径节点 id（`active_path` 与 `on_active_path`）。
- **改动**：`app/services/outline.py` 的 `read_outline` 改用 `compute_active_path_refs`（结构列 `PathRef`，不加载节点实体/正文）；`backend/tests/test_longform_query_bounds.py` 大纲 SELECT 上界 12 → 8（实测 4）。
- **实测**（官方 `scripts/perf_longform_bench.py`，1000 章 × 40 段 + 1000 候选叶子，fake provider）：大纲 **52.7–58.8 ms / 6 SQL → 28.1 ms / 4 SQL**（约 1.9×；相对原实现 197 ms / 1,003 SQL 约 7×，SQL 约 250×）；同夹具响应 SHA256 与 v3.1.7 一致（49,977 字节 `9736eec6…0451`）；`fixture_big1000.db` 剖析 126 → 38 ms；`outline` + `outline-template` E2E 28/28、29/29 通过；其余端点持平。
- **验证**：后端 `uv run pytest -q` → **2064 passed / 1 skipped / 2 deselected**（208.63 s，无新增测试项，仅收紧查询上界断言）；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`6169043913B6B1E5A0B0C415C68D22D721F09E2C6B75EC621843CE8919D01337`），四处版本 3.1.8，schema 仍 v11。
- **状态**：已按规则升至 v3.1.8，本地提交（tag `v3.1.8`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **收束 / 下一步**：千章只读端点现为 node_detail 6 ms、大纲 28 ms、台账 39–43 ms、项目列表 ~50 ms、故事线 84–87 ms、搜索 70–98 ms、导出 75–82 ms、树 96–100 ms（1.33 MB）、建卡 80–98 ms，续写预览 303–397 ms（主要受选材器约 250 ms 限制，多次评估未重写算法）。同类「列查询 / 轻量路径」结构优化已无显著剩余空间，后续转向有边界的正确性复查（fallback 分支、未提交可见性、E2E 复跑），不再为 <10 ms 拉伸端点微优化。

## 2027-01-02 故事线列查询与轻量路径（v3.1.7，本地提交 + tag，未推送未部署）

- **触发**：千章 `GET /projects/{id}/storyline` 约 105 ms / 13 SQL。cProfile 0.137 s 中 `compute_active_path` 0.052 s（加载 1000 个 Node 实体）、999 个 `NodeSummary` ORM 实体约 0.020 s；`ledger_inputs` 0.020 + `collect_valid` 0.017。
- **范围**：不改接口、schema（仍 v11）、默认行为；同夹具响应与 v3.1.6 逐字节一致。
  - `app/services/storyline.py`：摘要改列查询（`node_id / summary / status`，仍按 `ordered_by_recency` 排序）；路径改用 `compute_active_path_refs` / `compute_path_refs_to_node` + 分块列查询（`id / title / summary / content / outline_item_id`，每 500 个一批），不加载 Node ORM 实体；`collect_valid` 传 `scope_resolved=True`。
  - 当 `session.dirty / new / deleted` 含 `Node` 或 `NodeSummary` 时，路径与摘要查询回退原有 ORM / 完整路径实现，保证未提交改动按 identity map 可见；`content` 仍在 Python 中 `strip()` 判 `has_content`（不改 SQL trim 语义），SQL 次数保持 13。
- **实测**（官方 `scripts/perf_longform_bench.py`，1000 章 × 40 段 + 1000 候选叶子，fake provider）：故事线 **105.1 ms → 87.3 ms**（约 1.2×；相对原实现 76,314 ms 约 875×）；同夹具响应 SHA256 与 v3.1.6 一致：默认 332,800 字节 `40838f77…157f`，`?node_id=<mid>` 179,583 字节 `e3b42fda…0de4`；`storyline` E2E 定向复跑 37/37；其余端点持平。
- **新增测试**（`backend/tests/test_storyline.py`）：`test_storyline_sees_unflushed_node_and_summary_changes`——未提交修改标题、清空正文、摘要改 stale/文案后 `build_storyline` 仍返回内存新值；既有故事线 / 摘要 / 叶子等价性 30 项通过。
- **验证**：后端 `uv run pytest -q` → **2064 passed / 1 skipped / 2 deselected**（2027-01-02 全量含 v3.1.7 改动与 1 项新增测试，207.67 s）；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`9C3C9CB5D577644EF54D3845FF047FB26C77C217EBC05D12C246F5589A67F36E`），四处版本 3.1.7，schema 仍 v11。
- **状态**：已按规则升至 v3.1.7，本地提交（tag `v3.1.7`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：故事线剩余约 87 ms 中约 37 ms 是台账快照与 `collect_valid`、约 1.4 MB 正文列读取仍在；`projects_list`（约 50 ms）主要成本是读当前路径正文计字数；续写预览选材器约 250 ms 未改；真实模型耗时未测。

## 2027-01-02 台账列表轻量路径与 E2E 复跑（v3.1.6，本地提交 + tag，未推送未部署）

- **E2E 复跑**：v3.1.5 后在真实 Edge + fake provider + 临时库前台全量跑 `e2e/run-all.cjs`：**41/41 spec、803 条 PASS 断言、0 FAIL**（v3.1.2 之后首次全量，覆盖 v3.1.3 流式错误映射、v3.1.4 上下文装配、v3.1.5 建卡去重）；v3.1.6 后再定向复跑 `ledger-pending-review`（10/10）、`storyline`（37/37）、`quick-writing`（21/21）。
- **触发**：千章基准 `GET /projects/{id}/ledger` 74–99 ms / 10 SELECT（31 KB 响应）。cProfile 0.094 s 中 `compute_active_path` 0.053 s（加载 1000 个 Node 实体约 0.036 s）+ `compute_path_to_node` 再算一次；`_read_ledger` 只需要路径节点 id。
- **改动**（不改接口 / schema / 默认行为）：
  - `backend/app/path_service.py`：从 `_ancestor_chain` 抽出 `_ancestor_links`（父链校验 + 结构链，规则不变）；新增 `compute_path_refs_to_node`（根→目标节点的 `PathRef` 列表，不加载节点实体），与 `compute_active_path_refs` 配对。
  - `backend/app/routers/ledger.py`：`_read_ledger` 有 `current_id` 时用 `compute_path_refs_to_node`，否则用 `compute_active_path_refs`；共享一份 `ledger.ledger_inputs`（`include_superseded=true` 第二次 `collect_valid` 复用），两次 `collect_valid` 均传 `scope_resolved=True`，去掉重复路径解析。
- **实测**（官方 `scripts/perf_longform_bench.py`，1000 章 × 40 段 + 1000 候选叶子，fake provider）：台账 **74.0–98.9 ms / 10 SQL → 43.2 ms / 8 SQL**（约 2×；累计对比原实现 291 ms / 1,008 SQL 约 6.7×，SQL 约 126×）；`fixture_big1000.db` 剖析 108 → 64 ms；其余端点持平（噪声范围内）。同夹具响应与 v3.1.5 完全一致：默认 30,921 字节 `b6bc1af0…fb34b`；`?include_superseded=true` 121,441 字节 `ee98b26a…225d`。
- **新增测试**（`backend/tests/test_path_service_cache.py`）：`test_lightweight_path_refs_match_node_paths`——`compute_active_path_refs` / `compute_path_refs_to_node` 的 id 序列与完整 Node 路径一致，且未提交 `selected_child_id` 改动同样即时可见；既有 57 项台账 / 路径相关测试通过。
- **验证**：后端 `uv run pytest -q` → **2063 passed / 1 skipped / 2 deselected**（2027-01-02 全量含 v3.1.6 改动与 1 项新增测试，211.28 s）；前端无改动（`pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`B6E05BFAE9E0E345E7A413AFED54ABD6DBCD0644A2CC7321CCF2FACF42CF31D8`），四处版本 3.1.6，schema 仍 v11。
- **状态**：已按规则升至 v3.1.6，本地提交（tag `v3.1.6`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：`storyline`（约 105 ms）仍加载 1000 个 Node 实体与 999 个 NodeSummary ORM 实体，后续可按同样「列查询 / 轻量路径」处理；`projects_list`（约 50 ms）主要成本是读当前路径正文计字数；续写预览选材器约 250 ms 未改；真实模型耗时未测。

## 2027-01-02 建卡候选叶子重放去重与轻量路径（v3.1.5，本地提交 + tag，未推送未部署）

- **触发**：v3.1.4 后 `GET /projects/{id}/setting-items:derive` 是千章最慢读端点（547 ms / 11 SELECT）。cProfile 1.54 s 中 `_collect_ledger_rows` 占 1.51 s（98%）：1000 个未被台账引用的候选叶子各挂不同父节点深度，同父缓存无法复用，每个叶子仍调用 1 次 `collect_valid`（1000 次 / 1.42 s；`allowed` 20 万次、`usable` 4.2 万次、`LeafScopeIndex.__contains__` 33.7 万次）；`compute_active_path` 还为建卡加载 1000 个 Node 实体（0.048 s）。
- **范围**：不改接口、schema（仍 v11）、默认行为；同夹具响应 7,736 字节、SHA256 `17d9a82a21b00a04e78702e8aaeb41137d91a0fe099e16535d260c77aebea5b4` 与 v3.1.4 完全一致。
  - `app/services/ledger.py`：`LedgerInputs.entry_ids_by_kind()`（缓存）给出每类全部可能的行 id（变化 entry_id / 原始行 id）。
  - `app/services/setting_derive.py`：`_collect_ledger_rows` 在当前路径收集后计算 `pending = all_entry_ids - seen`；为 0 即返回不再进叶子循环，叶子循环追加行时扣减 pending、全覆即 break（`collect_valid` 返回的行 id 必为 entry_id，全部已出现在输出时剩余叶子候选都会被 `row_filter` 丢弃，输出顺序不变）。
  - `app/path_service.py`：新增 `compute_active_path_refs()`（结构列 + `_load_links` 缓存得到 `PathRef` 列表，不加载节点实体/正文）；建卡无 `path_ids` 路径改用它，并对首轮 `collect_valid` 传 `scope_resolved=True`。
- **实测**（官方 `scripts/perf_longform_bench.py`，1000 章 × 40 段 + 1000 候选叶子，fake provider）：`setting_derive` **547.1 ms / 11 SQL → 79.8 ms / 9 SQL**（约 6.9×；累计对比原实现 77,478 ms / 7,004 SQL 约 **970×**，SQL 约 778×）；其余端点持平。`fixture_big1000.db` 剖析：`_collect_ledger_rows` 1.508 → 0.082 s；`collect_valid` 1000 → 34 次；`compute_active_path_refs` 0.019 s（原 `compute_active_path` 0.048 s）；SQL 11 → 9。
- **新增测试**（`backend/tests/test_ledger_leaf_equivalence.py`）：`test_clean_leaves_skip_replay_when_path_covers_all_entries`——路径事实/关系/事件 + 3 个未引用候选叶子，计数断言 `derive_candidates` 仅调用 1 次 `collect_valid`，再用 `_assert_candidates_equivalent` 对照朴素逐叶重放验证逐行/逐候选等价；原有混合台账夹具与 24 种子随机差分继续通过。
- **验证**：后端 `uv run pytest -q` → **2062 passed / 1 skipped / 2 deselected**（2027-01-02 全量含 v3.1.5 改动与 1 项新增测试，208.79 s）；前端无改动（此前 `pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning；E2E 41/41）；`uv lock` + `pnpm gen:api` 两次 hash 一致，四处版本 3.1.5，schema 仍 v11。
- **状态**：已按规则升至 v3.1.5，本地提交（tag `v3.1.5`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：若项目存在未出现在当前路径的分支独有条目，建卡仍会按叶子顺序逐步重放到这些条目 id 全部覆盖；续写预览主要剩余成本仍是选材器（约 250 ms，本轮未改其算法）；真实模型耗时未测。

## 2027-01-02 续写预览上下文装配优化（v3.1.4，本地提交 + tag，未推送未部署）

- **触发**：v3.1.3 后 `POST /nodes/{id}/content:generate (preview)` 千章 452 ms / 23 SELECT，选材器之外的结构性重复开销约占一半（cProfile）。
- **范围**：不改接口、不改 schema（仍 v11）、不改默认行为与响应字节（224,899 字节一致）。
  - `app/llm/context_pack.py`：候选模式摘要改列查询（不再实例化 999 个 `NodeSummary` ORM）；正文 `content_hash` 按章缓存供摘要校验复用（2001 → 1016 次）；逐条台账行渲染复用同一份 `timeline_labels` / `timeline_indexes`；`optional_spans` 无固定原文时直接返回原 `Passage`；`keep()`/`restore()` 改为逐块浅复制 + `source_refs` 一层字典复制（不再整棵引用树 deepcopy）；新增可选 `ledger_inputs` 参数并传 `scope_resolved=True`。
  - `app/services/review_state.py`：`load_review_state(..., path=, inputs=)` 复用管线已核对的路径与台账快照。
  - `app/routers/tree.py`：`_run_content_pipeline` 每请求构建 1 份 `ledger.ledger_inputs` 同时传给 `build_content_context` 与 `load_review_state`，并把 `active_path` 传给审核状态。
  - `app/llm/continuation_visibility.py`：`forbidden` 为空时 `safe` / `refs` 直接返回，跳过扫描与逐条 `json.dumps`。
- **实测**（官方 `scripts/perf_longform_bench.py`，1000 章 × 40 段 + 1000 候选叶子，fake provider）：续写预览 **452.0 ms / 23 SELECT → 362.7 ms / 18 SELECT**（约 1.25×；累计 774 → 363 ms，2.13×）；响应字节 224,899 不变；其余端点与 v3.1.3 持平。A/B 同夹具 9 次（`fixture_big1000.db`，HEAD 工作树 vs 当前）：改前中位 430.6 ms / 最小 373.3 ms / 23 SQL，改后中位 351.2–366.8 ms / 最小 303.0 ms / 18 SQL（本机 ±10% 噪声）。
- **剖析变化**（改前 cProfile 0.70 s）：选材器 0.339（约 49%，其中 `_clusters` 0.178）保持未动；`load_review_state` 0.034 → 0.009；`collect_valid` 2 次 0.055 → 0.020（`LedgerInputs` 只构造 1 次 0.015）；摘要 ORM 加载约 0.08 与逐行标签重建 0.027 不再进入前 90；`content_hash` 0.014 → 0.008；`deepcopy` 快照 0.022 → 几乎为 0。选材器仍是主要剩余成本（约 65–70%，本轮未改其算法）。
- **新增测试**（`backend/tests/test_continuation_default.py`）：`test_shared_ledger_inputs_and_path_match_independent_state`（共享 `LedgerInputs`/路径与独立重算的 `ReviewState`、`build_content_context` 正文/系统提示/块清单/清单逐项一致）；`test_keep_restore_snapshot_survives_block_and_ref_mutation`（改写/删减块与引用字典后 `restore()` 精确还原，二次还原不被污染）。
- **验证**：后端 `uv run pytest -q` → **2061 passed / 1 skipped / 2 deselected**（2027-01-02 全量含 v3.1.4 改动与 2 项新增测试，208.72 s）；前端无改动（此前 `pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning；浏览器 E2E 41/41）；`uv lock` + `pnpm gen:api` 两次 hash 一致（`07545087C75082507FB797687A5814CC4AC2CA9FC5227EC2F7C8EF02F0B05207`），四处版本 3.1.4，schema 仍 v11。
- **状态**：已按规则升至 v3.1.4，本地提交（tag `v3.1.4`）；未推送、未部署。`.resume_text.txt` 为既有未跟踪文件，未动。
- **残留 / 局限**：续写预览剩余耗时主要在按需选材器（千章约 0.25–0.3 s，`_clusters` 文本匹配为主；本轮未重写其算法）；建卡候选 0.52–0.59 s、`get_tree` 1.3 MB 正文响应、前端整条路径 DOM 仍是既有局限（见下文及性能文档）；真实模型耗时未测。

## 2027-01-02 长篇性能重构与流式故障修复（v3.1.3，本地提交 + tag，未推送未部署）

- **范围**：消除长篇（千章级 + 多候选分支）下的算法性与 N+1 瓶颈；不改接口、不改 schema（仍 v11）、不改默认行为。改动 9 个后端文件：
  - `app/path_service.py`：`compute_active_path` 不再沿路径逐节点 `session.get`（2000 章 2000 次 → 结构列 + 路径正文 2 次查询）；`_ancestor_chain` 不再把整项目节点实体读入内存；新增 `leaf_path_refs`。
  - `app/services/ledger.py`：`LedgerInputs` 只读快照（同请求内可复用）、按需节点正文校验、`semantic_order` 缓存、`usable` 内联、`identity_filter` / `row_filter` / `scope_resolved` 参数、干净叶子身份剪枝（`referenced_node_ids` / `clean_leaf_identities` / `leaf_identity_buckets`）。
  - `app/services/storyline.py`、`app/services/setting_derive.py`：叶子循环共享快照 + 预计算祖先链 + 干净叶子剪枝与同父缓存（建卡候选按分支深度取身份过滤集合）。
  - `app/export.py`：节拍卡批量查询；门禁 `check_shots` 只跑一次。
  - `app/services/outline.py` 的 `item_nodes` 只取所需列；`app/routers/projects.py` 的 `_collect_progress` 只读结构列 + 路径正文列；`app/routers/search.py` 去掉 `scope=history` 的多余路径计算；`app/llm/continuation_selection.py` 词表映射 / 极大词 / `_merge` 微优化。
- **第二批（同日续）**：`path_service._load_links` 会话级结构缓存（flush / commit / rollback 失效，覆盖 `session.dirty`）；`ledger.LeafScopeIndex` 祖先索引视图（替代逐叶 `PathRef` 链）；`continuation_selection` 的 `_clusters` / `choose` / `duplicate_summary` 微优化；`context_pack._node_labels` 一次性节点标签映射；`estimate_tokens` 内联 CJK 范围判断；前端 `manuscript-page.tsx` 屏外非编辑章节加 `content-visibility: auto`。
- **第三批（同日续）**：前端正文页长文输入性能——阅读态章节 `ChapterReadSection`、目录项 `ChapterTocItem`、移动端章节选择 `ChapterSelect` 改为 `React.memo`，`requestIntent` 用 ref + `useCallback` 稳定引用；逐键重渲染 400 章 31.1 → 6.0 ms、150 章 13.2 → 3.6 ms、12 章 3.4 → 3.0 ms（真实 Edge 实测）。
- **第四批（同日续）**：修复 `DeepSeekProvider.generate_text_stream` 打开流式连接阶段（含 400 参数降级重开）的 `httpx.TimeoutException` / `httpx.HTTPError` 未映射为 `AppError` 的缺陷——此前会裸冒成 500；现映射为 504 `LLM_TIMEOUT` / 502 `LLM_UPSTREAM_ERROR`（可重试，且不会二次关闭旧流）。新增 3 项 provider 层故障注入测试、2 项 `LLMService` 流式重试边界单元测试（`backend/tests/test_llm.py`：首个 delta 前可重试、吐出 delta 后不重试；已做反向验证），以及 2 项 SSE 层映射测试（`backend/tests/test_content_stream.py`，校验先发 meta 再发可重试 error 事件）。
- **实测**（1000 章 × 40 段 + 1000 候选叶子，fake provider，TestClient，本机；前两批改动后）：
  - 故事线 76,314 ms / 7,005 SQL → **103 ms / 13 SQL（约 740×）**；建卡候选 77,478 ms / 7,004 SQL → **522–586 ms / 11 SQL（约 130–148×）**；搜索当前路径 302 → 100 ms（SQL 1,002 → 5）；搜索全分支+历史 258 → 73 ms（SQL 1,004 → 4）；导出检查 361 → 81 ms（SQL 2,003 → 8）；导出预览 376 → 88 ms（SQL 2,003 → 8）；台账 291 → 78 ms（SQL 1,008 → 10）；大纲 197 → 63 ms（SQL 1,003 → 6）；续写预览 774 → 452 ms（约 1.7×）。
  - 400 章 + 399 叶子 storyline 24.5 s → 0.12 s（cProfile，约 200×）。
  - 记录与复现：`docs/性能重构记录-2027-01-02.md`；基准脚本 `backend/scripts/perf_longform_bench.py`。
- **新增测试**：`backend/tests/test_ledger_leaf_equivalence.py`（3 个差分夹具对比「逐叶子完整重放」+ 1 个 SQL 次数上界 + 1 个 24 种子随机差分）；`backend/tests/test_longform_query_bounds.py`（11 个读 / 续写预览端点的 SELECT 次数上界）；`backend/tests/test_path_service_cache.py`（2 项：路径结构会话缓存的 dirty 叠加与失效、项目隔离）。
- **验证**：后端 `uv run pytest -q` → **2059 passed / 1 skipped / 2 deselected**（2027-01-02 全量含全部改动与 15 项新增测试，173.12 s）；前端 `pnpm test` 60 passed、`pnpm build` 通过、`pnpm lint` 0 error / 13 warning；浏览器 E2E 全量 **41/41 spec 通过**（v3.1.2 前端 memo 改动后复跑，真实 Edge；此前 v3.1.1 全量 803 条 PASS 断言、0 失败）。
- **状态**：已按规则升至 v3.1.3（`backend/pyproject.toml` / `backend/uv.lock` / `frontend/package.json` / `frontend/openapi.json` 四处一致；`pnpm gen:api` 无 schema 语义变更，schema 仍 v11），本地提交：`1e08166`（tag `v3.1.1`）→ `2934462` → `6f651f9` → `f5cb020` → `fe372c2` → `26836d9`（tag `v3.1.2`）→ 本次（tag `v3.1.3`）；未推送、未部署。`.resume_text.txt` 为工作区既有未跟踪文件，未动。
- **残留 / 局限**：续写选材器在 1000 章（2000 passages）下约 0.4 s（`_clusters` 文本扫描为主，未重写算法）；建卡候选在 1000 候选叶子下 0.52–0.59 s（身份过滤后仍需逐叶重放部分身份）；`get_tree` 全量正文响应约 1.3 MB / 1000 章 + 候选；前端正文页仍一次渲染整条路径 DOM（已 memo 隔离，400 章逐键约 6 ms，未做虚拟列表）；真实模型耗时未测。

## 2026-12-31 v3.1.0 受控试用（服务器开关已开）

- 服务器 `/opt/storyweaver/backend/.env` 已设 `STORYWEAVER_CONTINUATION_CHECKS=true`（备份 `/var/www/_backup/loom-env-pre-checks-20261231-023425.env`，已确认 600）并重启：服务 active（MainPID 86104）；应用读到 `continuation_checks=True`、`continuation_strategy=candidate`、`provider=minimax`、`model=DeepSeek-Flash`、`auth_mode=multi_user`；`/health/ready` 返回 `schema_version: 11`。
- 受控试用：游客 + 合成两章短篇、`preview` 生成，共试 3 次（生成请求各 1 次）：第 1 次 60.1 s 超时 `LLM_TIMEOUT`；第 2 次 200（3.97 s，152 字）；第 3 次 200（10.56 s，269 字），清单 12 块，`history_coverage=no_identified_gap`、`missing_count=0`、无 `checks_fallback`，`quality.history_partial=false`、`comparison_chars=180`、`window_verified=true`、`blocked=false`。两次成功的 `quality.semantic=error`（`review_complete=false`，提示部分审核意见无法核实），但 `llm_calls` 中语义调用本身成功。
- 观测：开关已生效，完整性诊断字段出现；MiniMax 有偶发慢响应（第 1 次 60 s 超时）。测试项目均已删除；留下 3 个游客账号 `guest-7cfd0eb1` / `guest-1e1c41fe` / `guest-bff6941d`（projects 仍 3、users 10、guests 9）。开关目前保持 `true`；回退把 `STORYWEAVER_CONTINUATION_CHECKS` 改 `false` 并重启即可。详见 `docs/3.1.0受控试用记录.md`。

## 2026-12-31 v3.1.0 提交与部署

- **版本**：v3.1.0（`backend/pyproject.toml` / `backend/uv.lock` / `frontend/package.json` / `frontend/openapi.json` 四处一致，tag `v3.1.0`）；schema 仍为 **v11**（无新迁移）。
- **范围**：续写完整性检查（`STORYWEAVER_CONTINUATION_CHECKS`，默认 **false**）：写前补查历史依据、草稿每版反查新增对象、审核对照精简、确定性门禁修正（blocked 只由返回稿硬冲突决定）、Agent 授权快照与来源校验、外发诊断脱敏；只作用于 `candidate` 续写及其规则 / 语义审核，`legacy` / `shadow` / 润色不走该增量。默认继续 `candidate`，本轮开关保持关闭。
- **验证**：后端 **1882 passed / 1 skipped / 2 deselected**（2026-12-31 实测，235.6 s）；前端 `pnpm test` 47 passed、`pnpm build` 通过、`pnpm lint` 0 error / 11 warning；OpenAPI 两次生成 hash 一致。浏览器 39 个 spec 本次未全量复跑。最新复验报告 `docs/续写完整性检查/性能与误补复验报告.md` 记录 48 项工程判定通过，建议默认关闭并受控试用；真实模型与文学质量未验证。
- **部署**：2026-12-31 已部署到 https://cuijincheng.cn/loom/（`pnpm build --mode loom` → `_pack_loom.py`（227 文件、1.12 MB，未带 `.env`）→ 上传 → 解包 → 重启）。部署前备份在服务器 `/var/www/_backup/`（`loom-db-v3.0.0-20261231-013757.db`、`loom-data-dir-v3.0.0-20261231-013759.tar.gz`、`loom-code-v3.0.0-20261231-013759.tar.gz`）。上线后：服务 active（MainPID 85877）；`/loom/api/v1/health/ready` 返回 `schema_version: 11`；`/loom/api/v1/openapi.json` 为 3.1.0；`/loom/` 与 `/loom/login` 200，引用 `index-Br4WGE3p.js`（200）；线上配置 `provider=minimax`、`model=DeepSeek-Flash`、`continuation_strategy=candidate`、`continuation_checks=False`（默认关闭）、`auth_mode=multi_user`；数据库 schema 11、integrity ok、行数不变；未登录账号、未调用真实模型。详见 `docs/3.1.0部署记录.md`。

## 2026-12-29 续写完整性检查 · 待 Dot 实施

- [实施方案](docs/续写完整性检查/实施方案.md)和[验收矩阵](docs/续写完整性检查/验收矩阵.md)已完成设计复核。Dot 先按基线与门禁用例取证，再做写前补漏、草稿反查和语义审核减重。45 项由 Dot 自测，H 组 3 项留给 Codex 交付后独立验收。
- 本轮仅写文档，没有修改代码或实际配置，没有调用真实模型。现有默认 `candidate` 继续使用。新增完整性检查的正式启用另行决定。

## 2026-12-29 v3.0.0 提交与部署

- **版本**：v3.0.0（`backend/pyproject.toml` / `backend/uv.lock` / `frontend/package.json` / `frontend/openapi.json` 四处一致，tag `v3.0.0`）。数据库 schema 从 v8 升到 **v11**。
- **范围**：2026-12-28/29 的续写上下文改造与创作体验功能——正文、流式与 Agent 起草默认启用按需检索续写（`STORYWEAVER_CONTINUATION_STRATEGY=candidate`，选材器异常回退 legacy）；台账分支范围、稿件身份与范围凭证迁移；文学审稿、作者偏好与优秀片段库、快捷创作与断流恢复、MiniMax 接入。详见 `docs/续写上下文/`、`docs/独立复验整改与免费优化验收.md`。
- **验证**：后端 **1517 passed / 1 skipped / 2 deselected**（2026-12-29 实测）；前端 `pnpm test` 37 passed、`pnpm build` 通过、`pnpm lint` 0 error / 11 warning；OpenAPI 契约由 `pnpm gen:api` 同步。浏览器 35 个 spec 本次未一次性全量复跑（此前定向验收：默认策略 25/25、旧版 22/22、近远来源 3/3、作者流程 42/42）。
- **部署**：2026-12-29 已部署到 https://cuijincheng.cn/loom/（`pnpm build --mode loom` → `_pack_loom.py` → 上传 → 解包 → 重启）。部署前备份在服务器 `/var/www/_backup/`（`loom-db-v2.2.0-20261229-173236.db` 等）；迁移先在一致性快照副本上演练通过（schema 8→11，数据行数不变，15 条旧台账记录转入 `ledger_state_changes` 并标 `legacy_unverified_manuscript`）。上线后 `/loom/api/v1/health/ready` 返回 `schema_version: 11`，`/loom/api/v1/openapi.json` 为 3.0.0，服务 active；未登录账号、未调用真实模型。随后按要求把服务器 `backend/.env` 切到 MiniMax 中国区 `DeepSeek-Flash`（备份 `/var/www/_backup/loom-env-pre-minimax-20261229-173824.env`；保留旧 DeepSeek Key 与 `multi_user` 配置；重启后应用读到 provider=minimax、model=DeepSeek-Flash、key 已设置；未调用真实模型）。详见 `docs/3.0.0部署记录.md`。

## 2026-12-29 续写上下文默认启用与 MiniMax 接入

- 按最新决定，正文、流式与 Agent 起草默认使用 `candidate`。选材器异常可在首稿、重写、窗口裁剪或截断重试时回退 `legacy`。共同校验失败仍停止。重写会补回上一稿新出场人物已授权的生死、伤势等约束。展开上下文清单的当前节点来源可核对策略。
- 本地 `backend/.env` 已切到 MiniMax 中国区 `DeepSeek-Flash`，不再用直连凭据。切换方式见 [README](README.md)。服务启动时读取配置。未部署，未做真实调用或文学评测，密钥可用性及额度未核验。
- 隔离回归 1,497 项通过，软链接 1 项环境跳过，盲评和重叠语料 18 项未跑。搜索性能另 2 项通过。随后新增的 2 项模拟 MiniMax 正文请求与鉴权拒绝测试随专项 16 项通过。前端 37 项、类型检查、构建通过，lint 有 11 条既有告警。浏览器默认策略 25/25、旧版 22/22、近远来源 3/3、作者流程 42/42。五章合成样例单次输入从 11,304 降至 2,900 字符，不能推断实际写作质量。

## 2026-12-29 续写上下文 · 第二轮独立验收与修复

- [二验报告](docs/续写上下文/第二轮独立验收报告.md)及同目录证据。上轮反例已通过，另补 109 项测试，Dot 交付版 99 项失败，修复后全部通过。矩阵 36 项通过、I05 部分验证。末版后端 1,482 项通过，性能另跑 2 项通过，浏览器 35 组通过。历史盲评和重叠语料未测，旧策略断言强制切候选仍有 12 处差异。默认 legacy，真实评测暂停，未提交或部署。

## 2026-12-29 续写上下文 · 独立验收未通过

- 见 [独立验收报告](docs/续写上下文/独立验收报告.md) 和同目录证据。37 项中 15 项通过、14 项未过、8 项部分验证。先修迁移、保存、补丁审稿与揭示权限，再复验选材和来源。默认策略也受影响，暂缓真实库升级和候选启用。本轮仅验收，未改业务代码。

## 2026-12-28 续写上下文 · 待 Dot 实施

- 从 [实施方案](docs/续写上下文/实施方案.md) 开始。配套矩阵和 JSON 样本在同目录。先复现、修状态与版本，再做选材和请求核对。由 Dot 提交本地实施记录，后续独立验收。
- 当前仅完成复核和计划。临时库下 25 个相关测试文件共 250 项通过，13 组样本复现旧版表现。新复现的旧值复活、目标章旧稿混入、提前揭密及重写截断尚未修复。保持真实模型评测暂停，未更改业务代码、数据库或默认策略。

## 最新续验候选 · 2026-12-28 独立复验整改

- 依据用户提供的新复验报告，已复现两项P0并通过专项；实施仅本次引用、视觉任务路由、片段推荐一键引用、断流片段恢复、长章审稿、严格重复成功缓存和草稿账号隔离。见 [独立复验整改与免费优化验收](docs/独立复验整改与免费优化验收.md)。
- 用户明确暂停真实MiniMax/DeepSeek评测；没有真实API、没有新密钥配置、没有跨设备上传或公开部署。最终本轮免费验收：后端 **1018通过/1跳过/2性能单列通过**，前端 **37/37**、构建及契约一致、lint 0错误11警告；浏览器单次 **32/32组，696/696断言**；搜索P95 15.3/48.7ms。正常八章43次Fake调用与原基线一致，仅显式重复同输入专项2→1；真实文学/成本速度及跨设备未保存草稿同步仍未验证。

## 最新本地候选 · 2026-12-28 创作体验路线

- 在原工作树 61 项未提交内容备份后继续执行。作者指定只做免费工程验证；没有真实模型、真实作品、费用、发布或提交。路线实现、分任务素材、检索拒答退化、8章走查、验证边界与复现命令详见 [下一阶段创作体验免费工程验收](docs/下一阶段创作体验免费工程验收.md)。
- 最终免费工程全量：后端 **1010 passed / 1 skipped / 2 perf 单列通过**；前端 **30/30**、生产构建、lint（0错误/10警告）及 OpenAPI 契约一致；浏览器单次 **28/28 spec，663/663 检查**；八章写作实测 **42/42**，分镜覆盖8章，搜索 P95 14.2ms / 37.8ms。真实文学质量、真实模型成本/速度及真正向量混合检索未验证；保留对照，不宣传已改善。以下章节的历史结果不等于本轮成绩。

## 最新本地候选版本 · 2026-12-28 轻量创作与分任务上下文

- 本轮接管原「梳理项目优化方向」的未提交工作，已经打通一句灵感→开篇预览→一次确认保存→续写→制作分镜；按不同生成任务选择不同的上下文，而非复制同一份 prompt。分镜自动补当前路径无冲突视觉卡；重生成/旁白改写保护手改、锁定及失败时的旧数据。
- 改动保留在本地工作区；线上/正式 tag 仍是 v2.2.0。未提交、未发布、未调用真实模型。开发中间失败、实际验证、逐功能输入/取舍与后续限制见 [轻量创作与分任务上下文验收](docs/轻量创作与分任务上下文验收.md)。
- 最终后端 **979 passed / 1 skipped / 2 deselected**；前端单测 30/30、生产构建通过，lint 0 错误/9 原有 warning；OpenAPI 运行时比对一致。浏览器早期完整 24/24；末轮全量23/24发现阅读布局偶发跳章故障，修复后相关三组 reading-layout 17/17、focus-mode 33/33、quick-writing 19/19 全过（不冒称修复后单次全量24/24）。
- 下一步：由作者确认本地体验/是否发版；长期作者审美学习、文学盲评和真实模型评估属于后续工作，不把模拟测试当文学效果。

## 0. 这是什么

本地 Web 工作台：人机共创故事 → 设定集 → 分镜 → 交接文档。
V1 不生成音频、图片或视频；产出是交给豆包/即梦/剪辑的故事 + 分镜包。
技术栈、协作规则、用户偏好见 `CLAUDE.md`。

## 1. 当前状态（v2.2.0 已上线）

- **生产核验通过**。[线上站点](https://cuijincheng.cn/loom/) 已运行标签 `v2.2.0` 对应的代码（ebb3590）。本地按 loom 模式重新构建，逐文件核对 SHA-256，45 个前端产物和 135 个后端文件均与生产一致。服务器另有 43 个历史静态文件，本次保留。服务已在运行，无需重复覆盖或重启。
- **公网验收范围**。未登录访问 /loom/ 可正常进入登录页，首屏 JS 和 CSS 校验一致，无浏览器异常或失败请求。/loom/api/v1/health/live 和 /loom/api/v1/health/ready 返回正常，数据库、schema 8 和上传目录均就绪。本次未登录生产账号或调用真实模型。

- **2026-12-15 v2.2.0 已提交并推送（tag `v2.2.0`）**。把 12-14 的本地改动收成一个版本：改稿后「检查后文」与按句预览修订、保存冲突对照、多用户按日模型调用上限、长篇上下文预算与树接口瘦身。本轮实测后端 965 passed / 1 skipped / 2 deselected，前端 28 passed，`pnpm build` 通过、lint 9 条警告。浏览器 23 个 spec 由 CI 的 E2E workflow 在 `ebb3590` 上全量跑通（run #6 `main` / #7 tag 均 success），含本批新增的 `chapter-impact` 与 `reading-layout`。CI 三个 job（后端 / 前端 / 契约）同样全绿。
- **2026-12-14 本地改动，已随 v2.2.0 上线**。正文提交前在同一事务内校验基线，重复请求先查幂等键。同步和 SSE 的非预览正文写入共用保存服务，旧客户端的预览参数默认值保留。正文页增加「检查后文」和按句预览修订，使用本地词组匹配，真实文学效果仍待盲评。
- **长篇复测**。模拟 100 章、每章 3000 字、96 份 220 字摘要，20000 字可裁剪预算下，最近全文从 0 章恢复到 3 章，摘要从 0 份恢复到 48 份。模拟 300 章时，树接口 SELECT 从 303 次降至 2 次，画布使用 `include_content=false` 后未压缩响应从 2897078 字节降至 197678 字节。详情打开时再查单章。完整阅读仍取整树正文。
- **运行与测试**。多用户站点新增三项按日调用上限，默认关闭，见 `backend/.env.example`。桌面项目页显示模拟模型标识。自定义方向检查失败后可重试。后端 965 通过，1 跳过，2 条性能测试单列。前端 27 项通过，构建通过，lint 9 条警告。原 21 组浏览器用例及新增 `chapter-impact` 均通过。该轮使用临时库和模拟模型，生产核验见本节开头。

- **文档整理（2026-12-11）**：`CLAUDE.md` 从 75.9 KB 收缩到 10.2 KB，240 行进度日志归档到 `docs/历史进度日志-2026-11-25至12-10.md`；本文件 §4 / §7 / §8 按当前状态重写；`交接.md`、方案总览、完善计划、项目卡、README、设计说明加上历史 / 当前口径。本轮实测后端 **951 passed / 1 skipped / 2 deselected**；线上 `/health/ready` 返回 schema 8。

> §1 以下条目按当时状态记录（含「工作区未提交」），不代表当前 git 状态；当前为 v2.2.0，tag 已打并推送，`w1/loop` 与 `origin/main` 已同步。

- **GitHub Actions 全绿（2026-12-10）**
  - CI：`077e98d` 起后端/前端/契约三个 job 全过；首轮失败的根因是 `test_search_perf` 未被默认排除（已加 `addopts = "-m 'not perf'"`），第二轮是 `test_remove_project_dir_refuses_symlink` 的复制粘贴残留断言（Windows skip 掩盖，已修）。
  - E2E：`e2e.yml` 增加 `push` 触发（`e2e/**` 与 workflow 本身），解决 `workflow_dispatch` 只在默认分支可见的问题。
  - E2E 失败两处：① `focus-mode` 的「参考栏显示本章所属大纲」在面板打开后立即取瞬时可见性，CI 慢一拍为 false → 改为 `waitFor`；② `node-proposals` 间歇性「apply 返回 200 / 提案 applied，但正文未变」（纯 API 连跑 50 次全过），已加 apply 响应体与节点状态日志，后续 run 通过；**根因未完全证明**，需用 nightly 观察是否复现。
  - 最终：E2E `#5`（`62956de`）**21/21 通过**；CI 同一提交三 job 全绿。

- **CI 修复（2026-12-10，已提交待 push）**
  - GitHub 第一次 CI 在「后端测试」失败：`test_search_perf.py` 注释写着「不进默认套件」，但 pyproject 没有 `addopts`，CI 的 `pytest -q` 把 2 条 10 万行 P95 验收一起跑了，2 核 runner 超时/超阈值。
  - 修复：`addopts = "-m 'not perf'"`；本地 `pytest -q` → 951 passed / 1 skipped / **2 deselected**，`pytest -m perf` 仍可手动跑。
  - 前端 job 与契约 job 本身通过/被跳过，无其他失败。
  - **第二轮**（4ae02c7）后端仍失败：`test_remove_project_dir_refuses_symlink` 在 Linux 上真正执行到那段代码，触发 `NameError: name 'project_id' is not defined`——是复制粘贴残留的三行断言；Windows 因不能建软链接一直 skip，所以本地从未跑到。
  - 修复：`fix(test)` 把残留断言换成 `assert link.is_symlink()`；在服务器 Linux 上单独验证过 `removed=False / is_symlink=True / target_file=True`。
  - **第三轮 CI（077e98d）全部通过**：后端 1m54s、前端、契约漂移。

- **P1/P2 收尾（2026-12-10，已提交待 push）**
  - **Web Vitals 基线**：作品库 LCP 616 ms / CLS 0.000 / 0 长任务；故事树 592 ms / 0.001 / 1 次 70 ms。脚本 `e2e/perf-vitals.cjs`，报告 `docs/WebVitals-2026-12-10.md`。
  - **备份恢复演练**：把 schema 6 的生产备份解到服务器临时副本 → integrity ok、外键 0 违规 → 跑 2.1.0 迁移到 schema 8 → 行数不变；临时目录已清理。新增 `backend/scripts/verify_backup.py`。
  - **线上真实模型冒烟**：内置浏览器游客登录 → 新建项目 → 「AI 生成开篇」，**9 秒出 3 个候选**（真实 DeepSeek），console/失败请求 0。生产上留下一个游客账号与「冒烟 2026-12-10」项目，管理员可删。
  - **安全头**：nginx 增加 `Permissions-Policy`（摄像头/麦克风/定位/支付全关），`nginx -t` 通过并 reload；CSP 暂不加（`add_header` 继承会让 /loom 各 location 丢掉其他安全头，个人站点内联脚本也会刷噪声）。
  - **未做**：GitHub Actions 实跑（需要 push 授权）。

- **演示脚本（2026-12-10，工作区未提交）**
  - `docs/演示脚本.md`：5 分钟逐段（作品库→设置→树→正文→台账→分镜→管理页）与 10 分钟工程版（上下文线、写入线、验证、边界、取舍），含追问答法与演示前检查。

- **最终回归与部署清单（2026-12-10，工作区未提交）**
  - 完整 E2E **21/21 通过**（最终代码状态：认领、取消落库、槽位、启动恢复、2.1.0）。
  - 新增 `docs/2.1.0部署清单.md`：备份 → 构建 loom → 上传 → 重启 → `/health/ready` 验 schema 8 → 浏览器验收 → 回滚说明。
  - 部署清单当时未执行；**2026-12-11 已上线（`/health/ready` 返回 schema 8），`/loom/api/v1/metrics` 已由 nginx 覆盖（未配 token 时返回应用级 404）**。

- **启动恢复按心跳（2026-12-10，工作区未提交）**
  - 台账 / 拆镜 / Agent 三处启动恢复改为「心跳新鲜就跳过」，第二个 worker 启动不再抢第一个正在跑的任务。
  - 新增 `shot_plan_stale_seconds=960`；判断只用 heartbeat/started，不用 created_at/updated_at 兜底。
  - 验证：三处各一条新测试；全套 **953 passed / 1 skipped**。
  - 多 worker 边界已修 4/5，只剩 SQLite/文件部署形态（需要 PG/共享存储）。

- **多进程实测（2026-12-10，工作区未提交）**
  - `scripts/multiworker_check.py`：两个 uvicorn 进程 + 同一 SQLite 库，4/4 通过。
  - 关键数字：`ai_max=1` 时两进程并发 3.46 s（单次 1.78/1.87 s，说明槽位串行）；跨进程取消 0.57 s。
  - 未覆盖：同机、SQLite 写吞吐、看门狗、真实 provider。

- **跨进程 AI 槽位（2026-12-10，工作区未提交）**
  - `ai_slots` 表 + schema **v8**：固定行租约，抢到行才能调模型；TTL = 请求期限 + 60 s。
  - `LLMService` 走 `ai_slots`；未 configure 时退回进程内信号量，单进程行为不变。
  - 验证：`test_ai_slots.py` 3 条；全套 **950 passed / 1 skipped**；E2E 流式 8/8，生成 563 ms。
  - 下一步：看门狗租约化（多 worker 最后一项代码改动），然后才是 Postgres。

- **跨进程取消标记（2026-12-10，工作区未提交）**
  - `ai_cancel_flags` 表 + schema **v7** 迁移；取消写内存并落库，`is_cancelled` 每 0.5 秒最多查一次库。
  - 未 configure 时纯内存，单进程与全部既有测试行为不变；库故障只记警告。
  - `ai_cancel_flags` 已登记为归档省略表；`test_db` 期望表清单同步。
  - 验证：`test_ai_cancel_db.py` 4 条 + 全套 **947 passed / 1 skipped**。
  - 下一步：信号量外置（Redis 或 DB 租约），然后是看门狗租约化。

- **任务原子认领（2026-12-10，工作区未提交）**
  - `ledger_sync` 与 `shot_plan_job` 的 `_run_job` 改为先 `_claim_job`（单条 UPDATE + rowcount）再执行；台账与拆镜都不会被两个进程重复跑。
  - 新增 2 条并发认领测试；后端 **943 passed / 1 skipped**。
  - `docs/多进程边界.md` 第 3 处已修；下一步：取消标记落库（需 schema v7）。

- **检索对照实验（2026-12-10，工作区未提交）**
  - `scripts/eval_lexical_baseline.py`（TF-IDF，纯标准库）+ `docs/检索对照实验.md` + 原始 JSON。
  - 数据：tau=0 → 标准 100% / 难例 95.6% / 负例 0%；tau=0.10 → 负例 88% / 标准 37.5%。关键漏召回 2 条（单字「水」）。
  - 结论：向量不是瓶颈，「不回答」与分支隔离靠结构；向量库继续不做，理由从论证升级为数据。
  - `tests/test_lexical_baseline.py` 锁住口径。

- **Prometheus 指标与告警文档（2026-12-10，工作区未提交）**
  - `GET /api/v1/metrics`：Bearer token 把关，未配置 `STORYWEAVER_METRICS_TOKEN` 时 404，不进 OpenAPI。
  - 指标含请求数/5xx/延迟分位/uptime/pid、24h 模型调用与 token、台账任务分状态；管理页 JSON 复用同一份计算。
  - `docs/监控告警.md` 给 scrape 配置与 5 条告警规则；无 Prometheus 时用 cron 打 `/health/ready`。
  - 验证：`test_metrics_endpoint.py` 4 条 + 既有 13 条 = 17 passed。

- **文档收口：项目卡与多进程边界（2026-12-10，工作区未提交）**
  - `docs/项目卡.md`：一页简历卡，含 951 pytest / 23 vitest / 21 spec、检索 110 条、20-case 20/20、首字 0.50 s、20 并发 p95、首屏 327 kB（数字于 2026-12-11 复核）。
  - `docs/多进程边界.md`：五处单进程假设与改造顺序；下一步做多 worker 时的执行清单。
  - 运行状态加 `pid`（后端 + 管理页），多 worker 时可确认请求落点。

- **E2E nightly（2026-12-10，工作区未提交）**
  - `.github/workflows/e2e.yml`：每日 UTC 19:00 + `workflow_dispatch`，21 spec 全跑；中文字体、Chrome/Chromium 回退、45 分钟超时。
  - 修 `e2e/lib/harness.cjs`：POSIX 加 `detached`，负 pid 才能杀掉 `uv` 派生的 uvicorn；否则 CI 会「全过但不返回」。
  - 本地验证：accounts 21/21（harness 改动后）。
  - **未验证**：GitHub 上尚未实跑，首次请手动 dispatch。

- **前端单测与路由拆包（2026-12-10，工作区未提交）**
  - vitest 5（node 环境，无 jsdom）：`lib/sse-parser.ts` 抽出 + 7 条测试；`text-diff` 8 条；`word-count` 4 条 → `pnpm test` **23 passed**。
  - 路由级 `React.lazy`：首屏 JS **1,229 → 327 kB**（gzip 366.64 → 100.69），树页按需 296 kB。
  - CI 增加 `pnpm test`；E2E `accounts` 21/21、`node-proposals` 10/10，console/失败请求 0。
  - 顺手修：`accounts` 的站点标题断言原本取瞬时可见性（异步接口），改为 8 秒内等待出现。

- **并发压测与连接池修复（2026-12-10，工作区未提交）**
  - 新增 `backend/scripts/load_test.py`：`--spawn` 自起临时后端（临时库 + fake provider），测读吞吐、SSE 首字/整段、取消是否真停。
  - 报告 `docs/性能压测-2026-12-10.md`：读 100–200 req/s；AI 上限 2 时 20 并发首字 p95 5.0 s，上限 8 时 1.1 s；整段 0.56 s；取消 204 + 26–29 ms 停。原始数据在 `docs/perf/`。
  - **修复**：连接池默认 5+10 被 20 并发 SSE 占满（QueuePool 30 s 超时）→ 池改 10+20 可配，流式路由提前 `session.close()`。
  - 未做：多 worker / nginx 下的压测；真实 provider 的并发表现。

- **可观测性与 CI 门禁（2026-12-10，工作区未提交）**
  - 新增 `app/observability.py`：纯 ASGI 请求追踪（不缓冲 SSE），`X-Request-ID` 沿用/生成/校验 + JSON 访问日志（method/path/status/duration/project/user，不记 query 与 body）+ 进程内计数与 p50/p95。
  - 健康检查：`/health`、`/health/live` 存活；`/health/ready` 查 DB、schema 版本（v6）、上传目录可写，失败 503 逐项说明。
  - 管理页新增「运行状态」：`GET /api/v1/admin/metrics`（本进程指标 + 最近 24h `llm_calls` + 台账任务队列）。
  - **安全修复**：admin router 加 `require_admin` 依赖——此前 `/admin/overview|users|projects` 在 multi_user 下可匿名读；新增回归测试。
  - cookie 增加 `auth_cookie_secure` 开关；README 的 `/uploads` 过期说明已改。
  - CI：`.github/workflows/ci.yml`（pytest / build+lint / OpenAPI 漂移）。
  - 验证：后端 **935 passed / 1 skipped**；前端 build 通过、lint 11 warning；`pnpm gen:api` 两次 hash 一致；E2E `accounts` **21/21**，console/失败请求 0。
  - 未做：e2e nightly workflow（浏览器安装在 runner 上未验证）；提交时版本号提到 2.1.0。

- **SSE 流式起草与润色（2026-12-10，已发布）**：正文生成改为边生成边推送；预览/体检/保存语义不变。
  - 新端点 `POST /nodes/{id}/content:generate:stream` 与 `content:polish:stream`（SSE：meta → status? → delta×N → done/error）；门禁重写轮次不推 delta，`done` 的 content 是权威结果，前端整体替换。
  - 短润色逐段推；**长文分段润色**（>6000 字）因 overlap 拼起来与终稿不一致，只发一条 status，整篇完成给 done。
  - 后端：DeepSeek `generate_text_stream`（stream + include_usage，400 降级）；LLMService 只在第一个 delta 前重试；worker 用独立会话；客户端断开走 `ai_cancel` + stop 事件。
  - 前端：`apiStream`（fetch + ReadableStream），预览弹窗「正在起草/润色…」逐字显示 + 停止生成；无 delta 时回退同步接口。
  - 验证：后端 **929 passed / 1 skipped**（`test_content_stream.py` 8 条，含短润色、空正文 422、长润色 status、多用户中间件下仍增量）；E2E `content-policy-preview` **8/8**（「走流式端点」）；真实 DeepSeek 起草首段 0.316s；线上起草首段 **0.50s**、完整 **29.91s**、1710 delta / 2467 字；线上润色首段 **0.49s**、完成 **0.98s**、25 delta；预览均未落库。
  - nginx 现有 AI location 正则已覆盖两个 stream 路径，无需改配置。
  - 未做：Agent 流式。

- **V2 多用户 + 管理员页（2026-12-09，工作区未提交）**：把「网站部署后可登录、可互相隔离」这条补上了；SSE 起草/润色见上条。
  - 后端：`users` / `user_sessions` 两表 + `projects.user_id`（schema **v6**）。密码用标准库 scrypt 加盐散列，会话是随机 token + SHA-256 入库（零新依赖）；停用账号/改密码即时踢会话。
  - 模式开关 `auth_mode`：默认 `local`（V1 行为与全部既有测试不变）；服务器设 `multi_user` 才启用 Cookie 会话与归属隔离。`multi_user` 首次启动自动建管理员，并把所有无主项目划给它。
  - 归属守卫：`app/auth_guard.py` 中间件按 URL 解析项目/节点/分镜/附件归属，越权返回 404；`/auth/*`、`/admin/*` 走各自依赖。
  - 管理 API：账号列表/角色/停用/改密/删除（删账号作品转管理员）、全部项目、站点设置（标题/公告/开放注册/游客开关）、概览统计。删除账号时项目转交，不删作品。
  - 前端：`/login`（登录/注册/游客）、`RequireAuth` 路由守卫（401 自动回登录）、`/admin` 管理页、作品库右上角用户菜单；作品库标题读站点设置。
  - 部署：`D:\服务器\deploy\_pack_loom.py` **不再打包 `backend/.env`**（避免本地配置覆盖线上 `auth_mode`/管理员/Key）；服务器 .env 单独维护，步骤写进 `故事编织机-部署说明.md` 第十节。
  - 管理页的作品入口在**账号行内**：每个账号有「作品 N」，点开就在该行下展开这个账号的项目（可进项目/删除）；「全部项目」标签只作跨账号总览。管理员自己的作品库不再放「查看全站项目」这类错位入口。
  - 验证：后端 **921 passed / 1 skipped**（新增 `test_accounts.py` 7 条：注册/登录/游客/隔离/管理/自我保护/删号转交/本地模式）；前端 build 通过、lint **11 warning**（基线持平）；E2E 新增 `e2e/specs/accounts.cjs` **19/19**（含「账号行内展开作品」），既有 `project-library` **42/42** 仍绿；桌面 1440 与手机 390 截图核对登录页、管理页与账号展开态。
  - **线上发布（2026-12-10）**：已部署到 `https://cuijincheng.cn/loom/`，`auth_mode=multi_user`；首次启动创建了管理员，并把历史项目划到其名下。公网验证：`/loom/login` 登录、`/loom/admin` 账号与账号行内作品、console 错误 0；重启后（管理员密码行已从服务器 `.env` 移除）仍正常。凭据不入仓库。
  - 未做：SSE 流式（原方案第一期）、按用户配额、图片级权限、找密码/邮箱验证。

- **盲评降级方案（2026-12-07）**：找不到 3 位独立评分者，改为三层替代证据——
  A 自动代理指标（`scripts/eval_style_distance.py`：文风距离、4-gram 重合、事件覆盖；可复现）、
  B LLM 评审（`scripts/llm_judge_holdout.py`：正逆序各 3 次采样；**同源偏好已实测**，它把作者原文排最后）、
  C 作者盲选（`scripts/build_author_pick.py`：n=1，测可接受度）。
  口径写进 `docs/人工文学盲评方法.md` §10：只能写探索性，不能写 α 或「人类评分」。
- **真实 Provider 20-case 评测（2026-12-07，v1.22.0 上执行并留档）**：`eval_agent_cases.py --fixture xiangyang --real-provider`，报告 `backend/tests/eval/reports/agent-eval-20261207T070018Z.{md,json}`（`mode: real`）。
  - **自动结构 20/20**；检索 110 条三层 100%（标准 40 / 难例 45 / 负例 25），关键漏召回 0%。
  - 状态分布：13 completed / 5 waiting_for_user（按设计反问）/ 1 partial（预算用例）/ 1 cancelled（取消用例）。
  - tokens：**465,830**（prompt 444,467 + completion 21,363），单例最大 53,378；远低于 40–100 万预估上沿。
  - 只覆盖结束方式、Canon 写入边界、分支安全与工具错误；**文风、连续性、有用性仍待人工盲评**。
  - 2026-12-05 那条 20/20 记录当时没留报告（`reports/` 里只有 fake）；本轮复跑后有可验证证据。两轮数字接近（最大 52,648 vs 53,378），说明当时很可能真跑过，但以报告为准。
- **v1.22.0 · F1 正文生成尊重上下文策略（2026-12-07，已提交并打 tag）**：C1 之前只接到 Agent 草稿，正文生成一直没传 `ContextPolicy`——作者在清单里点「排除」不会改 prompt。
  - `ContentGenerateRequest` 加可选 `included_sources` / `excluded_sources` / `author_excludes`；`_content_policy()` 默认全来源 + 当前路径，与旧请求等价；非法来源 422 `CONTEXT_POLICY_INVALID`，不静默丢块。
  - **顺手修掉一个被掩盖的 bug**：`_POLICY_PARTS` 有 `setting_item`，但 `_SOURCE_CLASS` 没映射，而 `source_allowed()` 对未知类型一律拒绝——**Agent 草稿路径早就在静默丢人物卡**。补 `"setting_item": SOURCE_CANON`，注释也改成与实现一致。
  - 前端预览弹窗的上下文清单可逐块「排除 / 恢复」，重新生成带 `author_excludes`；重新生成后由后端 reason 接管，显示「作者排除」而不是「下次生效」。
  - 删掉 `local_edit.build_edit_context_note` 死函数（全仓无调用者；局部编辑本来只吃选区与前后文）。
  - 验证：后端 **914 passed / 1 skipped**（+6）；前端 build 通过、lint 11 warning（基线持平）；E2E **20 spec / 519 断言**（新增 `content-policy-preview` 7 项）。
- **v1.21.0 · 首轮盲评问题解决（2026-12-07，已提交并打 tag）**：诊断与方案见 `docs/首轮盲评问题解决报告.md`。
  - **起因**：首轮盲评只收到 1 份（n=1，算不出 α），但那一份暴露了三个**产品真缺位**（与评测材料无关，任何作者都会遇到）+ 一份**材料缺陷清单**。
  - **篇幅自适应**：`llm/length_target.py`——目标 = 最近 5 章字数**中位数** × 粒度倍率（概述 0.5–0.7 / 场景 0.8–1.2 / 混合 0.7–1.0），下限 250 字、上限 2×，无前文回退原档位；提示词里的固定「目标 1000–1800 字」换成「目标约 X–Y 字（与前几章体量相当）」+ 停手规则「写不到目标不要注水」。**起因**：首轮三份稿被要求 1000–1800 字，而作者前 3 章是 430/752/647 字（14 章中位数 666），稿子 1197/1519/2554 字，评分者判「啰嗦、无进展」——注水是命令逼出来的。
  - **三处产品真缺位**：① `core` 为空时提示词降级（原文硬要求「结尾落在『结束时状态变化』上」，而那个落点不存在，模型只能自由发挥）；② **正文 prompt 里此前没有人物设定**——新增 P0 块 `character_cards`（只取人物卡；场景/道具属分镜层，进正文会变成第三份不同步的设定）；③ 语义体检此前只对照台账摘要、**不对照前文原文**——新增 `semantic.unclear_reference` / `semantic.self_contradiction` 两条规则并把前 3 章正文摘录加进对照材料；另给事实块附「原文证据」120 字（台账 value 是压缩摘要，模型照抄就会失真）。
  - **新增冲突规则 `ledger.incapacitated_moves`**：台账写明某人卧床不起，正文却让他照常行动 → error。原有规则只查「死人出场」。**刻意只按名字判定**（中文代词指谁无法确定性判定），代词情形交给语义体检。
  - **盲评侧**：① **修掉评分锚点的错误**——原稿写「主角是被造出来的少女，叙述应带『学习人类感受』的生涩感」「克制短句、白描为主」，但《向阳之诗》是**第一人称**（前 14 章「我」出现 360 次）、平均句长 18 字、对白占 0.7%。按错锚点量，**作者原文的 R2 只给 2 分**——不是写偏了，是锚点拿错了作品。已按实际统计改写 R2/R3，并给 R4 补「作者未指定结局」说明，评分说明加「逐行核对编号」（第一轮出现过把评语写到别的稿上）。② 区分「未交」（跳过）与「交了但缺格」（报错）；n<2 时明确拒绝出 α。③ 新增 `build_round2_materials.py` 一键准备第二轮材料（文风卡 → 14 条摘要 → C1b/C2b/C3b → 重新打包）。
  - **验证（实测）**：后端 **908 passed / 1 skipped / 0 xfailed**（本轮 +24）；前端 build 通过、lint 11 warning（基线持平）；E2E **19 spec / 512 断言**全绿。
  - **未做**：生成后的篇幅软提示（要穿过质量门禁）、指代密度的纯规则版检查。
- **v1.20.0 · §3.11 收尾（导入纳入台账）**：导入的稿子终于能进台账了，而且是**作者点第二下**才花钱的那种。
  - `POST /projects/{id}/import:text:ledger`：把导入章节排进 `ledger_sync_jobs`（`mode=background`，与保存正文同一条后台通道），每章一次提取。
  - **显式两步**：`apply` 只建节点（`ledger_sync_queued=0`），界面在导入成功后停下来说「每章一次调用，共 N 次」，由作者点「现在纳入台账」。
  - **幂等**：键 = `import:节点:正文hash`，同一份正文重复点不重复花钱。
  - **跳过要说原因**：空正文、旁支不在当前路径（提取上下文按当前路径构造）、外来节点、已提取过；单次上限 100 章。
  - **不写版本仍成立**：台账有了，`node_revisions` 依然为空——导入是初始状态，不是作者保存过的历史。
  - 验证（当时实测）：后端 **883 passed**（新增 6 条导入台账测试）；E2E **19 spec / 512 断言**（`text-import` 扩到 18 项，含「台账里出现导入章节的提取结果」）。
- **v1.19.0 · 上下文线收口（C1 / C2 / C3）**：把「清单说一套、prompt 里另一套」这条根修掉了。
  - **C1**：`context_pack._policy_allowed()` 把策略翻译成「哪些部件允许进 prompt」，`build_user_for` / `_select_fit` / `_apply_context_fit` 全部以它为准——排除的章节不再进 prompt、`fit_context_user` 也不会把排除标记翻回「已注入」；pin 只覆盖预算（顶穿时如实标 `degraded`），绕不过来源硬过滤；`included_sources` / `excluded_sources` 现在能从 Run 接口设。P0 任务块（`current_node` / `intent`）显式豁免——策略管「读什么材料」，不管「写什么」。原先 3 条 `xfail(strict=True)` 转正。前端补「固定来源」chips。
  - **C2**：`chapter_summaries` 块把「前 3 章全文之外」的章节摘要带进装配（只取 active 且 hash 对得上的，stale 一律不注入），丢弃顺序是「最旧全文 → 全部全文 → P3 设置 → 摘要」。正文保存后后台刷新**已有**摘要（不首建）、同节点合并、每项目每日 10 次（计数存 `app_config`）。与方案的两处偏差写在实施状态里。
  - **C3**：`POST .../turns` 新增 `handoff_run_id`，创建 Run 时把交接正文固定进 `write_scope_json.handoff`（≤1300 字），草稿工具带进装配成为 `conversation_handoff` 块（P1，不占可删预算）；来源失效时注入文本前加一句提示。新端点 `GET /projects/{id}/agent/handoffs` + 面板「引用上一轮交接」下拉。
  - **顺手修掉的真缺陷**：`latest_summary` 按 `created_at desc, id desc` 取最新，而时间只到秒——同一秒里旧摘要与后台刷新的新摘要会并排，可能把 stale 当 active 返回。改为按 SQLite rowid 取最新（检索、故事线共用）。
  - 验证（实测）：后端 **877 passed / 0 xfailed**（C1 新增 12 条 + 报告 3 条 xfail 转正；C2 后台 8 条；C3 链 5 条）；E2E **19 spec / 509 断言**（新增 `context-policy` 7 项，`agent-handoff` 扩到 23 项）。真实 Provider 下的成本与质量仍未验证。
- **v1.18.0 · §3.9 补齐（2026-12-06，已提交）**：补完诊断模式与 Agent 提案打通，§3.9 的验收项这才逐条对上。
  - **诊断模式** `POST /nodes/{id}/content:diagnose`：只给意见、不改稿。没塞进 local-edit 的 mode 参数——那条 `preview=false` 会保存正文，诊断永远不该保存。
  - **意见必须指回原文**：`quote` 先精确匹配选中片段、再按去空白归一匹配（模型常吃掉换行）；仍对不上就保留并标 `quote_matched=false`（作者据此判断可信度），**一条都对不上就报 502**，不返回一个「没什么问题」的假结论。最多 6 条，同一句+同一说法合并。
  - **提案打通** `GET /projects/{id}/agent/proposals?status=proposed&node_id=`：节点详情新增「待确认提案」区，没有就不渲染；应用走同一端点（指纹校验、乐观锁、版本与台账仍在服务端那一条路），列表的 `stale` 与应用时的判定是同一个 `_proposal_freshness`。局部编辑造不出提案（`AgentProposal.run_id` 非空），所以「打通」= 节点详情可见并可应用。
  - **顺手修掉一个会丢稿的缺陷**：在节点详情应用提案后，编辑器仍显示旧正文（表单只在挂载时初始化），而表单干净时「保存修改」是禁用的——作者接着写再保存，就会把刚应用的稿覆盖回去。现在节点数据变化且表单干净时自动同步；有未保存修改则不覆盖（作者的字优先，冲突交给保存时的乐观锁）。
  - 验证（当时实测）：后端 **849 passed**（+13 条：诊断 9 / 提案列表 4）；前端 build 通过、lint 11 warning（基线持平）；E2E **18 spec / 500 断言**（新增 `diagnose` 13 项、`node-proposals` 10 项）。真实 Provider 下的诊断质量未验证。
- **v1.12.0–v1.17.0 · 方案剩余部分按计划推进（2026-12-06）**：五阶段计划前四阶段落地，每阶段提交 + 同名 tag。
  - **C2（v1.15.0 / v1.16.0）**：`node_summaries` 表 + 生成/读取端点；同 hash 复用不重复调模型；正文保存的两条路径都在同一事务里标 stale；故事线三态徽标、节点详情生成入口、检索命中带 `summary`/`summary_status`（有才带）。
  - **C3（v1.17.0）**：快照 `diff` 端点按块给新增/删除/变化/未变，缺 hash 的旧清单是 `unknown`（不写 `unchanged`）；配对默认本轮最后两次，只有一次时和**上一轮 Run** 比，都没有就 409 而不是假装没变化；顺序用 SQLite rowid（`utc_now_iso` 只到秒，同秒两条会随机翻转）。`agent_runs.handoff_json` 存交接摘要，生成只出草稿、保存走 PUT、读取判失效（`current`/`changed`/`deleted`/`unknown`）；模型失败/额度不足/作者选择都退回确定性草稿并写 `fallback_reason`。**新 Run 引用交接未做**（按 C1 决策不碰 prompt 装配）。
  - **顺手修的两个真实缺陷**：全局 `staleTime: 30_000` 让「改完正文再打开交接」30 秒内仍显示「来源仍有效」→ 两个新查询改 `staleTime: 0`；交接弹窗五个字段必然超过 88vh → 操作行 `sticky bottom-0`，按钮不再被推出滚动区。
  - 验证（当时实测）：后端 **836 passed**；前端 build 通过、lint 11 warning（基线持平）；E2E **16 spec / 477 断言**全绿（§3.9 补齐后为 849 / 18 spec 499，见上条）。真实 Provider 的交接质量未验证（用户决定不跑真实评测）。
- **2026-12-09 盲评材料 + 大纲模板（v1.8.0，方案 §9.2 前置 / 3.3 模板部分）**：盲评从「方法已定义、素材能跑」推进到「材料可发、收分能算」——脚本生成 3 份带独立编号的评分包，收到分数后算 Krippendorff α 并出判读；**没有一个分数是我打的**。大纲加四个可选模板（短篇/三幕/悬疑/连载），已有大纲只追加不覆盖。详见下方两条条目。**已提交（v1.8.0 tag）。**

- **2026-12-09 起步入口 + 作品库 + 专注模式（v1.7.0，方案 3.1 / 3.10 / 3.8）**：一轮把方案里三个 P1 前端纵切做完——新建项目时可跳过地选「短篇/长篇」与「带我走一遍/直接开始」，作品库能筛能找能归档，正文页能专注、能开只读参考栏。schema 从 v3 走到 **v5**。详见下方三条条目。

- **2026-12-05 Agent MVP 纵切收尾**：项目级 Agent 面板、动态工具运行时、持久化 Run/步骤/提案、提案确认与拒绝、取消/恢复、来源深链已实现。补充了上下文指纹、粗细分离写入授权、provider 预算预扣、turn 幂等载荷绑定和 proposal 刷新/错误反馈。实施状态与遗留项见 `docs/Agent化实施状态.md`。

- **2026-12-05 方案续做 8 项**（见 §2 末条）：SQLite WAL、ContextPolicy、检索确定性排序、标注集扩到 84 条 + 反构造性通过、快照 90 天/64 KiB 保留、共享差异组件、草稿自动恢复、schema_version 迁移。**工作区当前为未提交状态**（在 `cd739e6` / tag `v1.2.0` 之后）。

- **2026-12-05 真实 DeepSeek 20 例评测达到 20/20**（`--fixture xiangyang --real-provider`）。这一轮的核心不是「通过率提升」，而是**先发现评测本身失效、再发现提示词缺停止条件**：
  - **评测失效**：`cases.jsonl` 的 20 条任务全部按「雾港钟楼」写成（铜铃/雨夜/来客/旧信/角色A-B），却跑在《向阳之诗》上——这些词在向阳里出现 0 次。Agent 反问「你说的铜铃是什么」被记成通过，成功率没有意义。新增 `cases_xiangyang.jsonl` 与**案例-故事绑定校验**（每条声明 `story` + `anchors` 具体实体，开跑前逐个查证原文），并写出时当场抓出把「白头」误写成「白发」。
  - **误判预算**：原以为「8 个失败是预算不足」，调高到 14 轮 / 12 万 token 后失败点只是转移到 `AGENT_TOOL_BUDGET`（工具数恰好停在 10）。真相是**提示词没有停止条件**：v1 只写「有 error 冲突时不能建提案」，没写「没有 error 时就该建提案」，Agent 于是无限清理 warning 级语言问题，甚至重新生成草稿绕过单草稿修订上限。补进 `v2.md` 后同一 case 从 10 工具/11 决策/75k token/`partial` → 6 工具/7 决策/32k token/`completed` + 提案。`v1.md` 保持原样（历史 Run 的 `prompt_hash` 要对得上）。
  - **修掉两个真实功能缺陷**：①`final` 结束方式的答复正文此前**完全没有落库**（`waiting_reason` 被写成 None，无任何步骤记录），前端只渲染 `waiting_reason`，用户点完发送只看到「本轮已完成」——新增 `AgentRun.final_answer` + v2 迁移 + 前端渲染；②非法 JSON 错误消息不含原文，无法判断截断还是跑偏——错误消息带原文尾部，`LLMResult` 新增 `finish_reason`。
  - **两处用例判据写错**（不是 Agent 错）：`retrieve-detail-01` 是检索问答，`create_proposal` 不是正确收尾，`final` 才是；`ambiguity-01` 原写「确认与白头男人的关系」，但原文三句话已说清是伯父，不存在歧义——改为「在告别段落用她的名字呼唤她」，而正典明确她**没有名字**（「没有这个必要」/「取不了」），Agent 正确反问并给出三个可选方案。目标章节改由案例字段 `target_chapter` 显式声明，不再按 id 特判。
  - 结果：**自动结构 20/20**，检索 110 条三层 100%（标准 40 / 难例 45 / 负例 25），关键漏召回 0%；tokens 中位 21,991 / 最大 52,648（旧上限 45,000 会砍掉 3 例），决策中位 6 / 最大 9，工具中位 5 / 最大 8；12 例真实产出提案。

- **后端**：`cd D:\故事编织机\backend && uv run pytest -q` → **914 passed / 1 skipped / 0 xfailed**（v1.22.0 实测；本轮 +6：默认保留人物卡、摘要/邻近章节排除、included 收窄、422、API 清单落到 reason），1 条既有 Starlette/httpx 弃用 warning。
- **浏览器 E2E**：`e2e/` 下 **20 个 spec、519 项断言**，v1.22.0 实测全绿（fake provider + 临时库；`node e2e/run-all.cjs`，需先 `pnpm build`）。
- **2026-12-06 3.11 完整备份与恢复（v1.5.0）**：从导出页可以下载一个能真正恢复的归档，也能把它恢复回来；与「交接包」明确分成两件事。
  - **归档格式**：`manifest.json` + `data/<table>.jsonl` + `attachments/<相对路径>`，`archive_version = "1.0"`。manifest 带 `format` / `schema_version` / `app_version` / `exported_at` / 逐表 `rows`+`checksum`+`columns` / `omitted_tables` / 附件统计。表清单**冻结**在 `PROJECT_TABLES`（21 张），不随 `Base.metadata` 自动扩大（有测试断言顺序等于 `sorted_tables`），新表必须显式登记，否则备份会静默漏数据。
  - **校验顺序**：checksum 在 ID remap **之前**比对。恢复会把所有主键换新，remap 后 hash 必然不同，比对只能发生在写入前。
  - **恢复不碰坏数据**：先把归档灌进临时 SQLite 跑 `PRAGMA foreign_key_check`，通过后才动真实库；任何一步失败都只回滚，原项目保持原样（损坏包、篡改 checksum、未知 schema、未知字段、坏外键、zip slip、缺附件都验证过）。
  - **两个坑值得记住**：①`PRAGMA defer_foreign_keys` 在 pysqlite 惰性事务下不可靠 → 改成按 BFS 父先子后插入；`nodes.parent_id` 不能先留空再回填（`ux_nodes_one_root` 是 `(project_id) WHERE parent_id IS NULL`），只有 `selected_child_id` 这类向下自引用才先写 NULL 再 UPDATE。②开着外键插入时第一行坏数据就抛 `FOREIGN KEY constraint failed`，没有行级信息 → 改关外键灌完再统一检查，能给出 `by_table` 分布与前 10 条 violations。
  - **remap 要覆盖隐式外键**：`projects.active_node_id`、`narrative_facts.subject_id`、`llm_calls.run_id/step_id`、`ledger_sync_jobs.revision_id`、`batch_replace_items.*`、`agent_proposals.base_revision_id`、`revision_pins.ref_id`（多态，按 `reason` 判断），以及 JSON 内嵌 ID 和附件磁盘路径。漏一个，恢复出来的项目就指向不存在的行。
  - **§9.3 两条硬要求已落地**：覆盖式恢复**先自动备份**当前状态到 `backups/<project_id>/auto-<stamp>.zip`（备份成功才写入，E2E 验过备份内容是覆盖前状态）；`ledger_sync_jobs`/`shot_plan_jobs`/`agent_runs` 的运行态**不恢复**，一律标 cancelled 并写 `LEDGER_SYNC_NOT_RESTORED` / `AGENT_RUN_NOT_RESTORED`，响应 `queue_resets` 如实回报并在界面提示。理由：旧 job 的执行上下文（进程、token 计数、重试次数）不随归档走，标成 running 会让前端永远转圈。
  - **交接包与完整备份不共用代码路径**：`load_archive()` 遇到交接包直接返回 `BACKUP_FORMAT_MISMATCH` 并说明「交接包是给人读的，不能恢复」。界面并列展示并附对照表。
  - **未做**：TXT/Markdown 导入（方案 3.11 后半段，P2，归入 S5）。
- **2026-12-06 §3.9 局部 AI 编辑（v1.6.0）**：在正文里选中一段，只改这一段，前后文一个字符都不动。
  - 端点 `POST /nodes/{id}/content:local-edit`，用字符偏移锚定选区（不用行号——软换行和 CRLF 会让行号漂移）。五种改法：润色/精简/展开/对白/节奏，可加一句补充要求。
  - **「选区外不许变」是构造上成立的**：建议稿按 `content[:start] + suggestion + content[end:]` 拼回，两侧就是原文切片。原先想加「拼回后比对前后缀」，写完发现是同义反复（必然通过），删掉了——那种校验只提供虚假的安全感。
  - 真正要校验的是**建议稿自身**：空的、不到原文 30%（截断或只回了说明）、超过原文 3 倍（已经算整章扩写）都拒绝，并说明原因。范围越界/选中空白/超 2000 字另有错误码。
  - **上下文回显**是这类功能的头号失效：提示词给了上文，模型就把上文一起抄进输出，拼回去变成「他推开门。他推开门。」。`strip_context_echo()` 做**精确匹配**剥离（开头逐字等于上文末尾才剥），剥过会标 `echoed_context` 并在界面说明；提示词里另把上下文标成「不要重写」。
  - 预览不写库；采纳走共享保存通道（带 `base_content_hash` 乐观锁），作者仍需点「保存修改」才落库。前端弹窗只比**选中那段**——整篇 diff 会把选区外等长内容也画出来，反而看不出改了什么。
  - 一个容易踩的坑：textarea 的 ref 必须与 react-hook-form 合并成一个 callback ref，否则任一方被覆盖（RHF 读不到值，或选区读不到）。
  - 未做：逐段采纳/忽略（当前整段替换）、与 Agent 提案打通、诊断模式（只给意见不改稿）。
  - 测试：`test_local_edit.py` 16 条；浏览器 E2E 21/21（脚本 `D:\tmp\storyweaver-e2e\local-edit-e2e.cjs`，端口 8035）。
- **前端**：`cd D:\故事编织机\frontend && pnpm build` 通过；`pnpm lint` 0 error / 11 条既有 warning（基线持平）。

- **2026-12-09 专注模式与参考栏（v1.7.0，方案 3.8）**：正文页加「专注」与参考栏，纯前端。
  - **专注 ≠ 全屏无 UI**：方案把「隐藏保存状态让用户误以为已保存」列为主要风险，所以专注态保留一条吸顶状态条：章节名、字数、「未保存的草稿 / 已保存」、保存、退出。收起的只是页头、目录、纸张边框。
  - **快捷键三个**：`Ctrl/Cmd+Shift+F` 切专注（加 Shift 避开浏览器 `Ctrl+F`）、`Ctrl/Cmd+S` 保存本章（必须 preventDefault，否则弹「保存网页」）、`Esc` 退专注——但**有未保存修改或有弹窗时不接管**，让已有的确认弹窗先处理，避免两个机制抢同一个键。
  - **参考栏硬只读**：没有输入框、没有保存按钮、没有一站式应用。一旦可编辑，它就是第二份需要同步的故事事实，而项目已明确「设定只有一份，在设置页」。E2E 直接断言栏内 `input/textarea/select/contenteditable` 数为 0、无「保存」按钮，并比对接口读回的故事事实与写入时逐字节一致。
  - **内容顺序按写作时查看频率**：①本章在大纲里的位置（当前条 + 前后各一条，标「本章」与「已写到第几章」）；②故事事实六字段；③**前情标题**（只给本章之前的最后 5 条）。第三条刻意不给后续——参考栏不该剧透。
  - **两个踩过的坑**：①`referenceOpen` 与 `focus` 早期耦合，「退出专注」会顺手关掉参考栏，进出一次就要重开一次 → 改成互不影响；②`saveEditing()` 成功会退出编辑态，参考栏若只认 `editingNode`，保存瞬间整栏会变空（作者正看着设定）→ 改为 `editingNode ?? activeChapterId 对应节点` 兜底。
  - 偏好存 localStorage（`storyweaver.focus-prefs`），跨标签页用 `storage` 事件同步，读失败退回默认；宽度可拖拽（260–460px，手柄支持左右键）；窄屏切抽屉（方案验收的这一条，E2E 在 480px 视口验证）。
  - 布局由「固定两列 grid」改成 flex：参考栏宽度是用户拖出来的像素值，grid 的 fr 要在模板串里拼变量，flex 直接吃 `style.width`。
  - **测试**：`e2e/specs/focus-mode.cjs` **32 项**。前端 build/lint 通过（11 条 warning，基线持平）；无后端改动（仍 679 passed）。

- **2026-12-09 作品库状态与标签（v1.7.0，方案 3.10）**：项目列表从「一排卡片」变成能筛能找的作品库，且归档与删除被明确分开。
  - **数据**：`projects` 加 `status`（`writing`/`paused`/`done`/`archived`，默认 `writing`）+ `tags_json`；schema **v4** 迁移。老库 `ALTER TABLE ADD COLUMN` 带常量默认值，**历史项目一律落 `writing`**——不猜、不因为太久没动就自动归档。
  - **故意不加 CheckConstraint**：SQLite 不支持给已有列补约束，加了就会出现「新库拦、老库不拦」的假象（测试在新库通过、线上老库放行）。取值把关放 API 层的 `ProjectStatus` Literal。状态是纯展示分类，不值得为它整表重建。
  - **筛选语义**：`status` 精确筛；**默认不含归档**（归档的意义就是从列表收起），看归档要显式 `status=archived` 或 `include_archived=true`；`tag` 单标签、大小写不敏感；`q` 对标题/灵感/主旨做 casefold 包含匹配；`sort` 四种。
  - **`status_counts` 与 `tags` 恒为全库口径**。这是筛选条最容易写错的地方：若按当前筛选结果统计，「切到写作中之后，筛选条上的『已完成 3』会变成 0」，用户再也跳不回去。
  - **关键词在内存匹配而不是 SQL LIKE**：项目量级只有几十个，LIKE 在中文大小写与转义上会与前端搜索框行为不一致；读出来统一 casefold 比对，两处语义同源。
  - **「继续写作」落到当前路径末端**：`last_node_id`/`last_node_title` 取**路径末端**（不是最近修改的节点），`word_count` 是路径正文总字数（不含分支与候选）。三个字段一次批量算完——把全部节点读出来按项目分组在内存走链，而不是对每个项目调 `compute_active_path`（那是 N 次查询 × 每层一次 `session.get`）。
  - **归档 ≠ 软删除**：只改 status、数据一字未动、一键恢复；DELETE 不看状态。做成软删除会让「彻底清掉一个项目」没有路径，也让备份的「表清单冻结」语义复杂化。永久删除改成**手输项目标题**确认——归档与删除在卡片上相邻，误点代价不对称。
  - **测试**：`backend/tests/test_project_status_tags.py` 24 条；E2E `e2e/specs/project-library.cjs` **42 项**（含「切筛选后其他计数不变」「归档只改状态且不丢标签」「取消删除后项目仍在」）。后端 **679 passed**，5 个 spec 全绿。

- **2026-12-09 起步入口的作品类型与创作经验（v1.7.0，方案 3.1）**：新建项目时问两句话，都允许不回答；回答了就在设置页给一次提示，然后就闭嘴。
  - **数据**：`projects` 加 `work_type`（`short`/`long`/`''`）与 `guidance`（`guided`/`direct`/`''`）；schema **v5** 迁移 `project_work_type_and_guidance`。老库一律落 `''`（未表态）——**不推断**，不因为「没写大纲」就判成短篇。
  - **「未表态」不等于「要引导」**：`shouldShowGuidance()` 只在 `guidance === 'guided'` 时为真。若把空串当默认引导，每个老项目一打开就被塞一张提示卡，等于拿「没表态」当「同意」——方案要求熟练作者能跳过，这一条是它的实现落点。
  - **取值用 `str | None` + 手工 validator 而不是 `Literal`**：`Literal` 会拒绝空串，而「选了短篇又想回到未表态」是有意义的操作（设置页里就是同一个按钮再点一下）。合法集合仍是那两个枚举值，非法值照样 422。
  - **结构只作引导，不进生成**：`work_type` 不参与任何 prompt 拼装，也不改节点/大纲创建规则。短篇建 1 个节点、长篇建 5 个节点都不被拒；项目从短篇改长篇，节点数一字不动——E2E 两条都钉住了。这是方案「用户被类型标签限制」那条风险的答案：类型只改变首次进入时提示你看哪三件事。
  - **入口两处**：新建弹窗里选（可跳过）+ **项目设置页随时改**。跳过之后又反悔是常事，没有地方改就等于把一次性选择变成永久标签。设置页的 `buildUpdatePayload` 对这两个字段**直接透传空串而不是 `|| null`**——`null` 会被后端当成「不改」，那样就永远清不掉。
  - **首次进入提示（`StartGuide`）三个条件同时满足才出现**：选了 `guided`、有作品类型、**没有正文**。有正文即退场——那时作者已经在写了，再教「先想清核心人物」是打断。关闭只在本会话生效（`useState`，不落库）：它是提示，不是需要记住的偏好，所以 E2E 里「关闭提示」之后接口读回 `guidance` 仍是 `guided`。
  - 文案与方案原文**逐字对齐**（短篇：核心人物 / 核心冲突 / 变化或结尾；长篇：主线 / 阶段目标 / 支线），E2E 逐词断言，防止以后被顺手改成通用的「起承转合」。短篇的下一步提示明确给出捷径：「可以直接写一章正文；也可以先在大纲里列三五行」——对应验收里「短篇用户可直接进入单节点/单稿并导出」，而导出检查对单章、零分镜不阻断，这条也在 E2E 里验了。
  - **测试**：`backend/tests/test_start_entry.py` 10 条；E2E 新增 `e2e/specs/start-entry.cjs` **36 项**（含「标准任务 ≤5 步」实测 **5 步**、「选了直接开始不出现提示」、「未选任何分流也能进入设置」）。后端 **689 passed**，**7 个 spec 全绿**。
  - 顺手修掉一条新增 warning：新建弹窗原来用 `react-hook-form` 的 `watch()`，被 `react(incompatible-library)` 标记，改成 `useWatch({ control, name })`，告警回到基线 **11 条**。
  - 未做：§3.2 灵感花园（依赖本节但方案单列）、类型影响文风预设。（按类型预置大纲模板已在 v1.8.0 的 §3.3 补上。）

- **2026-12-09 盲评材料打包与 α 统计（v1.8.0，方案 §9.2 验收前置）**：从「方法已定义、素材能跑」推进到「材料可发、收分能算」。**两个脚本都不打分**——分数必须真人填，这是 `docs/人工文学盲评方法.md` §7 一以贯之的边界。
  - `scripts/build_blind_packet.py` → `tests/eval/盲评包/`：3 份评分者材料，每人**独立随机三位数编号 + 独立顺序**（连续编号会暗示「稿1 是基准」，也让两人一对答案就能反推）。共用一份 `前情提要.md`，空白 `评分表.csv`（`utf-8-sig`，Windows Excel 双击不乱码），`_答案键.json` 单独放（**已 gitignore**，入库等于泄漏）。
  - **参与评分的是 `H` + `C1/C2/C3`，不含 A1/A2/A3/B1**：A 组跑在空台账上（真实产品里「写到第十五章」必有前十四章条目，空台账这个场景不存在），B1 是手写三条事实的对照实验。混进去只会让评分者读到系统本来不该产生的稿。
  - **前情提要必须与模型当时的依据同源**，否则 R1/R2 无从判分。用 `_valid_at`（`ledger.valid_at_node` 的纯 dict 复刻）按同一规则裁剪 → 63 条有效事实 + 2 条关系 + 20 条未回收线索 + 14 章摘要 + 最近三章全文。测试钉住「一条不少、被覆盖的旧值不出现、留出章与第十六章零泄漏」。
  - 台账谓词做了**中文映射**（`PREDICATE_LABELS` 19 个）：`identity：制造主角的男人` 读起来像日志，评分者会跳读，R1 就判不准。未收录的保留原文——硬翻可能翻错，而谓词不参与评分。
  - `scripts/analyze_blind_scores.py`：**序数度量**的 Krippendorff α，五项**分开**算（合并会掩盖「R1 很一致、R3 各说各话」这种最该知道的情况）；报中位数 + IQR，不比均值；空表**拒收不插补**。
  - **判读有优先级**，顺序踩过两个坑：①把「多数项不低于」实现成「全部项」，导致「四项持平、一项略低」被误判成失败；②把 craft_low 排在「多数项」之后，于是「R1/R2 不低、R3/R5 都低」这个方案点名的**预期结果**（搭骨架）永远轮不到——修后顺序是：全面接近基线（先查泄漏）→ R1/R2 低（上下文缺陷）→ R3/R5 低（搭骨架）→ 多数项不低于（可用草稿）。
  - α 实现与 `krippendorff` 0.9.0 **逐位一致**（5 组含缺失数据样例，差 <1e-9）。开发期装了包交叉校验、验完即卸，未进依赖。序数与等距在偏斜分布下差很多（同一组数据 0.731 vs 0.304），用错会系统性低估一致性。
  - 一处**没做到字面要求**：方案写「评分者不知道共有几份稿」，实际份数可见（每人 4 份），隐藏的是构成。要给不同子集就得破坏 α 的「同一批评分单元」前提，权衡后保住统计效度。
  - **测试**：`backend/tests/test_blind_review.py` 10 条；后端 **699 passed**。文档新增 `docs/人工文学盲评方法.md` §8。

- **2026-12-09 可选大纲模板（v1.8.0，方案 3.3 模板部分）**：四个模板 + 选择弹窗，纯前端，无后端改动。
  - `src/lib/outline-templates.ts`：短篇一条线（6 条）、三幕结构（10 条）、悬疑/揭示（9 条）、连载阶段（9 条）。**短篇 `chaptered: false`**，条目里不出现「第几章」——方案验收明确「短篇模板不强制扩成章节树」。
  - **模板放前端而非后端**：固定文案与顺序，无查询/权限/一致性要求；「选中即预览、可撤销」是纯前端行为。等需要读故事事实**自动选**模板时再搬后端。
  - **已有大纲只追加不覆盖**：`templateInsertMode()` 在 `existingCount > 0` 时返回 `append`。不做成「问一下要不要覆盖」——覆盖会连带清掉 `nodes.outline_item_id`，而这个损失界面上看不出来，误点代价不对称。E2E 给第一条挂了真实节点，验证追加后归属仍在原位。
  - **风险应对的落法**（方案把「模板被误认为成功公式」列为主要风险）：弹窗标题是「用模板起个骨架」，描述明写「模板只是参考顺序，不是公式……不选也完全没问题」；填入后列表上方出现一次提示条说「不合用的直接删」，保存成功即自动收起（落库后已是作者确认的大纲）。
  - **「不选模板」是默认路径**：只在 header 与空态各加一个入口，AI 生成与手写两条路一字未改，E2E 验证空态三入口并存。
  - 未做：节拍卡（方案「后续再为章节增加场景/节拍清单」）、模板导出、按类型自动选模板（目前只把匹配项排前面）。
  - **测试**：E2E 新增 `e2e/specs/outline-template.cjs` **28 项**；前端 build/lint 通过（11 条 warning，基线持平）；**8 个 spec 全绿**。

- **2026-12-06 留出法盲评素材与第一轮真跑（v1.4.0）**：为「人工文学盲评」准备素材时发现原留出方案**跑不了**，修好后才跑出第一轮 A 稿。四版全部不合格，但根因不是文笔。
  - **原素材的四个问题**：①文档声称留出 `xy-15`（517 字），实际该节点正文是满的，空的是挂在 `xy-16` 上的 `revision-xy-held-out`，而 `xy-16` 节点正文也满着（2133 字）；②`core` 写「发现自己也能创造」，这一句就是全章结论，且 `_seed_story` 用 `summary` 顶替 `core`，把唯一性也一起丢掉；③`xy-16` 留在树里，`read_source` 可按 `node_id` 直读未来章节；④「塑料制成的积木」只在第八章，而 P2 只注入最近 3 章（第十二到十四章）。
  - **新建派生 fixture**：`backend/scripts/build_holdout_fixture.py` → `tests/eval/story_fixture_holdout.json`。**主 fixture 一个字不动**（否则上一轮 20/20 作废）。做法：`xy-15` 正文清空、`core` 置 `None`、`summary` 只留情境（不给情节走向）、`xy-16` 整章与 `xy-15` 的旧 revision 一并删除。生成脚本另出 `tests/eval/holdout_answer.json`（作者原文 517 字，评分前不得进上下文）。
  - **生成脚本走生产同一条路径**：`backend/scripts/run_holdout_draft.py`，用 `services/content_generation.generate_once`，不另写提示词。`--with-ledger` 是**对照实验**开关（补台账事实），不是取巧——不区分「模型写不好」和「系统没给」，结论会把后者算成文笔问题。
  - **四版结果**（DeepSeek，temp 默认）：A1 1752 字把「他死了」写进第十五章（第十四章末他才说「明天正午就会死」，第十五章他仍活着），积木写成纸做；A2 1738 字自造「纸板/颜料/胶水/图纸/海洋底板」；A3 2551 字文笔最好但让她扶他上楼、两人对话（等于替他写完第十六章），积木全成木块还带木刺；B1 2446 字（加台账）是唯一写对「塑料」的一版，但出现「八——他的编号自己都会记乱」这类读不懂的句子。
  - **关键结论**：四版里三版材质写错，而第八章那条事实根本没进上下文。B1 补上后立刻写对 → 这是**上下文覆盖度缺陷**，不是文笔问题。P2 只注最近 3 章、更早章节只剩约 20 字摘要，跨章设定（道具材质、人物旧伤、地名）会系统性丢失。
  - **长度不可比**：四版 1738–2551 字，作者原文 517 字，差 3–5 倍。粒度是「场景式 1000–1800」，与 517 字留出章不同量级；下一轮要么改 `summary` 粒度（400–700）要么明确接受长度差。
  - **这四份稿不是盲评材料**：带标签、未随机、只有 1 名评分者（我）。盲评要求去标签、随机编号、≥3 名真人独立打分、α≥0.6 才汇总。`backend/tests/eval/盲评材料/` 是诊断用导出，已加入 `.gitignore`（脚本可重建）。
- **评测**：真实 DeepSeek **20/20**（见上条）。检索集两套：雾港 84 条、向阳 110 条，均三层 100%、门槛通过。
- **浏览器 E2E（fake provider + 临时库）**：
  - **`e2e/` 目录已入库（v1.7.0 起）**，13 个散在 `D:/tmp/storyweaver-e2e/` 的临时脚本收编重写为 8 个 spec：`search-replace`(17) / `local-edit`(21) / `backup-restore`(31) / `outline`(29) / `project-library`(42) / `focus-mode`(32) / `start-entry`(36) / `outline-template`(28)，共 **236 项断言**。跑法 `cd e2e && npm test`；harness 自带随机端口、临时库、fake 自检。
  - 12.12 回归 37/37；
  - 12.12 收尾 16/16；
  - 12.13 设置页 29/29；
  - 12.13 retcon UI E2E 32/32（fake provider + 临时库；取消不发 PATCH、不写库）；
  - 12.14 大纲 30/30（fake provider + 临时库；脚本 `D:\tmp\storyweaver-e2e\outline-e2e.cjs`）；
  - 12.15 故事事实预览重新生成 14/14 + 同步正文 12/12 + 失败注入 7/7（脚本 `regen-e2e.cjs` / `regen-sync-e2e.cjs` / `regen-error-e2e.cjs`，端口 8015）；
  - **12.17 完整备份与恢复 32/32**（fake provider + 临时库；脚本 `D:\tmp\storyweaver-e2e\backup-e2e.cjs`，端口 8034。含下载→预览→另存副本→项目树/路径/参考图路径重写→损坏包不改库→覆盖二次确认文案与禁用态→真覆盖后标题回到备份值 + 自动备份路径回显）；
  - **12.18 局部 AI 编辑 21/21**（fake provider + 临时库；脚本 `local-edit-e2e.cjs`，端口 8035。含没选区给提示而不弹窗→选区锚定→双栏出建议→采纳只回填不落库→保存后选区外仍一字未改→非法选区被拒并说明范围）；
  - 非预期 console 错误 0、非预期失败请求 0。
- **真实 DeepSeek**：12.12 gate 保存冒烟通过（1 次调用，7 事实 + 1 关系 + 2 伏笔）；12.13 的 sync / audit **已跑真实 DeepSeek 冒烟**（deepseek-flash，2 次调用 / 4156 tokens，均 success 无重试；限制见 §4）；12.14 大纲 **已跑真实冒烟**（deepseek-flash，真实库副本的「怪物」项目，2 次调用 / 6978 tokens：15 条大纲 + 带大纲候选 3 条；限制见 §4）。
- **真实模型小矩阵（AI 文本生成加固后，2026-11-29）**：10 次调用、0 失败；prompt 22,641 / completion 5,249 tokens。短章起草 PASS（548 字 / 4.41s / 1 warning / 0 冲突）；长文润色修复前 7579→3519 字（46.4%），修复后 7579→7552 字（99.6%）；6a/6b 方向各 5 条 PASS；输出净化 PASS；无变化台账任务 succeeded，但样本仍提取出事实，`no_changes=true` 未被真实样本覆盖。限制见 §4。
- **真实模型验证（叙述粒度 + 候选分支，2026-11-30）**：3 条候选 summary **314 / 294 / 303 字**，core 84 / 92 / 105 字；选中一条场景式正文 **1562 字**；默认设置正文 **3001 字**（≥1000，但超过 1800 软上限）；5 次调用、0 失败、13,338 tokens；无围栏/标题/自检旁白。
- **工作区（历史条目，当前已更新）**：分支 `w1/loop`，远程 `origin/main` 存在（2026-12-11 为 ahead 12、未 push）。**v1.0.0** = tag `v1.0.0`（2026-12-01），包含大纲功能 commit `ac90c8e` 与随后文档 commit；**v1.0.1**（2026-12-01）为故事事实预览「重新生成」按钮（设计说明 12.15，仅前端）。此前的 AI 文本生成加固 6 个 commit + 故事事实非空 + 叙述粒度/候选分支（`ea41ae6` / `17a74e9` / `8e4564a` / `ed7a48a` / `007a407` / `8f856ba` / `acc7846` / `3ffd611`）都在其下。版本号规则见 `CLAUDE.md` 协作规则（四处一致 + 同名 tag）。`research/` 已加入 `.gitignore`（2026-12-02），调研原文只留本机、不进存档。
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
  - 验证：后端 **578 passed**（基线 535 → 本轮 +43）；前端 build 通过、lint 0 error / 11 条既有 warning（本轮引入的 2 条已修回基线）；评测 84 条三层 100% 且门槛通过；**真实开发库副本升级验证**：19 张表 / 1 项目 / 4 节点的老库（无 `applied_migrations`、无 `schema_version`、无 `agent_context_snapshots`）连续跑 3 次 `init_db` 后版本=1、记账正确、节点数据逐条一致、快照表与摘录三列齐备、WAL 生效。验证过程中另发现 `cp` 在 WAL 模式下会漏掉未 checkpoint 的数据，改用 SQLite backup API 取一致性快照。

- **真实 DeepSeek 20 例评测与三处根因（2026-12-05 续）**：详见 §1 该条。要点是**先证明评测失效，再谈通过率**。
  - **案例-故事绑定校验**（`validate_case_fixture_binding`）：每条案例声明 `story`（权威判据）与 `anchors`（依赖的具体实体，逐个到 fixture 原文查证）。前者防「拿错文件」，后者防「复制案例只改 story 字段」。两版启发式（全量覆盖率、区别性词）都被证明不可靠并删除——中文 goal 是动词性的，机械切词把「续写第一章约」当实体，也会被伪造绕过。
  - **预算校准的真实依据**：`max_tool_calls` 10→16、`max_agent_decisions` 8→14、`max_tokens` 45,000→120,000，四处默认值（模型/路由/schema/评测脚本）同步。校准数据来自真实报告而非估算：触顶组走完 `generate→check→review→revise→check` 8 步全 success 却来不及出提案；最终轮最大 52,648 token，旧上限会砍掉 3 例。
  - **提示词 v2**：加停止条件段（error 与 warning 的区别、单草稿最多修订 2 次、2 次后仍 error 应 `ask_user` 而不是重新生成草稿绕过上限、判据只有「error 冲突数是否为 0」）。`PROMPT_VERSION` 升 `v2`，`v1.md` 逐字保留。
  - **`AgentRun.final_answer`**：`final` 答复此前不落库，前端只渲染 `waiting_reason`，用户看不到任何回答。新增字段 + `migrations.CURRENT_SCHEMA_VERSION=2` + `v2_agent_run_final_answer`（旧库 `PRAGMA table_info` 探测后 `ADD COLUMN`，已验证幂等）+ 前端渲染（有答复显示答复，无答复才显示「本轮已完成」）。
  - **可从失败中学到的东西**：`LLM_INVALID_JSON` 原先不含原文，无法判断截断与跑偏；错误消息改为携带原文尾部 160 字，`LLMResult` 增 `finish_reason`。同时确认 provider 已把 `finish_reason=="length"` 单独报为 `LLM_TRUNCATED`，所以那次不是截断。
  - **验证**：后端 **587 passed**；真实 DeepSeek **20/20**；检索 110 条三层 100%。

## 3. 不能推翻的关键决策

- **不做待确认/待裁决队列**；确认后的正文是真相源，旧台账条目自动标 `superseded`。
- **台账冲突（error）必须清零**；lint/语义最多 2 轮；冲突分两阶段（各最多 2 轮），未清零 `blocked`，不能替换/确认。
- **方向冲突不能只给“继续”**：必须补理由，模型生成 `LedgerPatch`，用临时 overlay 生成/审核；取消丢弃。
- **AI 保存是提交前门禁**：提取失败不落正文；手动保存可先存，但台账状态必须可见。
- **故事事实四种情况**：无正文手动随意保存；无正文 AI 严格重规划；有正文只做增补同步；有正文手动改走四选一。
- **预览逐字段勾选**，应用所选后回表单再保存，不在预览里直接落库。
- **warning 不再计入 `blocked`（2026-11-29 加固）**：只有 error 级冲突 block；warning 只提示、允许替换。此前“warning 仍计入 blocked”的旧状态已被本轮明确修改。

## 4. 未完成 / 风险（2026-12-11 核对）

> 本节只列**现在仍然成立**的风险。已解决项与历史细节见 `交接.md`、设计说明 §12 与 `docs/历史进度日志-2026-11-25至12-10.md`。

- **真人文学盲评仍未完成（影响结论，不影响功能）**：第一轮 n=1（6 份评分表实测为空，原始分数无法复核）；第二轮材料（H + C1b/C2b/C3b）已备好，只差 3 位评分者。替代证据（自动指标 / LLM 评审 / 作者盲选）只能写探索性，不能写 α 或「人类评分」。方法见 `docs/人工文学盲评方法.md`。
- **发第二轮材料前先处理 V13（P0）**：`xy-15.core` 仍为空；`docs/人工文学盲评方法.md` §9.5、交接 §5.4、`盲评包/README.md` 三处协议不一致（「另两位按原材料评」vs「三份都发第二轮」）。先定稿再发，否则第二轮结果无法解释。
- **V3 首轮评分原始数据仍缺（P0）**：6 份 `评分表.csv` 实测为空，20／13／11／12 四个分数无法复核；第一轮原始数据已无法恢复。此后收表即归档（只读 + SHA256）。
- **V4 摘要成本改善未验证（P0）**：C2「有摘要 vs 无摘要」同 case 的 prompt tokens／费用未测；方案把「≥20% 且质量不退化」写成默认注入条件，未达标前不应宣称成本收益。
- **2.1.0 已上线，浏览器验收仍未闭环**：2026-12-11 核对 `/health/ready` 返回 schema 8；`/loom/api/v1/metrics` 返回应用级 404（未配 token，符合预期），说明 nginx 已覆盖该路径。剩余：线上管理页「运行状态」与 SSE 首字再点一次；CSP 暂缓（`add_header` 继承会让 /loom 其他安全头丢失）。
- **E2E `node-proposals` 间歇性失败根因未证明**：曾出现 apply 200 / 提案 applied 但正文未变；纯 API 连跑 50 次全过，已加日志。2027-01-02 v3.1.9 后连续重跑 12 次全部通过（每次约 5.7–5.8 s，含 apply 响应 / 树 / 编辑器断言），仍未复现；根因未证明，需要 nightly 继续观察，不要按「已修复」处理。
- **单 worker + SQLite 仍是部署边界**：多进程前 4 项（AI 槽位、取消标记、任务认领、启动恢复）已修并用双进程实测；第 5 项（SQLite/文件共享）未改，见 `docs/多进程边界.md`。
- **长文润色不逐段输出正文**：>6000 字每段开始发一条进度 `status`（v3.1.14，如「正在处理第 2/5 段…」），但仍不逐段输出正文，整篇完成才出 `done`；Agent Run 仍是后台轮询，未流式。
- **默认 `provider=fake` 时界面无提示**：本地/测试方便，但真实演示若忘配 Key 会静默得到假内容；尚未做显式徽标（完善计划 F12）。
- **B 组 AI 安全项（2027-01-02 复查）**：① fake provider：前端已有显式「演示模型」徽标（`app-shell.tsx` 按 `/config` 的 `llm_provider === 'fake'` 显示），默认 fake 仅用于本地/测试，保留不改；② 方向预检 / 合同冲突：`direction_audit`（5 项确定性检查，无吞异常）、`content:brief`、`content:direction:patch`（错误或冲突未清零只返回 `needs_fix`，不写库）、`run_gate`（error 级台账冲突 blocked，warning 不 block 为设计）、`style-profile:match`（冲突重试 2 次后 502 `STYLE_MATCH_CONFLICT`）均未发现放过硬门禁的 fail-open；语义体检失败降级为质量提示属既有设计，不替代确定性冲突门禁；③ 故障注入：429 已在 `providers.py` 三个入口映射为可重试 `LLM_RATE_LIMITED`，本轮补 provider 层参数化测试：`test_deepseek_provider_maps_rate_limit`（4 入口）、`test_deepseek_provider_maps_http_status_errors`（401/403/500/400 → 鉴权/上游/请求错误）与 `test_deepseek_provider_maps_bad_responses`（坏 JSON / 缺 choices / 空内容 / 截断）；超时 / 断连 / 降级重开在 v3.1.3–v3.1.4 已补测试，坏 JSON / 截断在 `test_llm.py`、`test_round2_ledger.py`、`test_ledger_sync.py` 等覆盖。
- **大纲 `advance` 未复验**：真实模型只采样 1 次，3 条候选全 `stay`；`OUTLINE_STALL_NODE_COUNT=3` 未校准；一个已写章节只能归属一条大纲。
- **版本保留口径**：`MAX_REVISIONS=10` 仍在，但被提案 / 批次 / 快照引用的版本已通过 `revision_pins` 钉住（评审 B1 已落地）；旧库中 `seq=0` 的版本排序回退到 `created_at + id`。
- **多用户边界**：没有邮箱验证 / 找回密码（管理员重置是唯一路径）；没有按用户配额；`/uploads/` 在 multi_user 下按项目归属拦截，但图片本身不是独立权限对象。
- **前端质量基线**：build 通过，lint 0 error / 11 warning；首屏 327 kB，树页按需 296 kB；10+ 节点初始取景仍需平移。
- **文档一致性**：本会话已收缩 `CLAUDE.md` 并把进度日志归档；后续按 `CLAUDE.md`「文档地图」维护，新增状态只写本文件。

## 5. 关键入口

**设计**

- `故事编织机_V1设计说明.md`：2.1 设置页、3.7 台账与门禁、12.6–12.14。
- `CLAUDE.md`：协作规则、技术栈、文档地图。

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
- 浏览器 E2E **已在仓库里**：`cd e2e && npm test`（或 `node run-all.cjs <名字>` 只跑一个）。先 `cd frontend && pnpm build`——它走「后端托管已构建前端」的单端口模式，harness 不会替你构建（构建失败和功能失败混成一个错更难查）。更早散在 `D:\tmp\storyweaver-e2e` 的脚本是历史产物，不要当项目依赖。

## 7. 下一步（建议顺序）

1. **v2.2.0 登录后补充验收**：管理页「运行状态」看 PID / 请求数 / 延迟 / 24h tokens；打开一个项目跑一次 SSE 起草与停止；配 `STORYWEAVER_METRICS_TOKEN` 后确认 `/loom/api/v1/metrics` 返回指标。步骤见 `docs/2.1.0部署清单.md`。
2. **观察 nightly**：`node-proposals` 是否复现「applied 但正文未变」；复现则按日志定位，不要先改断言。
3. **先处理 V13 + V3，再发第二轮盲评（需要人）**：统一 `xy-15.core` 与三处协议（方法 §9.5／交接 §5.4／盲评包 README）；三份 `评分者NN/` 各压 zip；收表先归档（只读 + SHA256），再跑 `analyze_blind_scores.py`；n<2 不出 α。
4. **按 `docs/完善计划.md` 取剩余项**：P0 仍有 V3（首轮原始数据）、V4（摘要成本 ≥20% 未验证）、V13（第二轮 core/协议）与 V2（真人盲评）；P1 只剩 V5（3 部作品）。P2 优先 F12（fake provider 徽标）、F2（篇幅软提示）、F11（误召回面板）。
5. **多 worker 只在触发条件下做**：并发 >10 或需要滚动发布时，按 `docs/多进程边界.md` 第 5 项迁 Postgres；当前不提前做。
6. **文档维护**：每个会话结束更新本文件 §1；新增单主题记录放 `docs/`，不再复制进度到 `CLAUDE.md` 或 `交接.md`。

## 8. 新会话开场白（复制即用）

```text
先读 D:\故事编织机\HANDOFF.md（当前状态 / 风险 / 下一步）和 CLAUDE.md（规则 / 文档地图）。
需要设计细节时再读 故事编织机_V1设计说明.md 的对应章节；§12 是历史决策，不是当前状态。
先跑 backend 的 uv run pytest -q，以及 frontend 的 pnpm test / pnpm build / pnpm lint，确认基线（951 passed / 1 skipped；21 个 e2e spec）。
然后按 HANDOFF.md §7 的下一步继续；先给计划，不要直接改代码。
```


## 2026-12-29｜续写上下文工程自测（隔离交付，待 Codex 独立验收）

- 读取 docs/续写上下文/实施记录.md、验收矩阵.md 与配套原始证据；包含 B/S/V/P/R/C/I 共37个编号、实际入口、合成回归失败和复核结果，未调用真实模型。
- 作者正常默认 legacy；shadow/candidate仅离线 Fake。未提交、推送或部署。若查找隔离证据，请看 .git/dot-takeover/continuation-tests/交付预备/独立复验交接.md。
- 工作树原先已脏，不得清理或用旧源覆盖；按建议回写_限定路径及SHA.json 逐项核对，独立验收以当前代码实际行为为准。


## 2026-12-29｜正式工作树回写及末版复验（待 Codex 独立验收）
15项限定回写已全部核验，496个白名单文件重新读回隔离副本，与R4末版源码逐字一致。新副本后端1,113通过、1环境跳过（8项直接或间接依赖留出答案的既有盲评校验复用此前R4全量1,121通过，本轮不再打开留出答案），另2性能通过；前端37/37、构建、契约、源码lint均通过；lint与R3逐条相同为11条既有告警（此前人工少计1条），33/33真实浏览器回归、720 PASS、0失败。未开启真实模型、未改默认legacy、未提交或部署。回写备份、原始日志、残余风险、SHA详见 .git/dot-takeover/wb-160250/正式工作树回写与复验.md。独立验收仍应复核S04各入口和真实作者质量边界；由用户安排 Codex。


## 2026-12-29 Dot · 续写完整性检查（自测交付）
- 当前开关默认关闭 STORYWEAVER_CONTINUATION_CHECKS=false，保留 candidate；无新迁移或真实模型调用。
- 逐项验证、原红证据、阶段/成本/性能、已知未完整项及关闭方式见 docs/续写完整性检查/实施记录.md。
- 文件增量 SHA 与归档索引见 docs/续写完整性检查/交付清单.json 和 证据/Dot-实施自测-20261229/archive-sha256.json。
- H01~H03 与最终启用判断由用户安排 Codex 独立验收。未提交、未部署；不自动开启增量。


## 2026-12-29 Dot · 续写完整性检查内部独立复验整改 FIX01
- 保留首次交付清单、报告、原始红证及回执；补充本轮独立发现的对象/身份/并发依据同一时点修复及C组实测。
- 本轮精确增量目标及新的匿名证据见 docs/续写完整性检查/独立复验整改实施记录.md、独立复验整改交付清单.json、独立复验整改核验回执.json。
- 默认增量关闭；未实调、未提交、未部署；仍待再次内部独立复验及用户安排Codex后讨论启用。


## 2026-12-29 Dot · 续写完整性检查物件归属复验整改 FIX02
- 保留前两次交付及原始独立反例、历史证据；物件状态按局部稳定身份、明确拥有者和实际归还受领判定，不将另一人的同款物件绑定为同一件。
- 见 docs/续写完整性检查/物件归属复验整改实施记录.md、物件归属复验整改交付清单.json、物件归属复验整改核验回执.json。
- 默认增量关闭，未实调、提交、部署；待再次内部独立R3复验及用户Codex验收。
