"""Real HTTP gate with default Fake."""
import pytest
from sqlalchemy import select
from app.models import NarrativeFact
from app.services.ledger_sync import content_hash

@pytest.mark.parametrize("body,expected_change", [
    ("夜色很深。🕯她没参加葬礼。明天再来。", True),
    ("林默收起雨伞。如果明天会下雨，他就不出门。", True),
    ("如果明天会死。", False),
])
def test_chapter_impact_confirm_gate(client,session_factory,body,expected_change):
    p=client.post("/api/v1/projects",json={"title":"Synthetic chapter impact"}).json()["id"]
    def create(title,body,parent=None):
        r=client.post(f"/api/v1/projects/{p}/nodes",json={"title":title,"summary":"事件","core":"核心","content":body,"parent_id":parent})
        assert r.status_code==201,r.text
        return r.json()
    a=create("第一章 出海","林舟在海上遇难了。")
    b=create("第二章 回家","夜色很深。🕯她没有参加葬礼。明天再来。",a["id"])
    assert client.post(f"/api/v1/nodes/{b['id']}/select").status_code==200
    assert client.patch(f"/api/v1/nodes/{a['id']}",json={"content":"林舟在海上失踪了。"}).status_code==200
    r=client.patch(f"/api/v1/nodes/{b['id']}",json={"content":body,"ledger_sync":"gate",
       "idempotency_key":"chapter-impact-v04","base_content_hash":content_hash(b["content"])})
    assert r.status_code==200,r.text
    assert r.json()["content"]==body
    assert r.json()["ledger_sync"]["status"]=="succeeded"
    assert r.json()["ledger_sync"]["result"]["no_changes"] is not expected_change
    assert r.json()["ledger_sync"]["result"]["accepted_empty"] is False
    assert client.get(f"/api/v1/nodes/{b['id']}").json()["content"]==body
    with session_factory() as session:
        rows=session.scalars(select(NarrativeFact).where(NarrativeFact.valid_from_node==b["id"])).all()
        if expected_change:
            assert len(rows)==1
            expected=body.split("。",1)[0]+"。"
            assert rows[0].evidence==expected
            assert rows[0].value=="假模型提取："+expected
        else:
            assert rows==[]

def test_completed_quote_does_not_absorb_next_uncertain_sentence():
    from app.llm.ledger_extraction import validate_confirmed_evidence
    text="她取下铜钥匙。明天也许会回来。"
    quote="她取下铜钥匙。"
    got=validate_confirmed_evidence({"evidence":quote},text)
    assert text[got["evidence_start"]:got["evidence_end"]]==quote


def test_completed_quote_without_punctuation_is_same_scope():
    from app.llm.ledger_extraction import validate_confirmed_evidence
    text="她取下铜钥匙。明天也许会回来。"
    got=validate_confirmed_evidence({"evidence":"她取下铜钥匙"},text)
    assert text[got["evidence_start"]:got["evidence_end"]]=="她取下铜钥匙"


@pytest.mark.parametrize("text,quote",[
    ("如果她取下铜钥匙，门可能打开。","她取下铜钥匙"),
    ("她取下铜钥匙。明天也许会回来。","她取下铜钥匙。明天也许会回来。"),
])
def test_same_sentence_or_cross_sentence_uncertainty_still_rejected(text,quote):
    from app.llm.ledger_extraction import validate_confirmed_evidence
    from app.errors import AppError
    with pytest.raises(AppError) as err:
        validate_confirmed_evidence({"evidence":quote},text)
    assert err.value.code=="LEDGER_EVIDENCE_UNCERTAIN"
