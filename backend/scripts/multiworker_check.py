"""两个真实进程共享一个库，验证多 worker 改造是否真的生效。

不需要 Docker/PG/Redis：起两个 uvicorn 进程（不同端口、同一个临时 SQLite），
就等价于「2 个 worker 共享一个库」的服务端形态。

验证三件事：
1. 跨进程取消：在 A 发起生成，从 B 取消，A 的流应在 2 秒内以 AI_CANCELLED 结束。
2. AI 槽位共享：AI_MAX_CONCURRENCY=1 时，两个进程各跑一个生成，总耗时应
   接近「串行」（>= 1.6 倍单次），而不是并行。
3. 单次生成基线：两个进程都能独立完成一次生成。

跑法（在 backend 目录）：
    uv run python scripts/multiworker_check.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
CHUNK_DELAY_MS = 80


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Worker:
    """一个 uvicorn 进程；多个 Worker 共享同一个 data_dir。"""

    def __init__(self, data_dir: Path, ai_max: int) -> None:
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.log_path = data_dir / f"server-{self.port}.log"
        self._log = self.log_path.open("w", encoding="utf-8")
        env = os.environ.copy()
        env.update(
            {
                "STORYWEAVER_DATABASE_URL": f"sqlite:///{(data_dir / 'shared.db').as_posix()}",
                "STORYWEAVER_UPLOAD_DIR": str(data_dir / "uploads"),
                "STORYWEAVER_LLM_PROVIDER": "fake",
                "STORYWEAVER_LLM_MODEL": "fake-multi",
                "STORYWEAVER_AUTH_MODE": "local",
                "STORYWEAVER_AI_MAX_CONCURRENCY": str(ai_max),
                "STORYWEAVER_FAKE_STREAM_CHUNK_DELAY_MS": str(CHUNK_DELAY_MS),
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
                    if client.get(f"{self.base}/api/v1/health/ready").status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
        self.stop()
        raise SystemExit(f"worker 没有就绪：{self.base}")

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._log.close()


def setup_project(base: str) -> str:
    with httpx.Client(base_url=base, timeout=30.0) as client:
        project = client.post("/api/v1/projects", json={"title": "多进程实测"})
        project.raise_for_status()
        project_id = project.json()["id"]
        node = client.post(
            f"/api/v1/projects/{project_id}/nodes",
            json={"title": "第一章", "summary": "起点"},
        )
        node.raise_for_status()
        return str(node.json()["id"])


async def one_generation(client: httpx.AsyncClient, node_id: str) -> dict[str, Any]:
    payload = {
        "preview": True,
        "instruction": "多进程实测",
        "request_id": f"mw-{time.time_ns()}",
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
            return {"error": f"HTTP {response.status_code}", "total": None}
        async for line in response.aiter_lines():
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
                    error = json.dumps(event.get("error"), ensure_ascii=False)
                break
    return {"first": first_delta, "total": total, "error": error}


async def cancel_across_workers(
    stream_client: httpx.AsyncClient, cancel_client: httpx.AsyncClient, node_id: str
) -> dict[str, Any]:
    request_id = f"cancel-{time.time_ns()}"
    payload = {"preview": True, "request_id": request_id, "instruction": "跨进程取消"}
    ack: int | None = None
    stop_after: float | None = None
    end_event: str | None = None
    end_error: str | None = None
    cancel_at: float | None = None

    async with stream_client.stream(
        "POST", f"/api/v1/nodes/{node_id}/content:generate:stream", json=payload
    ) as response:
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "delta" and ack is None:
                cancel_at = time.perf_counter()
                ack = (await cancel_client.post(f"/api/v1/ai-cancel/{request_id}")).status_code
                continue
            if kind in ("done", "error"):
                end_event = kind
                if kind == "error":
                    end_error = json.dumps(event.get("error"), ensure_ascii=False)
                if cancel_at is not None:
                    stop_after = time.perf_counter() - cancel_at
                break
    return {"ack": ack, "stop_after": stop_after, "end_event": end_event, "end_error": end_error}


async def run_checks(worker_a: Worker, worker_b: Worker) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    node_id = setup_project(worker_a.base)
    timeout = httpx.Timeout(60.0, connect=10.0)
    limits = httpx.Limits(max_connections=10)

    async with httpx.AsyncClient(base_url=worker_a.base, timeout=timeout, limits=limits) as client_a:
        async with httpx.AsyncClient(base_url=worker_b.base, timeout=timeout, limits=limits) as client_b:
            single = await one_generation(client_a, node_id)
            checks.append(
                (
                    "单次生成（worker A）",
                    single["total"] is not None and single["error"] is None,
                    f"total={single['total']:.2f}s",
                )
            )
            other = await one_generation(client_b, node_id)
            checks.append(
                (
                    "单次生成（worker B）",
                    other["total"] is not None and other["error"] is None,
                    f"total={other['total']:.2f}s",
                )
            )

            started = time.perf_counter()
            results = await asyncio.gather(
                one_generation(client_a, node_id),
                one_generation(client_b, node_id),
            )
            concurrent = time.perf_counter() - started
            baseline = max(single["total"] or 1.0, other["total"] or 1.0)
            # ai_max=1：槽位共享时两个请求串行，总时长应接近 2 倍单次。
            serialized = concurrent >= baseline * 1.6
            checks.append(
                (
                    "AI 槽位跨进程共享（ai_max=1）",
                    serialized and all(r["total"] for r in results),
                    f"并发总耗时={concurrent:.2f}s，单次≈{baseline:.2f}s",
                )
            )

            cancel = await cancel_across_workers(client_a, client_b, node_id)
            checks.append(
                (
                    "跨进程取消（A 生成、B 取消）",
                    cancel["ack"] == 204
                    and cancel["end_event"] == "error"
                    and "AI_CANCELLED" in (cancel["end_error"] or "")
                    and (cancel["stop_after"] or 99) < 2.0,
                    f"ack={cancel['ack']}，停止耗时={cancel['stop_after']:.2f}s"
                    if cancel["stop_after"] is not None
                    else f"ack={cancel['ack']}，end={cancel['end_event']}",
                )
            )
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description="两个进程共享一个库的多 worker 实测")
    parser.add_argument("--keep", action="store_true", help="保留临时目录便于排查")
    args = parser.parse_args()

    data_dir = Path(tempfile.mkdtemp(prefix="sw-multiworker-"))
    workers: list[Worker] = []
    try:
        worker_a = Worker(data_dir, ai_max=1)
        workers.append(worker_a)
        worker_a.wait_ready()
        # 先起 A 再起 B：避免两个进程同时跑建表/迁移。
        worker_b = Worker(data_dir, ai_max=1)
        workers.append(worker_b)
        worker_b.wait_ready()

        checks = asyncio.run(run_checks(worker_a, worker_b))
        failures = 0
        for name, ok, detail in checks:
            print(f"{'PASS' if ok else 'FAIL'}  {name} :: {detail}")
            if not ok:
                failures += 1
        print(f"\n{len(checks) - failures}/{len(checks)} 通过")
        if failures:
            raise SystemExit(1)
    finally:
        for worker in workers:
            worker.stop()
        if args.keep:
            print(f"临时目录保留：{data_dir}")
        else:
            shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
