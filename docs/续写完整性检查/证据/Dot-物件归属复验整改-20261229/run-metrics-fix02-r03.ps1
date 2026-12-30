# FIX02-r03 frozen final B/C replay. Run only after parent announces product code frozen and CPU clear.
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$OutputEncoding=[Console]::OutputEncoding
$oldroot='D:\故事编织机\.git\dot-takeover\completeness-20261229'
$fix='D:\故事编织机\.git\dot-takeover\completeness-20261229-independent-fix02'
$w="$fix\work\backend";$ev="$fix\evidence";$tools="$ev\metric-tooling";$old="$oldroot\evidence";$p='D:\故事编织机\backend\.venv\Scripts\python.exe'
$dst="$ev\metrics-final-fix02-r03";if(Test-Path -LiteralPath $dst){throw 'Use a new run directory, no overwrite'}
if(Test-Path -LiteralPath "$w\.env"){throw 'Unexpected real config'}
$src=(Resolve-Path -LiteralPath $w).Path
if(!$src.Equals("$fix\work\backend",[StringComparison]::OrdinalIgnoreCase)){throw 'Unexpected backend'}
# Verify all exact historical comparator files used below, including frozen fixture hashes/denominators.
$index=Get-Content -LiteralPath "$old\metrics-evidence-index.json" -Raw -Encoding UTF8|ConvertFrom-Json
$chosen=@($index.entries|? rel -match '^evidence/(completeness-public(?:-supplement)?/|completeness-timeline/|C03-conditions/|metrics-final/journey-before(?:/|\.log$)|metrics-final-r02/B-before-|metrics-final-r02/C03-before(?:/|\.log$)|metrics-final-r02/B-budget-exact-serialized\.json$|metrics-final-r02/before-snapshot-hashes\.json$|metrics-final-r03-preview/preview-before(?:/|\.log$))')
if($chosen.Count-lt 190){throw 'Missing comparator whitelist entries'}
foreach($entry in $chosen){
    $path=(Resolve-Path -LiteralPath (Join-Path $oldroot $entry.rel)).Path
    if(!$path.StartsWith($oldroot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Unexpected baseline path'}
    if((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()-ne $entry.sha256){throw ('Historical mismatch '+$entry.rel)}
}
$snap='C:\Users\22284\AppData\Local\Temp\weaver-preview-completeness-final-4f1a8b33806e45e6a154835c5e7459f1'
$records=Get-Content -LiteralPath "$old\metrics-final-r02\before-snapshot-hashes.json" -Encoding UTF8 -Raw|ConvertFrom-Json
if($records.Count-ne 8){throw 'missing frozen snapshots'}
foreach($r in $records){$path=(Resolve-Path -LiteralPath (Join-Path $snap $r.name)).Path;if((Split-Path -Parent $path)-ne $snap){throw 'snapshot outside target'};if((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash-ne $r.sha){throw 'snapshot changed'}}
$assetMap=Get-Content -LiteralPath "$tools\static-assets.json" -Encoding UTF8 -Raw|ConvertFrom-Json
foreach($e in $assetMap){
    $asset=Join-Path "$fix\work\frontend\dist" $e.rel
    if((Get-FileHash -LiteralPath $asset -Algorithm SHA256).Hash-ne $e.sha){throw 'static build mismatch'}
}
$identical=@()
foreach($rel in 'e2e/lib/harness.cjs','e2e/specs/author-journey.cjs','backend/uv.lock','backend/pyproject.toml'){
    $sha1=(Get-FileHash -LiteralPath (Join-Path "$oldroot\work" $rel) -Algorithm SHA256).Hash;$sha2=(Get-FileHash -LiteralPath (Join-Path "$fix\work" $rel) -Algorithm SHA256).Hash
    if($sha1-ne $sha2){throw "frozen browser/runtime differs: $rel"};$identical += [PSCustomObject]@{rel=$rel;sha=$sha2}
}
New-Item -ItemType Directory -Path $dst|Out-Null
function Source-Hash {
    @(Get-ChildItem -LiteralPath "$w\app" -File -Filter '*.py' -Recurse|Sort-Object FullName|% {[pscustomobject]@{rel=$_.FullName.Substring($w.Length+1);sha=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash}})
}
$before=Source-Hash
$preflight=[PSCustomObject]@{source=$src;product_sha=$before;fixture_and_comparator_hash_count=$chosen.Count;all_historical_sha_match=$true;snapshot_sha=$records;static_assets_count=$assetMap.Count;static_sha_match=$true;matching_runtime=$identical;offline=$true;real_settings_untouched=$true}
[IO.File]::WriteAllText("$dst\preflight.json",($preflight|ConvertTo-Json -Depth 10),[Text.UTF8Encoding]::new($false))
$env:PYTHONDONTWRITEBYTECODE='1';$env:PYTHONHASHSEED='0';$env:SW_TEST_NETWORK_GUARD='1'
$env:STORYWEAVER_LLM_PROVIDER='fake';$env:STORYWEAVER_LLM_MODEL='fake-metrics';$env:STORYWEAVER_CONTENT_MODEL_WINDOWS='{"fake-metrics":65536}'
$env:STORYWEAVER_DEEPSEEK_API_KEY='';$env:STORYWEAVER_MINIMAX_API_KEY='';$env:STORYWEAVER_CONTINUATION_STRATEGY='candidate';$env:STORYWEAVER_CONTINUATION_CHECKS='true'
$env:UV_OFFLINE='1';$env:UV_NO_SYNC='1';$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv';$env:UV_CACHE_DIR="$oldroot\uv-cache-ui"
$env:SW_E2E_PLAYWRIGHT="$oldroot\work\e2e\node_modules\playwright-core"
$env:SW_METRIC_SCRIPTS=$tools;$env:SW_NET_GUARD_SCRIPT="$fix\guard\sitecustomize.py"
$statuses=[System.Collections.Generic.List[object]]::new()
function Run-Step([string]$name,[string]$cwd,[string]$exe,[string[]]$arguments) {
    Push-Location -LiteralPath $cwd
    try{
        $env:PYTHONPATH=if($exe -eq $p){"$fix\guard;$w"}else{$tools}
        Write-Host "BEGIN $name @ $(Get-Date -Format o)";$started=Get-Date
        & $exe @arguments 2>&1|Tee-Object -FilePath "$dst\$name.log"
        $code=$LASTEXITCODE
        $statuses.Add([pscustomobject]@{test=$name;cwd=$cwd;exe=$exe;args=$arguments;source=$src;code=$code;start=$started.ToString('o');end=(Get-Date -Format o)})
        [IO.File]::WriteAllText("$dst\statuses.json",($statuses|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
        Write-Host "END $name exit=$code"
    }finally{Pop-Location}
}
function Run-Py([string]$name,[string]$script,[string[]]$arguments) {
    Run-Step $name $w $p (@('-B','-X','utf8',"$tools\$script")+$arguments) | Out-Null
}
foreach($mode in 'off','on'){
    $enabled=if($mode -eq 'on'){'true'}else{'false'}
    $env:STORYWEAVER_CONTINUATION_CHECKS=$enabled
    $env:SW_METRIC_BACKEND=$w;$env:SW_METRIC_EVID="$dst\journey-$mode";$env:SW_METRIC_REPLAY="$old\metrics-final\journey-before\events.jsonl"
    # New work has identical, physically present reviewer-approved author script/harness and copied generated assets.
    Run-Step "journey-$mode" "$fix\work" 'node' @('e2e/specs/author-journey.cjs') |Out-Null
    Remove-Item Env:SW_METRIC_REPLAY,Env:SW_METRIC_EVID,Env:SW_METRIC_BACKEND -ErrorAction SilentlyContinue
    Run-Py "preview-$mode" 'eval_completeness_preview.py' @('--source',$w,'--history',"$old\metrics-final\journey-before\events.jsonl",'--snapshots',$snap,'--output',"$dst\preview-$mode",'--checks',$enabled)
    Run-Py "C03-$mode" 'eval_completeness_baseline.py' @('--source',$w,'--fixtures',"$old\C03-conditions",'--output',"$dst\C03-$mode",'--checks',$enabled,'--replay','1')
    foreach($g in @('completeness-public','completeness-public-supplement','completeness-timeline')){
        Run-Py "B-$mode-$g" 'eval_completeness_baseline.py' @('--source',$w,'--fixtures',"$old\$g",'--output',"$dst\B-$mode-$g",'--checks',$enabled,'--replay','2')
    }
}
Run-Py 'B-assessment' 'eval_completeness_assess.py' @('--base',$old,'--final',$dst,'--previous',"$old\metrics-final-r02",'--serialized',"$old\metrics-final-r02\B-budget-exact-serialized.json",'--output',"$dst\B-assessment.json")
Run-Py 'aggregate-before-to-on' 'eval_completeness_aggregate.py' @('--journey',"$old\metrics-final\journey-before","$dst\journey-on",'--preview',"$old\metrics-final-r03-preview\preview-before","$dst\preview-on",'--cases',"$old\metrics-final-r02\C03-before","$dst\C03-on",'--out',"$dst\aggregate-before-to-on.json")
Run-Py 'aggregate-off-to-on' 'eval_completeness_aggregate.py' @('--journey',"$dst\journey-off","$dst\journey-on",'--preview',"$dst\preview-off","$dst\preview-on",'--cases',"$dst\C03-off","$dst\C03-on",'--out',"$dst\aggregate-off-to-on.json")
Run-Py 'perf-cold-off' 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-cold-off",'--sizes','300:200','--densities','many','--cold-mode','off')
Run-Py 'perf-cold-on' 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-cold-on",'--sizes','300:200','--densities','many','--cold-mode','on')
Run-Py 'perf-paired' 'eval_completeness_perf.py' @('--source',$w,'--output',"$dst\perf-paired",'--pairs','20')
Run-Py 'perf-refits' 'eval_completeness_refits.py' @('--source',$w,'--output',"$dst\perf-refits.json")
$after=Source-Hash;$equal=!(Compare-Object ($before|% {"$($_.rel):$($_.sha)"}) ($after|% {"$($_.rel):$($_.sha)"}))
[IO.File]::WriteAllText("$dst\source-after.json",([pscustomobject]@{source=$src;unchanged=$equal;files=$after}|ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
$statuses|Select-Object test,code|Format-Table
if(!$equal){throw 'Product sources changed during measurement, results not final'}
if(@($statuses|? code -ne 0).Count){exit 1}
