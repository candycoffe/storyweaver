from pathlib import Path
import hashlib,json,subprocess,shutil
root=Path(r"D:\故事编织机")
d=root/".git/dot-takeover/completeness-20261229-independent-fix02";old=root/".git/dot-takeover/completeness-20261229-independent-fix01"
e=d/"evidence";w=d/"work"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
f=read(e/"formal-freeze.json");b={x["path"]:x["sha256"] for x in f["source_files"]}
changed={r for r,h in b.items() if sha(w/r)!=h};assert changed=={"backend/app/llm/continuation_checks.py","backend/app/services/continuation_review.py"},changed
new={"backend/tests/test_r2_independent_cross_identity_object.py","backend/tests/test_r2_independent_cross_owner_return.py","backend/tests/test_completeness_object_owner_bindings.py","backend/tests/test_completeness_object_owner_local_clause.py"}
assert sha(w/"backend/tests/test_r2_independent_cross_identity_object.py")==f["independent_cross_sha"]
assert sha(w/"backend/tests/test_r2_independent_cross_owner_return.py")=="C230C2DA2657230E0A92622913A08F66CBEDF0D43FA546A80C9640BDA7FA224A"
rows=[]; static_notes=[]
for rel in sorted(changed|new):
 p=w/rel;q=root/rel
 if rel in changed:assert sha(q)==b[rel]
 else:assert not q.exists()
 before=sha(q) if q.exists() else None
 compile(p.read_text(encoding="utf-8-sig"),rel,"exec")
 other=q if q.exists() else Path("NUL")
 r=subprocess.run(["git","diff","--no-index","--check",str(other),str(p)],capture_output=True,text=True,encoding="utf-8",errors="replace")
 # git no-index may exit 1 to indicate difference; explicit diagnostics other than standard LF/CRLF are not allowed.
 bad=[line for line in (r.stdout+r.stderr).splitlines() if line.strip() and not ("will be replaced by CRLF" in line or "will be replaced by LF" in line)]
 if bad and rel in {"backend/tests/test_r2_independent_cross_identity_object.py","backend/tests/test_r2_independent_cross_owner_return.py"} and all("new blank line at EOF." in line for line in bad):static_notes.append({"path":rel,"original_source_unchanged":True,"diagnostics":bad})
 else:assert not bad,(rel,bad)
 rows.append({"path":rel,"before":before,"after":sha(p),"bytes":p.stat().st_size})
assert all(sha(root/r)==h for r,h in b.items())
m=read(root/"docs/续写完整性检查/独立复验整改交付清单.json")
out=e/"fix02-final-targets-r03.json"
out.write_text(json.dumps({"base_fix01_manifest_sha":f["previous_manifest_sha"],"source_files_verified":len(b),"delta_targets":rows,"cumulative_target_count":len(m["product_and_test_targets"])+len(new),"static_check":"syntax and source diff --check no errors; original independent scripts EOF preserved","static_notes":static_notes},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
runner=(old/"evidence/run-fix01-broad-r02.ps1").read_text(encoding="utf-8-sig").replace("completeness-20261229-independent-fix01","completeness-20261229-independent-fix02").replace("^test_(snapshot_refit_send_boundary","^test_(r2_independent_cross|snapshot_refit_send_boundary")
runner=runner.replace("'tests/test_snapshot_refit_send_boundary.py')}","'tests/test_snapshot_refit_send_boundary.py','tests/test_r2_independent_cross_identity_object.py','tests/test_r2_independent_cross_owner_return.py')}")
(e/"run-fix02-broad.ps1").write_text(runner,encoding="utf-8-sig")
print("freeze",sha(out),"delta",rows)
