$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$OutputEncoding=[Console]::OutputEncoding
$root='C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3'
$pwsh=(Get-Command pwsh -ErrorAction Stop).Source
$steps=@(
  @{name='public';cwd='C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\completeness-20261229\actual\backend'},
  @{name='perf';cwd='C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\completeness-20261229\actual\backend'},
  @{name='broad';cwd='C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\actual\backend'},
  @{name='journey';cwd='C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\completeness-20261229\actual'},
  @{name='ui';cwd='C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\actual'},
  @{name='label';cwd='C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3\actual'}
)
$states=@()
foreach($step in $steps){
  $log=Join-Path $root ('runner-'+$step.name+'.log')
  $cmd=Join-Path $root ('run-r3-'+$step.name+'.ps1')
  if(Test-Path -LiteralPath $log){throw ('refusing to overwrite earlier log '+$log)}
  Set-Location -LiteralPath $step.cwd
  $start=Get-Date
  $inFlight=@{name=$step.name;start=$start.ToString('o');pid=$PID;cwd=$step.cwd;script=$cmd}
  $inFlight|ConvertTo-Json -Depth 4|Set-Content -LiteralPath (Join-Path $root 'pipeline-inflight.json') -Encoding utf8NoBOM
  & $pwsh -NoLogo -NoProfile -File $cmd *> $log
  $a=$LASTEXITCODE
  $states += [pscustomobject]@{name=$step.name;start=$start.ToString('o');finished=(Get-Date).ToString('o');elapsed_seconds=((Get-Date)-$start).TotalSeconds;exit=$a;cwd=$step.cwd;script=$cmd;log=$log}
  $states|ConvertTo-Json -Depth 4|Set-Content -LiteralPath (Join-Path $root 'pipeline-status.json') -Encoding utf8NoBOM
}
"ALL PIPELINE STEPS EXITED $(Get-Date -Format o)"|Set-Content -LiteralPath (Join-Path $root 'pipeline-ended.txt') -Encoding utf8NoBOM

