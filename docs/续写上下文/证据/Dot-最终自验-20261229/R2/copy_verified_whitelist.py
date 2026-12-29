from __future__ import annotations
from pathlib import Path
import hashlib, json, os, shutil, stat, sys
ROOT=Path(r"D:\故事编织机")
SAFE_NAMES=ROOT/".git/dot-takeover/remediation-20261229/work"
DEST=Path(__file__).resolve().parent
ALLOW_EVAL={"cases.jsonl","search_cases.jsonl","story_fixture.json"}
ALLOW_SCRIPTS={"analyze_blind_scores.py","dump_openapi.py","eval_lexical_baseline.py","eval_hybrid_retrieval.py","eval_hybrid_retrieval_hard.py","eval_agent_cases.py","eval_context_tasks.py","eval_continuation_remediation_perf.py","eval_continuation_remediation_messages.py"}
# No blind-scores workflow is needed for this functional task.
ALLOW_SCRIPTS.discard("analyze_blind_scores.py")
EXCLUDED_TESTS={"test_continuation_r03_factorial.py","test_blind_review.py","acceptance_data.py","independent_overlay.py","verify_messages.py"}
def ok_name(n):
    v=n.lower()
    return not any(s in v for s in ("holdout","xiangyang","留出","答案","阳光","向阳","secret_key","passwords","凭据","密钥")) and not n.startswith(".") and n not in {"__pycache__","node_modules","dist","data","uploads","作品"}
def files_under(root,extensions):
    for here,dirs,names in os.walk(root,followlinks=False):
        dirs[:] = [d for d in sorted(dirs) if ok_name(d) and not islink(Path(here)/d)]
        for name in sorted(names):
            p=Path(here,name)
            if ok_name(name) and p.suffix in extensions and not islink(p):
                yield p.relative_to(SAFE_NAMES)
def islink(p):
    return p.is_symlink() or bool(getattr(p.stat(follow_symlinks=False),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
def sha(p):
    return hashlib.file_digest(p.open("rb"),"sha256").hexdigest()
def firstdir(src,rel):
    if not src.is_dir() or islink(src): raise RuntimeError(f"invalid root {src}")
    pp=src
    for part in rel.parts:
        pp=pp/part
        if islink(pp):raise RuntimeError(f"reparse point {pp}")
    return pp
def main():
    assert DEST.name.startswith("storyweaver-independent-") and not (DEST/".env").exists()
    pairs=set(files_under(SAFE_NAMES/"backend/app",{".py",".md"}))
    pairs.update(files_under(SAFE_NAMES/"frontend/src",{".ts",".tsx",".css"}))
    pairs.update(files_under(SAFE_NAMES/"frontend/public",{".svg"}))
    pairs.update(files_under(SAFE_NAMES/"e2e/lib",{".cjs",".py"}));pairs.update(files_under(SAFE_NAMES/"e2e/specs",{".cjs"}))
    for p in (SAFE_NAMES/"backend/tests").glob("*.py"):
        if ok_name(p.name) and p.name not in EXCLUDED_TESTS:pairs.add(p.relative_to(SAFE_NAMES))
    pairs.update(Path("backend/tests/eval",s) for s in ALLOW_EVAL)
    pairs.update(Path("backend/scripts",s) for s in ALLOW_SCRIPTS)
    pairs.add(Path("docs/续写上下文/证据/专项整改-20261229/Fake审计/sitecustomize.py"))
    for s in ("backend/pyproject.toml","backend/uv.lock","frontend/.oxlintrc.json","frontend/pnpm-lock.yaml","frontend/index.html","frontend/openapi.json","frontend/package.json","frontend/tsconfig.app.json","frontend/tsconfig.node.json","frontend/tsconfig.json","frontend/vite.config.ts","frontend/vitest.config.ts","e2e/run-all.cjs","e2e/package.json","docs/续写上下文/验收样本.json"):pairs.add(Path(s))
    rows=[]
    for rel in sorted(pairs):
        original=firstdir(ROOT,rel)
        if not original.is_file():raise RuntimeError(f"missing file from worktree: {rel}")
        dst=DEST/rel
        if dst.exists() and sha(dst)!=sha(original): raise RuntimeError(f"refuse to overwrite {rel}")
        dst.parent.mkdir(parents=True,exist_ok=True)
        digest=sha(original)
        if not dst.exists():shutil.copyfile(original,dst)
        if sha(dst)!=digest or sha(original)!=digest:raise RuntimeError(f"copy mismatch {rel}")
        rows.append({"name":rel.as_posix(),"sha256":digest})
    for nm in ("acceptance_data.py","independent_overlay.py"):
        src=firstdir(ROOT,Path("docs/续写上下文/证据/独立复验-20261229",nm))
        dst=DEST/"backend/tests"/nm;assert not dst.exists();shutil.copyfile(src,dst);assert sha(src)==sha(dst)
    for nm in ("test_independent_fresh.py","test_independent_lw.py","test_independent_additional.py","test_independent_bad_plan_negative.py","test_independent_analogue_factorial.py"):
        src=DEST/nm;dst=DEST/"backend/tests"/nm;assert not dst.exists();shutil.copyfile(src,dst);assert sha(src)==sha(dst)
    (DEST/"actual-source-sha256.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
    print("frozen",len(rows),sha(DEST/"actual-source-sha256.json"))
if __name__=="__main__":main()





