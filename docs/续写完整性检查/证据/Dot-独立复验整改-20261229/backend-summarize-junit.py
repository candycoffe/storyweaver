"""Summarize actual final on JUnit testcases, keeping all failures explicit."""
from pathlib import Path
from xml.etree import ElementTree
import collections, hashlib, json
e=Path(__file__).parent
p=e/"backend-on-final03.xml"
tree=ElementTree.parse(p)
changes=json.loads((e/"fix-final-targets-r03.json").read_text(encoding="utf-8"))
new_modules={Path(x["path"]).stem for x in changes["delta_targets"] if x["before"] is None and x["path"].startswith("backend/tests/")}
counts=collections.Counter(); per=collections.defaultdict(collections.Counter); failed=[]
for case in tree.iter("testcase"):
 module=case.attrib.get("classname","").split(".")[-1]
 name=case.attrib.get("name","")
 status="failed" if case.find("failure") is not None else "error" if case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
 counts[status]+=1
 if module.startswith("test_completeness") or module in new_modules:per[module][status]+=1
 if status in {"failed","error"}:failed.append(module+"::"+name)
old_expected={
"test_agent_runtime::test_token_budget_stops_before_another_provider_request",
"test_content_api::test_semantic_fail_triggers_rewrite",
"test_content_api::test_semantic_error_does_not_block",
"test_continuation_matrix_entry::test_i01_ordinary_sse_agent_and_gate_rewrite",
"test_remediation_visibility::test_budget_slice_cannot_leak_partial_secret[candidate]",
}|{"test_remediation_review_overlay::test_patch_review_effective_state_and_rewrite["+mode+"-"+flag+"-candidate]" for mode in ("ordinary","sse") for flag in ("False","True")}
new_counts=collections.Counter()
for x in new_modules:new_counts.update(per[x])
all_special=collections.Counter()
for x in per.values():all_special.update(x)
result={"xml_sha256":hashlib.sha256(p.read_bytes()).hexdigest().upper(),"freeze_sha256":hashlib.sha256((e/"fix-final-targets-r03.json").read_bytes()).hexdigest().upper(),"counts":dict(counts),"failed":failed,"known_old_expected":sorted(old_expected),"unexpected_failures":sorted(set(failed)-old_expected),"old_expected_missing":sorted(old_expected-set(failed)),"new_FIX01_modules":{x:dict(per[x]) for x in sorted(new_modules)},"new_FIX01_totals":dict(new_counts),"all_initial_plus_FIX01_new_totals":dict(all_special),"all_special_modules":{x:dict(v) for x,v in sorted(per.items())}}
out=e/"backend-final03-junit-summary.json"
assert not out.exists()
out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps({k:v for k,v in result.items() if k!="all_special_modules"},ensure_ascii=False))
assert not result["unexpected_failures"] and all(per[x]["passed"] and not any(per[x][k] for k in ("failed","error","skipped")) for x in new_modules),result
