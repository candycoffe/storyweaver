# 故事编织机

人机共创故事 → 设定集 → 分镜 → 交接文档的本地 Web 工作台。

V1 不生成音频、图片或视频；产出是可直接交给豆包/即梦/剪辑的“故事 + 分镜制作包”。

## 状态

- 设计完成（v0.1，2026-11-24）
- 前端骨架已建（Vite 8 + React 19 + TypeScript 7，`pnpm build` / `pnpm lint` 通过）
- 后端 preflight 完成（FastAPI + `/api/v1/health`，`pytest` 2 passed）
- W1 循环准备就绪（`sequential` + `safe`，工作分支 `w1/loop`）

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