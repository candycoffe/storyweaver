# SSE 流式起草（实施记录）

## 范围

流式化**正文起草与润色**：

- `POST /api/v1/nodes/{id}/content:generate:stream`
- `POST /api/v1/nodes/{id}/content:polish:stream`
  - 短文：逐段推 delta
  - 长文（超过 `polish_chunk_threshold_chars`，默认 6000 字）：走分段管线，
    因为分段之间有 overlap、拼起来与最终稿不一致，只发一条 `status`，
    整篇完成后给 `done`
- 预览语义不变：`preview=true` 不写库；替换/保存仍由前端与原有保存链路完成
- 门禁重写轮次不推 delta（否则同一段开头会出现两次）；最终 `done` 里的
  `content` 是权威结果，前端整体替换缓冲区
- 候选、故事事实、大纲、分镜、Agent 仍未流式

## 事件协议

`text/event-stream`，每条消息是 `data: {json}\n\n`：

| type | 内容 |
|---|---|
| `meta` | request_id |
| `status` | 长文润色等整段任务的说明文案 |
| `delta` | 增量文本 |
| `done` | 与同步端点相同的完整 `NodeContentRead` |
| `error` | `{code, message, retryable, ...}` |

每 15 秒发一次 `: ping` 注释；客户端断开时关闭上游流并置取消标记。

## 后端实现

- `llm/providers.py`：DeepSeek `generate_text_stream`（`stream: true`、
  `stream_options.include_usage`、400 时去掉 thinking/temperature 重开一次）；
  FakeProvider 以 12 字为一块、每块 sleep 4ms，让测试能验证「逐段到达」。
- `llm/service.py`：第一个 delta 之前可重试；已经吐字后失败不再重试，
  避免把两份稿子拼在一起。`llm_calls` 照常记账。
- `routers/tree.py`：`_content_stream_response` 共用 async 路由 + 队列 +
  worker 线程；worker 用 `session_factory_for(session)` 的独立会话，
  测试的临时库同样生效。生成与润色只是 `mode` 不同。
- 取消：沿用 `services/ai_cancel.py`，并新增 `stop` 事件让 provider
  在每个 chunk 之间检查。

## 前端实现

- `api/http.ts` 的 `apiStream` 用 fetch + ReadableStream 解析 SSE
  （EventSource 不支持 POST/Cookie/body）。
- `AiContentPreviewDialog`：起草与润色都走流式，界面在「AI 正在起草/润色…」
  视图里逐字显示，生成中不可替换；可「停止生成」。流式失败且一个 delta
  都没有时自动回退同步接口；已经看到文字则保留现场报错。
- 长文润色显示 status 文案，完成后直接进入结果视图。

## nginx

现有 AI 生成 location 的正则 `content:(generate|polish|brief|audit)` 是
非锚定匹配，`content:generate:stream` 已被它覆盖，具备
`proxy_buffering off`、600s 读超时；后端另发 `X-Accel-Buffering: no`。
**本次不需要改 nginx 配置。**

## 验证

- 后端全量：**929 passed / 1 skipped**（`test_content_stream.py` 8 条：
  事件顺序、预览不落库、非预览保存、取消、多用户中间件下仍增量、
  短润色逐段、空正文 422、长润色 status + done）。
- 前端 build 通过、lint 11 warning（基线持平）。
- E2E `content-policy-preview` **8/8**，新增断言「起草走的是流式端点」。
- 真实 DeepSeek provider 冒烟：首段 0.316s，42 块，finish=stop。
- 线上真实验证（nginx + multi_user + DeepSeek）：
  - 起草：首段 **0.50s**、完整 **29.91s**、1710 个 delta、2467 字；预览后正文仍为空。
  - 润色：首段 **0.49s**、完成 **0.98s**、25 个 delta、29 字；预览后正文仍是原文。

## 已知限制

- 长文分段润色不逐段推 delta，只显示 status，整篇完成才出结果。
- 门禁重写时用户已看到的首稿会被最终结果整体替换，界面会显示体检结果，
  但没有逐轮 diff。
- 流式中途失败且已收到部分文字时，界面回退到方向页并显示错误，不保留
  半截草稿。
- 每个流式请求占一个 worker 线程；AI 并发仍由全局信号量（2）限制。
