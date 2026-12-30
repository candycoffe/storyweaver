from pathlib import Path
import json, hashlib, shutil, stat, os
root=Path(__file__).resolve().parent
metric=root/"completeness-20261229"
assert not metric.exists();metric.mkdir()
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest().upper()
def safe(p):return not p.is_symlink() and not getattr(p.stat(follow_symlinks=False),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT
for version in ("actual",):
    rows=json.loads((root/(version+"-sha256.json")).read_text(encoding="utf8"))
    mapping={r["path"]:r["sha256"] for r in rows}
    for rel,h in mapping.items():
        if not rel.startswith(("backend/app/","backend/scripts/","e2e/")) and rel not in ("backend/pyproject.toml","backend/uv.lock"):continue
        source=root/version/rel
        assert safe(source) and digest(source)==h
        target=metric/version/rel
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target);assert digest(target)==h
    for relative in ("frontend/dist","e2e/node_modules"):
        src=root/version/relative
        for there,dirs,files in os.walk(src,followlinks=False):
            assert all(safe(Path(there)/name) for name in dirs+files)
        shutil.copytree(src,metric/version/relative)
    print(version,"metric local only",flush=True)
guard=metric/"guard";guard.mkdir()
orig=(root/"guard/sitecustomize.py").read_text(encoding="utf8")
(guard/"sitecustomize.py").write_text(orig+'''
if os.environ.get("SW_METRIC_EVID"):
    from eval_completeness_journey_capture import install
    install()
''',encoding="utf8")
print("metric nested path ready, source app hashes preserved")
