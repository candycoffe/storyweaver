from pathlib import Path
import ast, hashlib, json, io, tokenize, sys, shutil
old=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2")
root=Path(r"D:\故事编织机")
dest=Path(__file__).resolve().parent
rel="backend/app/services/ledger_sync.py"
a=(old/rel).read_bytes()
b=(root/rel).read_bytes()
lines=a.splitlines(keepends=True)
assert lines[233] in (b"    \n",b"    \r\n"),repr(lines[233])
lines[233]=lines[233][4:]
assert b==b"".join(lines) and len(a)-len(b)==4,"must be exact four-byte deletion at former line 234"
oldTree,newTree=ast.parse(a),ast.parse(b)
def target(tree):
    fs=[f for f in ast.walk(tree) if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef)) and f.name=="filter_extraction_with_context"]
    assert len(fs)==1 and isinstance(fs[0].body[0],ast.Expr) and isinstance(fs[0].body[0].value,ast.Constant)
    return fs[0].body[0].value
ad,bd=target(oldTree),target(newTree)
assert ad.value!=bd.value and len(ad.value)-len(bd.value)==4,"honest raw docstring difference"
assert ast.dump(oldTree,include_attributes=True)!=ast.dump(newTree,include_attributes=True)
ad.value=bd.value
assert ast.dump(oldTree,include_attributes=True)==ast.dump(newTree,include_attributes=True)
def toks(raw):
    return [(x.type,x.string,x.start,x.end) for x in tokenize.tokenize(io.BytesIO(raw).readline)]
aa,bb=toks(a),toks(b)
assert len(aa)==len(bb)
different=[(x,y) for x,y in zip(aa,bb) if x!=y]
assert len(different)==1
assert different[0][0][0]==tokenize.STRING and different[0][1][0]==tokenize.STRING
assert len(different[0][0][1])-len(different[0][1][1])==4
print("Only the four ASCII spaces in a docstring blank line removed; exact byte/AST-normalized/token checks PASS.")
print("raw previous SHA",hashlib.sha256(a).hexdigest(),"new SHA",hashlib.sha256(b).hexdigest())
rows=json.loads((old/"actual-source-sha256.json").read_text(encoding="utf8"))
actual=[]
for row in rows:
    p=row["name"];source=root/p
    # The R2 source manifest is the exact already-approved whitelist; do
    # not enumerate or add any other original file.
    cur=source.read_bytes()
    digest=hashlib.sha256(cur).hexdigest()
    if p==rel: assert cur==b
    else: assert digest==row["sha256"],("unexpected changed source",p)
    actual.append({"name":p,"sha256":digest})
    if p.startswith("backend/") or p=="docs/续写上下文/验收样本.json":
        dst=dest/p
        dst.parent.mkdir(parents=True,exist_ok=True); assert not dst.exists()
        dst.write_bytes(cur);assert hashlib.sha256(dst.read_bytes()).hexdigest()==digest
for name in ("acceptance_data.py","independent_overlay.py","test_independent_fresh.py","test_independent_lw.py","test_independent_additional.py","test_independent_bad_plan_negative.py","test_independent_analogue_factorial.py"):
    p=old/"backend/tests"/name;q=dest/"backend/tests"/name
    assert not q.exists();shutil.copyfile(p,q);assert p.read_bytes()==q.read_bytes()
(dest/"final-whitelist-sha256.json").write_text(json.dumps(actual,ensure_ascii=False,indent=2),encoding="utf8")
print("R2 whitelist revalidated; only ledger_sync.py authorized 4-byte adjustment. Copied fresh backend and exact tests only.")

