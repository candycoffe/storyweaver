param([Parameter(Mandatory=$true)][string]$Tag,[Parameter(Mandatory=$true)][string[]]$Tests,[string]$Checks='true')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$OutputEncoding=[Console]::OutputEncoding
$d=Split-Path -Parent $PSScriptRoot
if((Split-Path -Leaf $d) -ne 'completeness-20261229-independent-fix01'){throw 'wrong isolated root'}
$w=Join-Path $d 'work\backend';$e=Join-Path $d 'evidence';$p='D:\故事编织机\backend\.venv\Scripts\python.exe'
if((Test-Path (Join-Path $w '.env')) -or (Test-Path (Join-Path $e "backend-$Tag.log"))){throw 'unsafe or existing result'}
Get-ChildItem Env:|Where-Object {$_.Name.StartsWith('STORYWEAVER_', [StringComparison]::OrdinalIgnoreCase)}|ForEach-Object {Remove-Item -LiteralPath ('Env:'+$_.Name)}
$env:PYTHONDONTWRITEBYTECODE='1';$env:PYTHONUTF8='1';$env:PYTHONHASHSEED='0';$env:SW_TEST_NETWORK_GUARD='1';$env:STORYWEAVER_LLM_PROVIDER='fake';$env:STORYWEAVER_LLM_MODEL='fake-test'
$env:STORYWEAVER_CONTINUATION_STRATEGY='candidate';$env:STORYWEAVER_CONTINUATION_CHECKS=$Checks
$env:STORYWEAVER_DEEPSEEK_API_KEY='';$env:STORYWEAVER_MINIMAX_API_KEY='';$env:STORYWEAVER_DATABASE_URL='sqlite:///'+(Join-Path $e "blank-$Tag.db").Replace('\','/')
$env:STORYWEAVER_UPLOAD_DIR=Join-Path $e "uploads-$Tag";$env:PYTHONPATH=(Join-Path $d 'guard')+';'+$w
$env:UV_OFFLINE='true';$env:UV_NO_SYNC='true';$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv'
Set-Location -LiteralPath $w
$arguments=@('-B','-X','utf8','-m','pytest','-q','-s','--tb=short','-p','no:cacheprovider','--basetemp',(Join-Path $e "pytest-$Tag"))+$Tests
$entry=[ordered]@{tag=$Tag;start=(Get-Date -Format o);python=$p;cwd=$w;args=$arguments;provider='fake';network='loopback only';database='isolated SQLite';checks=$Checks}
$meta=Join-Path $e "backend-$Tag-command.json";$entry|ConvertTo-Json -Depth 7|Set-Content -LiteralPath $meta -Encoding utf8
& $p @arguments *> (Join-Path $e "backend-$Tag.log")
$code=$LASTEXITCODE;$entry.exit=$code;$entry.end=(Get-Date -Format o)
$entry|ConvertTo-Json -Depth 7|Set-Content -LiteralPath $meta -Encoding utf8
Get-Content -LiteralPath (Join-Path $e "backend-$Tag.log") -Encoding UTF8 -Tail 32
exit $code
