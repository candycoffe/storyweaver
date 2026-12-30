from pathlib import Path
import hashlib,json
e=Path(__file__).parent
r=e/"独立复验整改实施记录.md"
s=r.read_text(encoding="utf-8")
x=json.loads((e/"backend-final03-junit-summary.json").read_text(encoding="utf-8"))
assert not x["unexpected_failures"] and not x["old_expected_missing"], x
assert len(x["failed"])==9 and len(x["new_FIX01_modules"])==9
assert x["freeze_sha256"]=="979A9E24A15F15D16860D74CB1D09593DA70DB72CB56A78C6BC5AB8C12EA00A1"
assert not any(x["new_FIX01_totals"].get(k,0) for k in ("failed","error","skipped"))
assert not any(x["all_initial_plus_FIX01_new_totals"].get(k,0) for k in ("failed","error","skipped"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
n=x["counts"]["passed"];new=x["new_FIX01_totals"]["passed"];special=x["all_initial_plus_FIX01_new_totals"]["passed"]
lines=[
f"末版 r03 同一源码冻结下，实际开启全相关后端 **{n}通过、9原互斥失败**、1安全筛除；仅保留之前明确的9个旧断言原样失败，无任何额外实质失败。JUnit SHA {x['xml_sha256']}，全测试脚本输出、退出码及测试名 backend-on-final03.log / .xml，逐例统计 backend-final03-junit-summary.json SHA {sha(e/'backend-final03-junit-summary.json')}。所有新增模块实际 {new}/{new}，原完整性新模块及本轮新增去重合计 {special}/{special}，无跳过或失败。原独立三脚本逐字原样4类实质反例已在实际末版同一次运行覆盖；先前同名当前硬事实缺失、合法OverlayFact失败也不再出现。",
"",
"| 本轮9个新永久模块（含原独立反例原样） | 末版通过/实际运行 |",
"|---|---:|",
]
for k,v in x["new_FIX01_modules"].items():
    lines.append(f"| {k} | {v['passed']}/{sum(v.values())} |")
lines += [
"",
"原9个完整开启旧断言精确名称（不修改、不删除）：",
"",
]
lines.extend("- "+k for k in x["failed"])
lines+=[
"",
"四个旧overlay要求排除台账仍外发完整V；旧secret清单要求列出保护章节ID和原因；旧自由方向要求转发模型未经证实的命令；旧token桩代替整个generate_once不模拟真实供应方计量，真实边界新对照仍正确；另外旧语义FAIL伪引文要求重写、旧审核故障要求标passed=true，均与方案新S03/S04/A04/I01/I04及真实预算规则不相容。原失败和对照依据详细见首次实施记录第4～5节；本轮保留原样失败及原正向调用、约束和不发送证据，仍不将C05报为全绿。",
"",
"关闭完整回归1748过、1环境跳过、13安全排除是在14目标初冻阶段执行，显式legacy/shadow各198及搜索独立性能2同阶段；后续增强同名/Overlay修正仅作用在开启增量，移动实际发前快照检查后原关闭相关72/72及同名三个策略3/3真实通过。r03最终普通关闭93公开、八章、六门禁、16性能配对的基线路径再次实际跑过。不能把早期完整off/legacy/shadow、原前端和浏览器验收重标成r03全量；最终R2应在正式树新副本重跑。前端、接口、浏览器代码本轮未变，更早实际46前端、构建/lint/契约、7专项81/81及原旧候选标签历史失败均留原证，本次不重新报为末版新实跑；R2独立再验时复跑。用户要求Codex之前再验的独立R2仍待安排。",
"",
"### 48项验收矩阵状态（45可自测+3独立）",
"",
"本轮增量范围是独立复核发现的四个真实反例及其回归，其他未改项保留原验收证据、在最终r03开启后端全集和同输入B/C复验覆盖。下列逐ID分组没有改验收标准；相应根因与证据见本报告2～7节、原《实施记录》逐项表和原冻结交付证据。自测状态：44项通过/组合证据，C05部分验证，H01～03待独立验收；不是最终Codex通过。",
"",
"| 原验收ID（组内每条逐项状态一致） | 自测状态 | 本轮增量证据和原证据边界 |",
"|---|---|---|",
"| B01 | 通过 | 原来源冻结、r03 18delta/71累计与132应用源码前后SHA、真实19命令、匿名权限。 |",
"| B02 | 通过（公开范围） | 93重复、57/66 W严格、7/7 V、增强0/14禁止；9缺口保留。 |",
"| B03 | 通过（基线对照） | 首次原基线真红及原样对照；本轮独立四实质红转绿并保留原红。 |",
"| S01、S02、S03、S04、S05 | 通过 | 原授权、祖先/回收/保密、补丁普通/SSE正反；r03全集无新增真红，合法OverlayFact三红原样转绿。 |",
"| S06 | 通过 | 稳定ID长短名、独立同名限制、唯一/共享别名、实际W/V；真正同一时点，真实409、重裁、边界及SSE/Agent。 |",
"| R01、R02、R03、R04 | 通过 | 原同输入、同人地点解除、精确因果源、重逢；B原分母含所有9缺项说明。 |",
"| R05、D02 | 通过 | 物件行为状态、命令/引用/后否定及新15例、原两真实红与旧相关139实际通过。 |",
"| R06、R07 | 通过（公开范围） | 原授权原文与变体、同句/摘要/来源；不访问受限留出。 |",
"| F01、F02、F03、F04、F05 | 通过（组合证据） | 原固定材料、紧预算、真实HTTP、上限；末版C04重裁7窗零SQL、候选无全书重扫，硬窗拒发。 |",
"| D01、D03、D04 | 通过 | 原稿后反查、实际最终稿证据、软待核不强改；实际C03调用与门禁复验。 |",
"| G01、G02、G03、G04 | 通过 | 原有门禁与不可核零发，真实快照过期409；G03新增严格正向对照，避免扩大权限。 |",
"| A01、A02、A03、A04、A05、A06 | 通过 | 原反查、2051压力、长章、严格引文/缓存；末版实际C/B、合法OverlayFact旧缓存真红转绿。 |",
"| I01、I02、I03、I04、I05 | 通过（组合证据） | 既有接口、前端、浏览器状态与权限；后端新增真实Agent/SSE边界、末版off普通八章对照。前端源不变；独立R2复跑现平台。 |",
"| C01 | 通过 | 42/42八章，两侧43调用、8/8快照一致，零额外调用。 |",
"| C02 | 通过 | 全字符-7.843%，预览审核-21.367%，最差单章-11.866%，非真实费用。 |",
"| C03 | 通过 | 六场景调用2/2/3/2/3/2一致，门禁及不强改。 |",
"| C04 | 通过（压力少档性能单列） | 常规12档配对P95最大170.31ms≤200；压力少223.09ms不超时/越权/扩预算；查询固定、冷长章和7窗证据。 |",
"| C05 | 部分验证 | 末版开启原9旧互斥失败保留，无新真红；原浏览器旧标签失败留历史。实际完整关闭版本及末版直接关闭见上；独立R2再执行。 |",
"| H01、H02、H03 | 待独立验收 | 用户安排Codex；不读留出、不声称真实文学/模型成本、默认增量关闭。 |",
"",
"量化辅助报告 metrics-fix01-summary.md SHA 94EE3612C01666B06FD4E2FE31DB84D8E7C87872B23D13AA0EE19859B3629B13；原始计量匿名证据458文件清单 metrics-fix01-evidence-index.json SHA 1058437A76A93375567A7AB07C7D068EFC8AC0C2CE29ABB158A9F300D27BBDA8。补充总交付清单涵盖原清单叠加、所有新增精确目标和匿名原始证据。\n",
]
assert s.count("【末版JUnit待终测】")==1
s=s.replace("【末版JUnit待终测】","\n".join(lines),1)
s=s.replace("独立身份10/10真绿，已合并；终态联调待全量","独立身份10/10及终态联调通过")
s=s.replace("独立末版118通过、已合并待广覆盖","独立末版118通过、终态广覆盖通过")
r.write_text(s,encoding="utf-8",newline="\n")
print(f"report finished tests={n} new={new} combined={special}")

