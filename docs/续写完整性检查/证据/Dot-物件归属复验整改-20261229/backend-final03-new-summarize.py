from pathlib import Path
import json,hashlib,collections
from xml.etree import ElementTree
e=Path(__file__).parent; p=e/"backend-new-final03.xml";f=json.loads((e/"fix02-final-targets-r03.json").read_text(encoding="utf-8"))
new={Path(r["path"]).stem for r in f["delta_targets"] if r["before"] is None}
counts=collections.Counter();per=collections.defaultdict(collections.Counter)
for case in ElementTree.parse(p).iter("testcase"):
    mod=case.attrib.get("classname","").split(".")[-1]
    s="failed" if case.find("failure") is not None else "error" if case.find("error") is not None else "skipped" if case.find("skipped") is not None else "passed"
    counts[s]+=1;per[mod][s]+=1
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest().upper()
delta=collections.Counter()
for m in new:delta.update(per[m])
x={"freeze_sha256":sha(e/"fix02-final-targets-r03.json"),"xml_sha256":sha(p),"counts":dict(counts),"new_FIX02":dict(delta),"new_modules":{k:dict(per[k]) for k in sorted(new)}}
out=e/"backend-final03-new-summary.json";assert not out.exists();out.write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps(x,ensure_ascii=False));assert counts=={"passed":291} and delta=={"passed":27}
r=e/"物件归属复验整改实施记录.md";s=r.read_text(encoding="utf-8")
s=s.replace("FIX02（自测，待R3）","FIX02（自测r03，待R3）")
s=s.replace("5目标与匿名证据","6目标与匿名证据")
s=s.replace("以新补充清单累计74代码/测试","以新补充清单累计75代码/测试（r02历史累计74）")
s=s.replace("## 4. 最终开启全量与全部新增复验","## 4. r02完整开启与r03最终新增复验")
s=s.replace("## 5. 最终B/C同输入实际计量","## 5. r02 B/C同输入实际计量（历史冻结版本）")
s=s.replace("末版r02实际19步骤全0","r02实际19步骤全0（明确不是r03数据）")
s=s.replace("原方案/验收标准或原始报告。","原方案/验收标准或原始报告。")
before="## 6. 48项验收矩阵及独立接力"
assert s.count(before)==1
lines=[
"## 5.1 同一根因的最后一个分句组合与最终r03",
"",
"r02完整19项之后，经根负责人批准，只对同一物件归属的明确逗号组合进行最后一组服务+HTTP正反：A实际拿出其表，逗号后B仅拿回自己的同款（不是新的使用动词），旧划分没有把恢复行为看作新主体，错误抑制A的取回提示。r02实际2红2正例绿，原探针完整字节见 object-owner-final-local-probe.py SHA A366A7CCA72E60402A03727E555395E353BDB06250829042BC15401E39A92391；backend-last-local-probe-first.log 保留真实失败。",
"",
"r03最小修：原既有真实局部分句拆分，同样识别另外一人执行的拿回/归还/恢复动作；稿后提示复用同一分句范围，不跨人用整句词或另一人的恢复删除警示。同一主体的真实恢复仍可消警、未改源权限、来源、物件类同名、无额外模型/SQL。原r02两个源码物理字节备份在 object-owner-r02-continuation-checks.py / object-owner-r02-continuation-review.py，SHA与r02冻表相同。原4用例只规范自编文件BOM/EOF后永久保存，断言完全不改，原样红探针证据保留。修后直接相关119/119（含4/4正反，原两独立脚本及既有D01/审核等）。backend-last-local-probe-green.log SHA "+sha(e/"backend-last-local-probe-green.log")+"。",
"",
"根负责人同意以r02完整开启1227绿/原9互斥版本证据与r03最终全部新增、相关、B/C作为实施方末版，再由独立R3对实际正式r03完整off/on/各策略/浏览器/性能复验；本轮不重复无意义完整开启，以版本SHA明确边界。r03实际291/291新增、4新FIX02模块共27/27零失败，JUnit SHA "+sha(p)+"，逐模块实际统计 backend-final03-new-summary.json SHA "+sha(out)+"。r03六目标最终冻结 SHA "+sha(e/"fix02-final-targets-r03.json")+"，累计75，两个旧独立测试SHA 仍逐字一致。",
"",
"| 最终r03目标 | SHA-256 |",
"|---|---|",
]
for z in f["delta_targets"]:lines.append(f"| {z['path']} | {z['after']} |")
lines += ["","## 5.2 最终r03 B/C原协议真实重测","","【r03末版B/C待终测】",""]
s=s.replace(before,"\n".join(lines)+"\n"+before,1)
s=s.replace("两个独立R2真实红、真实W/V及所有20新增/相关回归","两个独立R2真实红、同根最后逗号2红、真实W/V及所有27本轮新增/相关回归")
s=s.replace("最终增强全集回归","r02增强全集与r03相关/新增实际回归")
s=s.replace("增强全集。","r02增强全集及r03新相关回归。")
s=s.replace("末版真实量化见第5节","r03末版真实量化见第5.2节")
s=s.replace("本轮自编到20例","本阶段自编到20例（r03末版24例）")
s=s.replace("本轮新增永久 test_completeness_object_owner_bindings.py 20项","本轮新增永久 test_completeness_object_owner_bindings.py 20项")
r.write_text(s,encoding="utf-8",newline="\n")

