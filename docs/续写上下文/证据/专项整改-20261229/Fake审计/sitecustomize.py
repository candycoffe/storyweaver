"""Offline-only, metadata-only instrumentation for author journey's actual calls."""
import functools
import hashlib
import json
import os
import threading
import time
from pathlib import Path

log = os.environ.get("SW_FAKE_CAPTURE")
if log:
    if os.environ.get("STORYWEAVER_LLM_PROVIDER") != "fake":
        raise RuntimeError("capture requires Fake")
    import app
    root = Path(os.environ["SW_ISOLATED_BACKEND"]).resolve()
    if not Path(app.__file__).resolve().is_relative_to(root):
        raise RuntimeError("capture cannot read non-isolated app")
    from app.llm.providers import FakeProvider

    depth = threading.local()
    lock = threading.Lock()

    def wrap(name, method):
        @functools.wraps(method)
        def call(self, *args, **kwargs):
            outer = getattr(depth, "n", 0) == 0
            depth.n = getattr(depth, "n", 0) + 1
            result = None
            started = time.perf_counter()
            try:
                result = method(self, *args, **kwargs)
                return result
            finally:
                depth.n -= 1
                if outer:
                    system = str(kwargs.get("system", ""))
                    data = kwargs.get("user")
                    if data is None:
                        data = json.dumps(kwargs.get("messages", []), ensure_ascii=False, separators=(",",":"))
                    if not isinstance(data, str):
                        data = str(data)
                    row = {
                        "method": name, "task": kwargs.get("task"),
                        "system_chars": len(system), "payload_chars": len(data),
                        "chars": len(system) + len(data),
                        "prompt_tokens": getattr(result, "prompt_tokens", None),
                        "completion_tokens": getattr(result, "completion_tokens", None),
                        "finish_reason": getattr(result, "finish_reason", None),
                        "success": result is not None,
                        "message_sha256": hashlib.sha256((system+data).encode()).hexdigest(),
                        "ms": round((time.perf_counter()-started)*1000, 3), "pid": os.getpid(),
                    }
                    with lock, Path(log).open("a", encoding="utf-8") as f:
                        f.write(json.dumps(row, ensure_ascii=False)+"\n")
        return call

    for name in ("generate_text", "generate_text_stream", "generate_json", "generate_agent_decision"):
        setattr(FakeProvider, name, wrap(name, getattr(FakeProvider, name)))
