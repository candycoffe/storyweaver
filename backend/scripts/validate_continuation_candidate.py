"""Verify actual synthetic Fake message against immutable fixture source ranges.
Never reads holding/answer or user data. Exit 1 when source provenance/coverage gate fails.
"""
import argparse,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

def pad(start,unit,length):
    return start+(unit*(length//len(unit)+1))[:length-len(start)]

def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    rows=json.loads(a.evidence.read_text(encoding="utf-8-sig"))["rows"]
    spec=json.loads((ROOT/"docs/续写上下文/验收样本.json").read_text(encoding="utf-8"))
    results=[]
    for r in rows:
        if r["group"]=="holding":continue
        g=spec[r["group"]]
        case=next((c for c in g["cases"] if c["id"]==r["id"]),None)
        alt=r["id"]=="VAR-1"
        if alt: case={"length":[5700,10800,6300,14400],"summary":"variant"}
        assert case is not None
        ids=r["node_ids"]
        history={}
        marks=g.get("marks")
        if alt: marks=["静水纹","旧铜铃","远行舟","云雀羽"]
        for i,node in enumerate(ids[:-1],1):
            if r["group"]=="suitcase":
                start=g["body_start"].format(mark=marks[i-1]) if not alt else f"石阶旁的铁匣内放着{marks[i-1]}。\n"
                body=pad(start,g["pad"],case["length"][i-1])
                form=g["summary_forms"][case["summary"]]
                summary=form.format(mark=marks[i-1]) if form is not None else None
                if alt: summary=f"铁匣中留有{marks[i-1]}。"
            else:
                start=g["anchor"] if i==g["anchor_i"] else ""
                body=pad(start,g["pad"],case["length"])
                summary=pad(start+g["summary_base"].format(i=i),g["summary_pad"],g["summary_length"])
            history[node]=(i,body,summary)
        body_message=r["actual_messages"]["system"]+r["actual_messages"]["user"]
        findings=[]
        for b in r["manifest"]:
            if b.get("dropped") or not b.get("included",True): continue
            for ref in b.get("source_refs",[]):
                node=ref.get("node_id")
                if node not in history:continue
                if "start" not in ref or "end" not in ref:continue
                i,body,summary=history[node]
                is_summary=(ref.get("type")=="summary" or ref.get("summary") or ref.get("source_kind")=="summary")
                src=summary if is_summary else body
                start,end=ref["start"],ref["end"]
                range_valid=src is not None and 0<=start<end<=len(src)
                snippet=src[start:end] if range_valid else ""
                # Some candidate paths encode summary content hash rather than original body hash;
                # both are separately identifiable from the active fixture.
                source_hash=ref.get("content_hash")
                hash_valid=source_hash in ({sha(body),sha(src)} if src is not None else {sha(body)})
                findings.append({"chapter":i,"source":"summary" if is_summary else "body",
                    "start":start,"end":end,"range_valid":range_valid,
                    "hash_valid":hash_valid,"actual_text_present":bool(snippet and snippet in body_message),
                    "snippet_sha":sha(snippet),"marker_in_fragment":(
                        marks[i-1] in snippet if marks else (g["anchor"].strip() in snippet)),
                    "full_tail":not is_summary and range_valid and end==len(body)})
        all_valid=bool(findings) and all(f["range_valid"] and f["hash_valid"] and f["actual_text_present"] for f in findings)
        if marks:
            marker_body=sorted(set(f["chapter"] for f in findings if f["source"]=="body" and f["marker_in_fragment"]))
            gate=all_valid and marker_body==[1,2,3,4]
            extra={"proof_body_marker_chapters":marker_body}
        else:
            anchor=any(f["chapter"]==g["anchor_i"] and f["marker_in_fragment"] for f in findings)
            latest_tail=any(f["chapter"]==g["target"]-1 and f["full_tail"] for f in findings)
            summaries_without_anchor=sum(f["source"]=="summary" and not f["marker_in_fragment"] for f in findings)
            gate=all_valid and anchor and latest_tail and summaries_without_anchor==0
            extra={"proof_anchor":anchor,"proof_latest_tail":latest_tail,"irrelevant_summary_fragments":summaries_without_anchor}
        results.append({"id":r["id"],"pass":gate,"all_ranges_verified":all_valid,"refs":findings,**extra})
        print(r["id"],"PASS" if gate else "FAIL",extra)
    with a.output.open("x",encoding="utf-8") as f:json.dump(results,f,ensure_ascii=False,indent=2)
    return 0 if all(r["pass"] for r in results) else 1

if __name__=="__main__":raise SystemExit(main())

