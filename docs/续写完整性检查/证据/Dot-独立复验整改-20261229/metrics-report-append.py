from pathlib import Path
import json,hashlib
e=Path(__file__).parent
r=e/"独立复验整改实施记录.md"
s=r.read_text(encoding="utf-8")
m=e/"metrics-final-fix01"
b=json.loads((m/"B-assessment.json").read_text(encoding="utf-8"))
a=json.loads((m/"aggregate-off-to-on.json").read_text(encoding="utf-8"))
p=json.loads((m/"perf-paired"/"result.json").read_text(encoding="utf-8"))
f=json.loads((m/"perf-refits.json").read_text(encoding="utf-8"))
st=json.loads((m/"statuses.json").read_text(encoding="utf-8"))
assert len(st)==19 and all(x["code"]==0 for x in st)
assert len(p)==16 and all(x["pairs"]==20 for x in p)
assert len(b["unresolved"])==0 and b["totals"]["on"]["writing_exact"]==57
assert sum(x["delta"]["p95_ms"]<=200 for x in p if x["size"] not in ("100:2001","22k"))==12
x=a["full_journey"]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest().upper()
lines=[
"## 6. 末版 r03 B/C 专项同输入实际复跑",
"",
"全部19项实际命令结束码0，按先清空其他CPU测试、独占计量、冻结后再开全量顺序执行。目录 metrics-final-fix01 下 statuses.json 记录命令、开始/结束/代码；preflight.json、source-after.json 验证132个应用 .py 前后SHA相同，另有末版18精确目标SHA。没有重建样本分母、不调用真实模型、没有使用H组持出。下表仅本机匿名Fake工程数据。",
"",
"| B组冻结原口径 | 原始before | 实际r03 off | 实际r03 on |",
"|---|---:|---:|---:|",
]
for label,key in [("HTTP 200 /93","HTTP200"),("重复稳定 /93","stable"),("W字面原句 /66","writing_exact"),("V原文 /7","review_literal"),("禁止案观测 /14（越少越好）","forbidden_case_observed")]:
    lines.append("| "+label+" | "+" | ".join(str(b["totals"][k][key]) for k in ("before","off","on"))+" |")
lines += [
"",
"仍保留9个W严格字面缺项：有效摘要替代2、后续明确同主体同目的地解除旧誓3、最小100字符总可移除预算确实无法同时放下完整因果两段4；最后四例明确partial。按原判据始终是57/66，不能将合法替代统计成66/66。逐样本资格分类、确切原文引用/稿代/区间和缺口均见 B-assessment.json；未决字面缺项的原因分组为空不等于无缺口。三类公开合成探针与重复样本仅用于工程回归。关闭模式旧V的12/14观察明确保留，不声称关闭后全面保密；开启W/V禁止案0，公开范围内无新泄漏。H01~03仍需盲评。B-assessment SHA "+sha(m/"B-assessment.json")+"。",
"",
"**C01/C02：** 八章真实操作流程两侧均42/42断言、8/8最终快照一致，调用类别2大纲+8候选+8写作+8审稿+17台账共43→43。普通八章同快照预览16→16，每章1W1V；全旅程字符79,136→72,929（-7.843%），预览/审核29,049→22,842（-21.367%），最差单章增长-11.866%，Fake prompt使用19,769→18,219、completion 2,352→2,352，未定价。普通八章预览SQL231→319（每章额外11），保存859及其他322不变。新安全快照与原off路径对照有固定查询成本，无额外模型调用，没有真实费用/文学质量结论。原始完整旅程记录、操作/实际请求事件、JSON aggregate-off-to-on 与 aggregate-before-to-on 可复核。",
"",
"**C03：** 普通、纯待核、矛盾、审核失败、修订失败、随证据变化六类，off/on真实每类调用总数2/2/3/2/3/2均不增；矛盾2W+1V，修订失败3W但无V，门禁两侧均阻止非法写入，纯待核不引发重写。原始逐场景日志 C03-off/on.log 及同名证据子目录。",
"",
"**C04：** 每档3预热+20交错正式配对，全部16档共384对（含各一次档内冷测），768个真实Fake HTTP请求；差值先对单对相减再排序取第19值。以下绝对中位/P95及配对差P95单位均ms，记录真实总文章字符，另见逐阶段计时、SQL与授权/预算检查的 perf-paired/result.json、raw.jsonl。",
"",
"| 章数:记录数 | 命中 | 正文总字符 | off中位/P95 | on中位/P95 | 配对新增P95 | SQL off→on |",
"|---|---|---:|---:|---:|---:|---:|",
]
for y in p:
    q=y["sql_bounds"]
    lines.append(f"| {y['size']} | {y['density']} | {y['article_chars']:,} | {y['off']['median_ms']:.2f}/{y['off']['p95_ms']:.2f} | {y['on']['median_ms']:.2f}/{y['on']['p95_ms']:.2f} | {y['delta']['p95_ms']:.2f} | {q['False'][0]}→{q['True'][0]} |")
lines += [
"",
"原矩阵C04的≤200ms限值仅常规六档的少/多命中，十二档均达标，最大170.31ms。额外2001条记录压力少命中新增P95 223.09ms，多命中165.31ms，分别如实保留，不平均掩盖；压力的明确验收是不能超时、越权或扩大预算，均实际通过、每请求2次Fake、SQL固定36。该少命中压力性能为后续优化项，并非替换阈值。每档off/on总SELECT严格25→36，不逐章/逐条增长；此前on为28，此额外8次来自真实发前/发后共享时点校验固定成本。首次独立冷进程300:200 many 431.35→572.89ms，22,000字符长章两密度新增43.85/56.13ms。阶段装配、反查、审核准备和实际同请求合计见原始逐样本文件，不用孤立微基准代替。",
"",
"重裁用同一169,516字符安全合成上下文，7种窗口两侧实际SELECT全0、未重新准备/扫描全书历史。原off重裁仍有局部词频扫描32/24/24/30次，保留作为旧行为；候选on仅既有已备材料的allocate与coverage，不再weight_scan/history_prepare/history_select/history_eval。反复同窗SHA一致，300窗（预留2000）两侧均CONTEXT_HARD_WINDOW、零SQL/外发。最终应用源一致性、冷启动、压力和原严格refit工具均留原始证据。性能 result.json SHA "+sha(m/"perf-paired"/"result.json")+"，refits SHA "+sha(m/"perf-refits.json")+"，19步骤 SHA "+sha(m/"statuses.json")+"。",
"",
"## 7. 末版全量联调及矩阵复核",
"",
"【末版JUnit待终测】",
"",
]
assert "## 6. 交接" in s
s=s.replace("## 6. 交接","\n".join(lines)+"## 8. 交接",1)
s=s.replace("所有代理停写，正式同输入B/C及最终开启全集+JUnit待终测","所有功能代理停写，末版同输入B/C已真实测完，末版开启全集+JUnit见第7节")
r.write_text(s,encoding="utf-8",newline="\n")
print("r03 B/C report added")

