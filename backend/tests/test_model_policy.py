
from app.llm.model_policy import task_group,select_model,estimate_upper_cost
from app.llm.providers import FakeProvider
from app.llm.service import LLMService
from app.models import LLMCall,Project
from app.config import get_settings
from sqlalchemy import select

def test_model_routing_opt_in_and_fake_not_billed(db_session,monkeypatch):
    settings=get_settings()
    monkeypatch.setattr(settings,"llm_task_models",{"draft":"fake-writing","planning":"fake-planning"})
    monkeypatch.setattr(settings,"llm_model_unit_prices_usd",{"fake-writing":(1.0,2.0)})
    project=Project(title="合成测试")
    db_session.add(project);db_session.commit()
    service=LLMService(provider=FakeProvider(model="fake-default"),session=db_session,project_id=project.id)
    result=service.generate_text(endpoint="nodes:content:generate",system="写作",user="虚构段落")
    assert result.model=="fake-writing"
    result=service.generate_text(endpoint="nodes:content:polish",system="润色",user="虚构句子")
    assert result.model=="fake-default"
    rows=db_session.scalars(select(LLMCall).where(LLMCall.project_id==project.id)).all()
    assert len(rows)==2 and all(row.cost_estimate is None for row in rows)
    assert select_model("outline:generate","base",{})=="base"
    assert task_group("nodes:literary-review")=="literary"
    assert estimate_upper_cost("deepseek","example",1000000,500000,{"example":(0.3,1.2)}) is not None

def test_project_usage_reports_known_and_missing_tokens(client,db_session):
    p=client.post("/api/v1/projects",json={"title":"用量审计虚构作品"}).json()["id"]
    db_session.add_all([
        LLMCall(project_id=p,endpoint="nodes:content:generate",model="fake",status="success",prompt_tokens=120,completion_tokens=80,latency_ms=40),
        LLMCall(project_id=p,endpoint="nodes:content:generate",model="fake",status="error",latency_ms=100),
    ])
    db_session.commit()
    r=client.get(f"/api/v1/projects/{p}/generation-usage")
    assert r.status_code==200,r.text
    totals=r.json()["totals"]
    assert totals["calls"]==2 and totals["usage_known"]==1 and totals["prompt_tokens"]==120
    assert totals["cost_estimate_usd"] is None and totals["p95_ms"]==100


def test_style_cards_http_routes_and_usage(client,monkeypatch):
    settings=get_settings()
    monkeypatch.setattr(settings,"llm_task_models",{"visual":"fake-visual","planning":"fake-planning"})
    pid=client.post('/api/v1/projects',json={'title':'anonymous style route fixture'}).json()['id']
    models={}
    for kind in ('writing','visual','both'):
        response=client.post(f'/api/v1/projects/{pid}/style-cards:generate',json={'kind':kind})
        assert response.status_code==200,response.text
        models[kind]=response.json()['meta']['model']
    usage=client.get(f'/api/v1/projects/{pid}/generation-usage').json()
    buckets={(g['task'],g['model']):g['calls'] for g in usage['groups']}
    assert models=={'writing':'fake-planning','visual':'fake-visual','both':'fake-planning'},models
    assert buckets=={('planning','fake-planning'):2,('visual','fake-visual'):1},buckets
