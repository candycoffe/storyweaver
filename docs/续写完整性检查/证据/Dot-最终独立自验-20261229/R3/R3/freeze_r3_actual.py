from pathlib import Path
import hashlib, json, os, stat, shutil
ROOT=Path(r"D:\故事编织机")
WORK=ROOT/".git/dot-takeover/completeness-20261229"
DOC=ROOT/"docs/续写完整性检查"
DEST=Path(__file__).resolve().parent
assert DEST.name.startswith("storyweaver-completeness-independent-")
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest().upper()
def j(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def file(root,rel):
    pp=root
    for part in Path(rel).parts:
        assert part not in ("..",".") and not part.startswith("/")
        pp=pp/part
        st=pp.stat(follow_symlinks=False)
        assert not pp.is_symlink() and not getattr(st,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT,pp
    assert pp.is_file()
    return pp
def write(name,datum):
    (DEST/name).write_text(json.dumps(datum,ensure_ascii=False,indent=2),encoding="utf8")
def copy(src,dst,h):
    assert not dst.exists()
    dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst)
    assert sha(dst)==h and sha(src)==h,src
receipt=j(DOC/"交付核验回执.json")
manifest=j(DOC/"交付清单.json")
assert sha(DOC/"交付清单.json")==receipt["manifest_sha256"]
old_targets={x["path"]:x for x in manifest["product_and_test_targets"]+manifest["documentation"]+manifest["anonymous_evidence"]}
assert len(old_targets)==1683
assert sha(DOC/"独立复验整改交付清单.json")=="86C9CD20D32F231A7B236A841804DF29E9E9DE741680DADEC9BF393830EEAE80"
assert sha(DOC/"独立复验整改核验回执.json")=="43C553E3F9E560C8638A31F767BAC38B82541A70968C0E8DFED695BD12E5550D"
supp=j(DOC/"独立复验整改交付清单.json")
supp_receipt=j(DOC/"独立复验整改核验回执.json")
assert sha(DOC/"独立复验整改交付清单.json")==supp_receipt["manifest_sha256"]
assert supp["original_manifest_sha256"]==sha(DOC/"交付清单.json")
assert supp["original_receipt_sha256"]==sha(DOC/"交付核验回执.json")
new_products={v["path"]:v for v in supp["product_and_test_targets"]}
assert len(new_products)==71
assert set(x["path"] for x in manifest["product_and_test_targets"])<=new_products.keys()
delta={v["path"]:v for v in supp["delta_targets"]}
assert len(delta)==18 and len(supp["anonymous_evidence"])==590
for rel,v in delta.items():
    if rel in old_targets:assert v["before"]==old_targets[rel]["after"],(rel,"delta prior mismatch")
    assert v["after"]==new_products[rel]["after"] if rel in new_products else True
for rel,v in new_products.items():
    if rel in old_targets and rel not in delta:assert v["after"]==old_targets[rel]["after"],rel
    if rel not in old_targets:assert rel in delta,rel
targets=old_targets.copy()
targets.update(new_products)
for v in supp["documentation"]+supp["anonymous_evidence"]:
    if v["path"] in old_targets:assert v["before"]==old_targets[v["path"]]["after"]
    targets[v["path"]]=v
for rel,v in delta.items():
    assert rel in targets and targets[rel]["after"]==v["after"],rel

previous_targets=targets.copy()
fix2=j(DOC/"物件归属复验整改交付清单.json")
fix2_receipt=j(DOC/"物件归属复验整改核验回执.json")
assert sha(DOC/"物件归属复验整改交付清单.json")=="2C709CE8E7A82D9264504BE23549DAF7E2B79AA6EF20DDC053677C79E591DF69"==fix2_receipt["manifest_sha256"]
assert sha(DOC/"物件归属复验整改核验回执.json")=="FE1BE3DCF4913002B6DFB6DF0A156BB904313A3E9A878D19873E370F51BC787D"
assert sha(DOC/"物件归属复验整改实施记录.md")=="A9ED57C247EC54A68A94224FF6F62D5D8DA4180515ED2F36EFE9E470AC322E2A"
assert fix2["original_manifest_sha256"]==sha(DOC/"交付清单.json")
assert fix2["original_receipt_sha256"]==sha(DOC/"交付核验回执.json")
assert fix2["previous_manifest_sha256"]==sha(DOC/"独立复验整改交付清单.json")
assert fix2["previous_receipt_sha256"]==sha(DOC/"独立复验整改核验回执.json")
latest={v["path"]:v for v in fix2["product_and_test_targets"]}
delta2={v["path"]:v for v in fix2["delta_targets"]}
assert len(latest)==75 and len(delta2)==6 and len(fix2["anonymous_evidence"])==956
assert set(new_products)<=set(latest)
for rel,v in delta2.items():
    if rel in previous_targets:assert v["before"]==previous_targets[rel]["after"]
    else:assert v["before"] is None
    assert v["after"]==latest[rel]["after"]
for rel,v in latest.items():
    if rel in previous_targets and rel not in delta2:assert v["after"]==previous_targets[rel]["after"]
    if rel not in previous_targets:assert rel in delta2
targets.update(latest)
for v in fix2["documentation"]+fix2["anonymous_evidence"]:
    if v["path"] in previous_targets:assert v["before"]==previous_targets[v["path"]]["after"]
    targets[v["path"]]=v
all_results=[]
for rel,v in targets.items():
    assert not any(x in rel.lower() for x in ("holdout","xiangyang","answer","密码","密钥",".env","作品")),rel
    p=file(ROOT,rel);h=sha(p)
    assert h==v["after"] and p.stat().st_size==v["bytes"],(rel,h,v)
    all_results.append({"path":rel,"sha256":h})
for fname in ("交付清单.json","交付核验回执.json","独立复验整改交付清单.json","独立复验整改核验回执.json","物件归属复验整改交付清单.json","物件归属复验整改核验回执.json"):
    all_results.append({"path":"docs/续写完整性检查/"+fname,"sha256":sha(DOC/fname)})
write("delivery-sha256.json",all_results)
print(f"{len(targets)+6} total cumulative delivery paths exact; {len(latest)} product/test, {len(set(x['path'] for x in manifest['anonymous_evidence']+supp['anonymous_evidence']+fix2['anonymous_evidence']))} anonymous evidence, {len(set(x['path'] for x in manifest['documentation']+supp['documentation']+fix2['documentation']))} docs, 6 fixed manifests/receipts")
baseline=j(WORK/"evidence/baseline.json")["files"]+j(WORK/"evidence/baseline-augmentation.json")["files"]
base_map={r["path"]:r["sha256"] for r in baseline};assert len(base_map)==501
unchanged=0;oldrows=[]
for rel,h in base_map.items():
    assert not any(x in rel.lower() for x in ("holdout","xiangyang","answer","密码","密钥",".env","作品"))
    b=file(WORK/"before",rel)
    assert sha(b)==h,(rel,"old mismatch")
    oldrows.append({"path":rel,"sha256":h})
    if rel in targets:
        assert (old_targets.get(rel) or targets[rel]).get("before")==h,(rel,"before mismatch")
    else:
        assert sha(file(ROOT,rel))==h,(rel,"unexpected non-target change")
        unchanged+=1
assert unchanged>=0
write("baseline-sha256.json",oldrows)
print(f"501 frozen before files verified; {unchanged} non-target current files exact")
safe_scripts={"dump_openapi.py","eval_agent_cases.py","eval_context_tasks.py","eval_hybrid_retrieval.py","eval_hybrid_retrieval_hard.py","eval_lexical_baseline.py","eval_continuation_remediation_messages.py","eval_continuation_remediation_perf.py","eval_continuation_perf.py","eval_style_distance.py"}
def safe(rel):
    p=Path(rel)
    if any(x in rel.lower() for x in ("holdout","xiangyang","留出","答案",".env","密码","密钥","作品","credential","test_blind_review","test_continuation_r03_factorial")):return False
    if rel.startswith("backend/app/"):return p.suffix in (".py",".md")
    if rel.startswith("backend/tests/"):
        return p.suffix==".py" or rel in {"backend/tests/eval/cases.jsonl","backend/tests/eval/search_cases.jsonl","backend/tests/eval/story_fixture.json"}
    if rel.startswith("backend/scripts/"):return p.name in safe_scripts or p.name.startswith("eval_completeness_")
    if rel.startswith("frontend/") or rel.startswith("e2e/"):return True
    return rel in {"backend/pyproject.toml","backend/uv.lock","docs/续写上下文/验收样本.json","docs/续写完整性检查/实施方案.md","docs/续写完整性检查/验收矩阵.md",".gitignore"}
safe_current={p:(targets[p]["after"] if p in targets else base_map[p]) for p in base_map if safe(p)}
safe_current.update({p:v["after"] for p,v in targets.items() if p.startswith(("backend/","frontend/","e2e/")) and safe(p)})
safe_before={p:h for p,h in base_map.items() if safe(p)}
for name,root,rows in (("actual",ROOT,safe_current),):
    for p,h in sorted(rows.items()):copy(file(root,p),DEST/name/p,h)
    write(f"{name}-sha256.json",[{"path":p,"sha256":h} for p,h in sorted(rows.items())])
    print(name,"source files",len(rows))
print("Historical/real artifacts/credentials/held answer files excluded by physical whitelist.")
# Compare exact whitelist against our own first independent snapshot; report delta without reading content.
r1=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r2")
old={x["path"]:x["sha256"] for x in j(r1/"actual-sha256.json")}
diff=[{"path":p,"r3_sha256_prior":old.get(p),"r3_sha256":safe_current.get(p)} for p in sorted(set(old)|set(safe_current)) if old.get(p)!=safe_current.get(p)]
write("independent-r2-r3-delta.json",diff)
for f in sorted((DEST/"independent-tests").glob("test_*.py")):
    target=DEST/"actual/backend/tests"/f.name
    if target.exists():assert sha(target)==sha(f),(f,"Independent permanent test differs from frozen bytes")
    else:copy(f,target,sha(f))
print("Independent six frozen synthetic tests added, source target SHA untouched.")

