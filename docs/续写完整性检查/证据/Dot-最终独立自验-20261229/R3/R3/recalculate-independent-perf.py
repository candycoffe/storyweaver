import json,math,statistics,pathlib,collections
archive=pathlib.Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\completeness-20261229\all-pairs")
groups=collections.defaultdict(list)
for line in (archive/"raw.jsonl").read_text(encoding="utf8").splitlines():
    r=json.loads(line);groups[r["size"],r["density"]].append(r)
summaries={(r["size"],r["density"]):r for r in json.loads((archive/"result.json").read_text(encoding="utf8"))}
def p95(v):return sorted(v)[math.ceil(.95*len(v))-1]
results=[]
for key,rows in groups.items():
    assert len(rows)==24
    vals=[r for r in rows if not r["False"]["cold"] and not r["False"]["warmup"]]
    assert len(vals)==20 and all((r["False"]["pair"]==r["True"]["pair"]) for r in rows)
    assert all(r["False"]["content_sha"]==r["True"]["content_sha"] and r["False"]["calls"]==r["True"]["calls"]==2 for r in rows)
    off=[r["False"]["local_ms"] for r in vals];on=[r["True"]["local_ms"] for r in vals]
    deltas=[b-a for a,b in zip(off,on)]
    original=summaries[key]
    # Raw file increments are rounded; summary used higher precision. Tolerance only serialization.
    assert abs(p95(deltas)-original["delta"]["p95_ms"])<.002
    assert len({r["False"]["select_count"] for r in rows})==len({r["True"]["select_count"] for r in rows})==1
    results.append({"size":key[0],"density":key[1],"pairs":len(vals),"before_median":statistics.median(off),"before_p95":p95(off),"after_median":statistics.median(on),"after_p95":p95(on),"paired_delta_p95":p95(deltas),"sql_off":rows[0]["False"]["select_count"],"sql_on":rows[0]["True"]["select_count"]})
out={"source":"independently measured formal R3 clone","all_groups":len(groups),"all_pairs":sum(len(x) for x in groups.values()),"formal_pairs":sum(x["pairs"] for x in results),"max_delta":max(r["paired_delta_p95"] for r in results),"cases":results}
assert len(groups)==16 and out["all_pairs"]==384 and out["formal_pairs"]==320
out["regular_max"]=max(x["paired_delta_p95"] for x in results if x["size"] not in ("100:2001","22k"))
out["pressure_max"]=max(x["paired_delta_p95"] for x in results if x["size"]=="100:2001")
print(json.dumps(out,ensure_ascii=False,indent=2))
