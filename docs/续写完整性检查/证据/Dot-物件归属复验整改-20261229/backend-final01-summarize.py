from pathlib import Path
import hashlib,json,collections
from xml.etree import ElementTree
e=Path(__file__).parent; p=e/"backend-on-final01.xml"
f=json.loads((e/"fix02-final-targets-r01.json").read_text(encoding="utf-8"))
new={Path(r["path"]).stem for r in f["delta_targets"] if r["before"] is None}
special={"test_independent_completeness_edges","test_independent_named_identity","test_independent_ledger_snapshot","test_concurrent_snapshot_boundaries","test_snapshot_refit_send_boundary"}|new
old={"test_agent_runtime::test_token_budget_stops_before_another_provider_request","test_content_api::test_semantic_fail_triggers_rewrite","test_content_api::test_semantic_error_does_not_block","test_continuation_matrix_entry::test_i01_ordinary_sse_agent_and_gate_rewrite","test_remediation_visibility::test_budget_slice_cannot_leak_partial_secret[candidate]"}|{"test_remediation_review_overlay::test_patch_review_effective_state_and_rewrite["+mode+"-"+flag+"-candidate]" for mode in ("ordinary","sse") for flag in ("False","True")}
counts=collections.Counter();per=collections.defaultdict(collections.Counter);failed=[]
for case in ElementTree.parse(p).iter("testcase"):
 module=case.attrib.get("classname","").split(".")[-1];name=case.attrib.get("name","")
 status="failed" if case.find("failure") is not None else "error" if case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
 counts[status]+=1
 if module.startswith("test_completeness") or module in special:per[module][status]+=1
 if status in ("failed","error"):failed.append(module+"::"+name)
total=collections.Counter();delta=collections.Counter()
for m,v in per.items():total.update(v);delta.update(v if m in new else {})
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
x={"freeze_sha256":sha(e/"fix02-final-targets-r01.json"),"xml_sha256":sha(p),"counts":dict(counts),"failed":failed,"known_old_expected":sorted(old),"unexpected_failures":sorted(set(failed)-old),"old_expected_missing":sorted(old-set(failed)),"all_special":dict(total),"fix02_new":dict(delta),"new_modules":{m:dict(per[m]) for m in sorted(new)}}
out=e/"backend-final01-junit-summary.json";assert not out.exists();out.write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps(x,ensure_ascii=False))
assert not x["unexpected_failures"] and not x["old_expected_missing"] and total["passed"] and not any(total[k] for k in ("failed","error","skipped")) and delta["passed"]==23
r=e/"物件归属复验整改实施记录.md";s=r.read_text(encoding="utf-8");assert s.count("【末版JUnit待终测】")==1
lines=[f"r01末版完整开启实际 {counts['passed']}通过、{counts['failed']}原旧互斥失败、1安全筛除，无新增实质失败。原完整性、FIX01及FIX02新增合计 {total['passed']}/{total['passed']}，FIX02三个永久新模块 {delta['passed']}/{delta['passed']}；两独立真红原样及其短名正例均转绿。JUnit SHA {sha(p)}；逐项与冻结原9旧断言比较、模块统计见 backend-final01-junit-summary.json SHA {sha(out)}。命令 run-fix02-broad.ps1 -Phase on -Tag final01，完整输出 backend-on-final01.log。原9具体如下，不删除、不弱化：",""]+["- "+k for k in failed]+["","原旧断言冲突说明见首次《实施记录.md》第4节和FIX01《独立复验整改实施记录.md》第7节。上一轮独立R2已真实off1752/1跳13筛、on1205/9旧红/1筛、legacy/shadow各198、独立搜索2通过但其两真实新缺陷已在本轮整改，本轮关闭全量、前端/浏览器应由独立R3重新核验，不能将R2数据冒充本轮现源码。候选开启全集、全部新增以及B/C末版数据为本轮实际证据。"]
r.write_text(s.replace("【末版JUnit待终测】","\n".join(lines),1),encoding="utf-8",newline="\n")

