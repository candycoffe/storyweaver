param(
 [Parameter(Mandatory=$true)][ValidateSet('baseline-candidate','baseline-legacy','current-legacy','current-candidate')][string]$Case,
 [string]$Tag='freeze01'
)
$ErrorActionPreference='Stop'
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$r=(Split-Path -Parent $PSScriptRoot)
if((Split-Path -Leaf $r) -ne 'completeness-20261229' -or $Tag -notmatch '^[A-Za-z0-9_-]+$'){throw 'unsafe root/tag'}
$w=if($Case.StartsWith('baseline')){Join-Path $r 'ui-before-runtime'}else{Join-Path $r 'work'}
$env:SW_LABEL_RUNTIME=$w
$env:UV_OFFLINE='true'
$env:UV_NO_SYNC='true'
$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv'
$env:UV_CACHE_DIR=Join-Path $r 'uv-cache-ui'
$env:PYTHONPATH=(Join-Path $r 'guard')+';'+(Join-Path $w 'backend')
$env:SW_TEST_NETWORK_GUARD='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:SW_E2E_BROWSER='msedge'
$env:NO_COLOR='1'
$env:STORYWEAVER_LLM_PROVIDER='fake'
$env:STORYWEAVER_DATABASE_URL='sqlite:///:memory:'
$env:STORYWEAVER_DEEPSEEK_API_KEY=''
$env:STORYWEAVER_MINIMAX_API_KEY=''
$env:STORYWEAVER_CONTINUATION_STRATEGY=if($Case.EndsWith('legacy')){'legacy'}else{'candidate'}
$env:STORYWEAVER_CONTINUATION_CHECKS='false'
$env:SW_CONTINUATION_UI_CASE=$env:STORYWEAVER_CONTINUATION_STRATEGY
Set-Location $w
$log=Join-Path $PSScriptRoot ("ui-label-{0}-{1}.log" -f $Case,$Tag)
if(Test-Path -LiteralPath $log){throw ('refusing to erase '+$log)}
("CASE="+$Case+" STRATEGY="+$env:STORYWEAVER_CONTINUATION_STRATEGY+" CHECKS=false START="+(Get-Date -Format o)) | Set-Content -Encoding utf8 -LiteralPath $log
if($Case.StartsWith('baseline') -and -not (Test-Path 'frontend/dist/index.html')){
 'BASELINE BUILD: tsc -b; vite build'|Add-Content -LiteralPath $log -Encoding utf8
 Push-Location frontend
 & node node_modules/typescript/bin/tsc -b *>> $log
 $build1=$LASTEXITCODE
 if($build1 -ne 0){throw "baseline type check failed $build1"}
 & node node_modules/vite/bin/vite.js build *>> $log
 $build2=$LASTEXITCODE
 Pop-Location
 ("BASELINE BUILD EXITS="+$build1+","+$build2)|Add-Content -LiteralPath $log -Encoding utf8
 if($build2 -ne 0){throw "baseline build failed $build2"}
}
("ORIGINAL SCRIPT: node e2e/run-all.cjs content-policy-preview SHA="+(Get-FileHash -Algorithm SHA256 -LiteralPath 'e2e/specs/content-policy-preview.cjs').Hash) | Add-Content -LiteralPath $log -Encoding utf8
& node e2e/run-all.cjs content-policy-preview *>> $log
$original=$LASTEXITCODE
("ORIGINAL EXIT="+$original)|Add-Content -LiteralPath $log -Encoding utf8
("EXACT-FIXTURE LABEL WITNESS: node "+(Join-Path $PSScriptRoot 'ui-label-witness.cjs'))|Add-Content -LiteralPath $log -Encoding utf8
& node (Join-Path $PSScriptRoot 'ui-label-witness.cjs') *>> $log
$witness=$LASTEXITCODE
("WITNESS EXIT="+$witness+" END="+(Get-Date -Format o))|Add-Content -LiteralPath $log -Encoding utf8
Get-Content -LiteralPath $log -Encoding utf8 -Tail 20
if($witness -ne 0 -or $original -ne $(if($Case.EndsWith('legacy')){0}else{1})){exit 2}
exit 0
