# 故事编织机线上14项缺陷——独立 QA 修复前后对照

## 范围、隔离、判据

- 独立 QA 不参与主业务源码修改；分别验证冻结基准（`5269fb2`）和隔离修复工作树 `dot/online-bugs-20261231`。正式工程 HEAD、工作区检查仍为 5269fb2，只显示原有未跟踪 .resume_text.txt。
- 线上三轮原始报告是修复依据，不覆盖它们。测试脚本使用独有合成作品、Fake 模型、空 DeepSeek/MiniMax 密钥、独立临时 SQLite/上传目录，真实 Microsoft Edge headless + 本地 HTTP/API；不读真实作品，不访问留出数据，不调用真实付费模型，不部署。
- 下列 PASS 是对明确验收判据的测试结果，非“线上已修复”断言。未能本地重现的原线上表现保留边界，不改写原报告。
- 独立测试先跑旧码、后跑修复码；修复过程中发现 SW-12（替换目标误识别为历史必需原句）、SW-13（恢复版本后过期旧摘要仍显示为现行摘要）、SW-09（非法分镜候选虽禁止采用但仍显示 ready）三个追加检查已反馈实现方。中期结果留存，不用最终结果覆盖。

## 按 14 项验收矩阵

| ID | 旧版复现及影响 | 修复后独立验证 | 证据 |
|---|---|---|---|
| SW-01 P0 | 混杂拉丁/CJK/西里尔/阿拉伯片段、U+FFFD且重写失败，非预览200并写入异常原文，SSE以done结束且blocked=false；不含替换符的严重混杂脚本亦可落库 | 后端普通生成502且作者旧文不变，SSE terminal error且旧文不变；不含替换符的混杂片段502；合法混合语言正常200真实落库。独立真实浏览器精确注入降级done终态，旧版仍可直接采用，新版禁用按钮，实际修订后仍需真实复检，复检通过才可明确点击写入。注：流式过程中曾传递不可信delta，不能把终态拒绝误报为零delta。 | 旧码_Fake接口_全同样本.json / 修复后_Fake接口.json；降级预览终测 |
| SW-02 P1 | 人工保存同一合法正文成功，AI采用门禁遇不可确认台账证据422不落库，未给正常安全“先保存正文”入口 | 真实后端返回502 LEDGER_SYNC_FAILED 与 can_save_background=true，旧正文原子不变；合法手动保存200无虚构确认事实。真实浏览器确定性故障注入后保留试稿、告知失败、显式二次确认，才使用真实后台同步入口，正文最终与草稿字面完全一致。 | Fake接口、浏览器HTTP 同样本 |
| SW-03 P1 | 项目设定、视觉人物卡、分镜的两个独立浏览器页面先开后改不同字段，均200，第二次覆盖第一字段 | 三入口A200/B409，A变更真实落库；B不静默覆盖，界面有版本冲突并保留本地输入（视觉卡/分镜直接断言仍在） | 浏览器HTTP 同样本 |
| SW-04 P1 | 青铜鱼不在现行春潮木签证据，旧验证允许、实际正文保存后确认虚构事实；故事圣经旧夹具以伪造文字充当正文证据 | 不受当前原文支撑的值证据拒绝，真实保存后没有虚构确认记录；真实字面客观事实正例仍通过。既有故事圣经测试保留旧样本作负例，新合法来源样本作正例，两者均通过 | Fake接口；test_story_bible.py；独立既有回归 |
| SW-05 P1 | 预设前文桑榆到白塔、许舟持有绿灯/旧册、固定报时规则；显式绝对否认三项旧结果0冲突 | 检测4条关联源证据的冲突警告，三类均覆盖，正常离开/归还等正对照0冲突，不武断判所有状态变化为矛盾 | Fake接口 |
| SW-06 P1 | 视觉卡、镜头跨模块退出，镜头对象切换、台账对象切换，未提交内容默默变回原值 | 真实浏览器取消离开/切换后保存未提交值或显式守卫；4入口均通过，未保存Emoji也保留 | 浏览器HTTP |
| SW-07 P1 | 重新编辑镜头画面后旧prompt继续可导出且无阻断；被锁定镜头的角色依赖变化亦仍可实际下载MD200 | 仍保留旧prompt以审计但明确 stale，E07_STALE_PROMPT阻断导出；角色卡依赖变更不破坏锁定，重新装配409、MD422、未确认解锁422；确认解锁全量装配后 stale=false，包含新外观 | 浏览器HTTP，旧码_分镜边界.json，修复后_分镜边界_终测.json |
| SW-08 P2 | 相同 `甲\n\n乙🌙` 样本正式章节3、草稿6 | 真实浏览器正式与草稿均3，差值显示一致 | 浏览器HTTP |
| SW-09 P2 | HTTP创建 beat=land 返回201实际落库；Fake分批生成10条 land，preview ready、apply200并覆盖旧正式镜 | HTTP非法输入422，正式列表无land；候选持续非法时不能采用且旧镜100%保留，加严终测任务 partial/incomplete + PLAN_BEAT_INVALID，apply409，不再声称可用成功候选 | 浏览器HTTP、旧码_分镜边界.json、修复后_分镜边界_终测.json |
| SW-10 P2 | 清单将空来源算作已注入 | 实际prompt有合法来源标记；11行清单，5行注入，空块注入0；有意义来源仍保留 | Fake接口 |
| SW-11 P2 | 已有第一章，进入第二空章续写，终态标签为“开篇预览” | 真浏览器同样本终态“续写预览”，明示确认前不写库 | 浏览器HTTP |
| SW-12 P1 | Agent读取当前章原句成功，但要求逐字引用原句并替换时，错误把新句当必需旧来源，CONTEXT_REQUIRED_SOURCE_MISSING | Agent同样本读取成功、草稿生成成功，旧正式正文不改；真正不存在的必须来源仍阻断且无草稿。保留两个独立正负对照 | Fake接口 |
| SW-13 P2 | 导入后后端预览有新稿但当前页面无；恢复旧版本后接口stale、页面仍呈现新稿旧摘要。大纲解绑旧现象在当前冻结本地空库未复现（线上实测报告仍保留） | 导入后当前页面立即有真实新稿；恢复旧正文后接口stale且旧摘要不再当现行摘要；大纲解绑后立即出现在未归属列表；17项最终浏览器全过 | 浏览器HTTP |
| SW-14 P2 | B路径预览串入A专属分镜且错误计数；缺镜真实下载422，不能把预览缺陷说成旧版实际下载泄露。“没有阻塞项”与阻断同时出现的旧线上UI组合，冻结本地样本未复现 | 缺镜时B预览只含B、路径覆盖明确，阻断文案不自相矛盾，下载422；补齐A/B路径后分别确认实际MD及ZIP均200、CRC正常、包含当前分支独占标记且无交叉分支标记 | 浏览器HTTP、Fake接口 |

## 核心真实复跑结果

| 检查 | 冻结旧版本 | 修复版 |
|---|---:|---:|
| 独立Fake/HTTP原子性、门禁、内容、上下文以及实际MD/ZIP（14个检查） | 3/14，退出1 | 14/14，退出0 |
| 独立真实浏览器+HTTP（17个检查） | 2/17，退出1 | 17/17，退出0 |
| 既有后端回归（13组测试文件，包括新增回归） | 不作为旧版新契约结论 | 195 passed、1既有 Starlette 弃用提示、39.75s，退出0 |
| 分镜两项独立追加边界 | 0/2，退出1 | 2/2（含加严后的 partial/incomplete 与明确错误），退出0 |
| SW01 额外真实浏览器降级候选 | 0/1，退出1 | 1/1，退出0 |

**上述独立专项合计：冻结旧码5/34，修复码34/34（不含195项普通回归）。** 追加终态证据：修复后_分镜边界_终测.json，旧码/修复后_降级预览浏览器_终测.json。

同样本核心对照原始文件：旧码_Fake接口_全同样本.json、修复后_Fake接口.json、旧码_浏览器HTTP_最终同样本.json、修复后_浏览器HTTP.json。中期前端16/17，失败SW13已在重建后的17/17终测证明消除。旧版实际通过的3个接口检查是合法多语、无矛盾正例、缺失必须来源门禁；旧版17个浏览器中通过的2个是大纲解绑即时、本地特定导出阻断文案不矛盾，说明不能夸称冻结样本全失败。追加浏览器夹具初次未命中 SSE 格式的日志不作为产品失败，保留供审计；实际终测用正确 `data:{"type":"done","result":...}` 格式。

## 复跑方法

所有下列脚本均在修复树 e2e/qa，需两工作树及现有依赖已准备好。命令示例（PowerShell；路径由操作者显式指定；不要指向正式作品数据库）：

```powershell
$repair='D:\故事编织机_线上BUG修复_20261231'
$old='D:\故事编织机_线上BUG旧版QA_20261231'
$qa=Join-Path $repair 'e2e\qa'
$ev=Join-Path $repair 'docs\线上BUG整改\证据\独立QA'
$py='D:\故事编织机\backend\.venv\Scripts\python.exe'
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONDONTWRITEBYTECODE='1'
& $py -B (Join-Path $qa 'independent-online-api.py') $old (Join-Path $ev '旧码_再次复跑.json')
& $py -B (Join-Path $qa 'independent-online-api.py') $repair (Join-Path $ev '修复后_再次复跑.json')
node (Join-Path $qa 'independent-online-bugs.cjs') $old (Join-Path $ev '旧码_浏览器再次复跑.json')
node (Join-Path $qa 'independent-online-bugs.cjs') $repair (Join-Path $ev '修复后_浏览器再次复跑.json')
& $py -B (Join-Path $qa 'independent-online-shot-boundaries.py') $repair (Join-Path $ev '分镜边界_再次复跑.json')
node (Join-Path $qa 'independent-online-preview-quality.cjs') $repair (Join-Path $ev '预览门禁_再次复跑.json')
```

原有回归：固定 Fake、两密钥空、独立临时数据库/上传目录、PYTHONDONTWRITEBYTECODE=1；在修复树 backend 运行：

```powershell
& $py -B -m pytest -q -p no:cacheprovider --basetemp $tmp tests/test_content_stream.py tests/test_content_api.py tests/test_agent_context_snapshot.py tests/test_export_api.py tests/test_shots_api.py tests/test_shot_check.py tests/test_ledger_sync_hardening.py tests/test_summary_refresh.py tests/test_outline_api.py tests/test_text_import.py tests/test_node_revision_restore.py tests/test_story_bible.py tests/test_online_bug_backend.py
```

复验永久回归文件另见实现分支测试脚本。检查 git diff --check 退出0；OpenAPI/schema文件换行转换提示无实际缺陷；该独立QA写入范围仅 e2e/qa、docs/线上BUG整改/证据/独立QA，不添加 .env、DB、模型缓存、线上配置、真实作品。工作树与正式仓保持隔离。

## 剩余边界与安全

- 真实模型产出的未知语言混杂可能不满足确定性特征；本地测试证明已知污染形态、非法字节、异常/失败终态及门禁，不证明真实模型永远不再生成乱码。实际线上回归必须在部署授权及版本验明后使用隔离合成作品。不得用Fake质量冒充真实模型文学质量。
- 本地已重现核心UI缺陷和其闭环；已备份三轮线上原证据。旧码大纲解绑刷新和特殊矛盾导出提示在本地样本未重现，修复后正常控制通过；线上仍应界面回归。
- 既有无 revision 的兼容 API 调用者未被强制要求新 token；新版浏览器发送打开表单时 revision，自动检查同一对象并发覆盖，旧客户端应升级；非浏览器调用者须主动提供 revision 才可获得上述冲突保护。
- 依赖标记和原子性回归在隔离 SQLite/Fake；没有主动修补或删除用户历史数据，不回写旧提示词。真实服务多进程、部署缓存以及 14 项线上回归需最终独立阶段确认。
- 此记录不能代替独立 Codex 最终验收，也不能自动构成上线授权。



## 终版追加独立复验（最终 Unicode 与视觉版本兼容补丁）

1. **SW08 Unicode 极端空白计数**：真实 Edge + 本地 HTTP，旧码 0/2、修复码 2/2。原始3字样本仍为草稿/正文3；新样本的码点为 `7532,1c,1d,1e,1f,85,a0,4e59,feff,200b,1f319,65,301`，输入及落库保持全部原始字符。旧码章节11、草稿14、作品库7；新码章节7、草稿7、正式正文保存后章节7、作品库API7。此扩展不改变文字本身，仅统一计数。证据：旧码_Unicode计数_终测.json、修复后_Unicode计数_终测.json、脚本 independent-online-unicode-counter.cjs。
2. **SW03/SW07 原视觉AI采用及撤销兼容**：全量回归发现原测试的全部字段相等断言实施了新增revision而未区分业务语义与版本令牌。独立中期复现为5/6（其它相关场景已过）；终版保持原有业务字段的全部精确相等断言，单独更严格验证三次 revision 不相等，且采用前的旧revision明确PATCH409、无任何副作用。作者名称、角色、服装、参考图、锁词、旧标签、旧别名全部保留。既存测试 test_setting_preview.py 的4项全部通过（2.27s，既有1弃用提示，退出0；独立既有回归_视觉撤销.log）。
3. **SW03/SW07 实际并发/撤销组合**：同样本独立真实HTTP旧码2/6→终版6/6（退出0）；其中旧码项目API主动提供revision时本就有CAS，旧AI预览采用/撤销的CAS原本也有效，保持其正对照。旧版视觉卡/镜头API无token，两次独立PATCH可200；旧版AI采用/撤销不使关联旧prompt失效。修复后的三入口同时双线程HTTP PATCH均恰一条200、一条409：赢家更改确实落库，输家的字段原值不受覆盖；新AI采用与撤销关联镜头均stale并阻断导出；AI过期采用与过期撤销均409、不覆盖作者新的角色或正文描述。真实浏览器两个独立页面再次复验三入口3/3，退出0。证据：修复中_视觉撤销并发_复现.json、旧码_视觉撤销并发_终测.json、修复后_视觉撤销并发_终测.json、修复后_并发浏览器_最终复验.json。脚本 independent-online-visual-undo-and-race.py。
4. 最终专项计数分开记录以避免重复：核心及追加分镜/降级预览34/34；最终Unicode专项2/2（其中1条原SW08重跑）、最终视觉撤销及竞态6/6、最终浏览器竞态3/3（原3入口重跑）、原视觉回归4/4（增强原合同，与195项既有回归独立运行）。不能把这些重跑简单相加称为不重复的Bug数。所有14个缺陷均有独立本地通过记录。
5. 本轮隔离测试均已退出，无仍在等待的独立服务；QA脚本在 finally 中关闭浏览器和终止其自行启动的uvicorn实例，未删除证据，也未改动正式项目、任何线上配置和作品。线上验证仍待实际发布授权及版本验明。


