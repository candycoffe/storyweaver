# Dot独立复验最终工程报告｜2026-12-29（非Codex验收）
- 本轮不涉及真实作品/库/密钥、任何持出答案、真实模型、付费、部署、提交或Codex。工作区不是干净HEAD：01281606e408dc555d2ff87f0547947b27d0c76b。独立R2由实际实际正式树逐文件提取，不依赖实施者可写目录的业务代码。
- 109个累计交付文件及16个历史证据SHA独立全一致，安全477文件源码/普通匿名评测材料单独SHA冻结，49最终目标逐一匹配。原旧版25文件250项、L/W13组在另一个冻结副本实际复现。
- 第一轮正式树独立新增C05多引文反向绑定错误3红、常用明确作者禁令遗漏导致结构化秘密进入Fake 6红。记录第一轮原始日志，不降断言。实施R2修复并精确回写后，我在新独立目录实际重跑9例均绿。旧9个HTTP/数据独立反例、另4次补丁探针原样保持全绿。
- 独立定向54项全部通过（1项早期测试错误正例已隔离保留：未将补丁写入正文就希望门禁放行；合法覆盖双章同键正例和非法未落实重复保存负例分别追加并通过）；安全全量1402 passed /1 Windows软链接环境跳过 /14 deselected，1原Starlette警告。14筛出包括独立早期错误正例1与另行跑的搜索性能2；依赖留出/无法排除答案重合的向阳资料物理不复制，原holdout因子及blind_review模块整文件不纳入，另按精确用例名过滤；没有用假的夹具补绿。因此不报整个历史后端全绿。完整详细实际收集节点ID在 backend-collect.log。
- 独立前端8文件37项全绿、TypeScript检查和生产打包、lint0退出（11既有警告），运行时OpenAPI及生成TS契约逐字节与正式文件一致。R2原git差异检查正常配置退出2，仅ledger_sync.py:234 docstring空行四空格尾白，六条换行警告。保留git-diff-check-red.log；不隐瞒。
- 真实浏览器35规格34通过，730 PASS、3 FAIL均为原未改脚本同一候选旧来源断言（远章第1章必须归相邻3章，而规范明确区分）。专业独立静态裁决证明同输入正反条件无法同时诚实成立；不为绿重复原文、伪造ref或削弱旧断言。原脚本legacy另21/21。新增严格同五章对照3/3：实际Fake远章[0,510)/排除近期后[0,517)，SHA1a23447f...精确对原文且稿代1，远章完整区间每次实收恰1次，排近后实际近章长结尾0，取消新稿不落库。全套照报exit1，不冒充全规格通过。
- 真实浏览器八章作者全链每策略42/42，43/43次Fake调用成功。81,566→79,136(-2.98%)，正文15,508→13,078(-15.67%)；大纲2/1194字符、候选8/18821、台账17/30072、语义审稿8/15971都不变；预览16次76,520→50,384字符，不混算。真实价格、文学质量或作者耗时不作结论。

## 同机完整组装：每格中位数/P95毫秒、7次；P95=本批最大
|章/台账|旧冻结版（SELECT）|修正legacy（SELECT）|修正candidate（SELECT）|
|---|---:|---:|---:|
|10/20|4.71/13.84（21）|6.22/35.84（17）|10.86/41.54（16）|
|10/200|96.18/110.37（21）|134.29/174.24（17）|25.75/73.79（16）|
|100/20|20.80/60.81（111）|15.04/16.83（17）|35.90/40.63（16）|
|100/200|335.48/353.49（111）|435.56/467.42（17）|50.86/56.29（16）|
|300/20|58.07/64.52（311）|44.44/88.49（17）|91.45/141.13（16）|
|300/200|647.81/739.41（311）|843.41/885.78（17）|111.09/158.51（16）|
采样与相同合成输入见original-freeze-perf.json（初始独立目录）、legacy-perf-final.json、candidate-perf-final.json。候选稀疏长书仍慢、多台账快；相同批次无按章增查。不是普遍性能提升。


## 最终唯一格式修复R3及独立等价/回归
- R2完整实测之后只允许处理 Git 静态检查指出的那一处尾白。实施者已停写。
- 在最新实际正式树重新核对累计115目标文件SHA和16原始历史证据SHA全部一致，最终49源码/测试文件逐一匹配最终清单，重新比对477安全白名单文件：唯一源差异是 `backend/app/services/ledger_sync.py` 第234行docstring内4个ASCII空格被删除，所有其他字节（含CRLF）不变。
- old SHA `a8dc2ab46a49a46d689dd85769ce18e17836c0b6f96110ab453e4e689b7074f6` → final SHA `cff28d74efa549995967c1450df9218a4e5d2c2cb2328b95aaa5b31fe7817c60`。原始AST **不**完全相等（该文档字符串文本确实变了）；将唯一该docstring规范化后，含位置元数据的AST完全一致。6235个词法token中唯一STRING字面值变化4空间字符，其他tokens完全相等；optimize=2的序列化Python编译字节码完全一致。新鲜隔离后端副本由最终实际源字节生成，局部同步、保存、审稿、迁移、R2关键证据与旧反例14文件共224 passed、1有解释的独立早期正例排除、1原Starlette警告（26.95s）。正式49目标路径git diff --check 退出0，留下6条换行转换提醒。保留R2真实红日志，不覆盖。R2的完整产品功能证据只对应R2；基于上述严格源等价与R3目标回归核验最终实际树，不冒称R3重新跑完所有前端和浏览器。
- **最终结论**：37项中34项有本轮独立证据支持通过，R03及I05部分，B03原样本受限。原两处真实缺陷9个独立红例均已转绿；除原契约冲突及预先隔离的封存材料，无新增功能失败证据。需要Codex独立验收；真实模型及文学质量仍未评，不切默认，不自动启用候选。

## 37项独立矩阵
|编号|状态|本次独立取证|限制|
|---|---|---|---|
|B01|通过|旧冻结25文件250/250、1原警告；150匿名源及夹具与原清单SHA相同；R2正式源477文件与49目标哈希一致。|B01-r2-log.txt、actual-source-sha256.json；首次漏拷明确允许夹具导致12项缺文件，原失败保留，补入原SHA夹具后重跑。|
|B02|通过|旧冻结13组复现，L九组七组漏；W48/17/4/0，W04远章漏；R2的legacy与shadow实收同，L/W候选每例原始证据完整。|B02-log.txt、material-messages.log、independent-probes-r2.log。|
|B03|受限|未打开原《重拼帆船》前文语料/持出任务；无法认证原样本新版请求。|原历史数值仅供背景，本轮不算通过。|
|S01|通过|test_continuation_state(12)、test_continuation_matrix_entry(4)、test_content_api(18)、test_storyline(13)：严格目标祖先、多入口、非目标路径隔离。|正式安全全量及实际Fake。|
|S02|通过|state 的 branch_recovery、branch_knowledge、two_sessions_same_chapter_defer_order、local_scope；分支局部更新，重复及同章顺序稳定。|backend-collect.log/全量。|
|S03|通过|原 cutoff 反例与 state/ledger_state 的重新载入、改起点、清空/删除范围：关开开关。|原探针实跑与全量。|
|S04|通过|原 mixed 反例、remediation_ledger_state 的 strict_batch_scope/direct_write、remediation_save_sync；整笔越界失败、数据状态不半提交。|独立事务/HTTP；未操作真实账号/数据库。|
|S05|通过|state 的 multivalue、retcon；ledger_state 的 same_name_distinct_people、同描述歧义事件；作者事实优先。|不承诺确定所有无结构同名自然语言。|
|S06|通过|test_migrations(13)、project_archive(37)、state/ledger_state、原 old orphan；v8/v10→v11真实结构、重复启动、隔离、备份/还原、FK。|独立匿名数据库；不代表真实库已迁移。|
|V01|通过|test_confirmed_manuscript(20)、node_revision_restore(6)、text_search(16)、ledger_sync(28)核对首存改稿、清空/恢复、唯一证据撤回与独立支持。|后端全量。|
|V02|通过|ledger_state(22)与 confirmed_manuscript 涵盖未确认正文、错源、偏移、假设、否定/传闻和真实事实正例。|确定性规则有限，不代替真实文本判断。|
|V03|通过|confirmed_manuscript A→B→A、祖先依赖/摘要旧结果；save_sync(13)、sync_hardening(8)，任务认领与并发。|原 supersede 探针200/后台成功。|
|V04|通过|原 duplicate/mixed 反例、save_sync/cross_ledger(3)、confirmed_manuscript 回滚门禁；新独立两普通节点同key各自重放，仅2条业务结果，错误未落实补丁重复409无半写。|初始错误正例夹具保留，明确负向及合法正向各重测通过；不是删除产品原测试。|
|V05|通过|ledger_sync、text_import_ledger(6)、summary_refresh(8)、summaries(10)、Agent/归档回归：no_changes/失败/部分区分。|旧书打开和续写不自动首建摘要。|
|V06|通过|confirmed_manuscript 的三策略 v06 和 matrix_entry 任务边界；重起草不带目标旧正文的状态，润色可带本稿。|全量与Fake实发。|
|P01|通过|scope_http 三策略 old/new address：排除最新值不恢复旧值。|按完整时间线算状态后过滤输出。|
|P02|通过|context_assembly(19)、continuation_dispatch(3)、remediation_selection 与严格近远来源实发；排除与固定、设置类别、正文/证据独立。|旧历史候选邻章分类断言冲突单列I05，不伪造来源。|
|P03|通过|remediation_visibility(57)、新增 required_reveal_veto(48)；独立2种常见禁令×3策略先正后反，R1 6红→R2 6绿。|明确标注真相及常见作者禁令，非未标注隐喻。|
|P04|通过|visibility 的明确绑定、共享人物/同名ID、不同关系授权、部分知情；新原始授权正例保留，禁令优先。|正反真实Fake。|
|P05|通过|visibility budget_slice、字段/文风裁剪、Agent、SSE，scope_http长稿反馈；R2两自然禁令保护完整已结构化秘密。|无结构暗示/比喻不保证被识别；真实模型行为未验。|
|P06|通过|matrix_entry P06、review_overlay(21)、ledger patch 10及旧独立补丁探针；合法撤销/新增有效状态与临时覆盖一致，确认一次。|旧4项原红转绿。|
|R01|通过|公开L01–09各4线索同稿；独立R2新测试逐源校核原文区间、源正文SHA及确认稿代，L06长章尾、L07重写留存。|Fake非文学评测。|
|R02|通过|W01–04都找回第7章远处线索及近章末，不将无关散步摘要塞入；另3个换题/远处位置、无摘要变体。|material-messages.log 与独立公开13组。|
|R03|部分|原语料禁止复跑；实现者匿名8组合，以及独立另造三个锚点（不同章号及物件）×摘要/台账/核心8组合皆实发、核对源范围/哈希，仍保留未来不确定。|无法为原《重拼帆船》第8/10/14章来源或原故事语义背书。|
|R04|通过|continuation_selection(26)、route_selection(2)、remediation_selection(28)：弱指代时关键限制、远距开锁结果、动作未完时显式缺口而不擅猜。|同类合成及正式路由；一般语义边界仍需人工。|
|R05|通过|允许的非向阳《雾港钟楼》普通合成公开夹具与测试；计划与历史分开、改稿后实际消息不回流旧证据。|只使用明确允许夹具。|
|R06|通过|test_r06_real_http_verified_summary_and_changed_body及summary/selection；紧额度可由有效摘要独立提供原因、改稿使摘要失效。|保留摘要不是自动首建。|
|C01|通过|windows(3)、context_assembly、remediation_selection/cross_review(34)，共享可选预算/完整窗口、0和固定项，原文引用范围去重。|真实输入长度；中文token估算，不是供应商token。|
|C02|通过|长超过8100字符的末句与修改指令真实传给重写，scope_http及quality_gate。|Fake仅证明输入覆盖。|
|C03|通过|windows 的 truncation_retry、cross_review重试中的引用、content_stream(9)流式取消/截断；重算预算而不拼接已输出。|仅Fake。|
|C04|通过|L/W独立SHA/稿代+区间、上下文来源去重、Agent最新清单、严格浏览器实际Fake与SSE清单逐一对应。|无重复伪造近远引用。|
|C05|通过|缺原文时0模型调用、错误章号/排除/硬预算，required_span_terminal(7)与multiple_scope(37)，R1独立多引文三红→R2三绿，改正文后旧引文失效。|规则受自然语言表达边界；无法满足时明确422。|
|I01|通过|matrix_entry 普通/SSE/Agent/反馈重写/润色/局部/分镜的任务差异，review_overlay及实际Fake。|不是所有任务强行共用相同内容。|
|I02|通过|原legacy/shadow完全相等实际请求、调用和业务写；候选真正进入Fake；TypeError选择器回退，同时SourceIntegrityError及共同约束失败不可吞。|默认legacy、无真实模型、无真实DB回退。|
|I03|通过|exact_review_cache(2)、review_overlay、consistency/semantic/direction审稿；原独立两补丁审稿读取新状态，失败/取消不缓存。|缓存只读隔离服务。|
|I04|通过|六档同机旧/改后legacy/candidate各7轮；SQL 21/111/311→17/16；8章预览76,520→50,384字符/16调用；真实作者流程两策42/42、43成功调用，81,566→79,136。|稀疏长书候选仍慢；密集快；未评文学和费用。|
|I05|部分|安全后端1402过1环境跳过14筛出、搜索2/2、前端37/37、TS/build/lint/OpenAPI/TS契约一致。完整浏览器34/35：730 PASS/3 FAIL仅原candidate同一旧分类断言；原legacy另21/21，新严格Fake对照3/3，作者42/42×2。尾白R2红证保留，R3仅四个docstring空格，Git检查正式49路径0退出，针对最末实际SHA独立224/224过。|禁止语料/旧历史契约冲突，不能报历史所有原测试全绿；6换行提示和11预存lint警告。|

## 可复核指令与证据
全部命令由本人在三个互斥普通临时目录执行，源码/测试均从实际对应树的正向白名单逐项SHA提取。禁止打开留出答案、无法确认无重合的向阳3夹具或真实数据；Python使用本机已安装的只读venv解释器，运行cwd与导入app均限定当次独立副本；测试项目使用匿名SQLite、Fake，前端仅物理复制普通依赖包，无junction。不得在真实原项目执行pytest或E2E。
- 旧冻结版实际B01/B02及六档旧基线：`C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357` 中 `B01-log.txt`、`B01-r2-log.txt`、`B02-log.txt`、`original-freeze-perf.json`。R1真实反例见`independent-probes-final.log`、`independent-additional.log`、`badplan-negative.log`。
- R2完整：`C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2` 中 `actual-source-sha256.json`、`cumulative-delivery-sha-verified.json`；`copy_verified_whitelist.py`、`run-r2-backend.ps1`、`run-r2-frontend.ps1`、`run-r2-performance-browser.ps1` 保存原命令，勿改输出路径覆盖日志。文件中包含确切pytest筛选表达式、专属测试路径、实际依赖命令、真实Fake/SSE脚本；日志 `backend-collect.log`、`backend-full.log`、`independent-probes-r2.log`、`material-messages.log`、`search-perf.log`、`browser-all-r2.log`、`browser-legacy-r2.log`、`legacy-author-journey-r2.log`、`candidate-author-journey-r2.log`、`legacy-calls-r2.jsonl`、`candidate-calls-r2.jsonl` 和两策略性能JSON。
- R3末版唯一格式验证：本目录 `verify_docstring_only.py`、`final-whitelist-sha256.json`、`cumulative-delivery-sha256.json`、`git-diff-check-final.log`、`targeted-final-regression.log`；前次真实红报告 `C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\git-diff-check-red.log`。
- R3局部实际复跑的14文件：test_ledger_sync.py、test_ledger_sync_hardening.py、test_remediation_save_sync.py、test_remediation_cross_ledger.py、test_confirmed_manuscript.py、test_remediation_review_overlay.py、test_migrations.py、test_required_multiple_scope.py、test_required_reveal_veto.py、test_independent_additional.py、test_independent_fresh.py、test_independent_bad_plan_negative.py、acceptance_data.py、independent_overlay.py。pytest -B -X utf8 -m pytest -q --tb=short -p no:cacheprovider（由指定Python解释器以-B -X utf8参数执行，pytest本身不接收-B或-X）且排除仅新独立未落实原文的错误正例，JSON匿名数据库专用路径，实际退出0。

