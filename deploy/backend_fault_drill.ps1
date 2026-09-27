param(
    [string]$ComposeFile = "deploy\docker-compose.production.yml",
    [switch]$Execute
)

$ErrorActionPreference = "Stop"
if (-not $Execute) {
    Write-Host "Dry run only. This drill restarts one platform worker and verifies API availability. Re-run with -Execute."
    exit 0
}

$before = Invoke-RestMethod http://localhost:8000/health
if ($before.status -ne "ok") { throw "API is not healthy before drill" }
docker compose -f $ComposeFile restart platform-worker-1
if ($LASTEXITCODE -ne 0) { throw "Worker restart failed" }
Start-Sleep -Seconds 5
$after = Invoke-RestMethod http://localhost:8000/health
if ($after.status -ne "ok") { throw "API became unavailable during worker restart" }
docker compose -f $ComposeFile ps platform-worker-1
Write-Host "Fault drill passed: API remained available and worker was restarted."
