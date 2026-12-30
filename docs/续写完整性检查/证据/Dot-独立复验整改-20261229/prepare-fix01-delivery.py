"""Stage an exact supplemental delivery; apply only with root approval."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, uuid
from pathlib import Path

ROOT=Path(r"D:\故事编织机")
ISO=ROOT/".git/dot-takeover/completeness-20261229-independent-fix01"
WORK,EV=ISO/"work",ISO/"evidence"
DOC=Path("docs/续写完整性检查")
REPORT=DOC/"独立复验整改实施记录.md"
ARC=DOC/"证据/Dot-独立复验整改-20261229"
MANIFEST=DOC/"独立复验整改交付清单.json"
RECEIPT=DOC/"独立复验整改核验回执.json"
ORIG_M=DOC/"交付清单.json"
ORIG_R=DOC/"交付核验回执.json"
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
def dump(p,x):
 p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n",encoding="utf-8",newline="\n")
def rooted(p,root):
 if not p.resolve().is_relative_to(root.resolve()):raise RuntimeError(f"outside path {p}")
 for q in (p,*p.parents):
  if q==root:break
  if q.exists() and (q.is_symlink() or getattr(q,"is_junction",lambda:False)()):raise RuntimeError(f"linked path {q}")
def git(*args):return subprocess.run(["git","-C",str(ROOT),*args],capture_output=True,encoding="utf-8",errors="replace")
def verify_original():
 freeze=read(EV/"formal-freeze.json")
 expected=freeze["official_manifest_sha"],freeze["old_receipt_sha"]
 if (sha(ROOT/ORIG_M),sha(ROOT/ORIG_R))!=expected:raise RuntimeError("original manifest or receipt changed")
 m=read(ROOT/ORIG_M);rr=read(ROOT/ORIG_R)
 if git("rev-parse","HEAD").stdout.strip()!=m["head"] or git("branch","--show-current").stdout.strip()!=m["branch"]:raise RuntimeError("branch/HEAD changed")
 old=m["product_and_test_targets"]+m["documentation"]+m["anonymous_evidence"]
 for r in old:
  p=ROOT/r["path"];rooted(p,ROOT)
  if not p.is_file() or sha(p)!=r["after"]:raise RuntimeError(f"original delivery collision {r['path']}")
 for r in freeze["source_files"]:
  p=ROOT/r["path"];rooted(p,ROOT)
  if sha(p)!=r["sha256"]:raise RuntimeError(f"formal source changed {r['path']}")
 return m,rr,old,freeze
def delta(freeze):
 f=read(EV/"fix-final-targets-r03.json")
 rows=f["delta_targets"];assert len({r["path"] for r in rows})==len(rows)
 b={x["path"]:x["sha256"] for x in freeze["source_files"]}
 changed={rel for rel,h in b.items() if sha(WORK/rel)!=h}
 if changed!={r["path"] for r in rows if r["before"] is not None}:raise RuntimeError(f"unexpected source delta {changed}")
 for r in rows:
  src=WORK/r["path"];dst=ROOT/r["path"];rooted(src,WORK);rooted(dst,ROOT)
  if not src.is_file() or sha(src)!=r["after"] or src.stat().st_size!=r["bytes"]:raise RuntimeError(f"frozen candidate changed {r['path']}")
  if r["before"] is None:
   if dst.exists():raise RuntimeError(f"new collision {r['path']}")
  elif b.get(r["path"])!=r["before"] or sha(dst)!=r["before"]:
   raise RuntimeError(f"delta collision {r['path']}")
 return rows
def evidence():
 allowed={".json",".jsonl",".log",".py",".patch",".ps1",".md",".csv",".cjs",".txt",".xml"}
 explicit={"formal-freeze.json","fix-final-targets.json","fix-final-targets-r02.json","fix-final-targets-r03.json","context-pack-before-overlay-compat.py","run-fix01-backend.ps1","run-fix01-broad.ps1","run-fix01-broad-r02.ps1","run-metrics-fix01.ps1","context-pack-identity-before-snapshot.py","context-pack-combined-before-refit.py","context-pack-before-limitation-fix.py","context-pack-limitation-merge-conflict.txt","prepare-fix01-delivery.py"}
 pattern=re.compile(r"^(backend-|identity-|snapshot-|reviewer-|object-|metrics-)")
 out={}
 for p in EV.iterdir():
  if p.is_file() and p.suffix.lower() in allowed and (p.name in explicit or pattern.match(p.name)):
   out[p.name]=p
 for name in ("metric-tooling","snapshot-refits-tooling","metrics-final-fix01"):
  folder=EV/name
  if not folder.is_dir():raise RuntimeError(f"missing frozen evidence directory {name}")
  for p in folder.rglob("*"):
   rel=p.relative_to(EV)
   if p.is_file() and p.suffix.lower() in allowed and not set(rel.parts)&{"__pycache__",".pytest_cache","node_modules","data","uploads","storage-state","cache","profile",".env"}:
    out[rel.as_posix()]=p
 out["network-guard/sitecustomize.py"]=ISO/"guard/sitecustomize.py"
 for rel,p in out.items():
  rooted(p,ISO)
  if not p.is_file() or re.search(r"(?i)(?:^|[/\\])(?:holdout|heldout|xiangyang|real-works|\.env)(?:[./\\_-]|$)",rel):raise RuntimeError(f"unsafe archive path {rel}")
 return out
def stage():
 m,rr,old,freeze=verify_original();rows=delta(freeze)
 if any((ROOT/x).exists() for x in (REPORT,ARC,MANIFEST,RECEIPT)):raise RuntimeError("supplemental documentation collision")
 report=EV/"独立复验整改实施记录.md"
 text=report.read_text(encoding="utf-8")
 if any(t in text for t in ("待终测","待整合","待填")):raise RuntimeError("unfinished report")
 results=read(EV/"metrics-final-fix01/statuses.json")
 if len(results)!=19 or any(r["code"]!=0 for r in results):raise RuntimeError("metrics executions not complete")
 st=ISO/"delivery-stage"
 if st.exists():raise RuntimeError("staging exists")
 st.mkdir()
 archive=st/ARC;ix=[]
 for rel,p in sorted(evidence().items()):
  to=archive/rel;to.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,to)
  h=sha(p)
  if sha(to)!=h:raise RuntimeError(f"archive copy {rel}")
  ix.append({"path":rel,"sha256":h,"bytes":p.stat().st_size})
 index=archive/"archive-sha256.json";dump(index,{"scope":"offline synthetic evidence, no real data or independent heldout answers","entries":ix})
 dest=st/REPORT;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(report,dest)
 # Append only after preserving prior HANDOFF exactly; original report/receipt remain immutable.
 hand=ROOT/"HANDOFF.md";desthand=st/"HANDOFF.md"
 note="\n\n## 2026-12-29 Dot · 续写完整性检查内部独立复验整改 FIX01\n- 保留首次交付清单、报告、原始红证及回执；补充本轮独立发现的对象/身份/并发依据同一时点修复及C组实测。\n- 本轮精确增量目标及新的匿名证据见 docs/续写完整性检查/独立复验整改实施记录.md、独立复验整改交付清单.json、独立复验整改核验回执.json。\n- 默认增量关闭；未实调、未提交、未部署；仍待再次内部独立复验及用户安排Codex后讨论启用。\n"
 desthand.write_bytes(hand.read_bytes()+note.encode("utf-8"))
 docs=[{"path":REPORT.as_posix(),"before":None,"after":sha(dest),"bytes":dest.stat().st_size},{"path":"HANDOFF.md","before":sha(hand),"after":sha(desthand),"bytes":desthand.stat().st_size}]
 er=[{"path":(ARC/x["path"]).as_posix(),"before":None,"after":x["sha256"],"bytes":x["bytes"]} for x in ix]
 er.append({"path":(ARC/"archive-sha256.json").as_posix(),"before":None,"after":sha(index),"bytes":index.stat().st_size})
 prior={r["path"]:dict(r) for r in m["product_and_test_targets"]}
 for r in rows:
  if r["path"] in prior:
   prior[r["path"]]["after"]=r["after"];prior[r["path"]]["bytes"]=r["bytes"]
  else:prior[r["path"]]=dict(r)
 cumulative=[prior[k] for k in sorted(prior)]
 assert len(cumulative)==len(m["product_and_test_targets"])+sum(r["path"] not in {x["path"] for x in m["product_and_test_targets"]} for r in rows)
 manifest=st/MANIFEST
 dump(manifest,{"head":m["head"],"branch":m["branch"],"original_manifest_sha256":sha(ROOT/ORIG_M),"original_receipt_sha256":sha(ROOT/ORIG_R),"candidate_freeze_sha256":sha(EV/"fix-final-targets-r03.json"),"original_targets_verified":len(old),"product_and_test_targets":cumulative,"delta_targets":rows,"documentation":docs,"anonymous_evidence":er,"anonymous_evidence_count":len(ix),"anonymous_evidence_index_sha256":sha(index)})
 print(json.dumps({"stage":str(st),"delta":len(rows),"cumulative":len(cumulative),"evidence":len(er),"original":len(old),"manifest_sha256":sha(manifest),"collision":0},ensure_ascii=False))
def apply():
 m,rr,old,freeze=verify_original();rows=delta(freeze)
 st=ISO/"delivery-stage";manifest=st/MANIFEST;s=read(manifest);mh=sha(manifest)
 if s["delta_targets"]!=rows:raise RuntimeError("candidate changed after staging")
 targets=rows+s["documentation"]+s["anonymous_evidence"]+[{"path":MANIFEST.as_posix(),"before":None,"after":mh,"bytes":manifest.stat().st_size}]
 newcode={r["path"] for r in rows}
 backup=ISO/"writeback-backup"
 if backup.exists() or (ROOT/RECEIPT).exists():raise RuntimeError("possible prior commit; inspect before retry")
 before_check=git("diff","--check")
 for r in targets:
  rel=r["path"];src=(WORK if rel in newcode else st)/rel;dst=ROOT/rel
  rooted(src,ISO);rooted(dst,ROOT)
  if not src.is_file() or sha(src)!=r["after"]:raise RuntimeError(f"stage changed {rel}")
  if r["before"] is None:
   if dst.exists():raise RuntimeError(f"new collision {rel}")
  elif not dst.is_file() or sha(dst)!=r["before"]:raise RuntimeError(f"collision {rel}")
 backup.mkdir()
 for r in targets:
  if r["before"] is None:continue
  to=backup/r["path"];to.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/r["path"],to)
  if sha(to)!=r["before"]:raise RuntimeError("backup mismatch")
 completed=[]
 try:
  for r in targets:
   rel=r["path"];src=(WORK if rel in newcode else st)/rel;dst=ROOT/rel
   if r["before"] is None:
    if dst.exists():raise RuntimeError(f"mid-write collision {rel}")
   elif sha(dst)!=r["before"]:raise RuntimeError(f"mid-write changed {rel}")
   dst.parent.mkdir(parents=True,exist_ok=True);tmp=dst.with_name(dst.name+".dot-"+uuid.uuid4().hex+".tmp");shutil.copyfile(src,tmp)
   if sha(tmp)!=r["after"]:raise RuntimeError(f"temporary mismatch {rel}")
   os.replace(tmp,dst);completed.append(r)
   if sha(dst)!=r["after"]:raise RuntimeError(f"written mismatch {rel}")
 except Exception:
  # Roll back only files written by this transaction and still matching our exact bytes.
  for r in reversed(completed):
   dst=ROOT/r["path"]
   if not dst.is_file() or sha(dst)!=r["after"]:continue
   if r["before"] is None:dst.unlink()
   else:
    tmp=dst.with_name(dst.name+".dot-rollback-"+uuid.uuid4().hex+".tmp");shutil.copyfile(backup/r["path"],tmp);os.replace(tmp,dst)
  raise
 touched={r["path"] for r in targets}
 unchanged=[r for r in old if r["path"] not in touched]
 for r in unchanged:
  if sha(ROOT/r["path"])!=r["after"]:raise RuntimeError(f"original target changed {r['path']}")
 for r in s["product_and_test_targets"]:
  if sha(ROOT/r["path"])!=r["after"]:raise RuntimeError(f"cumulative source mismatch {r['path']}")
 for r in targets:
  if sha(ROOT/r["path"])!=r["after"]:raise RuntimeError(f"supplemental mismatch {r['path']}")
 if sha(ROOT/ORIG_M)!=s["original_manifest_sha256"] or sha(ROOT/ORIG_R)!=s["original_receipt_sha256"]:raise RuntimeError("original history modified")
 check=git("diff","--check");prefix=(ROOT/"HANDOFF.md").read_bytes().startswith((backup/"HANDOFF.md").read_bytes())
 receipt={"manifest_sha256":mh,"original_manifest_sha256":sha(ROOT/ORIG_M),"original_receipt_sha256":sha(ROOT/ORIG_R),"targets":len(targets),"delta_source_count":len(rows),"cumulative_source_count":len(s["product_and_test_targets"]),"original_valid_except_updated_count":len(unchanged),"sha_mismatch":0,"collision":0,"handoff_prefix_unchanged":prefix,"git_diff_check_before":before_check.returncode,"git_diff_check_after":check.returncode,"git_diff_check_output":check.stdout+check.stderr,"head":git("rev-parse","HEAD").stdout.strip(),"branch":git("branch","--show-current").stdout.strip(),"no_commit_or_deploy":True}
 local=ISO/"writeback-receipt.json";dump(local,receipt);dest=ROOT/RECEIPT
 if dest.exists():raise RuntimeError("receipt collision")
 tmp=dest.with_name(dest.name+".dot-"+uuid.uuid4().hex+".tmp");shutil.copyfile(local,tmp);os.replace(tmp,dest)
 if sha(dest)!=sha(local):raise RuntimeError("receipt mismatch")
 print(json.dumps({**receipt,"receipt_sha256":sha(dest)},ensure_ascii=False))
 if check.returncode or not prefix:raise RuntimeError("final worktree check requires review")
if __name__=="__main__":
 parser=argparse.ArgumentParser();parser.add_argument("action",choices=("stage","apply"));args=parser.parse_args();stage() if args.action=="stage" else apply()
