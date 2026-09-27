param(
    [string]$Python = "D:\miniconda3\envs\htc_project\python.exe",
    [switch]$NoBuild
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

& docker compose -f data-persistence\docker-compose.yml up -d
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$composeArgs = @("compose", "-f", "deploy\docker-compose.production.yml", "up", "-d")
if (-not $NoBuild) {
    $composeArgs += "--build"
}
& docker @composeArgs agent
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Waiting for Agent readiness..."
$ready = $null
$deadline = (Get-Date).AddMinutes(5)
do {
    try {
        $ready = Invoke-RestMethod -Uri "http://localhost:8000/ready" -TimeoutSec 10
        if ($ready.status -eq "ready") { break }
    } catch {
        Start-Sleep -Seconds 3
    }
} while ((Get-Date) -lt $deadline)

if (-not $ready -or $ready.status -ne "ready") {
    & docker compose -f deploy\docker-compose.production.yml logs --tail=100 agent
    throw "Agent did not become ready within 5 minutes."
}

& $Python deploy\online_tools_eval.py --http-only
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& docker compose -f deploy\docker-compose.production.yml exec -T agent python deploy/online_tools_eval.py --runtime-only --output /app/data-persistence/data/test-reports
exit $LASTEXITCODE
