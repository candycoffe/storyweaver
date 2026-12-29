"""Legacy raw rows have no chapter-local sequence: never use UUID for truth."""
import pytest
from sqlalchemy.orm import sessionmaker
from app.db import create_engine_for,init_db
from app.models import NarrativeFact,Node,Project
from app.services import ledger


@pytest.mark.parametrize("reverse",[False,True])
def test_raw_legacy_same_scope_order_is_semantic(reverse):
    engine=create_engine_for("sqlite:///:memory:")
    init_db(engine)
    factory=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
    with factory() as s:
        p=Project(title="synthetic deterministic")
        s.add(p);s.flush()
        root=Node(project_id=p.id,title="r",summary="r")
        s.add(root);s.flush()
        cutoff=Node(project_id=p.id,parent_id=root.id,title="end",summary="end")
        s.add(cutoff);s.flush()
        def row(id,predicate,value,*,start=root.id,end=None,subject_id=None,status="active"):
            return NarrativeFact(id=id,project_id=p.id,subject_type="character",subject_name="same",
                subject_id=subject_id,predicate=predicate,value=value,valid_from_node=start,valid_to_node=end,status=status,
                confidence="fact",source="author",created_at="2020-01-01",updated_at="2020-01-01")
        ids=["a","z"] if not reverse else ["z","a"]
        rows=[
            row(ids[0]+"-1","resolved","expired",end=cutoff.id,status="superseded"),
            row(ids[1]+"-1","resolved","live"),
            row(ids[0]+"-2","ambiguous","left"),row(ids[1]+"-2","ambiguous","right"),
            row(ids[0]+"-3","all-expired","left",end=cutoff.id,status="superseded"),
            row(ids[1]+"-3","all-expired","right",end=cutoff.id,status="superseded"),
            row(ids[0]+"-4","no-resurrection","old"),
            row(ids[1]+"-4","no-resurrection","newer expired",start=cutoff.id,end=cutoff.id,status="superseded"),
            row(ids[0]+"-5","distinct","one",subject_id="person-1"),
            row(ids[1]+"-5","distinct","two",subject_id="person-2"),
            row(ids[0]+"-6","same-value","shared"),row(ids[1]+"-6","same-value","shared"),
        ]
        s.add_all(rows if not reverse else list(reversed(rows)));s.commit()
        current=ledger.collect_valid(s,p.id,[root,cutoff],cutoff.id)[0]
        observed=[(r.predicate,r.subject_id,r.value) for r in current]
        assert set(observed)=={("resolved",None,"live"),("distinct","person-1","one"),
                              ("distinct","person-2","two"),("same-value",None,"shared")}
        assert len(observed)==4
        # At the earlier chapter neither ordering can establish which of the
        # two live versions of "resolved" preceded the other.
        previous=ledger.collect_valid(s,p.id,[root],root.id)[0]
        assert "resolved" not in {r.predicate for r in previous}
        assert "no-resurrection" in {r.predicate for r in previous}
    engine.dispose()
