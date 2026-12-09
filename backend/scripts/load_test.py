"""并发压测：测服务器在并发下的排队与延迟，不测模型质量。

跑法（在 backend 目录）：

    uv run python scripts/load_test.py --spawn --concurrency 1,5,20
    uv run python scripts/load_test.py --spawn --concurrency 20 --json-out ../docs/perf/load.json

几个取舍：

- 自己起一个临时后端（--spawn）：临时 SQLite + 临时 uploads + fake provider，
  跑完删掉。压测最怕对着开发库跑，一次误写就把真实数据搅了。
- 读与生成分开测：读接口给吞吐上限（FastAPI + 单 worker），生成接口给首字
  与整段延迟（AI 信号量 + 排队）。
- 首字延迟单独记：SSE 的价值就在首字，只看整段耗时会把它埋掉。
- 假模型延迟可调：测试默认 4ms/块；压测调到 25ms 模拟真实吐字，否则几十
  毫秒就生成完，并发上限造成的排队根本看不出来。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent


def now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def percentile(values: list[float], pct: int) -> float | None:
    """最近秩法，与 app/observability.py 同口径。"""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = math.ceil(pct / 100 * len(ordered))
    return ordered[min(max(rank, 1), len(ordered)) - 1]


def fmt_ms(value: float | int | None) -> str:
    return "—" if value is None else f"{value} ms"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class SpawnedServer:
    def __init__(self, ai_max: int, chunk_delay_ms: int) -> None:
        self.data_dir = Path(tempfile.mkdtemp(prefix="sw-load-"))
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.log_path = self.data_dir / "server.log"
        self._log = self.log_path.open("w", encoding="utf-8")
        env = os.environ.copy()
        env.update(
            {
                "STORYWEAVER_DATABASE_URL": f"sqlite:///{(self.data_dir / 'load.db').as_posix()}",
                "STORYWEAVER_UPLOAD_DIR": str(self.data_dir / "uploads"),
                "STORYWEAVER_LLM_PROVIDER": "fake",
                "STORYWEAVER_LLM_MODEL": "fake-load",
                "STORYWEAVER_AUTH_MODE": "local",
                "STORYWEAVER_AI_MAX_CONCURRENCY": str(ai_max),
                "STORYWEAVER_FAKE_STREAM_CHUNK_DELAY_MS": str(chunk_delay_ms),
                "STORYWEAVER_LEDGER_SYNC_INLINE": "true",
                "STORYWEAVER_SUMMARY_REFRESH_ENABLED": "false",
                "STORYWEAVER_AGENT_INLINE": "true",
            }
        )
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--log-level",
                "warning",
            ],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
        )

    def wait_ready(self, timeout: float = 40.0) -> None:
        deadline = time.monotonic() + timeout
        with httpx.Client(timeout=3.0) as client:
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    break
                try:
                    response = client.get(f"{self.base}/api/v1/health/ready")
                    if response.status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
        tail = self.tail()
        self.stop()
        raise SystemExit(f"后端没有就绪（{self.base}）。日志尾部：\n{tail}")

    def tail(self, lines: int = 20) -> str:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
            return "\n".join(text.splitlines()[-lines:])
        except OSError:
            return "(读不到日志)"

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._log.close()
        if os.environ.get("SW_LOAD_KEEP"):
            print(f"服务端数据目录保留在 {self.data_dir}")
            return
        shutil.rmtree(self.data_dir, ignore_errors=True)


def setup_project(base: str) -> str:
    """建一个项目 + 根节点，返回根节点 id。"""
    with httpx.Client(base_url=base, timeout=30.0) as client:
        project = client.post("/api/v1/projects", json={"title": "压测项目"})
        project.raise_for_status()
        project_id = project.json()["id"]
        node = client.post(
            f"/api/v1/projects/{project_id}/nodes",
            json={"title": "第一章 压测", "summary": "压测起点"},
        )
        node.raise_for_status()
        return str(node.json()["id"])


async def bench_reads(
    client: httpx.AsyncClient, *, requests: int, concurrency: int
) -> dict[str, Any]:
    semaphore = asyncio.Semaphore(concurrency)

    async def one() -> tuple[float, int]:
        async with semaphore:
            started = time.perf_counter()
            response = await client.get("/api/v1/projects")
            return time.perf_counter() - started, response.status_code

    started = time.perf_counter()
    results = await asyncio.gather(*(one() for _ in range(requests)))
    wall = time.perf_counter() - started
    latencies = [latency for latency, _ in results]
    errors = sum(1 for _, status in results if status >= 400)
    return {
        "requests": requests,
        "concurrency": concurrency,
        "wall_seconds": round(wall, 3),
        "qps": round(requests / wall, 1) if wall else None,
        "p50_ms": round((percentile(latencies, 50) or 0) * 1000),
        "p95_ms": round((percentile(latencies, 95) or 0) * 1000),
        "errors": errors,
    }


async def one_generation(client: httpx.AsyncClient, node_id: str) -> dict[str, Any]:
    request_id = f"load-{uuid.uuid4().hex[:10]}"
    payload = {
        "preview": True,
        "instruction": "压测：写一段两百字左右的场景",
        "request_id": request_id,
    }
    started = time.perf_counter()
    first_delta: float | None = None
    total: float | None = None
    error: str | None = None

    async with client.stream(
        "POST", f"/api/v1/nodes/{node_id}/content:generate:stream", json=payload
    ) as response:
        if response.status_code != 200:
            await response.aread()
            return {
                "first_delta_ms": None,
                "total_ms": round((time.perf_counter() - started) * 1000),
                "error": f"HTTP {response.status_code}",
            }
        async for line in response.aiter_lines():
            # 后端不写 event: 字段，事件类型在 data 的 JSON 里（见 _sse_event）。
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "delta" and first_delta is None:
                first_delta = time.perf_counter() - started
            elif kind in ("done", "error"):
                total = time.perf_counter() - started
                if kind == "error":
                    error = json.dumps(event.get("error"), ensure_ascii=False)[:200]
                break

    return {
        "first_delta_ms": None if first_delta is None else round(first_delta * 1000),
        "total_ms": None if total is None else round(total * 1000),
        "error": error,
    }


async def bench_generations(
    client: httpx.AsyncClient, *, node_id: str, requests: int, concurrency: int
) -> dict[str, Any]:
    semaphore = asyncio.Semaphore(concurrency)

    async def one() -> dict[str, Any]:
        async with semaphore:
            return await one_generation(client, node_id)

    started = time.perf_counter()
    results = await asyncio.gather(*(one() for _ in range(requests)))
    wall = time.perf_counter() - started

    first = [r["first_delta_ms"] / 1000 for r in results if r["first_delta_ms"]]
    total = [r["total_ms"] / 1000 for r in results if r["total_ms"]]
    errors = [r for r in results if r["error"]]
    return {
        "requests": requests,
        "concurrency": concurrency,
        "wall_seconds": round(wall, 3),
        "first_delta_p50_ms": round((percentile(first, 50) or 0) * 1000) if first else None,
        "first_delta_p95_ms": round((percentile(first, 95) or 0) * 1000) if first else None,
        "total_p50_ms": round((percentile(total, 50) or 0) * 1000) if total else None,
        "total_p95_ms": round((percentile(total, 95) or 0) * 1000) if total else None,
        "errors": len(errors),
        "error_sample": errors[0]["error"] if errors else None,
    }


async def bench_cancel(client: httpx.AsyncClient, node_id: str) -> dict[str, Any]:
    """开一个生成，收到首块后取消，看多久真的停下来。"""
    request_id = f"cancel-{uuid.uuid4().hex[:10]}"
    payload = {"preview": True, "request_id": request_id, "instruction": "压测取消"}
    started = time.perf_counter()
    ack_status: int | None = None
    stopped_after_cancel: float | None = None
    end_event: str | None = None
    cancel_at: float | None = None

    def kind_of(line: str) -> str | None:
        if not line.startswith("data:"):
            return None
        try:
            return str(json.loads(line[5:].strip()).get("type"))
        except json.JSONDecodeError:
            return None

    async with client.stream(
        "POST", f"/api/v1/nodes/{node_id}/content:generate:stream", json=payload
    ) as response:
        # 一次流只能迭代一次：取消后继续在同一个循环里读到 done/error。
        async for line in response.aiter_lines():
            kind = kind_of(line)
            if kind == "delta" and ack_status is None:
                cancel_at = time.perf_counter()
                cancel = await client.post(f"/api/v1/ai-cancel/{request_id}")
                ack_status = cancel.status_code
                continue
            if kind in ("done", "error"):
                end_event = kind
                if cancel_at is not None:
                    stopped_after_cancel = time.perf_counter() - cancel_at
                break

    return {
        "cancel_ack_status": ack_status,
        "stop_after_cancel_ms": (
            None if stopped_after_cancel is None else round(stopped_after_cancel * 1000)
        ),
        "end_event": end_event,
        "wall_ms": round((time.perf_counter() - started) * 1000),
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"假模型块间隔 {report['chunk_delay_ms']}ms，AI 并发上限 "
        f"{report['ai_max_concurrency']}，读与生成共用同一进程。",
        "",
        "| 并发 | 读请求 | 读 QPS | 读 p50 | 读 p95 | 生成 | 首字 p50 | 首字 p95 | 完成 p50 | 完成 p95 | 错误 |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for level in report["levels"]:
        read = level["read"]
        generation = level["generation"]
        lines.append(
            f"| {level['concurrency']} | {read['requests']} | {read['qps']} | "
            f"{fmt_ms(read['p50_ms'])} | {fmt_ms(read['p95_ms'])} | "
            f"{generation['requests']} | "
            f"{fmt_ms(generation['first_delta_p50_ms'])} | "
            f"{fmt_ms(generation['first_delta_p95_ms'])} | "
            f"{fmt_ms(generation['total_p50_ms'])} | "
            f"{fmt_ms(generation['total_p95_ms'])} | "
            f"{generation['errors']} |"
        )
    cancel = report["cancel"]
    lines += [
        "",
        "取消：ack=" + str(cancel["cancel_ack_status"]) + "，首块后 "
        + str(cancel["stop_after_cancel_ms"]) + " ms 收到 " + str(cancel["end_event"]) + "。",
    ]
    return "\n".join(lines)


async def run(args: argparse.Namespace, base: str) -> dict[str, Any]:
    node_id = setup_project(base)
    limits = httpx.Limits(max_connections=max(40, args.max_concurrency * 2))
    report: dict[str, Any] = {
        "generated_at": now_iso(),
        "base": base,
        "ai_max_concurrency": args.ai_max,
        "chunk_delay_ms": args.chunk_delay_ms,
        "levels": [],
    }
    async with httpx.AsyncClient(
        base_url=base, timeout=httpx.Timeout(120.0, connect=10.0), limits=limits
    ) as client:
        for concurrency in args.concurrency:
            read = await bench_reads(
                client, requests=args.reads, concurrency=concurrency
            )
            generation = await bench_generations(
                client,
                node_id=node_id,
                requests=max(args.generations, concurrency),
                concurrency=concurrency,
            )
            report["levels"].append(
                {
                    "concurrency": concurrency,
                    "read": read,
                    "generation": generation,
                }
            )
            print(
                f"[并发 {concurrency}] 读 {read['qps']} req/s，"
                f"p95 {read['p95_ms']}ms；生成首字 p95 "
                f"{generation['first_delta_p95_ms']}ms，错误 {generation['errors']}"
            )
        report["cancel"] = await bench_cancel(client, node_id)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="故事编织机并发压测")
    parser.add_argument("--base", default=None, help="已有后端地址；不填则配合 --spawn 自起")
    parser.add_argument("--spawn", action="store_true", help="起一个临时后端（临时库 + fake provider）")
    parser.add_argument("--concurrency", default="1,5,20", help="逗号分隔，如 1,5,20")
    parser.add_argument("--reads", type=int, default=200, help="每种并发下的读请求数")
    parser.add_argument("--generations", type=int, default=8, help="每种并发下的生成请求数")
    parser.add_argument("--max-concurrency", type=int, default=20)
    parser.add_argument("--ai-max", type=int, default=2, help="后端 AI 并发上限")
    parser.add_argument("--chunk-delay-ms", type=int, default=25, help="假模型每块间隔")
    parser.add_argument("--json-out", default=None, help="把结果写成 JSON")
    args = parser.parse_args()

    args.concurrency = [int(value) for value in args.concurrency.split(",") if value.strip()]
    args.max_concurrency = max(args.max_concurrency, max(args.concurrency))

    server: SpawnedServer | None = None
    base = args.base
    if args.spawn:
        server = SpawnedServer(ai_max=args.ai_max, chunk_delay_ms=args.chunk_delay_ms)
        server.wait_ready()
        base = server.base
    if not base:
        parser.error("需要 --base 或 --spawn")

    try:
        report = asyncio.run(run(args, base))
        print()
        print(render_markdown(report))
        if args.json_out:
            output = Path(args.json_out)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"\n已写入 {output}")
    finally:
        if server is not None:
            tail = server.tail(30)
            failed = sys.exc_info()[0] is not None
            server.stop()
            if failed or "ERROR" in tail or "Traceback" in tail:
                print("\n服务端日志尾部：\n" + tail)


if __name__ == "__main__":
    main()
