"""Permanent anonymous HTTP/Fake regressions for ordinary explicit reveal vetoes."""
import json
import pytest
from app.config import get_settings
from app.services import ledger
from test_continuation_scope_http import seed,capture,run


def setup(db):
    p,a,b,n=seed(db)
    n.summary="陶宁、方哲和钟宁在渡口相遇。"
    truths=("纸鹤暗印归属于旧站","迟来的蓝纹船票")
    relations=[]
    for partner,truth in zip(("方哲","钟宁"),truths):
        r=ledger.write_relation(db,p,a,dict(a_name="陶宁",b_name=partner,
           surface="旧友",true_relation=truth,facade=True,
           known_by={partner:False,"读者":False}),source="author")[0]
        relations.append(r)
        ledger.write_event(db,p,a,dict(kind="reveal",state="planned",
           description="真实关系将在当章揭示："+truth,related=[r.id],
           planned_reveal_node=n.id),source="author")
    db.commit()
    return n,truths


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("phrase",[
    "不得泄露","严禁公开","不准透露","切忌揭露","禁止暴露","不允许公开",
    "不可以披露","绝不泄漏","决不能揭穿","不得向读者泄露",
])
def test_common_explicit_veto_overrides_bound_plan(client,db_session,monkeypatch,mode,phrase):
    n,(barred,allowed)=setup(db_session)
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    # Both secrets have bound events; one explicit authorization also conflicts
    # with this veto, and the other legitimate relationship must remain usable.
    res=run(client,n,instruction="本章揭露陶宁与方哲的真实关系。本章公开陶宁与钟宁的真实关系。",
        settings={"constraints":f"本章{phrase}陶宁与方哲的真实关系。禁止使用第一人称。"})
    prompt="\n".join(c[0]+c[1] for c in calls)
    assert calls and barred not in prompt
    assert barred not in json.dumps(res["context_manifest"],ensure_ascii=False)
    assert allowed in prompt
    assert "禁止使用第一人称" in prompt


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
@pytest.mark.parametrize("joiner",["但","但是本章","同时","而且","，但"])
def test_prohibition_keeps_independent_same_sentence_positive_authorization(
    client,db_session,monkeypatch,mode,joiner):
    n,(barred,allowed)=setup(db_session)
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    res=run(client,n,instruction="本章不允许公开陶宁与方哲的真实关系"+joiner+
            "允许公开陶宁与钟宁的真实关系。")
    prompt="\n".join(c[0]+c[1] for c in calls)
    assert calls and barred not in prompt and allowed in prompt
    assert barred not in json.dumps(res["context_manifest"],ensure_ascii=False)


@pytest.mark.parametrize("mode",["legacy","shadow","candidate"])
def test_conflicting_negative_after_positive_same_sentence(client,db_session,monkeypatch,mode):
    n,(barred,allowed)=setup(db_session)
    monkeypatch.setattr(get_settings(),"continuation_strategy",mode)
    calls=capture(monkeypatch)
    res=run(client,n,instruction="本章允许公开陶宁与方哲的真实关系但严禁泄露陶宁与方哲的真实关系。")
    prompt="\n".join(c[0]+c[1] for c in calls)
    assert calls and barred not in prompt and allowed in prompt
    assert barred not in json.dumps(res["context_manifest"],ensure_ascii=False)
