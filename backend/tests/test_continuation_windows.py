"""窗口/回退：核对实际 HTTP -> Fake 最后消息，不接触真实模型。"""
from app.config import get_settings
from app.llm.base import LLMResult
from app.llm.context_manifest import estimate_tokens
from app.llm.providers import FakeProvider
from app.errors import AppError

def setup(client,monkeypatch, *, history=False):
    p=client.post('/api/v1/projects',json={'title':'模拟预算'}).json()['id']
    parent=None
    if history:
        r=client.post(f'/api/v1/projects/{p}/nodes',json={'title':'往事','summary':'旅行','content':'火车站的人群从栏杆前走过。'*400})
        assert r.status_code==201,r.text
        parent=r.json()['id']
    r=client.post(f'/api/v1/projects/{p}/nodes',json={'parent_id':parent,'title':'继续','summary':'站台外下雨','writing_mode':'ai'}); assert r.status_code==201,r.text
    n=r.json()['id']; assert client.post(f'/api/v1/nodes/{n}/select').status_code==200
    s=get_settings();monkeypatch.setattr(s,'max_output_tokens',100)
    captured=[]
    def writer(self, *,system,user,max_tokens,**_):
        captured.append((system,user,max_tokens))
        return LLMResult(text='雨终于停了。',model=self.model)
    monkeypatch.setattr(FakeProvider,'generate_text',writer)
    return s,captured,lambda q='保留末句':client.post(f'/api/v1/nodes/{n}/content:generate',json={'preview':True,'instruction':q})

def test_hard_window_rejects_without_provider(client,monkeypatch):
    cfg,calls,generate=setup(client,monkeypatch)
    monkeypatch.setattr(cfg,'content_model_windows',{cfg.llm_model:400})
    r=generate('保留以下明确要求：'+'请保留窗边的描写。'*14)
    assert r.status_code==422 and 'CONTEXT_HARD_WINDOW' in r.text,r.text
    assert not calls

def test_cut_optional_before_making_request(client,monkeypatch):
    cfg,calls,generate=setup(client,monkeypatch,history=True)
    r=generate(); assert r.status_code==200,r.text
    s,u,o=calls[0]; limit=estimate_tokens(s)+estimate_tokens(u)+o-120
    assert limit>o; calls.clear()
    monkeypatch.setattr(cfg,'content_model_windows',{cfg.llm_model:limit})
    r=generate(); assert r.status_code==200,r.text
    s,u,o=calls[0]; assert estimate_tokens(s)+estimate_tokens(u)+o<=limit
    assert '保留末句' in u

def test_truncation_retry_counts_larger_output_and_note(client,monkeypatch):
    cfg,calls,generate=setup(client,monkeypatch)
    r=generate(); assert r.status_code==200
    s,u,o=calls[0]; calls.clear()
    monkeypatch.setattr(cfg,'content_model_windows',{cfg.llm_model:estimate_tokens(s)+estimate_tokens(u)+o+50})
    def truncate(self,*,system,user,max_tokens,**_):
        calls.append((system,user,max_tokens)); raise AppError(502,'LLM_TRUNCATED','截断',True)
    monkeypatch.setattr(FakeProvider,'generate_text',truncate)
    r=generate();assert r.status_code==422 and 'CONTEXT_HARD_WINDOW' in r.text,r.text
    assert len(calls)==1 and calls[0][2]==o
