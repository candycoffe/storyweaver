from pathlib import Path
import xml.etree.ElementTree as ET,collections,json
root=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3")
expected={
"test_agent_runtime::test_token_budget_stops_before_another_provider_request",
"test_content_api::test_semantic_fail_triggers_rewrite",
"test_content_api::test_semantic_error_does_not_block",
"test_continuation_matrix_entry::test_i01_ordinary_sse_agent_and_gate_rewrite",
"test_remediation_review_overlay::test_patch_review_effective_state_and_rewrite[ordinary-False-candidate]",
"test_remediation_review_overlay::test_patch_review_effective_state_and_rewrite[ordinary-True-candidate]",
"test_remediation_review_overlay::test_patch_review_effective_state_and_rewrite[sse-False-candidate]",
"test_remediation_review_overlay::test_patch_review_effective_state_and_rewrite[sse-True-candidate]",
"test_remediation_visibility::test_budget_slice_cannot_leak_partial_secret[candidate]",
}
data={}
for mode in ("off","on"):
 rows=[]
 for row in ET.parse(root/f"full-{mode}.xml").iter("testcase"):
  mod=row.attrib["classname"].split(".")[0] if "." not in row.attrib["classname"] else next((x for x in row.attrib["classname"].split(".") if x.startswith("test_")),row.attrib["classname"])
  status=next((k for k in ("failure","error","skipped") if row.find(k) is not None),"passed")
  rows.append({"module":mod,"name":row.attrib["name"],"status":status})
 fails={x["module"]+"::"+x["name"] for x in rows if x["status"] in ("failure","error")}
 assert fails==(expected if mode=="on" else set()),fails
 assert (mode!="off" or all(any(y["module"]+"::"+y["name"]==n and y["status"]=="passed" for y in rows) for n in expected))
 counts=collections.defaultdict(collections.Counter)
 for x in rows:counts[x["module"]][x["status"]]+=1
 new=[x for x in rows if x["module"].startswith(("test_completeness_","test_independent_","test_r2_independent_")) or x["module"] in ("test_concurrent_snapshot_boundaries","test_snapshot_refit_send_boundary")]
 assert len(new)==292 and all(x["status"]=="passed" for x in new),(mode,len(new))
 data[mode]={"total_collected":len(rows),"counts":dict(collections.Counter(x["status"] for x in rows)),"new_permanent_and_independent_pass":len(new),"failures":sorted(fails),"modules":{k:dict(v) for k,v in sorted(counts.items())}}
 if mode=="on":data["on"]["new_tests_detail"]=new
print(json.dumps(data,ensure_ascii=False,indent=2))
