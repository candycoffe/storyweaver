"""Test-only instrumentation for the real public 8-chapter Fake browser journey.

Loaded from test-only sitecustomize. Only isolated synthetic projects can be measured.
Rows include ASGI source, actual calls, projected SQL, and local SQLite preview snapshot.
"""
from __future__ import annotations
import contextvars,functools,hashlib,importlib,itertools,json,os,re,sqlite3,threading,time
from collections import Counter
from pathlib import Path

def install():
    if getattr(install,'did',False):return
    install.did=True
    source=Path(os.environ['SW_METRIC_BACKEND']).resolve()
    from app.main import app
    import app as pkg
    from app.llm.providers import FakeProvider, _estimate_tokens
    from app.llm.context_manifest import estimate_tokens
    from app.llm.base import LLMResult
    from app.config import get_settings
    from sqlalchemy.engine import Engine
    from sqlalchemy import event
    import socket
    try:socket.getaddrinfo("no-external-access.invalid",443)
    except OSError as e: assert 'prohibits' in str(e)
    else:raise RuntimeError("No network guard")
    c=get_settings(); db=Path(c.database_url.removeprefix("sqlite:///"))
    assert Path(pkg.__file__).resolve().is_relative_to(source) and source == Path(r'D:\故事编织机\.git\dot-takeover\completeness-20261229-independent-fix01\work\backend').resolve()
    assert not (source/'.env').exists() and c.llm_provider=="fake" and not os.environ.get('STORYWEAVER_DEEPSEEK_API_KEY')
    assert 'sw-e2e-' in str(db) or 'weaver-preview-' in str(db)
    out=Path(os.environ['SW_METRIC_EVID']).resolve();out.mkdir(exist_ok=True,parents=True)
    log=out/'events.jsonl'; lock=threading.RLock();req= contextvars.ContextVar('metric_req',default=None)
    nested=threading.local(); groupn=itertools.count(1); calln=itertools.count(1);order=Counter()
    frozen=os.environ.get('SW_METRIC_REPLAY');ref=[]
    if frozen:ref=[x for x in [json.loads(line) for line in Path(frozen).read_text('utf8').splitlines()] if x.get('kind')=='call']
    def save(**row):
        with lock,log.open('a',encoding='utf8') as fh:
            fh.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
    save(kind='environment',provider=c.llm_provider,model=c.llm_model,strategy=c.continuation_strategy,checks=getattr(c,'continuation_checks',False),windows=c.content_model_windows,
         source=str(source),output_reserve=c.max_output_tokens,guard="denied nonloopback",fixed_replies=bool(ref))
    @event.listens_for(Engine,'before_cursor_execute')
    def sql(conn,cursor,stmt,pars,ctx,many):
        r=req.get()
        if r and stmt.lstrip().upper().startswith("SELECT"):
            sources=re.search(r'\bFROM\s+([\w.]+)',stmt,re.I)
            r['sql'][sources.group(1) if sources else 'other']+=1
    # Python threads made explicitly for SSE don't inherit the request ContextVar.
    orig_start=threading.Thread.start
    @functools.wraps(orig_start)
    def start(self,*a,**kw):
        current=req.get()
        if current and self.name.startswith('content-stream-'):
            orig=self.run
            def with_request():
                token=req.set(current)
                try:return orig()
                finally:req.reset(token)
            self.run=with_request
        return orig_start(self,*a,**kw)
    threading.Thread.start=start
    def count_entry(module,name,label):
        try:mod=importlib.import_module(module)
        except ModuleNotFoundError as e:
            if e.name!=module:raise
            return
        old=getattr(mod,name,None)
        if not callable(old):return
        @functools.wraps(old)
        def counted(*a,**kw):
            r=req.get()
            if r is not None:r['local_counts'][label]+=1
            result=old(*a,**kw)
            if r is not None and label=='review_cache_get':
                r['local_counts']['review_cache_hit' if result is not None else 'review_cache_miss']+=1
            return result
        setattr(mod,name,counted)
    count_entry('app.services.continuation_review','inspect_draft','reverse')
    count_entry('app.services.exact_review_cache','get','review_cache_get')
    count_entry('app.services.exact_review_cache','put','review_cache_put')
    class Boundary:
        def __init__(self,app):self.app=app
        async def __call__(self,scope,receive,send):
            if scope['type']!='http' or scope.get('method') not in ('POST','PUT','PATCH','DELETE'):return await self.app(scope,receive,send)
            path=scope['path']; r=dict(http_id=next(groupn),path=path,method=scope['method'],sql=Counter(),local_counts=Counter());token=req.set(r)
            capture=path.endswith(('content:generate','content:generate:stream'));body=bytearray();response=bytearray();started=time.perf_counter()
            if capture and os.environ.get("SW_METRIC_SNAPDIR"):
                d=Path(os.environ["SW_METRIC_SNAPDIR"]);d.mkdir(exist_ok=True,parents=True)
                dst=d/('at-%04d.db'%r['http_id'])
                with sqlite3.connect('file:'+db.resolve().as_posix()+'?mode=ro',uri=True) as original,sqlite3.connect(dst) as target:original.backup(target)
                r['database_snapshot']=dst.name
            async def recv():
                m=await receive()
                if m['type']=='http.request':body.extend(m.get('body',b''))
                return m
            async def emit(m):
                if m['type']=='http.response.start':r['status']=m['status']
                if capture and m['type']=='http.response.body':response.extend(m.get('body',b''))
                await send(m)
            try:return await self.app(scope,recv,emit)
            finally:
                r['elapsed_ms']=round((time.perf_counter()-started)*1000,3)
                if capture:
                    r['request']=json.loads(body) if body else {}
                    r['response_capture_bytes']=len(response)
                    try:
                        text=response.decode('utf8')
                        if text.startswith('{'):result=json.loads(text)
                        else:result=next((json.loads(line[5:].strip())['result'] for line in text.splitlines()
                                   if line.startswith('data:') and json.loads(line[5:].strip()).get('type')=='done'),{})
                        if result:
                            r['quality']=result.get('quality')
                            r['manifest']=result.get('context_manifest')
                            r['actual_budget']=[x for b in (r['manifest'] or []) for x in b.get('source_refs',[]) if x.get('type')=='input_budget']
                    except (UnicodeError,ValueError,KeyError,TypeError) as e:r['response_parse_error']=type(e).__name__
                save(kind='http',**r);req.reset(token)
    app.add_middleware(Boundary)
    for method in ("generate_text","generate_text_stream","generate_json","generate_agent_decision"):
        old=getattr(FakeProvider,method)
        def wrap(self,*a,_method=method,_old=old,**kw):
            if getattr(nested,'depth',False):return _old(self,*a,**kw)
            nested.depth=True;task=kw.get('task') or _method;r=req.get() or {};idx=order[task];order[task]+=1
            system=str(kw.get('system',''));user=str(kw['user']) if 'user' in kw else json.dumps(kw.get('messages',[]),ensure_ascii=False,separators=(',',':'))
            row=dict(kind="call",index=next(calln),task=task,attempt_in_task=idx+1,method=_method,path=r.get('path'),http_id=r.get('http_id'),system=system,user=user,
                system_chars=len(system),user_chars=len(user),tokens=estimate_tokens(system)+estimate_tokens(user),reserve=kw['max_tokens'],model=self.model,applied_replay=False)
            try:
                gold=[x for x in ref if x['task']==task]
                if ref and idx>=len(gold):raise AssertionError('unexpected additional attempt: '+task)
                if ref:
                    want=gold[idx]
                    # Keep literal responses identical. Fakes for task-dependent IDs must not silently relabel.
                    text=want['reply']
                    if not want['ok']:raise RuntimeError('fixed failure')
                    if _method=='generate_text_stream':
                        for i in range(0,len(text),12):
                            if kw.get('should_stop') and kw['should_stop']():raise RuntimeError('cancelled')
                            kw['on_delta'](text[i:i+12])
                    result=LLMResult(text=text,model=self.model,prompt_tokens=_estimate_tokens(system+user),completion_tokens=_estimate_tokens(text),finish_reason=want['finish'])
                    row['applied_replay']=True
                else:result=_old(self,*a,**kw)
                row.update(ok=True,provider_reported_prompt_tokens=result.prompt_tokens,provider_reported_completion_tokens=result.completion_tokens,reply=result.text,finish=result.finish_reason,output_chars=len(result.text),reply_sha=hashlib.sha256(result.text.encode()).hexdigest())
                return result
            except Exception as e:
                row.update(ok=False,error=type(e).__name__);raise
            finally:
                nested.depth=False;save(**row)
        setattr(FakeProvider,method,wrap)
