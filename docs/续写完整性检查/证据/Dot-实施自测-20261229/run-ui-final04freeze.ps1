$ErrorActionPreference='Stop'
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$r=(Split-Path -Parent $PSScriptRoot)
if((Split-Path -Leaf $r) -ne 'completeness-20261229' -or (Split-Path -Leaf $PSScriptRoot) -ne 'evidence') {throw 'unsafe root'}
$w=Join-Path $r 'work'
$env:UV_OFFLINE='true'
$env:UV_NO_SYNC='true'
$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv'
$env:UV_CACHE_DIR=Join-Path $r 'uv-cache-ui'
$env:PYTHONPATH=(Join-Path $r 'guard')+';'+(Join-Path $r 'work\backend')
$env:SW_TEST_NETWORK_GUARD='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:SW_E2E_BROWSER='msedge'
$env:NO_COLOR='1'
$env:STORYWEAVER_LLM_PROVIDER='fake'
$env:STORYWEAVER_DATABASE_URL='sqlite:///:memory:'
$env:STORYWEAVER_DEEPSEEK_API_KEY=''
$env:STORYWEAVER_MINIMAX_API_KEY=''
$env:SW_UI_WORKDIR=$w
$env:SW_UI_LOOPBACK_GUARD=Join-Path $r 'guard\sitecustomize.py'
$env:NODE_OPTIONS='--require='+ (Join-Path $PSScriptRoot 'ui-test-runner\chain-source.cjs')
$env:STORYWEAVER_CONTINUATION_STRATEGY='candidate'
$env:STORYWEAVER_CONTINUATION_CHECKS='true'
$env:SW_CONTINUATION_UI_CASE='candidate'
Set-Location $w
$log=Join-Path $PSScriptRoot 'ui-targeted-on-final04freeze.log'
if(Test-Path -LiteralPath $log){throw ('refusing to erase '+$log)}
("BROWSER PHASE=on TAG=final04freeze DEFAULT STRATEGY=candidate CHECKS=true START="+(Get-Date -Format o))|Set-Content -LiteralPath $log -Encoding utf8
$frozen=(Get-Content -LiteralPath (Join-Path $PSScriptRoot 'backend-source-freeze-final04freeze.json') -Encoding utf8 -Raw|ConvertFrom-Json).targets
if($frozen.Count -ne 61){throw ('unexpected freeze target count '+$frozen.Count)}
function Check-Freeze([string]$Stage){
 $bad=@()
 foreach($item in $frozen){
   $p=$item.path
   if([IO.Path]::IsPathRooted($p) -or ($p -split '[/\\]') -contains '..'){throw ('unsafe freeze target '+$p)}
   $dest=Join-Path $w $p
   if(-not (Test-Path -LiteralPath $dest -PathType Leaf) -or ((Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -ne $item.after)){$bad+=$p}
 }
 ("FREEZE "+$Stage+" SHA verified="+($frozen.Count-$bad.Count)+"/"+$frozen.Count) | Add-Content -Encoding utf8 -LiteralPath $log
 if($bad.Count){("MISMATCH="+($bad -join ', '))|Add-Content -LiteralPath $log -Encoding utf8;throw 'source freeze drift'}
}
Check-Freeze 'before'
# Four new browser specs and only old affected context/source/chapter-impact groups.
$status=0
foreach($filter in @('completeness-','continuation-','chapter-impact')){
 ("COMMAND: node e2e/run-all.cjs "+$filter)|Add-Content -Encoding utf8 -LiteralPath $log
 & node e2e/run-all.cjs $filter *>> $log
 $code=$LASTEXITCODE
 ("COMMAND EXIT="+$code+" END="+(Get-Date -Format o)) | Add-Content -Encoding utf8 -LiteralPath $log
 if($code -ne 0){$status=1}
}
Check-Freeze 'after'
("PHASE EXIT="+$status)|Add-Content -Encoding utf8 -LiteralPath $log
Get-Content -Encoding utf8 -LiteralPath $log -Tail 25
exit $status
