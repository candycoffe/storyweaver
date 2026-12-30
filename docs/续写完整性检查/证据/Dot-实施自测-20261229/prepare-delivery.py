from __future__ import annotations
import argparse,hashlib,json,os,re,shutil,subprocess,uuid
from pathlib import Path
ROOT=Path(r"D:\故事编织机")
ISO=ROOT/".git"/"dot-takeover"/"completeness-20261229"
WORK,EV=ISO/"work",ISO/"evidence"
DOC=Path("docs")/"续写完整性检查"
ARC=DOC/"证据"/"Dot-实施自测-20261229"
REPORT=DOC/"实施记录.md"
MANIFEST=DOC/"交付清单.json"
RECEIPT=DOC/"交付核验回执.json"
CHANGED=set("""backend/app/agent/tools.py
backend/app/config.py
backend/app/llm/context_manifest.py
backend/app/llm/context_pack.py
backend/app/llm/continuation_fit.py
backend/app/llm/continuation_selection.py
backend/app/llm/service.py
backend/app/routers/tree.py
backend/app/schemas.py
backend/app/services/consistency_audit.py
backend/app/services/content_generation.py
backend/app/services/content_review.py
backend/app/services/ledger.py
backend/app/services/quality_gate.py
backend/app/services/semantic_audit.py
frontend/openapi.json
frontend/src/api/ledger.ts
frontend/src/api/schema.d.ts
frontend/src/api/tree.ts
frontend/src/components/generation/ai-content-preview-dialog.tsx
frontend/src/components/generation/content-conflict-panel.tsx
frontend/src/components/generation/context-manifest-list.tsx
frontend/src/components/generation/semantic-audit-panel.tsx
frontend/src/components/tree/content-audit-panel.tsx""".splitlines())
NEW=set("""backend/app/llm/continuation_checks.py
backend/app/services/continuation_flow.py
backend/app/services/continuation_review.py
backend/app/services/continuation_semantic.py
frontend/src/components/generation/semantic-audit-panel.test.ts
frontend/src/components/tree/content-audit-panel.test.ts
frontend/src/lib/draft-review-scope.test.ts
frontend/src/lib/draft-review-scope.ts
e2e/specs/probes/completeness-scope/sitecustomize.py""".splitlines())
NEW.update(f"backend/scripts/eval_completeness_{x}.py" for x in "aggregate assess baseline budget cases fixtures journey_capture perf preview probes refits timeline".split())
NEW.update(f"backend/tests/test_completeness_{x}.py" for x in "contract_boundaries gate history_delivery history_lookup history_security history_remaining history_pair_budget pipeline recovered_authority review review_public review_remaining".split())
NEW.update(f"e2e/specs/completeness-{x}.cjs" for x in "draft-lifecycle review-scope source-notes style-rewrite".split())
DIRECTORIES=set("""B-before-01 B-before-02 B-before-s01 B-on-diagnostic01 B-on-diagnosticsup01 B-on-diagnosticsup02 B-timeline-before-01 B-timeline-on-diagnostic01 C-journey-before-01 C-journey-on-diagnostic01 C-preview-before-01 C-preview-before-02 C-preview-on-diagnostic01 C03-before-01 C03-conditions C03-on-diagnostic01 C04-big-diagnostic01 C04-smoke-01 completeness-public completeness-public-supplement completeness-timeline metrics-final metrics-final-r02 metrics-final-r03-preview metrics-final-r04 B-on-history-pair-r01 B-on-history-pair-r02 journey-capture ui-test-runner""".split())
SUFFIXES={".json",".jsonl",".log",".py",".ps1",".md",".cjs",".csv"}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def dump(p,obj):
 p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8",newline="\n")
def rooted(p,root):
 if not p.resolve().is_relative_to(root.resolve()):raise RuntimeError(f"escaped path {p}")
 for q in (p,*p.parents):
  if q==root:break
  if q.exists() and (q.is_symlink() or getattr(q,"is_junction",lambda:False)()):raise RuntimeError(f"linked path {q}")
def git(*args):
 return subprocess.run(["git","-C",str(ROOT),*args],capture_output=True,encoding="utf-8",errors="replace")
def baseline():
 b=read(EV/"baseline.json");rs=b["files"]+read(EV/"baseline-augmentation.json")["files"]
 assert len({r["path"] for r in rs})==len(rs)
 if git("rev-parse","HEAD").stdout.strip()!=b["head"]:raise RuntimeError("HEAD changed")
 for r in rs:
  p=ROOT/r["path"];rooted(p,ROOT)
  if not p.is_file() or sha(p)!=r["sha256"]:raise RuntimeError(f"original collision {r['path']}")
 return b,rs
def code(rs):
 orig={r["path"]:r for r in rs}
 actual=set()
 for rel,r in orig.items():
  p=WORK/rel
  if not p.is_file():raise RuntimeError(f"candidate missing {rel}")
  if sha(p)!=r["sha256"]:actual.add(rel)
 if actual!=CHANGED:raise RuntimeError(f"unexpected tracked change {actual-CHANGED}; missing {CHANGED-actual}")
 out=[]
 for rel in sorted(CHANGED|NEW):
  src,dst=WORK/rel,ROOT/rel;rooted(src,WORK);rooted(dst,ROOT)
  if not src.is_file():raise RuntimeError(f"missing target {rel}")
  old=orig[rel]["sha256"] if rel in orig else None
  if (old is None and dst.exists()) or (old is not None and sha(dst)!=old):raise RuntimeError(f"target collision {rel}")
  out.append(dict(path=rel,before=old,after=sha(src),bytes=src.stat().st_size))
 return out
def evidence():
 out={}
 pattern=r"^(?:B-|C-|C03-|C04-|G01-|S03-|history-|review-|pipeline-|backend-|full-backend-|ui-|baseline(?:-augmentation)?\.json$|run-(?:backend|metrics|ui)-final\.ps1$|run-ui-label-proof\.ps1$|run-ui-final04freeze\.ps1$|run-metrics-resume\.ps1$|run-metrics-final-r04\.ps1$|metrics-final-|prepare-delivery\.py$)"
 for p in EV.iterdir():
  if p.is_file() and p.suffix.lower() in SUFFIXES and re.match(pattern,p.name):out[p.name]=p
 for name in sorted(DIRECTORIES):
  folder=EV/name
  if not folder.exists():continue
  for p in folder.rglob("*"):
   if p.is_file() and p.suffix.lower() in SUFFIXES and not set(p.parts)&{"node_modules",".pytest_cache","__pycache__","data","uploads","cache","profile","storage-state"}:
    out[p.relative_to(EV).as_posix()]=p
 out["network-guard/sitecustomize.py"]=ISO/"guard"/"sitecustomize.py"
 # Exact frozen metric evidence supplied by measurement worker; validate all 1460 ordinary files.
 metric=EV/"metrics-evidence-index.json"
 if sha(metric)!="30060F9A711D1F11CEA6C1112CCC0FCA50F3D8AC11C60579A3B48E7E50C2FC90":raise RuntimeError("metric index changed")
 mi=read(metric)
 if mi["count"]!=1460 or len(mi["entries"])!=1460:raise RuntimeError("metric index incomplete")
 for q in mi["entries"]:
  rel=q["rel"];src=ISO/rel;rooted(src,ISO)
  if not src.is_file() or src.stat().st_size!=q["bytes"] or sha(src)!=q["sha256"].upper():raise RuntimeError(f"metric input changed {rel}")
  if rel.startswith("evidence/"):out[rel[len("evidence/"):]]=src
  elif rel.startswith("work/") and rel[len("work/"):] in NEW:pass
  else:raise RuntimeError(f"metric unlisted source {rel}")
 out[metric.name]=metric
 # Exact regenerated API contract artifacts retained as evidence, not source replacements.
 for x in ("ui-contract-verify/openapi.json","ui-contract-verify/schema.d.ts"):
  out[x]=EV/x
 for rel,p in out.items():
  rooted(p,ISO)
  if not p.is_file() or re.search(r"(?i)(?:^|[/\\])(?:holdout|heldout|xiangyang|real-works|\.env)(?:[./\\_-]|$)",rel):raise RuntimeError(f"unsafe evidence {rel}")
 return out
def stage():
 b,rs=baseline();rows=code(rs)
 frozen=read(EV/"backend-source-freeze-final04freeze.json")
 if frozen["targets"]!=rows:raise RuntimeError("source changed during frozen broad regression")
 src=WORK/REPORT
 text=src.read_text(encoding="utf-8")
 if "待终测" in text or "待复测 |" in text:raise RuntimeError("report has incomplete placeholders")
 dest=ISO/"delivery-stage"
 if dest.exists() or any((ROOT/x).exists() for x in (REPORT,MANIFEST,ARC,RECEIPT)):raise RuntimeError("staging or docs collision")
 dest.mkdir()
 arc=dest/ARC;index=[]
 for rel,p in sorted(evidence().items()):
  to=arc/rel;to.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,to)
  h=sha(p)
  if sha(to)!=h:raise RuntimeError(f"archive copy mismatch {rel}")
  index.append(dict(path=rel,sha256=h,bytes=p.stat().st_size))
 ix=arc/"archive-sha256.json";dump(ix,dict(scope="offline synthetic evidence only",entries=index))
 report=dest/REPORT;report.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,report)
 note=("\n\n## 2026-12-29 Dot · 续写完整性检查（自测交付）\n"
 "- 当前开关默认关闭 STORYWEAVER_CONTINUATION_CHECKS=false，保留 candidate；无新迁移或真实模型调用。\n"
 "- 逐项验证、原红证据、阶段/成本/性能、已知未完整项及关闭方式见 docs/续写完整性检查/实施记录.md。\n"
 "- 文件增量 SHA 与归档索引见 docs/续写完整性检查/交付清单.json 和 证据/Dot-实施自测-20261229/archive-sha256.json。\n"
 "- H01~H03 与最终启用判断由用户安排 Codex 独立验收。未提交、未部署；不自动开启增量。\n")
 old=ROOT/"HANDOFF.md";(dest/"HANDOFF.md").write_bytes(old.read_bytes()+note.encode())
 docs=[dict(path=REPORT.as_posix(),before=None,after=sha(report),bytes=report.stat().st_size),
       dict(path="HANDOFF.md",before=sha(old),after=sha(dest/"HANDOFF.md"),bytes=(dest/"HANDOFF.md").stat().st_size)]
 evrows=[dict(path=(ARC/r["path"]).as_posix(),before=None,after=r["sha256"],bytes=r["bytes"]) for r in index]
 evrows.append(dict(path=(ARC/"archive-sha256.json").as_posix(),before=None,after=sha(ix),bytes=ix.stat().st_size))
 dump(dest/MANIFEST,dict(head=b["head"],branch=b["branch"],collision_checked=len(rs),product_and_test_targets=rows,documentation=docs,anonymous_evidence_count=len(index),anonymous_evidence_index_sha256=sha(ix),anonymous_evidence=evrows))
 print(json.dumps(dict(stage=str(dest),code=len(rows),docs=3,evidence=len(evrows),manifest=sha(dest/MANIFEST),collision=0),ensure_ascii=False))
def apply():
 b,rs=baseline();rows=code(rs)
 staged=ISO/"delivery-stage"
 m=read(staged/MANIFEST)
 if m["product_and_test_targets"]!=rows:raise RuntimeError("code changed after staging")
 mh=sha(staged/MANIFEST)
 targets=rows+m["documentation"]+m["anonymous_evidence"]+[dict(path=MANIFEST.as_posix(),before=None,after=mh,bytes=(staged/MANIFEST).stat().st_size)]
 backup=ISO/"writeback-backup"
 if (ROOT/RECEIPT).exists():raise RuntimeError("receipt collision")
 full_before=git("diff","--check")
 if backup.exists():raise RuntimeError("backup already exists; inspect prior operation")
 for r in targets:
  rel=r["path"];src=(WORK if rel in CHANGED|NEW else staged)/rel;dst=ROOT/rel
  rooted(src,ISO);rooted(dst,ROOT)
  if not src.is_file() or sha(src)!=r["after"]:raise RuntimeError(f"staged source changed {rel}")
  if (r["before"] is None and dst.exists()) or (r["before"] is not None and (not dst.is_file() or sha(dst)!=r["before"])):raise RuntimeError(f"collision {rel}")
 backup.mkdir()
 for r in targets:
  if r["before"] is None:continue
  p=backup/r["path"];p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/r["path"],p)
  if sha(p)!=r["before"]:raise RuntimeError("backup mismatch")
 completed=[]
 try:
  for r in targets:
   rel=r["path"];src=(WORK if rel in CHANGED|NEW else staged)/rel;dst=ROOT/rel
   if (r["before"] is None and dst.exists()) or (r["before"] is not None and (not dst.is_file() or sha(dst)!=r["before"])):raise RuntimeError(f"mid-write collision {rel}")
   dst.parent.mkdir(parents=True,exist_ok=True)
   tmp=dst.with_name(dst.name+".dot-"+uuid.uuid4().hex+".tmp")
   shutil.copyfile(src,tmp)
   if sha(tmp)!=r["after"]:raise RuntimeError(f"copy mismatch {rel}")
   os.replace(tmp,dst);completed.append(r)
   if sha(dst)!=r["after"]:raise RuntimeError(f"written SHA mismatch {rel}")
 except Exception:
  for r in reversed(completed):
   dst=ROOT/r["path"]
   if dst.is_file() and sha(dst)==r["after"]:
    if r["before"] is None:dst.unlink()
    else:
     tmp=dst.with_name(dst.name+".dot-rollback-"+uuid.uuid4().hex+".tmp");shutil.copyfile(backup/r["path"],tmp);os.replace(tmp,dst)
  raise
 touched={r["path"] for r in targets}
 unchanged=[r for r in rs if r["path"] not in touched]
 for r in unchanged:
  if sha(ROOT/r["path"])!=r["sha256"]:raise RuntimeError(f"non-target changed {r['path']}")
 for r in targets:
  if sha(ROOT/r["path"])!=r["after"]:raise RuntimeError(f"final mismatch {r['path']}")
 g=git("diff","--check","--",*sorted(CHANGED))
 full_after=git("diff","--check")
 receipt=dict(targets=len(targets),code_and_test=len(rows),non_target_frozen_unchanged=len(unchanged),sha_mismatch=0,collision=0,manifest_sha256=mh,git_diff_check_code=g.returncode,git_diff_check_output=g.stdout+g.stderr,head=git("rev-parse","HEAD").stdout.strip(),branch=git("branch","--show-current").stdout.strip(),full_diff_check_before=full_before.returncode,full_diff_check_after=full_after.returncode,full_diff_check_after_output=full_after.stdout+full_after.stderr,handoff_original_prefix_sha256=sha(backup/'HANDOFF.md'),handoff_prefix_unchanged=(ROOT/'HANDOFF.md').read_bytes().startswith((backup/'HANDOFF.md').read_bytes()),no_commit_or_deploy=True)
 dump(ISO/"writeback-receipt.json",receipt)
 if not (ROOT/RECEIPT).exists():
  tmp=(ROOT/RECEIPT).with_name(RECEIPT.name+".dot-"+uuid.uuid4().hex+".tmp")
  shutil.copyfile(ISO/"writeback-receipt.json",tmp);os.replace(tmp,ROOT/RECEIPT)
  if sha(ROOT/RECEIPT)!=sha(ISO/"writeback-receipt.json"):raise RuntimeError("receipt copy mismatch")
 print(json.dumps({**receipt,"receipt_sha256":sha(ROOT/RECEIPT)},ensure_ascii=False))
 if g.returncode:raise RuntimeError("official git diff check needs investigation")
if __name__=="__main__":
 parser=argparse.ArgumentParser()
 parser.add_argument("action",choices=("stage","apply"))
 args=parser.parse_args();stage() if args.action=="stage" else apply()

