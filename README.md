# 故事编织机

人机共创故事 → 设定集 → 分镜 → 交接文档的 Web 工作台。

一个人写长篇最难的不是「写」，是两件事：**记得前面写过什么**，以及**把稿子交给下一个人（画图的、剪片子的）时不丢信息**。这个项目把这两件事做成工具——故事树管「往哪儿写」，叙事台账管「前面发生过什么」，导出把结果变成能直接开工的分镜包。

V1 不生成音频、图片或视频；产出是可直接交给豆包 / 即梦 / 剪辑的「故事 + 分镜制作包」。

V2 补上两块：**多用户账号与管理员页**，以及**正文起草 / 润色的 SSE 流式输出**。

线上演示：https://cuijincheng.cn/loom/ （`multi_user`，需要登录或游客进入）

## 现在能做什么（v3.1.14）

按一条真实工作流走，10 个工作流页面，加上登录与站点管理：

1. **项目设置** —— 灵感、主旨、文风卡（7 板块 + 禁止项）、画风卡；故事圣经先 AI 生成、再由人改。
2. **大纲** —— 先用一句话一条铺完整部故事。一条大纲由多个节点共同完成，是方向不是锁死。
3. **故事树** —— 轻节点 + 3/4/5 个 AI 候选；「换一批」只替换同一批候选，选中后同父级未选的候选自动清理；画布可拖拽调宽、支持键盘操作。
4. **正文** —— 单章编辑 / 全篇阅读。AI 起草与润色都**先出预览再替换**，并改为 **SSE 流式**显示（首段通常在 0.5 秒内出现）；长文分段润色按段发送进度状态；支持停止生成。**局部 AI 编辑**按字符选区只改选中段；**诊断模式**只给意见不改稿。
5. **搜索替换** —— 全文检索 + 按节点安全替换（先预览、可撤销、留版本）。
6. **故事线** —— 长篇连续性只读视图：按当前路径、大纲归属、台账事实、伏笔组织。
7. **叙事台账** —— 事实 / 关系 / 伏笔三张表，版本化（被新版本 supersede，不物理删除），带冲突检测与语义体检。
8. **视觉设定** —— 人物 / 场景 / 道具卡：三视图提示词、锁定词、参考图上传与删除。
9. **分镜** —— 从当前路径一键拆镜。一镜 = 1 图 + 1 段旁白；拆分 / 合并 / 拖拽排序 / 旁白改写 / 提示词生成 / 门禁检查。
10. **导出** —— 检查 → Markdown 预览 → 导出 md / json / **交接包 zip**；另有完整备份与恢复、TXT / Markdown 导入（先预览章节映射，落库后可显式「纳入台账」）。
11. **账号与站点管理** —— 注册 / 登录 / 一键游客；管理员页可管理账号（角色、停用、改密、删除）、查看全部账号的作品、修改站点标题 / 公告 / 注册与游客开关。

此外还有：**快捷创作与断流恢复**（一句灵感直接生成开篇、末章「接着写」、重载后恢复未完成的试稿）、**作者偏好与优秀片段库**、**长章文学审稿**（每条意见须能在原文唯一定位）、**生成用量统计**，以及正文、流式与 Agent 起草默认启用的**新版按需检索续写上下文**（可回退 legacy）。

还有一条横线：**创作 Agent**（项目级面板）。任务 → 工具调用 → 待确认提案；正式正文只在作者确认后写入，取消 / 恢复 / 上下文快照对比 / 跨 Run 交接都在里面。

## 续写怎么选取前文

正文起草、流式起草和 Agent 起草默认启用新版检索。系统在当前分支和授权范围内选取近期原文、版本有效的章节摘要、相关台账与必要的远章片段。没有摘要时仍可检索原文。默认可裁剪材料共享 20,000 字符，完整输入软上限为 30,000 字符。润色沿用原稿优先的专用流程。

生成后展开上下文清单中当前节点的来源，可以看到「新版按需检索」或「新版选材异常，已回退旧版」。只有选材器发生可恢复异常时才自动回退。来源校验失败、缺少指定原文或必需内容超出模型窗口时停止发送。模型鉴权或额度错误不会切换供应商。需要手动回退时，在 `backend/.env` 设置 `STORYWEAVER_CONTINUATION_STRATEGY=legacy` 并重启后端，恢复新版设为 `candidate`。

另有一项默认关闭的**续写完整性检查**（`STORYWEAVER_CONTINUATION_CHECKS=false`）：开启后在写前补查会改变当前场景理解的历史依据，并在草稿引入新对象时反查；只作用于 candidate 续写及其对应的规则 / 语义审核，legacy / shadow 与润色不走该增量。受控试用时在 `backend/.env` 设为 `true` 并重启后端即可，设回 `false` 立即回到原有流程。

## 本地使用 MiniMax 的 DeepSeek V4.1 Flash（1214）

在 `backend/.env` 中配置以下变量，密钥仅填入本地的 `STORYWEAVER_MINIMAX_API_KEY`，然后重启后端。模板默认使用离线的 `fake`。模型名和窗口见 [MiniMax 中国区 OpenAI 兼容接口文档](https://platform.minimax.cn/docs/api-reference/text-openai-api)。

```dotenv
STORYWEAVER_LLM_PROVIDER=minimax
STORYWEAVER_LLM_MODEL=DeepSeek-Flash
STORYWEAVER_MINIMAX_BASE_URL=https://api.minimax.cn/v1
STORYWEAVER_MINIMAX_API_KEY=
STORYWEAVER_CONTENT_MODEL_WINDOWS='{"DeepSeek-Flash":1000000}'
```

## 改稿后怎么检查后文

在「正文」页保存已有章节的修改后，点击该章的 **检查后文**。页面对照最近一份非空历史正文，在当前路径的后续章节里查找旧称呼和相关情节。每章显示一处原句，可以手动换关键词复查。匹配结果可能漏掉隐含线索，也可能命中无关的同类事件。

查找在浏览器中完成。点击「预览局部修订」可以核对和编辑补充要求，点「生成建议」才会调用模型。采纳后仍是草稿，点「保存并同步台账」才写入正式正文。遇到其他窗口同时改稿时，可以在差异对照中核对最新版，继续手动合并。

## 四条设计线

- **写入线**：所有正文写入只走 `services/content_save.py`——乐观锁、版本记录、台账同步三件事绑在同一个事务里。AI 提案、局部编辑、导入都不另开路径。
- **上下文线**：`llm/context_pack.py` 按 P0–P3 装配上下文，每次生成都落一份 manifest：每个块来自哪、版本多少、内容 hash、为什么被丢弃（预算 / 作者排除 / 超出范围）。Agent 草稿与上下文快照共用同一份清单，所以「这次到底看到了什么」可以逐块核对。
- **审计线**：台账版本化（`superseded` + 有效时点），版本滚动只删**没有被引用**的旧版本；备份恢复会把全部 ID / 外键 / 附件路径重写一遍，损坏包不碰原库。
- **身份线**：`auth_mode=local|multi_user`。local 保持 V1 的单用户无登录；multi_user 用 Cookie 会话 + 服务端会话表 + `projects.user_id` 归属，越权访问统一 404。

## 关键取舍（为什么不是别的做法）

| 选了什么 | 为什么 |
|---|---|
| SQLite（WAL + busy_timeout） | 本地单用户，备份就是一个文件。当前规模换 Postgres 只增加部署成本，换不来这一阶段需要的能力。 |
| 自研 ContextPack + 关键词/结构化检索 | 难例 Recall@5 已 ≥0.80，方案里「向量召回」的门槛（<70%）没有触发。先让「读到的是对的那几段」可解释，再谈语义召回。 |
| 故事树是**线性规划树**，不是分支叙事 | 最终产物是一条线性视频；分支只是探索记录，不是多个结局。 |
| 一切 AI 产出**先预览、再应用** | 正文、设定、分镜、导入、交接都遵守；AI 不直接落库，作者永远有最后一票。 |
| 台账只增不改 | 事实被新版本 superseded，不物理删除——否则「第 3 章写过什么」就查不回来了。 |
| 交接包与完整备份是两件事 | 一个给人读（逐镜页 + 贴图规则），一个给系统恢复（JSONL + checksum + ID remap）。混在一起两件事都做不好。 |
| 会话用服务端 Cookie，不用 JWT | 需要「停用账号立即踢人」；scrypt + secrets 都是标准库，零新依赖。 |
| SSE 而不是 WebSocket | 生成只需要服务器 → 浏览器的单向推送；普通 HTTP 就能过 nginx，不必再维护一套双向协议。 |

## 验证

| 项 | 结果 |
|---|---|
| 后端 | `cd backend && uv run pytest -q` → **2082 passed / 1 skipped**（另有 2 条 perf 手动：`pytest -m perf`；2027-01-02 实测） |
| 浏览器回归 | `e2e/` 下 **41 个 spec**（fake provider + 临时库）；2027-01-02 全量 **41/41 通过（803 断言，0 失败；v3.1.5、v3.1.8、v3.1.11 后三次全量复跑，中间版本定向复跑 ledger-pending-review / storyline / quick-writing / outline）** |
| 前端单测 | `cd frontend && pnpm test` → **60 passed**（SSE / 行级 diff / 字数口径 / 后文检查 / 续写恢复 / 片段推荐 / 标题推导 / 完整性检查面板） |
| 接口契约 | `pnpm gen:api` 连跑两次输出 hash 一致；CI 用 `git diff --exit-code` 卡住漂移 |
| 并发压测 | 读 ~100–200 req/s；SSE 首字 p95 **5.0 s**（AI 上限 2）/ **1.1 s**（上限 8）；20 并发 0 错误；见 `docs/性能压测-2026-12-10.md` |
| 监控 | `/api/v1/metrics`（Bearer token，未配置则 404）+ 5 条告警规则；见 `docs/监控告警.md` |
| 检索对照 | 词法向量基线：标准 100% / 难例 95.6% / 负例 0%（tau=0）；见 `docs/检索对照实验.md` |
| 多进程 | 2 个真实进程共享库：`ai_max=1` 时并发 3.46 s ≈ 2×单次；跨进程取消 0.57 s；见 `docs/多进程实测-2026-12-10.md` |
| Web Vitals | 作品库 LCP 616 ms / CLS 0.000；树页 592 ms / 0.001（1 次 70 ms 长任务）；见 `docs/WebVitals-2026-12-10.md` |
| 前端 | `pnpm build` 通过；`pnpm lint` 0 error / 13 warning |
| 长篇性能 | 1000 章 + 1000 候选叶子（fake）：故事线 **76.3 s → 0.087 s（约 875×，v3.1.7 列查询与轻量路径）**、建卡候选 **77.5 s → 0.08 s（约 970×，v3.1.5 跳过必然重复的叶子重放）**、台账 **291 ms → 43 ms（SELECT 1,008 → 8，v3.1.6 轻量路径）**、大纲 **197 ms → 28 ms（SELECT 1,003 → 4，v3.1.8 轻量路径）**、续写预览 774 → 452 → 363 ms（SELECT 25 → 23 → 18，v3.1.4 上下文装配去重）、搜索 / 导出 / 台账 / 大纲 SQL 次数降 2–3 个数量级；正文页逐键重渲染 400 章 **31 → 6 ms**（memo 化阅读章节与目录）；见 `docs/性能重构记录-2027-01-02.md`、脚本 `backend/scripts/perf_longform_bench.py` |
| 数据库 | schema **v11**；项目表随归档冻结 |
| 线上 | `multi_user`；2027-01-02 已部署 v3.1.14，`/health/ready` 返回 schema 11（db / schema / uploads 均就绪）；模型配置沿用服务器 `.env`（`/config`：`deepseek` / `deepseek-flash`，见 `docs/3.1.14部署记录.md`） |

CI 分两条：`.github/workflows/ci.yml`（push / PR：pytest、前端单测与 build、OpenAPI 漂移）；`.github/workflows/e2e.yml`（每天北京时间 03:00 + 手动触发，跑全套 41 个 spec，用 fake provider 与临时库）。

**未完成（影响结论，不影响功能）**：真人文学盲评。其材料（3 份独立编号的评分包 + α 统计脚本）已备好，只差 3 位评分者打分。真实 Provider 20-case 已于 2026-12-07 执行并留档（`mode: real`，20/20，465,830 tokens），但它只证明协议与安全结构；文风、连续性、有用性仍未评。

## 已知限制

- 单 worker + SQLite：AI 槽位、取消标记、任务认领、启动恢复已支持多进程，但 SQLite/文件仍是单机单写者（见 `docs/多进程边界.md`）。
- SSE 长连接在整个生成期间占住一个数据库连接（池默认 10+20）；并发超过池上限会排队而不是报错，但延迟会显著变长。
- 线上演示使用平台共享 DeepSeek Key。多用户版支持按日限制模型调用次数，默认关闭。每次消耗的 Token 数量仍会随输入输出长度变化。
- `auth_mode=local` 下 `/uploads/` 是公开静态目录；`multi_user` 已由归属守卫按项目拦截（越权 404）。
- 长文分段润色每段开始发送进度 `status`（如「正在处理第 2/5 段…」），但仍不逐段输出正文，整篇完成才出 `done`；Agent Run 仍是后台执行 + 轮询，未流式。
- 首屏 JS 约 332 kB（gzip 103 kB）；树页（React Flow）按需加载约 290 kB。10+ 节点时画布初始取景仍需平移。
- 导入不写历史版本（导入是初始状态，不是「作者保存过的历史」）；导出预览是纯文本。
- 没有邮箱验证 / 找回密码；管理员重置密码是唯一找回路径。
- 观测是**单进程**口径：进程内请求计数与延迟分位只统计本进程；跨进程的模型延迟与成本看 `llm_calls`（管理页「运行状态」的 24 小时窗口）。

## 技术栈

- 前端：Vite + React + TypeScript + Tailwind + shadcn/ui 风格组件（源码在 `components/ui`）+ React Flow + dagre + TanStack Query + react-hook-form/zod
- 后端：FastAPI + SQLite（SQLAlchemy）· 统一错误码 · pytest
- 模型支持 DeepSeek 直连和 MiniMax，测试默认使用离线的 `fake`。
- 流式：SSE（`text/event-stream`）+ fetch ReadableStream
- 回归：Playwright（浏览器 spec 自己起临时后端 + 临时库）· vitest（纯逻辑单测，node 环境）

## 快速开始

### 本地单端口（推荐，日常使用）

双击 `start-local.bat`，或在 Git Bash 运行：

```bash
bash start-local.sh
```

脚本会先 `pnpm build`，再由 FastAPI 托管 `frontend/dist`；打开：

```text
http://127.0.0.1:8000
```

不需要 Vite 进程、域名或账号。local 模式不启用登录；数据仍在 `backend/data/`。

### 开发模式（改代码热更新）

```bash
# 终端 1：后端（FastAPI，默认 http://127.0.0.1:8000）
cd backend
uv run uvicorn app.main:app --reload

# 终端 2：前端（Vite，默认 http://localhost:5173）
cd frontend
pnpm dev
```

### 服务器多用户

服务器 `.env` 至少需要：

```ini
STORYWEAVER_AUTH_MODE=multi_user
STORYWEAVER_AUTH_COOKIE_SECURE=true
# 可选：配置后 /api/v1/metrics 才能被 Prometheus 抓取
STORYWEAVER_METRICS_TOKEN=换成一串随机值
STORYWEAVER_ADMIN_USERNAME=你的管理员用户名
STORYWEAVER_ADMIN_PASSWORD=你的管理员密码
STORYWEAVER_LLM_PROVIDER=deepseek
STORYWEAVER_DEEPSEEK_API_KEY=sk-...
```

可选的每日模型调用次数上限见 `backend/.env.example`。以下三个变量只在 `multi_user` 生效，设为正整数开启对应限制，设为 0 关闭。

| 变量 | 适用范围 |
|---|---|
| `STORYWEAVER_AI_GUEST_DAILY_CALLS` | 每个游客账号 |
| `STORYWEAVER_AI_MEMBER_DAILY_CALLS` | 每个普通账号 |
| `STORYWEAVER_AI_SITE_DAILY_CALLS` | 全站，含管理员 |

按项目所属账号累计，UTC 00:00 重置。发起模型调用前扣次，后台提取、重试和 Agent 的多次调用分别计数。达到上限后仍可手动保存正文，台账可能需要次日重试。此功能不限制 Token 总量或实际金额。

首次以 `multi_user` 启动会创建管理员，并把无主项目划到该账号。前端用
`pnpm build --mode loom` 构建 `/loom/` 子路径版本。完整步骤见
`docs/多用户与账号方案.md`；本地部署机器上的 `D:\服务器\deploy\故事编织机-部署说明.md`
记录了这台服务器的具体路径与更新脚本。

## 文档

- [项目卡](./docs/项目卡.md) —— 一页版：问题、三个决策、量化结果、边界
- [监控告警](./docs/监控告警.md) —— /api/v1/metrics 的指标清单、Prometheus 抓取与 5 条告警规则
- [检索对照实验](./docs/检索对照实验.md) —— 词法向量基线 vs 结构化检索：召回追平、负例 0%、2 条关键漏召回
- [多进程实测](./docs/多进程实测-2026-12-10.md) —— 两个真实进程共享一个库：槽位串行、跨进程取消 0.57 s
- [Web Vitals 基线](./docs/WebVitals-2026-12-10.md) —— LCP 592–616 ms、CLS ≈0、树页一次 70 ms 长任务
- [2.1.0 部署清单](./docs/2.1.0部署清单.md) —— 增量部署步骤、验收命令与回滚
- [演示脚本](./docs/演示脚本.md) —— 5/10 分钟逐段画面与讲法、追问答法、演示前检查
- [多进程边界](./docs/多进程边界.md) —— 为什么只能单 worker、会坏在哪、改造顺序
- [交接说明](./交接.md) —— 历史实施记录与决策依据（截至 2026-12-07）
- [历史进度日志](./docs/历史进度日志-2026-11-25至12-10.md) —— 从 CLAUDE.md 移出的逐日实现记录（2026-11-25 – 12-10）
- [会话交接](./HANDOFF.md) —— 当前状态、风险与下一步
- [多用户与账号](./docs/多用户与账号方案.md) —— 账号、游客、管理员页与部署开关
- [SSE 流式实施记录](./docs/SSE流式实施记录.md) —— 事件协议、线程/取消、验证与限制
- [方案：产品优化与 Agent 上下文](./docs/产品优化与Agent上下文实施方案.md) —— 12 个产品模块 + 6 条上下文线
- [V1 设计说明](./故事编织机_V1设计说明.md) —— 页面线框、表结构、API 清单
- [人工文学盲评方法](./docs/人工文学盲评方法.md) —— 五项 rubric、判读规则、材料打包与 α 统计
- [项目协作说明](./CLAUDE.md) —— 协作规则、关键决策、库选型
- [浏览器回归](./e2e/README.md) —— 每个 spec 覆盖什么、怎么跑
