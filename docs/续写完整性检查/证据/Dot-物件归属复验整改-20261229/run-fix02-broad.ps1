param(
  [Parameter(Mandatory)][ValidateSet('off','on','new','perf','legacy','shadow')][string]$Phase,
  [Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9_-]+$')][string]$Tag
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$OutputEncoding=[Console]::OutputEncoding
$d='D:\故事编织机\.git\dot-takeover\completeness-20261229-independent-fix02'
$w=Join-Path $d 'work'
$e=Join-Path $d 'evidence'
$p='D:\故事编织机\backend\.venv\Scripts\python.exe'
$backend=Join-Path $w 'backend'
if ((Test-Path -LiteralPath (Join-Path $backend '.env')) -or !(Test-Path -LiteralPath (Join-Path $d 'guard\sitecustomize.py'))){throw 'Refuse a non-isolated run.'}
$log=Join-Path $e "backend-$Phase-$Tag.log"
$pytest=Join-Path $e "pytest-$Phase-$Tag"
if ((Test-Path -LiteralPath $log) -or (Test-Path -LiteralPath $pytest)){throw 'Use a fresh tag; do not overwrite evidence.'}
Get-ChildItem Env: | Where-Object {$_.Name.StartsWith('STORYWEAVER_', [StringComparison]::OrdinalIgnoreCase)} | ForEach-Object {Remove-Item -LiteralPath ("Env:"+$_.Name)}
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONHASHSEED='0'
$env:STORYWEAVER_LLM_PROVIDER='fake'
$env:STORYWEAVER_LLM_MODEL='fake-test'
$env:STORYWEAVER_DEEPSEEK_API_KEY=''
$env:STORYWEAVER_MINIMAX_API_KEY=''
$env:STORYWEAVER_METRICS_TOKEN=''
$env:STORYWEAVER_DATABASE_URL='sqlite:///'+(Join-Path $e "blank-$Phase-$Tag.db").Replace('\','/')
$env:STORYWEAVER_UPLOAD_DIR=Join-Path $e "uploads-$Phase-$Tag"
$env:STORYWEAVER_CONTINUATION_STRATEGY=if($Phase -in 'legacy','shadow'){$Phase}else{'candidate'}
$env:STORYWEAVER_CONTINUATION_CHECKS=if($Phase -in 'on','new','legacy','shadow'){'true'}else{'false'}
$env:SW_TEST_NETWORK_GUARD='1'
$env:UV_NO_SYNC='true'
$env:UV_OFFLINE='true'
$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv'
$env:UV_CACHE_DIR=Join-Path $d 'uv-cache'
$env:PYTHONPATH=(Join-Path $d 'guard')+';'+$backend
$env:SW_E2E_BROWSER='msedge'
$exclude='not (test_r03_holdout or xiangyang or test_each_case_set_declares_its_own_story or test_binding_validation_rejects_wrong_story or test_binding_validation_rejects_forged_story_field or test_search_cases_reference_nodes_in_their_own_fixture or test_historical_search_cases_have_revisions or test_lexical_baseline_keeps_its_conclusions)'
Set-Location -LiteralPath $backend
$base=@('-B','-m','pytest','-q','--basetemp',$pytest)
switch($Phase){
'off' {$args2=$base+@('-m','not perf','-k',$exclude,'--ignore=tests/test_continuation_r03_factorial.py')}
'on' {
  $paths=@(Get-ChildItem -LiteralPath 'tests' -File -Filter 'test_*.py' | Where-Object {$_.Name -match '^test_(r2_independent_cross|snapshot_refit_send_boundary|concurrent_snapshot_boundaries|independent_(completeness_edges|named_identity|ledger_snapshot)|completeness|continuation|remediation|round2|required|exact_review|content|semantic|agent_(context_snapshot|contract|handoff|proposals|runtime|snapshot)|context|quality_gate|consistency_audit|direction|ledger|v04_atomic|node_(read_hash|revision_restore|save_version)|local_edit|local_diagnose|long_polish|text_import|ai_cancel|candidate_window|chapter_impact|confirmed_manuscript|generation|length_target|model_policy|snapshot_retention|migrations|observability|tree_api|summary|author_preferences|author_snippets)' -and $_.Name-ne'test_continuation_r03_factorial.py'} | ForEach-Object {'tests/'+$_.Name})
  $args2=$base+@('-m','not perf','-k',$exclude)+$paths
}
'new' {$args2=$base+@(Get-ChildItem -LiteralPath 'tests' -File -Filter 'test_completeness*.py' | ForEach-Object {'tests/'+$_.Name})+@('tests/test_independent_completeness_edges.py','tests/test_independent_named_identity.py','tests/test_independent_ledger_snapshot.py','tests/test_concurrent_snapshot_boundaries.py','tests/test_snapshot_refit_send_boundary.py','tests/test_r2_independent_cross_identity_object.py','tests/test_r2_independent_cross_owner_return.py')}
'perf' {$args2=$base+@('-m','perf','tests/test_search_perf.py')}
default {
  $args2=$base+@('-m','not perf','-k',$exclude,'tests/test_continuation_dispatch.py','tests/test_continuation_scope_http.py','tests/test_required_multiple_scope.py','tests/test_required_reveal_veto.py','tests/test_required_span_terminal.py','tests/test_remediation_save_sync.py','tests/test_round2_save.py','tests/test_round2_visibility.py','tests/test_round2_materials.py')
}
}
$args2+=@('--junitxml',(Join-Path $e "backend-$Phase-$Tag.xml"))
$meta=Join-Path $e "backend-$Phase-$Tag-command.json"
$start=Get-Date
$entry=[ordered]@{phase=$Phase;tag=$Tag;start=$start.ToString('o');python=$p;cwd=$backend;arguments=$args2;strategy=$env:STORYWEAVER_CONTINUATION_STRATEGY;incremental=$env:STORYWEAVER_CONTINUATION_CHECKS;provider='fake';network='loopback only';database='isolated SQLite';exclude=$exclude}
[IO.File]::WriteAllText($meta,($entry|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
& $p @args2 *> $log
$exit=$LASTEXITCODE
$entry.exit_code=$exit
$entry.end=(Get-Date).ToString('o')
$entry.elapsed_seconds=((Get-Date)-$start).TotalSeconds
[IO.File]::WriteAllText($meta,($entry|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
Get-Content -LiteralPath $log -Tail 80
exit $exit
