"""Isolated SW02 UI adapter. Uses Fake only, no real keys or works."""
import os,json
from pathlib import Path
from starlette.applications import Starlette
from starlette.routing import Mount
from contextlib import asynccontextmanager
from app import main
from app.config import get_settings
from app.llm.providers import FakeProvider
from app.llm.base import LLMResult
s=get_settings()
assert s.llm_provider=='fake' and 'sw07-independent-browser-' in s.database_url and s.database_url.endswith('/data.db') and not s.deepseek_api_key and not s.minimax_api_key
main._frontend_dist=Path(os.environ['SW_QA_FRONTEND_DIST']).resolve()
main._frontend_root=main._frontend_dist
LOC='陆遥在河堤。'
NEG='方宁没到码头。'
REPORT='有人说陈禾与钟林是朋友。'
HYP='假如灯塔倾倒，归人会迷路。'
BODY=LOC+NEG+REPORT+HYP
def text(self,**kw):
    return LLMResult(text=BODY,model=self.model,finish_reason='stop')
def stream(self,**kw):
    kw['on_delta'](BODY)
    return text(self)
FakeProvider.generate_text=text
FakeProvider.generate_text_stream=stream
original_json=FakeProvider.generate_json
def generate_json(self,**kw):
    if kw.get('task')!='ledger_extraction':return original_json(self,**kw)
    mode=Path(os.environ['SW_QA_TEST_CONTROL']).read_text(encoding='utf8')
    print('SW07_INDEPENDENT_LEDGER',mode,flush=True)
    facts=[dict(subject_type='character',subject_name='陆遥',predicate='location',value='河堤',evidence=LOC,confidence='fact'),dict(subject_type='character',subject_name='方宁',predicate='location',value='码头',evidence=NEG,confidence='fact')]
    if mode=='mixed-invalid':
        facts.append(dict(subject_type='character',subject_name='黎桐',predicate='location',value='船坞',evidence='原文并不存在这一句',confidence='fact'))
    if mode=='all-invalid':
        facts=[dict(subject_type='character',subject_name='黎桐',predicate='location',value='船坞',evidence='原文并不存在这一句',confidence='fact')]
    result=dict(facts=facts,relations=[dict(a_name='陈禾',b_name='钟林',surface='朋友',evidence=REPORT if mode!='all-invalid' else '虚构关系引文')],events=[dict(kind='twist',state='recovered',description='灯塔倾倒',evidence=HYP if mode!='all-invalid' else '虚构事件引文')])
    return LLMResult(text=json.dumps(result,ensure_ascii=False),model=self.model,finish_reason='stop')
FakeProvider.generate_json=generate_json
@asynccontextmanager
async def life(app):
    async with main.app.router.lifespan_context(main.app):yield
app=Starlette(routes=[Mount('/loom',app=main.app)],lifespan=life)

