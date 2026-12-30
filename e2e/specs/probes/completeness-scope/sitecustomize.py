"""Independent Fake-boundary observation for the real browser's synthetic fixture only."""
import functools
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import socket
import tempfile
import threading


def install():
    path = os.getenv("SW_COMPLETENESS_UI_TRACE")
    if not path:
        return
    trace = Path(path).resolve()
    dburl = os.getenv("STORYWEAVER_DATABASE_URL", "")
    db = Path(dburl.removeprefix("sqlite:///")).resolve()
    temp = Path(tempfile.gettempdir()).resolve()
    if not (os.getenv("STORYWEAVER_LLM_PROVIDER") == "fake"
            and dburl.startswith("sqlite:///") and db.name == "e2e.db"
            and db.parent.parent == temp and db.parent.name.startswith("sw-e2e-")
            and trace.name == "wire.jsonl" and trace.parent.parent == temp
            and trace.parent.name.startswith("sw-completeness-ui-")):
        os._exit(89)  # Python otherwise ignores a sitecustomize exception.

    def is_local(host):
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    # sitecustomize here shadows the optional outer test guard: enforce loopback here too.
    for method in ("connect", "connect_ex"):
        original = getattr(socket.socket, method)
        def connect(self, address, _orig=original):
            if isinstance(address, tuple) and not is_local(address[0]):
                raise OSError("synthetic browser scope witness permits loopback only")
            return _orig(self, address)
        setattr(socket.socket, method, connect)
    getaddrinfo = socket.getaddrinfo
    def resolve(host, *args, **kwargs):
        if host is not None and not is_local(host):
            raise OSError("synthetic browser scope witness permits loopback DNS only")
        return getaddrinfo(host, *args, **kwargs)
    socket.getaddrinfo = resolve

    from app.llm.providers import FakeProvider
    lock = threading.Lock()

    def wrap(original, method):
        @functools.wraps(original)
        def capture(self, *args, **kwargs):
            task = kwargs.get("task", "writer")
            if task in {"writer", "semantic_audit"}:
                # Temporary private test spool is deleted after the run. Logs retain only hashes,
                # counts and fixture booleans (never raw prompts/db credentials).
                row = {"task": task, "method": method, "system": kwargs["system"], "user": kwargs["user"]}
                with lock, trace.open("a", encoding="utf8") as output:
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
            return original(self, *args, **kwargs)
        return capture

    for method in ("generate_text", "generate_text_stream", "generate_json"):
        setattr(FakeProvider, method, wrap(getattr(FakeProvider, method), method))


install()
