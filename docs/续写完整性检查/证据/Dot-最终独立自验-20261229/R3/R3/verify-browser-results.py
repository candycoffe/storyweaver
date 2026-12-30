from pathlib import Path
import re,json
root=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3")
def read(n):return (root/n).read_text(encoding="utf-8-sig")
rows=[]
for status in json.loads(read("ui-status.json")):
    mode="legacy" if status["strategy"]=="legacy" else "on" if status["checks"] else "off"
    name="ui-off.log" if mode=="off" else "ui-legacy-content-policy-preview.log" if mode=="legacy" else f"ui-on-{status['filter']}.log"
    s=read(name)
    n=int(re.search(r"准备跑\s+(\d+)\s+个 spec",s).group(1))
    done=re.findall(r"^\[([^\]]+)\] 通过，用时",s,re.M)
    summaries=re.findall(r"^(\d+)/(\d+)\s+通过\s*$",s,re.M)
    match=re.search(r"^(\d+)/(\d+)\s+个 spec 失败：\s*\n([\s\S]+)$",s,re.M)
    failures=re.findall(r"^\s*-\s+([^（]+)（退出码",match.group(3),re.M) if match else []
    assert len(done)+len(failures)==n,(name,done,failures,n)
    assert len(summaries)==len(done),(name,summaries,done)
    rows.append(dict(mode=mode,filter=status["filter"],log=name,specs=n,passed=len(done),failures=failures,assertions_passed=sum(int(a) for a,b in summaries),assertions_total=sum(int(b) for a,b in summaries),exit=status["exit"]))
labels=[]
for x in json.loads(read("ui-label-status.json")):
    n=f"ui-label-{x['strategy']}-{x['checks'].lower()}.log"
    s=read(n)
    sums=re.findall(r"^(\d+)/(\d+)\s+通过\s*$",s,re.M)
    labels.append({**x,"log":n,"assertions":sums,"actual_sse":("LABEL_ACTUAL" in s)})
totals={}
for mode in ("off","on","legacy"):
    r=[x for x in rows if x["mode"]==mode]
    totals[mode]={k:sum(x[k] for x in r) for k in ("specs","passed","assertions_passed","assertions_total")}
    totals[mode]["failures"]=[i for x in r for i in x["failures"]]
print(json.dumps({"totals":totals,"rows":rows,"independent_label":labels},ensure_ascii=False,indent=2))

