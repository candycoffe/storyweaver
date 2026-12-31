"""Isolated QA ASGI host for the existing /loom build; no production access."""
import os
from pathlib import Path
from contextlib import asynccontextmanager
from threading import Lock
import time
from starlette.applications import Starlette
from starlette.routing import Mount
from app import main
from app.config import get_settings
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
assert get_settings().llm_provider == "fake"
assert get_settings().continuation_strategy == "candidate"
assert get_settings().continuation_checks is True
main._frontend_dist=Path(os.environ["SW_QA_FRONTEND_DIST"]).resolve()
main._frontend_root=main._frontend_dist
counter=0
lock=Lock()
def custom_stream(self, **kwargs):
    global counter
    with lock:
        counter += 1
        case=counter
    print("QA_PROVIDER_ATTEMPT",case,flush=True)
    emit=kwargs["on_delta"]
    if case in (1,3):
        emit("不可信首轮草稿QA唯一标记。")
        time.sleep(1.4)
        emit("异常\ufffd。")
        raise AssertionError("invalid delta must already be rejected")
    if case==2:
        time.sleep(2.0)
        text="合法新正文唯一标记。青禾在邮局门前等候。"
        emit(text)
        return LLMResult(text=text,model=self.model,finish_reason="stop")
    if case==4:
        time.sleep(1.2)
        emit("第二轮坏稿\ufffd。")
        raise AssertionError("invalid delta must already be rejected")
    raise AssertionError("Unexpected third generation attempt in a recovery case")
FakeProvider.generate_text_stream=custom_stream
@asynccontextmanager
async def life(app):
    async with main.app.router.lifespan_context(main.app):
        yield
app=Starlette(routes=[Mount("/loom",app=main.app)],lifespan=life)
