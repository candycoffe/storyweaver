"""导出 FastAPI OpenAPI 文档，供前端生成 TypeScript 类型。

用法（在 backend 目录）：uv run python -m scripts.dump_openapi <输出文件>
"""

import json
import sys
from pathlib import Path

from app.main import app


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("用法：python -m scripts.dump_openapi <输出文件>")

    output = Path(sys.argv[1])
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(app.openapi(), file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(f"OpenAPI 已写入 {output}")


if __name__ == "__main__":
    main()