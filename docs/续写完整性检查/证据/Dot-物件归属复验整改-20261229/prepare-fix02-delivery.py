"""FIX02 exact supplemental delivery. Stage in .git isolation; apply only after root approval."""
from __future__ import annotations
import argparse,hashlib,json,os,re,shutil,subprocess,uuid
from pathlib import Path
ROOT=Path(r"D:\故事编织机")
ISO=ROOT/".git/dot-takeover/completeness-20261229-independent-fix02"
WORK,EV=ISO/"work",ISO/"evidence"
DOC=Path("docs/续写完整性检查")
REPORT=DOC/"物件归属复验整改实施记录.md"
MANIFEST=DOC/"物件归属复验整改交付清单.json"
RECEIPT=DOC/"物件归属复验整改核验回执.json"
ARCH=DOC/"证据/Dot-物件归属复验整改-20261229"
ORIG_M,ORIG_R=DOC/"交付清单.json",DOC/"交付核验回执.json"
PREV_M,PREV_R=DOC/"独立复验整改交付清单.json",DOC/"独立复验整改核验回执.json"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def dump(p,x):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n",encoding="utf-8",newline="\n")
def rooted(p,root):
    if not p.resolve().is_relative_to(root.resolve()):raise RuntimeError(f"path outside {p}")
    for q in (p,*p.parents):
        if q==root:break
        if q.exists() and (q.is_symlink() or getattr(q,"is_junction",lambda:False)()):raise RuntimeError(f"linked path {q}")
def git(*args):return subprocess.run(["git","-C",str(ROOT),*args],capture_output=True,encoding="utf-8",errors="replace")
def verify_prior():
    freeze=read(EV/"formal-freeze.json")
    for p,k in [(ORIG_M,"orig_manifest_sha"),(ORIG_R,"orig_receipt_sha"),(PREV_M,"previous_manifest_sha"),(PREV_R,"previous_receipt_sha")]:
        if sha(ROOT/p)!=freeze[k]:raise RuntimeError(f"prior manifest/receipt changed {p}")
    orig,prev=read(ROOT/ORIG_M),read(ROOT/PREV_M)
    if git("rev-parse","HEAD").stdout.strip()!=prev["head"] or git("branch","--show-current").stdout.strip()!=prev["branch"]:raise RuntimeError("branch/HEAD changed")
    old={r["path"]:r for r in orig["product_and_test_targets"]+orig["documentation"]+orig["anonymous_evidence"]}
    old.update({r["path"]:r for r in prev["delta_targets"]+prev["documentation"]+prev["anonymous_evidence"]})
    old.update({r["path"]:r for r in prev["product_and_test_targets"]})
    if len(old)!=freeze["prior_targets_verified"]:raise RuntimeError("prior total diverged")
    for r in old.values():
        p=ROOT/r["path"];rooted(p,ROOT)
        if not p.is_file() or sha(p)!=r["after"]:raise RuntimeError(f"prior collision {r['path']}")
    for r in freeze["source_files"]:
        p=ROOT/r["path"];rooted(p,ROOT)
        if not p.is_file() or sha(p)!=r["sha256"]:raise RuntimeError(f"formal safe source mismatch {r['path']}")
    return orig,prev,old,freeze
def delta(freeze):
    rows=read(EV/"fix02-final-targets-r03.json")["delta_targets"];assert len(rows)==6
    prior={x["path"]:x["sha256"] for x in freeze["source_files"]}
    changed={r for r,h in prior.items() if sha(WORK/r)!=h}
    if changed!={r["path"] for r in rows if r["before"] is not None}:raise RuntimeError(f"unexpected safe source delta {changed}")
    for r in rows:
        a,b=WORK/r["path"],ROOT/r["path"];rooted(a,WORK);rooted(b,ROOT)
        if not a.is_file() or sha(a)!=r["after"] or a.stat().st_size!=r["bytes"]:raise RuntimeError(f"candidate changed {r['path']}")
        if r["before"] is None:
            if b.exists():raise RuntimeError(f"new collision {r['path']}")
        elif prior.get(r["path"])!=r["before"] or sha(b)!=r["before"]:raise RuntimeError(f"delta collision {r['path']}")
    return rows
def evidence():
    allowed={".json",".jsonl",".log",".py",".patch",".ps1",".md",".csv",".cjs",".txt",".xml"}
    pattern=re.compile(r"^(backend-|object-owner|reviewer-|metrics-|run-fix02|run-metrics-fix02|freeze-fix02|fix02-final-targets|formal-freeze|prepare-fix02)")
    out={}
    for p in EV.iterdir():
        if p.is_file() and p.suffix.lower() in allowed and pattern.match(p.name):out[p.name]=p
    for n in ("metric-tooling","metrics-final-fix02","metrics-final-fix02-r03"):
        q=EV/n;assert q.is_dir(),q
        for p in q.rglob("*"):
            rel=p.relative_to(EV)
            if p.is_file() and p.suffix.lower() in allowed and not set(rel.parts)&{"__pycache__",".pytest_cache","node_modules","data","uploads","storage-state","cache","profile",".env"}:out[rel.as_posix()]=p
    out["network-guard/sitecustomize.py"]=ISO/"guard/sitecustomize.py"
    for rel,p in out.items():
        rooted(p,ISO)
        if not p.is_file() or re.search(r"(?i)(?:^|[/\\])(?:holdout|heldout|xiangyang|real-works|\.env)(?:[./\\_-]|$)",rel):raise RuntimeError(f"unsafe archive path {rel}")
    return out
def stage():
    orig,prev,old,freeze=verify_prior();rows=delta(freeze)
    if any((ROOT/q).exists() for q in (REPORT,MANIFEST,RECEIPT,ARCH)):raise RuntimeError("supplement collision")
    report=EV/REPORT.name;text=report.read_text(encoding="utf-8")
    if any(k in text for k in ("待终测","待填","待整合")):raise RuntimeError("unfinished report")
    metrics=read(EV/"metrics-final-fix02-r03/statuses.json")
    if len(metrics)!=19 or any(r["code"]!=0 for r in metrics):raise RuntimeError("metric steps incomplete")
    check=read(EV/"backend-final02-junit-summary.json")
    if check["unexpected_failures"] or check["old_expected_missing"] or len(check["failed"])!=9:raise RuntimeError("unexpected functional regressions")
    new_check=read(EV/"backend-final03-new-summary.json")
    if new_check["counts"]!={"passed":291} or new_check["new_FIX02"]!={"passed":27}:raise RuntimeError("r03 new suite incomplete")
    st=ISO/"delivery-stage"
    if st.exists():raise RuntimeError("stage exists")
    st.mkdir();archive=st/ARCH;ix=[]
    for rel,p in sorted(evidence().items()):
        dest=archive/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dest)
        h=sha(p)
        if sha(dest)!=h:raise RuntimeError(f"archive copy mismatch {rel}")
        ix.append({"path":rel,"sha256":h,"bytes":p.stat().st_size})
    index=archive/"archive-sha256.json";dump(index,{"scope":"offline synthetic evidence only","entries":ix})
    dest=st/REPORT;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(report,dest)
    hand=ROOT/"HANDOFF.md";dh=st/"HANDOFF.md"
    note="\n\n## 2026-12-29 Dot · 续写完整性检查物件归属复验整改 FIX02\n- 保留前两次交付及原始独立反例、历史证据；物件状态按局部稳定身份、明确拥有者和实际归还受领判定，不将另一人的同款物件绑定为同一件。\n- 见 docs/续写完整性检查/物件归属复验整改实施记录.md、物件归属复验整改交付清单.json、物件归属复验整改核验回执.json。\n- 默认增量关闭，未实调、提交、部署；待再次内部独立R3复验及用户Codex验收。\n"
    dh.write_bytes(hand.read_bytes()+note.encode("utf-8"))
    docs=[{"path":REPORT.as_posix(),"before":None,"after":sha(dest),"bytes":dest.stat().st_size},{"path":"HANDOFF.md","before":sha(hand),"after":sha(dh),"bytes":dh.stat().st_size}]
    ar=[{"path":(ARCH/x["path"]).as_posix(),"before":None,"after":x["sha256"],"bytes":x["bytes"]} for x in ix]
    ar.append({"path":(ARCH/"archive-sha256.json").as_posix(),"before":None,"after":sha(index),"bytes":index.stat().st_size})
    prior={r["path"]:dict(r) for r in prev["product_and_test_targets"]}
    for r in rows:
        if r["path"] in prior:prior[r["path"]].update(after=r["after"],bytes=r["bytes"])
        else:prior[r["path"]]=dict(r)
    cumulative=[prior[k] for k in sorted(prior)];assert len(cumulative)==75
    mf=st/MANIFEST
    dump(mf,{"head":prev["head"],"branch":prev["branch"],"original_manifest_sha256":sha(ROOT/ORIG_M),"original_receipt_sha256":sha(ROOT/ORIG_R),"previous_manifest_sha256":sha(ROOT/PREV_M),"previous_receipt_sha256":sha(ROOT/PREV_R),"candidate_freeze_sha256":sha(EV/"fix02-final-targets-r03.json"),"preceding_targets_verified":len(old),"product_and_test_targets":cumulative,"delta_targets":rows,"documentation":docs,"anonymous_evidence":ar,"anonymous_evidence_count":len(ix),"anonymous_evidence_index_sha256":sha(index)})
    print(json.dumps({"stage":str(st),"delta":len(rows),"cumulative":len(cumulative),"evidence":len(ar),"prior_verified":len(old),"manifest_sha256":sha(mf),"collision":0},ensure_ascii=False))
def apply():
    orig,prev,old,freeze=verify_prior();rows=delta(freeze);st=ISO/"delivery-stage";mf=st/MANIFEST;manifest=read(mf);mh=sha(mf)
    if manifest["delta_targets"]!=rows:raise RuntimeError("candidate changed after stage")
    targets=rows+manifest["documentation"]+manifest["anonymous_evidence"]+[{"path":MANIFEST.as_posix(),"before":None,"after":mh,"bytes":mf.stat().st_size}]
    source_paths={r["path"] for r in rows}
    bk=ISO/"writeback-backup"
    if bk.exists() or (ROOT/RECEIPT).exists():raise RuntimeError("possible previous write; inspect")
    before_check=git("diff","--check")
    for r in targets:
        rel=r["path"];src=(WORK if rel in source_paths else st)/rel;dst=ROOT/rel;rooted(src,ISO);rooted(dst,ROOT)
        if not src.is_file() or sha(src)!=r["after"]:raise RuntimeError(f"stage changed {rel}")
        if r["before"] is None:
            if dst.exists():raise RuntimeError(f"new collision {rel}")
        elif not dst.is_file() or sha(dst)!=r["before"]:raise RuntimeError(f"collision {rel}")
    bk.mkdir()
    for r in targets:
        if r["before"] is None:continue
        to=bk/r["path"];to.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/r["path"],to)
        if sha(to)!=r["before"]:raise RuntimeError("backup mismatch")
    completed=[]
    try:
        for r in targets:
            rel=r["path"];src=(WORK if rel in source_paths else st)/rel;dst=ROOT/rel
            if r["before"] is None:
                if dst.exists():raise RuntimeError(f"mid-write collision {rel}")
            elif sha(dst)!=r["before"]:raise RuntimeError(f"mid-write changed {rel}")
            dst.parent.mkdir(parents=True,exist_ok=True);tmp=dst.with_name(dst.name+".dot-"+uuid.uuid4().hex+".tmp")
            shutil.copyfile(src,tmp)
            if sha(tmp)!=r["after"]:raise RuntimeError(f"temporary mismatch {rel}")
            os.replace(tmp,dst);completed.append(r)
            if sha(dst)!=r["after"]:raise RuntimeError(f"written mismatch {rel}")
    except Exception:
        for r in reversed(completed):
            dst=ROOT/r["path"]
            if not dst.is_file() or sha(dst)!=r["after"]:continue
            if r["before"] is None:dst.unlink()
            else:
                tmp=dst.with_name(dst.name+".dot-rollback-"+uuid.uuid4().hex+".tmp")
                shutil.copyfile(bk/r["path"],tmp);os.replace(tmp,dst)
        raise
    touched={r["path"] for r in targets}
    unchanged=[r for k,r in old.items() if k not in touched]
    for r in unchanged+manifest["product_and_test_targets"]+targets:
        if sha(ROOT/r["path"])!=r["after"]:raise RuntimeError(f"final mismatch {r['path']}")
    for q,k in [(ORIG_M,"original_manifest_sha256"),(ORIG_R,"original_receipt_sha256"),(PREV_M,"previous_manifest_sha256"),(PREV_R,"previous_receipt_sha256")]:
        if sha(ROOT/q)!=manifest[k]:raise RuntimeError(f"history modified {q}")
    check=git("diff","--check");prefix=(ROOT/"HANDOFF.md").read_bytes().startswith((bk/"HANDOFF.md").read_bytes())
    receipt={"manifest_sha256":mh,"original_manifest_sha256":manifest["original_manifest_sha256"],"original_receipt_sha256":manifest["original_receipt_sha256"],"previous_manifest_sha256":manifest["previous_manifest_sha256"],"previous_receipt_sha256":manifest["previous_receipt_sha256"],"targets":len(targets),"delta_source_count":len(rows),"cumulative_source_count":len(manifest["product_and_test_targets"]),"previous_valid_except_updated_count":len(unchanged),"sha_mismatch":0,"collision":0,"handoff_prefix_unchanged":prefix,"git_diff_check_before":before_check.returncode,"git_diff_check_after":check.returncode,"git_diff_check_output":check.stdout+check.stderr,"head":git("rev-parse","HEAD").stdout.strip(),"branch":git("branch","--show-current").stdout.strip(),"no_commit_or_deploy":True}
    local=ISO/"writeback-receipt.json";dump(local,receipt);dest=ROOT/RECEIPT
    if dest.exists():raise RuntimeError("receipt collision")
    tmp=dest.with_name(dest.name+".dot-"+uuid.uuid4().hex+".tmp");shutil.copyfile(local,tmp);os.replace(tmp,dest)
    if sha(dest)!=sha(local):raise RuntimeError("receipt mismatch")
    print(json.dumps({**receipt,"receipt_sha256":sha(dest)},ensure_ascii=False))
    if check.returncode or not prefix:raise RuntimeError("final worktree check requires review")
if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("action",choices=("stage","apply"));args=parser.parse_args();stage() if args.action=="stage" else apply()

