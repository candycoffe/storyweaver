"""Run the inherited loopback-only guard *and* the unmodified old source probe.
The old spec prepends its own sitecustomize, so the test wrapper chains both rather than
allowing Python to silently load only the first one. Only synthetic Fake services are allowed.
"""
import os
from pathlib import Path
import runpy

try:
    this = Path(__file__).resolve()
    guard = Path(os.environ["SW_UI_LOOPBACK_GUARD"]).resolve()
    work = Path(os.environ["SW_UI_WORKDIR"]).resolve()
    if (os.getenv("SW_TEST_NETWORK_GUARD") != "1" or os.getenv("STORYWEAVER_LLM_PROVIDER") != "fake"
            or guard.name != "sitecustomize.py" or guard.parent.name != "guard"
            or guard.parent.parent != work.parent):
        raise ValueError("outside isolated guard")
    runpy.run_path(str(guard))
    old = work / "e2e/lib/source-probe/sitecustomize.py"
    runpy.run_path(str(old))
except Exception:
    os._exit(89)
