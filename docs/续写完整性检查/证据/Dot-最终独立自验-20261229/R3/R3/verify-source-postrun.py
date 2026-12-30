from pathlib import Path
import json,hashlib,stat
root=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3")
formal=Path(r"D:\故事编织机")
metric=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\completeness-20261229")
def sha(p):
 with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest().upper()
rows=json.loads((root/"actual-sha256.json").read_text(encoding="utf8"))
out=[]
for x in rows:
 p=x["path"];h=x["sha256"];a=root/"actual"/p;s=formal/p
 assert s.is_file() and a.is_file() and not s.is_symlink() and not a.is_symlink()
 assert sha(s)==sha(a)==h,(p,"source drift")
 sub=metric/"actual"/p
 if sub.is_file():assert sha(sub)==h,(p,"metric drift")
 out.append({"path":p,"sha256":h,"formal":True,"independent":True,"metric_if_present":sub.is_file()})
assert len(out)==539
deliver=json.loads((root/"delivery-sha256.json").read_text(encoding="utf8"))
for x in deliver:
 assert sha(formal/x["path"])==x["sha256"],(x["path"],"delivery drift")
assert len(deliver)==3251
print(json.dumps({"formal_and_independent_source_files":len(rows),"cumulative_delivery_verified":len(deliver),"metric_files_verified":sum(x["metric_if_present"] for x in out),"all_match":True,"rows":out},ensure_ascii=False,indent=2))

