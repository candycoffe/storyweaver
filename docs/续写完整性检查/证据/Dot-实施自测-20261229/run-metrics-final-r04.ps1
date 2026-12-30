# Re-run after the four legal 170-character causal omissions are fixed AND all implementation/tests are frozen.
# Previously completed original/off runs form immutable comparators.
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$OutputEncoding=[Console]::OutputEncoding
$root='D:\故事编织机\.git\dot-takeover\completeness-20261229'
$b="$root\before\backend";$w="$root\work\backend";$ev="$root\evidence";$p='D:\故事编织机\backend\.venv\Scripts\python.exe'
$dst="$ev\metrics-final-r04";if(Test-Path -LiteralPath $dst){throw 'Use a new run directory; no overwrite'}
New-Item -ItemType Directory -Path $dst|Out-Null
$old="$ev\metrics-final";$pair="$ev\metrics-final-r02";$prev="$ev\metrics-final-r03-preview"
$snap='C:\Users\22284\AppData\Local\Temp\weaver-preview-completeness-final-4f1a8b33806e45e6a154835c5e7459f1'
$records=Get-Content -LiteralPath "$pair\before-snapshot-hashes.json" -Encoding UTF8 -Raw|ConvertFrom-Json;if($records.Count-ne 8){throw 'missing frozen snapshots'}
foreach($r in $records){$path=Join-Path $snap $r.name;if((Split-Path -Parent (Resolve-Path -LiteralPath $path).Path)-ne $snap){throw 'snapshot outside target'};if((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash-ne $r.sha){throw 'snapshot changed'}}
$env:PYTHONDONTWRITEBYTECODE='1';$env:PYTHONHASHSEED='0';$env:SW_TEST_NETWORK_GUARD='1'
$env:STORYWEAVER_LLM_PROVIDER='fake';$env:STORYWEAVER_LLM_MODEL='fake-metrics';$env:STORYWEAVER_CONTENT_MODEL_WINDOWS='{"fake-metrics":65536}'
$env:STORYWEAVER_DEEPSEEK_API_KEY='';$env:STORYWEAVER_MINIMAX_API_KEY='';$env:STORYWEAVER_CONTINUATION_STRATEGY='candidate';$env:STORYWEAVER_CONTINUATION_CHECKS='true'
$env:UV_OFFLINE='1';$env:UV_NO_SYNC='1';$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv';$env:UV_CACHE_DIR="$root\uv-cache-ui"
$env:SW_E2E_PLAYWRIGHT="$root\work\e2e\node_modules\playwright-core";$env:SW_METRIC_SCRIPTS="$w\scripts";$env:SW_NET_GUARD_SCRIPT="$root\guard\sitecustomize.py"
$statuses=[System.Collections.Generic.List[object]]::new()
function Run-Step([string]$name,[string]$cwd,[string]$exe,[string[]]$arguments) {
    Push-Location -LiteralPath $cwd
    try{
        $env:PYTHONPATH=if($exe -eq $p){"$root\guard;$w"}else{"$ev\journey-capture"}
        Write-Host "BEGIN $name @ $(Get-Date -Format o)";$started=Get-Date
        & $exe @arguments 2>&1|Tee-Object -FilePath "$dst\$name.log"
        $code=$LASTEXITCODE
        $statuses.Add([pscustomobject]@{test=$name;cwd=$cwd;exe=$exe;args=$arguments;code=$code;start=$started.ToString('o');end=(Get-Date -Format o)})
        [IO.File]::WriteAllText("$dst\statuses.json",($statuses|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
        Write-Host "END $name exit=$code"
    }finally{Pop-Location}
}
function Run-Py([string]$name,[string]$script,[string[]]$arguments) {
    Run-Step $name $w $p (@('-B','-X','utf8',"$w\scripts\$script")+$arguments) | Out-Null
}
foreach($mode in 'off','on'){
    $enabled=if($mode -eq 'on'){'true'}else{'false'}
    $env:STORYWEAVER_CONTINUATION_CHECKS=$enabled
    $env:SW_METRIC_BACKEND=$w;$env:SW_METRIC_EVID="$dst\journey-$mode";$env:SW_METRIC_REPLAY="$old\journey-before\events.jsonl"
    Run-Step "journey-$mode" "$root\work" 'node' @('e2e/specs/author-journey.cjs') |Out-Null
    Remove-Item Env:SW_METRIC_REPLAY,Env:SW_METRIC_EVID,Env:SW_METRIC_BACKEND -ErrorAction SilentlyContinue
    Run-Py "preview-$mode" 'eval_completeness_preview.py' @('--source',$w,'--history',"$old\journey-before\events.jsonl",'--snapshots',$snap,'--output',"$dst\preview-$mode",'--checks',$enabled)
    Run-Py "C03-$mode" 'eval_completeness_baseline.py' @('--source',$w,'--fixtures',"$ev\C03-conditions",'--output',"$dst\C03-$mode",'--checks',$enabled,'--replay','1')
    foreach($g in @('completeness-public','completeness-public-supplement','completeness-timeline')){
        Run-Py "B-$mode-$g" 'eval_completeness_baseline.py' @('--source',$w,'--fixtures',"$ev\$g",'--output',"$dst\B-$mode-$g",'--checks',$enabled,'--replay','2')
    }
}
Run-Py 'B-assessment' 'eval_completeness_assess.py' @('--base',$ev,'--final',$dst,'--previous',$pair,'--serialized',"$pair\B-budget-exact-serialized.json",'--output',"$dst\B-assessment.json")
Run-Py 'aggregate-before-to-on' 'eval_completeness_aggregate.py' @('--journey',"$old\journey-before","$dst\journey-on",'--preview',"$prev\preview-before","$dst\preview-on",'--cases',"$pair\C03-before","$dst\C03-on",'--out',"$dst\aggregate-before-to-on.json")
Run-Py 'aggregate-off-to-on' 'eval_completeness_aggregate.py' @('--journey',"$dst\journey-off","$dst\journey-on",'--preview',"$dst\preview-off","$dst\preview-on",'--cases',"$dst\C03-off","$dst\C03-on",'--out',"$dst\aggregate-off-to-on.json")
Run-Py 'perf-cold-off' 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-cold-off",'--sizes','300:200','--densities','many','--cold-mode','off')
Run-Py 'perf-cold-on' 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-cold-on",'--sizes','300:200','--densities','many','--cold-mode','on')
Run-Py 'perf-paired' 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-paired",'--pairs','20')
Run-Py 'perf-refits' 'eval_completeness_refits.py' @('--source',$w,'--output',"$dst\perf-refits.json")
$statuses|Select-Object test,code|Format-Table
if(@($statuses|? code -ne 0).Count){exit 1}
