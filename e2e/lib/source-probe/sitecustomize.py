"""Test-only witness: inspect Fake writer inputs solely for a newly seeded E2E database.
Nothing here is imported by the application. The caller prepends this directory only
for its temporary child process and deletes transient synthetic messages after checking.
"""
import functools
import json
import os
import sqlite3
import tempfile
import threading
from pathlib import Path

def install():
    location = os.environ.get("SW_SOURCE_TEST_TRACE")
    if not location:
        return
    base = Path(tempfile.gettempdir()).resolve()
    trace = Path(location).resolve()
    url = os.environ.get("STORYWEAVER_DATABASE_URL", "")
    db = Path(url.removeprefix("sqlite:///")).resolve()
    if (os.environ.get("STORYWEAVER_LLM_PROVIDER") != "fake" or not url.startswith("sqlite:///")
        or db.name != "e2e.db" or db.parent.parent != base or not db.parent.name.startswith("sw-e2e-")
        or trace.name != "writer.jsonl" or trace.parent.parent != base or not trace.parent.name.startswith("sw-source-e2e-")):
        raise RuntimeError("source trace requires the test harness's fresh Fake-only temporary directories")
    from app.llm.providers import FakeProvider
    depth = threading.local()
    lock = threading.Lock()

    def wrap(original):
        @functools.wraps(original)
        def track(self, *args, **kwargs):
            level = getattr(depth, "level", 0)
            depth.level = level + 1
            try:
                if level == 0:
                    ids = json.loads((trace.parent/"node-ids.json").read_text(encoding="utf8"))
                    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
                        versions={nid:conn.execute("select content_generation from nodes where id=?", (nid,)).fetchone()[0] for nid in ids}
                    with lock,trace.open("a",encoding="utf8") as out:
                        out.write(json.dumps({"system":kwargs["system"],"user":kwargs["user"],"versions":versions},ensure_ascii=False)+"\n")
                return original(self,*args,**kwargs)
            finally:
                depth.level=level
        return track
    for name in ("generate_text","generate_text_stream"):
        setattr(FakeProvider,name,wrap(getattr(FakeProvider,name)))
install()
