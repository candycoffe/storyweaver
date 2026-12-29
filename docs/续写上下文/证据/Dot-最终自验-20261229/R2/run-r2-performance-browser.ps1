[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);$env:PYTHONPATH='C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\backend';$env:PYTHONDONTWRITEBYTECODE='1';$env:PYTHONUTF8='1';$env:STORYWEAVER_LLM_PROVIDER='fake';$env:STORYWEAVER_LLM_MODEL='fake-test';$env:STORYWEAVER_DEEPSEEK_API_KEY='';$env:STORYWEAVER_DATABASE_URL='sqlite:///C:/Users/22284/AppData/Local/Temp/storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2/review-default.db';$env:STORYWEAVER_UPLOAD_DIR='C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\review-uploads';$env:UV_NO_SYNC='true';$env:UV_OFFLINE='true';$env:UV_PROJECT_ENVIRONMENT='D:\故事编织机\backend\.venv';$env:UV_CACHE_DIR='C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\uv-cache';$env:SW_E2E_BROWSER='msedge';$env:STORYWEAVER_CONTINUATION_STRATEGY='legacy'; $p='D:\故事编织机\backend\.venv\Scripts\python.exe';
foreach($s in 'legacy','candidate') {
$env:STORYWEAVER_CONTINUATION_STRATEGY=$s; & $p -B -X utf8 scripts/eval_continuation_remediation_perf.py --source . --output (Join-Path 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2' "$s-perf-final.json") *> (Join-Path 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2' "$s-perf-final.log");$a=$LASTEXITCODE;Get-Content -LiteralPath (Join-Path 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2' "$s-perf-final.log") -Tail 14 -Encoding utf8;if($a-ne 0){exit $a}
}
$env:STORYWEAVER_CONTINUATION_STRATEGY='legacy'
Set-Location -LiteralPath 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2'
node e2e/run-all.cjs *> 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\browser-all-r2.log'
$all=$LASTEXITCODE;Get-Content -LiteralPath 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\browser-all-r2.log' -Tail 8 -Encoding utf8
$env:SW_CONTINUATION_UI_CASE='legacy'
node e2e/run-all.cjs continuation-materials *> 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\browser-legacy-r2.log';$l=$LASTEXITCODE
Get-Content -LiteralPath 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\browser-legacy-r2.log' -Tail 8 -Encoding utf8
Remove-Item Env:SW_CONTINUATION_UI_CASE
$evidence='C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\docs\续写上下文\证据\专项整改-20261229\Fake审计'
$env:SW_ISOLATED_BACKEND='C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2\backend'
$env:PYTHONPATH=$evidence+';'+$env:SW_ISOLATED_BACKEND
foreach($s in 'legacy','candidate'){
$env:STORYWEAVER_CONTINUATION_STRATEGY=$s
$env:SW_FAKE_CAPTURE=Join-Path 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2' "$s-calls-r2.jsonl"
node e2e/run-all.cjs author-journey *> (Join-Path 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2' "$s-author-journey-r2.log")
$a=$LASTEXITCODE;Get-Content -LiteralPath (Join-Path 'C:\Users\22284\AppData\Local\Temp\storyweaver-independent-b7508e9b17114aa1aaba979799872357-r2' "$s-author-journey-r2.log") -Tail 7 -Encoding utf8;if($a-ne 0){exit $a}
}
Write-Output "Full E2E recorded exit $all; separate legacy exit $l" 
exit ($all -bor $l)

