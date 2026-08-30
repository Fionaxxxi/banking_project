param(
  [ValidateSet("smoke", "full")]
  [string]$Suite = "smoke",
  [ValidateSet("baseline", "none")]
  [string]$Compare = "baseline",
  [switch]$UpdateBaseline,
  [switch]$SkipStart,
  [string]$Python = "D:\miniconda3\envs\htc_project\python.exe",
  [string]$BaseUrl = "http://localhost:8000"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

if (-not (Test-Path -LiteralPath $Python)) {
  throw "Python不存在：$Python"
}

if (-not $SkipStart) {
  Write-Host "Checking production services..." -ForegroundColor Cyan
  docker compose -f deploy\docker-compose.production.yml up -d --no-build | Out-Host
}

$ready = $false
for ($attempt = 1; $attempt -le 24; $attempt++) {
  try {
    $status = Invoke-RestMethod -UseBasicParsing "$BaseUrl/ready" -TimeoutSec 5
    if ($status.status -eq "ready") { $ready = $true; break }
  } catch {
    Start-Sleep -Seconds 5
  }
}
if (-not $ready) {
  throw "Agent未在规定时间内进入ready状态，请检查Docker日志。"
}

$Arguments = @(
  "deploy\unified_eval.py",
  "--suite", $Suite,
  "--base-url", $BaseUrl,
  "--env", "agent\.env",
  "--output", "deploy\test-reports",
  "--baseline", "deploy\test-reports\baselines\unified-quality-$Suite-baseline.json"
)
if ($Compare -eq "none") {
  $Arguments[$Arguments.IndexOf("--baseline") + 1] = "deploy\test-reports\baselines\disabled-$Suite-baseline.json"
}
if ($UpdateBaseline) {
  $Arguments += "--update-baseline"
}

Write-Host "Running unified $Suite evaluation..." -ForegroundColor Cyan
& $Python @Arguments
exit $LASTEXITCODE