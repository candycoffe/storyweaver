"""应用版本号（唯一来源：`backend/pyproject.toml`）。

开发态用 `uv run` 直接跑源码，包未安装，`importlib.metadata` 取不到版本，
所以这里直接读 `pyproject.toml`。这样 `pyproject.toml` / `uv.lock` /
`frontend/package.json` 三处口径之外，不再有第四个硬编码位置。
"""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


@lru_cache
def get_version() -> str:
    """读取后端版本号；文件缺失时退回 0.0.0，避免影响启动。"""
    try:
        with _PYPROJECT.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return "0.0.0"
    return str(data.get("project", {}).get("version", "0.0.0"))