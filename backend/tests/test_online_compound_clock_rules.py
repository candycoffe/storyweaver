"""Fixed daily compound adverbs are not part of the world-rule subject."""
import pytest
from app.schemas import dump_json
from test_online_history_denials import _check, WORLD
from test_remediation_selection import chain

@pytest.mark.parametrize("rule,text,expected", [
 ("白塔每天固定三点二十报时。","白塔只在正午报时，从不在三点二十报时。",True),
 ("白塔每日固定在凌晨三点二十报时。","白塔从不在凌晨三点二十报时。",True),
 ("白塔每天固定三点二十报时。","白塔依然在三点二十报时。",False),
 ("白塔每天固定三点二十报时。","白塔今天没在三点二十报时。",False),
 ("白塔每天固定三点二十报时。","东港白塔只在正午报时。",False),
 ("白塔偶尔在三点二十报时。","白塔只在正午报时。",False),
 ("白塔并非每天固定三点二十报时。","白塔只在正午报时。",False),
 ("每天书店每日固定在凌晨三点二十开门。","书店只在正午开门。",False),
 ("白塔每天固定三点二十报时。","白塔从不在下午三点二十报时。",False),
])
def test_compound_rule(db_session,rule,text,expected):
    p,path=chain(db_session, [], "时刻规则测试")
    p.story_bible_json=dump_json({"rules":rule}); db_session.commit()
    conflicts=[x for x in _check(db_session,p,path[-1],text) if x.rule_id==WORLD]
    assert bool(conflicts) is expected
    if expected:
        assert len(conflicts)==1 and conflicts[0].ledger_entry==rule and conflicts[0].source_id==p.id
