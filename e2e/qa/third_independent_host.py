"""Local test-only fixture for shipped /loom assets. No live provider, accounts or remote network."""
import os, json, time
from pathlib import Path
from threading import Lock
from contextlib import asynccontextmanager
from starlette.applications import Starlette
from starlette.routing import Mount
from app import main
from app.config import get_settings
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
assert get_settings().llm_provider=="fake"
assert get_settings().database_url.endswith('/data.db') and 'sw-qa-third-browser-' in get_settings().database_url
main._frontend_dist=Path(os.environ["SW_QA_FRONTEND_DIST"]).resolve()
main._frontend_root=main._frontend_dist
bad=json.loads(Path(__file__).with_name('third-independent-fixture.json').read_text(encoding='utf-8'))['ACTUAL_BAD']
good='天快亮时，阿禾把玻璃收进盒子。他听见旧钟多响了一声，决定开门后问问守钟人。'
count={}
lock=Lock()
def fake(self,**kw):
    mode=Path(os.environ['SW_QA_TEST_CONTROL']).read_text(encoding='utf-8')
    with lock:
        count[mode]=k=count.get(mode,0)+1
    print('THIRD_INDEPENDENT_CALL',mode,k,flush=True)
    val=(bad if k==1 or mode=='double' else good) if mode not in ('normal','cancel','semantic') else good
    if k==1:
        kw['on_delta'](val[:40]);time.sleep(0.95)
        if mode=='cancel':time.sleep(2.6)
        kw['on_delta'](val[40:])
    else:
        time.sleep(1.6);kw['on_delta'](val)
    return LLMResult(text=val,model=self.model,finish_reason='stop')
FakeProvider.generate_text_stream=fake
original_json=FakeProvider.generate_json
def semantic(self,**kw):
    if Path(os.environ['SW_QA_TEST_CONTROL']).read_text(encoding='utf-8')=='semantic' and kw.get('task')=='semantic_audit':
        print('INDEPENDENT_SEMANTIC_INCOMPLETE',flush=True)
        return LLMResult(text='{"findings":null}',model=self.model,finish_reason='length')
    return original_json(self,**kw)
FakeProvider.generate_json=semantic
@asynccontextmanager
async def life(app):
    async with main.app.router.lifespan_context(main.app):yield
app=Starlette(routes=[Mount('/loom',app=main.app)],lifespan=life)