param(
    [switch]$Watch,
    [int]$IntervalSeconds = 30,
    [int]$MinWorkers = 1,
    [int]$MaxWorkers = 10
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $PSScriptRoot 'docker-compose.production.yml'

function Update-ResearchWorkerScale {
    if (-not $env:AGENT_JWT) {
        throw 'AGENT_JWT is required to read the administrator runtime endpoint.'
    }
    $headers = @{ Authorization = "Bearer $($env:AGENT_JWT)" }
    $runtime = Invoke-RestMethod -UseBasicParsing -Headers $headers -Uri 'http://localhost:8000/api/admin/research/runtime'
    $recommended = [Math]::Max($MinWorkers, [Math]::Min($MaxWorkers, [int]$runtime.queue.recommended_workers))
    Write-Host "Queue=$($runtime.queue.queue_depth), active=$($runtime.queue.active_workers), target=$recommended"
    docker compose -f $composeFile up -d --no-build --scale "research-worker=$recommended" research-worker
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose scaling failed: $LASTEXITCODE" }
}

Set-Location $projectRoot
do {
    Update-ResearchWorkerScale
    if ($Watch) { Start-Sleep -Seconds ([Math]::Max(10, $IntervalSeconds)) }
} while ($Watch)
