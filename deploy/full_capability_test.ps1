param(
  [Parameter(Mandatory=$true)][string]$Token,
  [switch]$SkipOnline
)

$ErrorActionPreference = "Stop"
$python = "D:\miniconda3\envs\htc_project\python.exe"
$pytestBase = Join-Path (Get-Location) (".pytest_runtime-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $pytestBase | Out-Null
Write-Output "[1/4] Agent/Data Pipeline automated regression"
$previousAuthMode = $env:AUTH_MODE
$env:AUTH_MODE = "development"
& $python -m pytest agent/tests -q --basetemp $pytestBase\agent
if ($LASTEXITCODE -ne 0) { throw "Agent tests failed" }
Push-Location data-pipeline
& $python -m pytest tests -q --basetemp $pytestBase\data-pipeline
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "Data Pipeline tests failed" }
Pop-Location
if ($null -eq $previousAuthMode) { Remove-Item Env:AUTH_MODE -ErrorAction SilentlyContinue } else { $env:AUTH_MODE = $previousAuthMode }

Write-Output "[2/4] Production online health and readiness"
& .\deploy\production_smoke.ps1
if ($LASTEXITCODE -ne 0) { throw "Production smoke failed" }

if (-not $SkipOnline) {
  Write-Output "[3/4] Comprehensive online QA"
  & $python deploy\online_qa_eval.py --token $Token --cases deploy\online_qa_cases_comprehensive.json
  if ($LASTEXITCODE -ne 0) { throw "Online QA quality gate failed; inspect deploy\test-reports" }
} else { Write-Output "[3/4] Online QA skipped" }

Write-Output "[4/4] Capability test completed"
