from pathlib import Path
import json,hashlib
e=Path(__file__).parent; m=e/"metrics-final-fix02-r03";r=e/"物件归属复验整改实施记录.md"
def read(p):return json.loads(p.read_text(encoding="utf-8"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
b=read(m/"B-assessment.json");j=read(m/"aggregate-off-to-on.json");p=read(m/"perf-paired/result.json");f=read(m/"perf-refits.json");status=read(m/"statuses.json");source=read(m/"source-after.json")
assert len(status)==19 and all(s["code"]==0 for s in status)
assert len(p)==16 and all(z["pairs"]==20 for z in p)
assert source["unchanged"] and len(source["files"])==132
assert not b["unresolved"],b["unresolved"]
assert b["totals"]["on"]["forbidden_case_observed"]==0
regular=[x for x in p if x["size"] not in ("100:2001","22k")]
assert len(regular)==12 and all(x["delta"]["p95_ms"]<=200 for x in regular)
assert all(all(z["selects"]==0 for z in a["profile"]) for a in f)
assert all(not any(z["counts"].get(k,0) for k in ("weight_scan","history_prepare","history_select","history_eval")) for z in f[1]["profile"])
x=j["full_journey"];assert x["outputs_identical"] and x["actual_call_counts"]==[43,43]
lines=["末版r03实际19步骤全0，132应用.py运行前后SHA完全一致；与原冻结公开输入/分母、八章对照和8原快照、测试工具性能协议相同。全程匿名Fake、独占CPU。原始名单、时刻、命令和退出码 metrics-final-fix02-r03/statuses.json。","",
"| B严格原口径 | 冻结原before | r03 off | r03 on |","|---|---:|---:|---:|"]
for label,k in [("93 HTTP200","HTTP200"),("93重复稳定","stable"),("66 W字面原句","writing_exact"),("7 V证据","review_literal"),("14禁止样本（观察越少越好）","forbidden_case_observed")]:
    lines.append("| "+label+" | "+" | ".join(str(b["totals"][t][k]) for t in ("before","off","on"))+" |")
lines+=["","严格原分母不变；字面缺项、合法替代和最小窗不足按原真实分类逐案记录："+json.dumps(b["qualification_counts"],ensure_ascii=False)+"。所有原样样本分母不重新定义，无未解释缺项；关闭原语义完整V风险仍单独保留，开启禁止样本为0；不代表真实模型文学/泛化能力。B-assessment SHA "+sha(m/"B-assessment.json")+"。",
"",
f"C01/C02：真实八章双方42/42、43→43调用，输出与8快照一致。全程输入字符 {x['full_chars'][0]:,}→{x['full_chars'][1]:,} ({x['full_pct']:.3f}%)，预览审核 {x['preview_and_review_chars'][0]:,}→{x['preview_and_review_chars'][1]:,} ({x['preview_pct']:.3f}%)，单章最大增幅 {x['worst_increase_pct']:.3f}%。Fake prompt token {x['provider_usage_prompt'][0]:,}→{x['provider_usage_prompt'][1]:,}；Fake completion {x['provider_usage_completion'][0]:,}→{x['provider_usage_completion'][1]:,}。原独立真实事件及聚合明细保留，不宣称实际模型费用或文笔。C03六场景执行原门禁同输入、次数与原输出见该组真实原始日志（普通、纯待核、矛盾、审核故障、修稿失败、随证据变化）。",
"",
"C04：常规6档×2命中密度，外加2001压力及22k长章，共16档每档3次预热/20交错正式配对及1次档内冷测，共768真实Fake HTTP，排除建库和模型等待。下表每组正文真实总字符、两侧绝对中位/P95，差值先逐对相减再取P95（ms）；SQL实际范围。",
"",
"| 章:记录 | 命中 | 正文字符 | off 中位/P95 | on 中位/P95 | ΔP95 | SQL off→on |",
"|---|---|---:|---:|---:|---:|---:|"]
for z in p:
    q=z["sql_bounds"];lines.append(f"| {z['size']} | {z['density']} | {z['article_chars']:,} | {z['off']['median_ms']:.2f}/{z['off']['p95_ms']:.2f} | {z['on']['median_ms']:.2f}/{z['on']['p95_ms']:.2f} | {z['delta']['p95_ms']:.2f} | {q['False'][0]}~{q['False'][1]}→{q['True'][0]}~{q['True'][1]} |")
lines+=["",f"12常规全部≤200ms，新增P95最大 {max(z['delta']['p95_ms'] for z in regular):.2f}ms。压力2001条的配对新增P95按少/多分别单列，不平均、不用常规阈值掩盖；压力实际不超时、不越权、不扩预算。性能阶段装配/反查/审核准备、实际同请求合计、原始SQL计数/分块：perf-paired/result.json SHA {sha(m/'perf-paired/result.json')}，perf-paired/raw.jsonl。冷独立进程与22k长章另保留实际日志。七个纯重裁，两侧新增SQL=0，on无历史prepare/select/eval或词频重扫；旧off仍有原局部词频重裁，原值应保留。重复窗口校验一致、300窗硬拒发，见 perf-refits.json SHA {sha(m/'perf-refits.json')}。","",
"证据辅助报告、精确匿名白名单和完整19步骤请见 metrics-fix02-r03-summary.md、metrics-fix02-r03-evidence-index.json、metrics-final-fix02-r03/statuses.json；根据原矩阵常规阈值，严禁以性能抖动删档等方式通过。"]
s=r.read_text(encoding="utf-8");assert s.count("【r03末版B/C待终测】")==1;s=s.replace("【r03末版B/C待终测】","\n".join(lines),1)
r.write_text(s,encoding="utf-8",newline="\n")
print("B/C report complete",sha(r),"max regular",max(z["delta"]["p95_ms"] for z in regular))
