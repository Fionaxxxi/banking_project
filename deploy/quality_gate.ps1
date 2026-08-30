param(
  [switch]$IncludeOnline,
  [string]$Python = "D:\miniconda3\envs\htc_project\python.exe",
  [string]$BaseUrl = "http://localhost:8000"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Test-Path -LiteralPath $Python)) {
  throw "Python executable not found: $Python"
}

Write-Host "[1/4] Agent automated tests" -ForegroundColor Cyan
& $Python -m pytest agent\tests -q -p no:cacheprovider
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if (-not $IncludeOnline) {
  Write-Host "Offline quality gate passed. Use -IncludeOnline for smoke and load regression." -ForegroundColor Green
  exit 0
}

Write-Host "[2/4] Unified online smoke evaluation" -ForegroundColor Cyan
& "$Root\deploy\eval.ps1" -Suite smoke -SkipStart -Python $Python -BaseUrl $BaseUrl
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[3/4] Distributed traffic-governance evaluation" -ForegroundColor Cyan
& $Python deploy\traffic_governance_eval.py --agent $BaseUrl --env agent\.env --output deploy\test-reports
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[4/4] Online load and stable-baseline comparison" -ForegroundColor Cyan
$started = Get-Date
& $Python deploy\online_load_test.py --agent $BaseUrl --env agent\.env --output deploy\test-reports --concurrency 10 --requests-per-level 10 --max-p95-ms 120000
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$report = Get-ChildItem deploy\test-reports\online-load-*.json |
  Where-Object LastWriteTime -ge $started |
  Sort-Object LastWriteTime -Descending |
  Select-Object -First 1
if (-not $report) { throw "Current load-test report was not found." }

& $Python deploy\performance_gate.py --report $report.FullName --baseline evals\baselines\online-load-10-baseline.json --output deploy\test-reports\performance-gate-latest.json
exit $LASTEXITCODE
