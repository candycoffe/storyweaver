"""Compare two continuation evidence JSONs, never invoke models or open story files."""
import argparse
import json
from pathlib import Path

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--old",required=True)
    p.add_argument("--new",required=True)
    p.add_argument("--old-perf",required=True)
    p.add_argument("--new-perf",required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    old,new,oldp,newp=map(read,(a.old,a.new,a.old_perf,a.new_perf))
    comparison=[]
    for before,after in zip(old["rows"],new["rows"],strict=True):
        assert before["id"]==after["id"]
        item={"case":before["id"],"old_chars":before["total_chars"],"new_chars":after["total_chars"],
             "old_calls":before["calls"],"new_calls":after["calls"],"old_estimated_tokens":before["estimated_tokens"],
             "new_estimated_tokens":after["estimated_tokens"],"old_ms":before["assembly_ms"],"new_ms":after["assembly_ms"]}
        if "missing" in before:
            item.update(old_missing=before["missing"],new_missing=after["missing"],all_markers_delivered=not after["missing"],
                  all_original_body_prefixes=sum(x["body_prefix_present"] for x in after["marker_observations"]))
        elif "found" in before:
            item.update(old_found=before["found"],new_found=after["found"],old_summary_refs=before["summary_ref_count"],
                        new_summary_refs=after["summary_ref_count"])
        else:
            item.update(old_valid=before["valid_counts"],new_valid=after["valid_counts"])
        comparison.append(item)
    perf=[]
    for b,n in zip(oldp["selection_scale"],newp["selection_scale"],strict=True):
        assert (b["chapters"],b["facts"])==(n["chapters"],n["facts"])
        perf.append({"chapters":b["chapters"],"facts":b["facts"],"old_median_ms":b["median_ms"],"new_median_ms":n["median_ms"],
                     "old_P95_ms":b["p95_nearest_rank_ms"],"new_P95_ms":n["p95_nearest_rank_ms"],
                     "old_selects":b["select_counts"],"new_selects":n["select_counts"],
                     "new_max_repeated_template":max(x["count"] for s in n["samples"] for x in s["select_templates"])})
    route=[]
    for b,n in zip(oldp["eight_chapter_preview_route"],newp["eight_chapter_preview_route"],strict=True):
        assert b["chapter"]==n["chapter"]
        route.append({"chapter":b["chapter"],"old_status":b["status"],"new_status":n["status"],
                "old_breakdown":b["call_breakdown"],"new_breakdown":n["call_breakdown"],
                "old_chars":b["total_call_chars"],"new_chars":n["total_call_chars"]})
    report={"fixtures":comparison,"performance":perf,"eight_route_chapters":route,
            "holding_literal_probes":{"old":oldp["holding_literal_diagnostics"],"new":newp["holding_literal_diagnostics"]},
            "limits":["No real-model literary-quality or financial savings claim.",
                      "Actual Fake final message marker presence is distinct from authority or semantic use."]}
    with a.output.open("x",encoding="utf-8") as f:json.dump(report,f,indent=2,ensure_ascii=False)
    print(json.dumps(report,indent=2,ensure_ascii=False))
if __name__=="__main__":main()

