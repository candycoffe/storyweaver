# Offline retained reproducibility entry. Invoke only when implementation is frozen and other CPU-heavy jobs stopped.
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$OutputEncoding=[Console]::OutputEncoding
$root='D:\故事编织机\.git\dot-takeover\completeness-20261229'
$b="$root\before\backend";$w="$root\work\backend";$ev="$root\evidence"
$p='D:\故事编织机\backend\.venv\Scripts\python.exe'
$dst="$ev\metrics-final";if(Test-Path -LiteralPath $dst){throw 'Use a new run directory; never overwrite original evidence'}
New-Item -ItemType Directory -Path $dst|Out-Null
$env:PYTHONDONTWRITEBYTECODE='1';$env:PYTHONHASHSEED='0';$env:SW_TEST_NETWORK_GUARD='1'
$env:STORYWEAVER_LLM_PROVIDER='fake';$env:STORYWEAVER_LLM_MODEL='fake-metrics';$env:STORYWEAVER_CONTENT_MODEL_WINDOWS='{"fake-metrics":65536}'
$env:STORYWEAVER_DEEPSEEK_API_KEY='';$env:STORYWEAVER_MINIMAX_API_KEY=''
$env:STORYWEAVER_CONTINUATION_STRATEGY='candidate'
$env:UV_OFFLINE='1';$env:UV_NO_SYNC='1';$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv';$env:UV_CACHE_DIR="$root\uv-cache-ui"
$env:SW_E2E_PLAYWRIGHT="$root\work\e2e\node_modules\playwright-core";$env:SW_METRIC_SCRIPTS="$w\scripts";$env:SW_NET_GUARD_SCRIPT="$root\guard\sitecustomize.py"
$env:SW_METRIC_SNAPDIR="C:\Users\22284\AppData\Local\Temp\weaver-preview-completeness-final-"+[Guid]::NewGuid().ToString('N')
$snap=$env:SW_METRIC_SNAPDIR
$statuses=[System.Collections.Generic.List[object]]::new()
function Log-Step([string]$name,[string]$cwd,[string]$exe,[string[]]$argv,[string]$source) {
    Push-Location -LiteralPath $cwd
    try{
        if($exe -eq $p){ $env:PYTHONPATH="$root\guard;$source" }else{$env:PYTHONPATH="$ev\journey-capture"}
        Write-Host "BEGIN $name @ $(Get-Date -Format o)"
        $started=Get-Date
        & $exe @argv 2>&1|Tee-Object -FilePath "$dst\$name.log"
        $code=$LASTEXITCODE
        $row=[pscustomobject]@{test=$name;cwd=$cwd;exe=$exe;args=$argv;source=$source;code=$code;start=$started.ToString('o');end=(Get-Date -Format o)}
        $statuses.Add($row);[IO.File]::WriteAllText("$dst\statuses.json",($statuses|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
        Write-Host "END $name exit=$code"
        return $code
    }finally {Pop-Location}
}
function Run-Py([string]$name,[string]$source,[string]$script,[string[]]$args){
    (Log-Step $name $source $p (@('-B','-X','utf8',"$w\scripts\$script")+ $args) $source) | Out-Null
}
# Existing browser course: same exact eight chapters, frozen replies. No historical code touched.
$env:SW_METRIC_BACKEND="$ev\journey-before-runtime\backend";$env:SW_METRIC_REPLAY="$ev\C-journey-before-01\events.jsonl";$env:SW_METRIC_EVID="$dst\journey-before";$env:STORYWEAVER_CONTINUATION_CHECKS='false'
Log-Step 'journey-before' "$ev\journey-before-runtime" 'node' @('e2e/specs/author-journey.cjs') $env:SW_METRIC_BACKEND | Out-Null
$env:SW_METRIC_REPLAY="$dst\journey-before\events.jsonl";Remove-Item Env:SW_METRIC_SNAPDIR -ErrorAction SilentlyContinue
foreach($mode in @('off','on')){
    $env:SW_METRIC_BACKEND=$w; $env:SW_METRIC_EVID="$dst\journey-$mode";$env:STORYWEAVER_CONTINUATION_CHECKS=if($mode -eq 'on'){'true'}else{'false'}
    Log-Step "journey-$mode" "$root\work" 'node' @('e2e/specs/author-journey.cjs') $w | Out-Null
}
Remove-Item Env:SW_METRIC_REPLAY,Env:SW_METRIC_EVID,Env:SW_METRIC_BACKEND -ErrorAction SilentlyContinue
# Preview only: actual per-chapter state and original request body, separately restored from the eight before previews.
foreach($mode in @('before','off','on')){
    $source=if($mode -eq 'before'){$b}else{$w};$enable=if($mode -eq 'on'){'true'}else{'false'}
    Run-Py "preview-$mode" $source 'eval_completeness_preview.py' @('--source',$source,'--history',"$dst\journey-before\events.jsonl",'--snapshots',$snap,'--output',"$dst\preview-$mode",'--checks',$enable)
    Run-Py "C03-$mode" $source 'eval_completeness_baseline.py' @('--source',$source,'--fixtures',"$ev\C03-conditions",'--output',"$dst\C03-$mode",'--checks',$enable,'--replay','1')
}
foreach($mode in @('before','off','on')){
    $source=if($mode -eq 'before'){$b}else{$w};$enable=if($mode -eq 'on'){'true'}else{'false'}
    foreach($group in @('completeness-public','completeness-public-supplement','completeness-timeline')){
        Run-Py "B-$mode-$group" $source 'eval_completeness_baseline.py' @('--source',$source,'--fixtures',"$ev\$group",'--output',"$dst\B-$mode-$group",'--checks',$enable,'--replay','2')
    }
}
foreach($mode in @('before','off')){
    Run-Py "aggregate-$mode-to-on" $w 'eval_completeness_aggregate.py' @('--journey',"$dst\journey-$mode","$dst\journey-on",'--preview',"$dst\preview-$mode","$dst\preview-on",'--cases',"$dst\C03-$mode","$dst\C03-on",'--out',"$dst\aggregate-$mode-to-on.json")
}
# Explicitly separate cold processes; no concurrent CPU test.
Run-Py 'perf-cold-off' $w 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-cold-off",'--sizes','300:200','--densities','many','--cold-mode','off')
Run-Py 'perf-cold-on' $w 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-cold-on",'--sizes','300:200','--densities','many','--cold-mode','on')
Run-Py 'perf-paired' $w 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-paired",'--pairs','20')
Run-Py 'perf-refits' $w 'eval_completeness_refits.py' @('--source',$w,'--output',"$dst\perf-refits.json")
$statuses|Select-Object test,code|Format-Table
if($statuses.Where({$_.code -ne 0}).Count){exit 1}
