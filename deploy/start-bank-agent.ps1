$ErrorActionPreference = "Stop"

$projectRoot = "D:\bank_agent"
$composeFile = Join-Path $projectRoot "deploy\docker-compose.production.yml"
$vectorComposeFile = Join-Path $projectRoot "data-persistence\docker-compose.yml"
$frontendUrl = "http://localhost:3000"
$readyUrl = "http://localhost:8000/ready"

if (-not (Test-Path -LiteralPath $composeFile) -or -not (Test-Path -LiteralPath $vectorComposeFile)) {
    Write-Host "Compose file not found. Check deploy and data-persistence compose files." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

try {
    Set-Location -LiteralPath $projectRoot

    Write-Host "Starting Banking Knowledge Agent..." -ForegroundColor Cyan
    docker compose -f $vectorComposeFile up -d
    if ($LASTEXITCODE -ne 0) {
        throw "Milvus Compose failed. Make sure Docker Desktop is running."
    }

    docker compose -f $composeFile up -d --no-build
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose failed. Make sure Docker Desktop is running."
    }

    Write-Host "Waiting for Milvus and the Agent service..." -ForegroundColor Yellow
    $deadline = (Get-Date).AddMinutes(3)

    do {
        try {
            $milvusReady = Test-NetConnection -ComputerName "127.0.0.1" -Port 19530 -InformationLevel Quiet -WarningAction SilentlyContinue
            $ready = Invoke-RestMethod -Uri $readyUrl -TimeoutSec 5
            if ($milvusReady -and $ready.status -eq "ready" -and $ready.retrieval_ready) {
                Write-Host "Project is ready. Opening the web application." -ForegroundColor Green
                Start-Process $frontendUrl
                exit 0
            }
        }
        catch {
            # The API can briefly reject connections while models are loading.
        }
        Start-Sleep -Seconds 3
    } while ((Get-Date) -lt $deadline)

    Write-Host "The Agent did not become ready within 3 minutes. Recent logs:" -ForegroundColor Red
    docker compose -f $composeFile logs --tail=100 agent
    Read-Host "Press Enter to exit"
    exit 1
}
catch {
    Write-Host "Startup failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Make sure Docker Desktop is running, then run this script again." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"
    exit 1
}
