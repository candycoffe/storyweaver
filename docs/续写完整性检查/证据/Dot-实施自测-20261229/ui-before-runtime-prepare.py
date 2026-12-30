from pathlib import Path
from hashlib import sha256
import json,shutil,stat

w=Path.cwd(); root=w.parent
assert w.name=="work" and root.name=="completeness-20261229"
before=root/"before"; dest=root/"ui-before-runtime"
assert not dest.exists()
manifest=json.loads((root/"evidence/baseline.json").read_text("utf8"))["files"]
def safe_file(p):
    ls=p.lstat()
    return p.is_file() and not (getattr(ls,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
def is_normal(p):
    return not (getattr(p.lstat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
def copy_file(a,b):
    assert safe_file(a) and not b.exists(),(a,b)
    b.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(a,b)
    return a.stat().st_size
dest.mkdir()
fbytes=0;n=0
for entry in manifest:
    name=entry["path"]
    assert not Path(name).is_absolute() and ".." not in Path(name).parts
    if not(name.startswith("frontend/") or name.startswith("backend/app/") or name.startswith("backend/scripts/") or name in ("backend/pyproject.toml","backend/uv.lock","e2e/package.json","e2e/run-all.cjs","e2e/specs/content-policy-preview.cjs") or name.startswith("e2e/lib/")):
        continue
    p=before/name
    assert safe_file(p) and sha256(p.read_bytes()).hexdigest().upper()==entry["sha256"]
    fbytes+=copy_file(p,dest/name);n+=1
print("source files verified/copied",n,"bytes",fbytes)
nb=0;db=0
for folder in ("frontend","e2e"):
    dep=w/folder/"node_modules";target=dest/folder/"node_modules"
    for top in dep.iterdir():
        if top.name.startswith("."): continue
        assert is_normal(top),top
        if top.is_file():
            db+=copy_file(top,target/top.name);nb+=1;continue
        assert top.is_dir()
        for p in top.rglob("*"):
            assert is_normal(p),p
            if p.is_file():
                db+=copy_file(p,target/p.relative_to(dep));nb+=1
            else: assert p.is_dir(),p
print("ordinary dependency files copied",nb,"bytes",db)
print("no original tree mutation / no caches or link copying")
