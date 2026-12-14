# 故事编织机 · 后端

FastAPI + SQLite（SQLAlchemy）。完整说明、环境变量与部署步骤见仓库根 [`README.md`](../README.md)。

- 启动：`uv run uvicorn app.main:app --reload`
- 测试：`uv run pytest -q`；性能验收手动跑 `uv run pytest -m perf`
- 迁移：`app/migrations.py`（当前 schema v8）
- 模型 provider：默认 `fake`（不联网）；真实调用在 `.env` 配 `STORYWEAVER_LLM_PROVIDER=deepseek` 与 Key
