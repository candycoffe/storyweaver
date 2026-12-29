"""隔离补测，验证恰好等于硬窗口或差一 token；不得覆盖业务工作树。"""
from test_continuation_windows import setup, estimate_tokens
def test_exact_token_window_and_one_less(client,monkeypatch):
    cfg,calls,generate=setup(client,monkeypatch)
    response=generate();assert response.status_code==200
    system,user,out=calls[0];exact=estimate_tokens(system)+estimate_tokens(user)+out
    calls.clear();monkeypatch.setattr(cfg,'content_model_windows',{cfg.llm_model:exact})
    ok=generate();assert ok.status_code==200
    info=[r for b in ok.json()['context_manifest'] for r in b['source_refs'] if r.get('type')=='input_budget']
    assert info[0]['known_window'] and info[0]['window']==exact and info[0]['estimated_input_tokens']+info[0]['reserved_output']==exact
    calls.clear();monkeypatch.setattr(cfg,'content_model_windows',{cfg.llm_model:exact-1})
    under=generate()
    if under.status_code==200:
        x,y,o=calls[0];assert estimate_tokens(x)+estimate_tokens(y)+o<=exact-1 and '保留末句' in y
    else:
        assert under.status_code==422 and 'CONTEXT_HARD_WINDOW' in under.text and not calls
