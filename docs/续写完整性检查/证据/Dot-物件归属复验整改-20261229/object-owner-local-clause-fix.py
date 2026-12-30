from pathlib import Path
import hashlib,shutil
d=Path(r"D:\故事编织机\.git\dot-takeover\completeness-20261229-independent-fix02")
e=d/"evidence";w=d/"work/backend"
p=w/"app/llm/continuation_checks.py";q=w/"app/services/continuation_review.py"
for src,name in ((p,"object-owner-r02-continuation-checks.py"),(q,"object-owner-r02-continuation-review.py")):
    dst=e/name;assert not dst.exists();shutil.copyfile(src,dst);assert src.read_bytes()==dst.read_bytes()
s=p.read_text(encoding="utf-8")
assert s.count("def _local_object_queries(text,resolver):")==1
s=s.replace("def _local_object_queries(text,resolver):","def object_local_statements(text,resolver=None):\n    resolver=IdentityNames.coerce(resolver)")
old="if chunk and subject and actor and actor!=subject and _OBJECT.search(clause):"
new="if chunk and subject and actor and actor!=subject and (_OBJECT.search(clause) or _ACTUAL_RESOLUTION.search(clause)):"
assert s.count(old)==1;s=s.replace(old,new)
assert s.count("_local_object_queries(text,history.aliases)")==1;s=s.replace("_local_object_queries(text,history.aliases)","object_local_statements(text,history.aliases)")
p.write_text(s,encoding="utf-8",newline="\n")
t=q.read_text(encoding="utf-8")
old="from app.llm.continuation_checks import object_resolution_matches, object_statement_matches\n    notes=[]"
new="from app.llm.continuation_checks import object_local_statements, object_resolution_matches, object_statement_matches\n    statements=tuple(object_local_statements(draft,identities))\n    notes=[]"
assert t.count(old)==1;t=t.replace(old,new)
old='for sent in re.split(r"[。！？；\\n]",draft):'
assert t.count(old)==1;t=t.replace(old,"for sent in statements:")
old='for s in re.split(r"[。！？；\\n]",draft)):'
assert t.count(old)==1;t=t.replace(old,"for s in statements):")
q.write_text(t,encoding="utf-8",newline="\n")
# Only remove the new own file's BOM/EOF, keeping the exact red probe separately.
test=w/"tests/test_completeness_object_owner_local_clause.py";a=test.read_text(encoding="utf-8-sig");test.write_text(a.rstrip()+"\n",encoding="utf-8",newline="\n")
for src in (p,q,test):compile(src.read_text(encoding="utf-8"),str(src),"exec");print(src.name,hashlib.sha256(src.read_bytes()).hexdigest().upper())

