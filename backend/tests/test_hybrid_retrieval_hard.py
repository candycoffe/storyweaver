from scripts.eval_hybrid_retrieval_hard import CASES, run


def test_frozen_hard_retrieval_reproducible_and_scope_bounded():
    left, right = run(), run()
    assert left == right
    assert len(CASES) == len(left["cases"]) == 32
    assert left["positive"] == left["negative"] == 16
    assert all(m["scope_leaks"] == 0 for m in left["methods"].values())
    assert left["methods"]["guarded"]["negative_abstention"] >= left["methods"]["baseline"]["negative_abstention"]
    # Preserve the independently frozen outcome, including the observed miss.
    assert left["methods"]["guarded"]["recall_at_3"] == 15/16
    assert next(case for case in left["cases"] if case["query"] == "郑同 红伞")["guarded"] == []