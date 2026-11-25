# 故事编织机

人机共创故事 → 设定集 → 分镜 → 交接文档的本地 Web 工作台。

V1 不生成音频、图片或视频；产出是可直接交给豆包/即梦/剪辑的“故事 + 分镜制作包”。

## 状态

- 设计完成（v0.1，2026-11-24）
- W1 完成（2026-11-25）：项目列表 / 设置 / 故事树可点；SQLite 7 张表、项目与树 API 打通；mock provider 候选可用；设定集 / 分镜 / 导出为标注 W3 的占位页
- W2 完成（2026-11-25）：官方 DeepSeek `deepseek-flash` 接入；故事圣经/风格卡生成；真实候选与「换一批」替换；正文 AI 起草/润色 + 最近 10 版本 API
- W3 完成（2026-11-25）：设定集 CRUD + AI 设定 + 参考图；分镜生成/编辑/排序/拆分合并/旁白/提示词；导出检查、Markdown 预览、md/json/zip
- 验证：后端 `uv run pytest -q` 102 passed；前端 `pnpm build` / `pnpm lint` 通过；真实 W3 冒烟 10 节点 → 16 镜头，设定/分镜/导出页面 console 错误 0
- 已知限制：项目 JSON 导入、参考图删除、历史版本 UI 未做；导出预览为纯文本；10+ 节点取景需平移；前端包约 823 kB
- 下一步（W4）：3 个真实故事、5 项 rubric + 3 人盲评、README/演示

## 文档

- [V1 设计说明](./故事编织机_V1设计说明.md) —— 5 页线框、SQLite 表结构、API 清单、4 周里程碑
- [项目协作说明](./CLAUDE.md) —— 给 Claude Code 的上下文：关键决策、边界、库选型

## V1 范围

- 项目设置：灵感、主旨、文风卡、画风卡、故事圣经
- 故事树：轻节点、3–5 个 AI 候选、分支保留、路径切换
- 设定集：人物/场景/道具卡、三视图提示词、参考图
- 分镜：按镜头拆、标准字段、中文提示词
- 导出：Markdown + JSON

不做：登录、部署、TTS、图片生成、视频合成、时长、节点上限。

## 技术栈

- 前端：Vite + React + TypeScript + Tailwind + shadcn/ui + React Flow + Zustand + TanStack Query
- 后端：FastAPI + SQLite
- 模型：DeepSeek（provider 可换）

## 快速开始

```bash
# 后端（FastAPI，默认 http://127.0.0.1:8000）
cd backend
uv run uvicorn app.main:app --reload

# 前端（Vite，默认 http://localhost:5173）
cd frontend
pnpm dev
```