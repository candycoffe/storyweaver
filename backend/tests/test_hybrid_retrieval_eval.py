from scripts.eval_hybrid_retrieval import CASES, run


def test_synthetic_hybrid_is_scope_safe_and_reproducible():
    a, b = run(), run()
    assert len(a["cases"]) == len(CASES) == 24
    assert a["baseline"]["scope_leaks"] == a["hybrid"]["scope_leaks"] == 0
    for left, right in zip(a["cases"], b["cases"]):
        assert left["baseline"] == right["baseline"]
        assert left["hybrid"] == right["hybrid"]
        if left["baseline"]:
            assert left["baseline"] == left["hybrid"]
        assert set(left["hybrid"]) <= set(left["allowed"])
    assert a["baseline"]["recall_by_group"]["exact"] == 1.0
    assert a["baseline"]["recall_by_group"]["alias"] == 1.0
