# 浏览器回归测试（E2E）

真实浏览器 + 真实后端，验证「功能在界面上确实能用」——单元测试能覆盖
数据契约，覆盖不了「点了按钮没反应」「保存后正文没变」这类问题。

方案 §9.4 要求「每阶段将可重复的回归脚本放入仓库」。这里的**可重复**是
指：任何人 clone 下来、装一次依赖、跑一条命令就能得到相同结果，不依赖
操作者记得先起后端、先建项目、先改环境变量。

## 跑起来

```bash
# 1. 前端必须先构建：E2E 走「后端托管 dist」的单端口模式
cd frontend && pnpm build

# 2. 装一次浏览器驱动（只需一次）
cd ../e2e && npm install

# 3. 跑全部
npm test

# 只跑某一个
node run-all.cjs local-edit
```

浏览器优先级：本机 chromium → 系统 Edge → 系统 Chrome。都没装时会给出
明确提示。也可以用 `SW_E2E_BROWSER=msedge` 强制指定。

## 脚本自己负责什么

每个 spec 通过 `lib/harness.cjs` 起一个**隔离后端**：

- 随机空闲端口（并发跑或本机已有服务时不会撞车）
- 临时 SQLite（系统临时目录，跑完删除，不碰 `backend/data/`）
- 临时 uploads 目录
- **强制 fake provider**

最后一件事踩过坑，值得单独说：settings 用的是
`env_prefix="STORYWEAVER_"`，所以必须写 `STORYWEAVER_LLM_PROVIDER=fake`。
写成 `LLM_PROVIDER=fake` 会被静默忽略，而 `backend/.env` 里正好把 provider
设成了 deepseek——测试于是**真的调用真实模型**：慢、花钱、输出不可复现，
key 失效时还会伪装成功能故障。harness 现在会在启动后查一次
`/api/v1/config`，看到的不是 `fake` 就直接报错退出。

## spec 一览

| 文件 | 覆盖 | 关键断言 |
|---|---|---|
| `attachment-cleanup.cjs` | §9.3 参考图删除与孤儿附件清理 | 删一张图不动别的文件（直接打 `/uploads/...` 看状态码）；被镜头引用要二次确认，拒绝时什么都不改；孤儿预览不删任何东西，确认后只删勾选的那几条 |
| `backup-restore.cjs` | §3.11 完整备份与恢复 | 另存副本后 ID/附件路径全量重写；损坏包不改库；覆盖需输项目名；覆盖前自动备份 |
| `beats.cjs` | §3.3 节拍卡 | 加卡（含补充）后接口与界面同步；默认状态/来源正确；改状态落库；编辑标题与补充生效；刷新后仍在；**上移/下移改顺序、首末位按钮禁用**；**280px 窄侧栏无横向溢出且标题完整**；**导出预览含节拍卡**；删除后接口清空并回到空态；**AI 生成先预览再落库、来源为 ai** |
| `draft-recovery.cjs` | §3.5 正文草稿自动恢复 | **真浏览器重启**（持久化上下文）后仍可恢复；正文已被别处改过时提示并二次确认；多标签/多项目草稿互不串用；删除项目只清它的草稿 |
| `focus-mode.cjs` | §3.8 专注模式与参考栏 | 快捷键进出专注；专注下保存状态与字数仍可见；**参考栏内无可编辑控件、故事事实一字未改**；参考栏不剧透后续章节；窄屏切抽屉 |
| `inspirations.cjs` | §3.2 灵感花园 | 记卡即落库、刷新仍在；**随机组合不调模型也不写库**，存成卡后可归档；AI 前提只给候选，**采用只回填表单、未保存前服务端仍是旧灵感**；覆盖前弹确认框、取消不改原文；向导 5–7 问且可「先不问」、答案一次落库；行内编辑内容与备注；**前提可只换一条（其余不动）**、前提展开成六字段草稿 → 复用逐字段预览 → 应用只回填表单；归档后默认列表消失但数据还在 |
| `local-edit.cjs` | §3.9 局部 AI 编辑 | 没选区给提示而不弹窗；采纳只回填不落库；**保存后选区外一字未改** |
| `outline.cjs` | 12.14 大纲 | 预览与草稿都不落库；未保存离开拦截；候选归属只能 stay/advance |
| `outline-template.cjs` | §3.3 大纲模板 | 空态三入口并存（模板/自己写/AI）；四模板可切、条目可改可删；**填入不落库**；已有大纲时只追加、原节点归属不被覆盖；短篇 6 条不拆章 |
| `project-library.cjs` | §3.10 作品库状态与标签 | 状态计数是全库口径（切筛选后数字不变）；归档只改状态、不丢数据、可恢复；删除需手输标题；「继续写作」直达末章 |
| `search-replace.cjs` | §3.7 全文搜索与安全替换 | 预览不写库；应用按节点保存；撤销留下新版本而非删历史 |
| `storyline.cjs` | §3.4 长篇故事线（只读） | 步骤条 10 步；32 条大纲可滚动且区分「已写/未写」；缺正文有标记；**岔路事实默认不显示、勾选后显示并标注「其他分支」**；**按角色筛选的 chips 不含岔路角色**；窄屏 480px 无横向溢出 |
| `start-entry.cjs` | §3.1 起步入口 | 不选类型也能建项目且字段落空串；**标准任务 ≤5 步**（实测 5）；「直接开始」与未表态都不出提示；只有 `guided` 才出且可关闭（不落库）；有正文后自动退场；改类型不动节点数；单章短篇能直接导出 |

## 加一个 spec

```js
const { runSpec, openPage } = require('../lib/harness.cjs')

runSpec('my-feature', async ({ base, api, browser, checks }) => {
  const { check } = checks
  // api.json(path, method, payload) 造数据；浏览器只用来验交互
  const project = await api.json('/projects', 'POST', { title: 'E2E' })
  check('建项目', project.status === 201, String(project.status))

  const page = await openPage(browser)
  await page.page.goto(`${base}/projects/${project.body.id}/tree`)
  check('无异常 console 错误', page.unexpectedConsole().length === 0)
})
```

约定：

- **造数据用 `api`，验交互用浏览器。** 为了测一个标题而点五次弹窗，会让
  失败原因变得难以定位。
- **不要 `waitForTimeout` 代替等待条件。** 固定 sleep 在慢机器上假失败、
  在快机器上白等；用 `waitFor` 或 `waitForFunction` 等真实状态。
- **断言写给下一个看的人。** `detail` 里放实际值，失败时不用再跑一遍。
- **别按模型输出的文字定位元素。** 标题、摘要都是模型给的，换 provider 就
  变；按位置、角色或稳定属性定位。

## 已知边界

- 只覆盖桌面端（视口 1280×800）。窄屏适配靠人工走查。
- 依赖 `frontend/dist`，改了前端必须先 `pnpm build`；脚本不会自动构建——
  那会把「构建失败」和「功能失败」混成同一个错误。
- 不测真实 provider 的文学质量。fake 只能证明协议、状态机和交互正确。