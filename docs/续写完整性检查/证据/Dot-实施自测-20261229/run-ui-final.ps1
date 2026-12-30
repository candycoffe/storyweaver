param(
 [Parameter(Mandatory=$true)][ValidateSet('off','on','legacy')][string]$Phase,
 [string]$Tag='v1'
)
$ErrorActionPreference='Stop'
$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$r=(Split-Path -Parent $PSScriptRoot)
if((Split-Path -Leaf $r) -ne 'completeness-20261229' -or (Split-Path -Leaf $PSScriptRoot) -ne 'evidence') {throw 'unsafe root'}
if($Tag -notmatch '^[A-Za-z0-9_-]+$'){throw 'unsafe tag'}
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
$env:STORYWEAVER_CONTINUATION_STRATEGY=if($Phase -eq 'legacy'){'legacy'}else{'candidate'}
$env:STORYWEAVER_CONTINUATION_CHECKS=if($Phase -eq 'on'){'true'}else{'false'}
$env:SW_CONTINUATION_UI_CASE=$env:STORYWEAVER_CONTINUATION_STRATEGY
Set-Location $w
$log=Join-Path $PSScriptRoot ("ui-final-{0}-{1}.log" -f $Phase,$Tag)
if(Test-Path -LiteralPath $log){throw ('refusing to erase '+$log)}
("BROWSER PHASE="+$Phase+" TAG="+$Tag+" DEFAULT STRATEGY="+$env:STORYWEAVER_CONTINUATION_STRATEGY+" CHECKS="+$env:STORYWEAVER_CONTINUATION_CHECKS+" START="+(Get-Date -Format o)) | Set-Content -Encoding utf8 -LiteralPath $log
# New completeness-* tests intentionally opt into candidate checks in their own harness env.
# Off includes the full original 35 without altering any scripts. On covers related old/new.
$filters=if($Phase -eq 'off'){@('')}elseif($Phase -eq 'legacy'){@('continuation-materials')}else{@('continuation-','content-policy-preview','context-policy','chapter-impact','quick-writing','interrupted-writing','draft-recovery','draft-account-isolation','one-shot-reference','author-journey','agent-handoff','local-edit','completeness-')}
$status=0
foreach($filter in $filters){
 ("COMMAND: node e2e/run-all.cjs "+$filter) | Add-Content -Encoding utf8 -LiteralPath $log
 & node e2e/run-all.cjs $filter *>> $log
 $code=$LASTEXITCODE
 ("COMMAND EXIT="+$code+" END="+(Get-Date -Format o)) | Add-Content -Encoding utf8 -LiteralPath $log
 if($code -ne 0){$status=1}
}
("PHASE EXIT="+$status) | Add-Content -Encoding utf8 -LiteralPath $log
Get-Content -Encoding utf8 -LiteralPath $log -Tail 20
exit $status
