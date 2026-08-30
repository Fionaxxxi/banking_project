$ErrorActionPreference = "Stop"

$projectRoot = "D:\bank_agent"
$composeFile = Join-Path $projectRoot "deploy\docker-compose.production.yml"
$frontendUrl = "http://localhost:3000"
$readyUrl = "http://localhost:8000/ready"

if (-not (Test-Path -LiteralPath $composeFile)) {
    Write-Host "未找到项目配置：$composeFile" -ForegroundColor Red
    Read-Host "按 Enter 键退出"
    exit 1
}

try {
    Set-Location -LiteralPath $projectRoot

    Write-Host "正在启动 Banking Knowledge Agent..." -ForegroundColor Cyan
    docker compose -f $composeFile up -d --no-build
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose 启动失败，请确认 Docker Desktop 已启动。"
    }

    Write-Host "正在等待 Agent 服务就绪..." -ForegroundColor Yellow
    $deadline = (Get-Date).AddMinutes(3)

    do {
        try {
            $ready = Invoke-RestMethod -Uri $readyUrl -TimeoutSec 5
            if ($ready.status -eq "ready") {
                Write-Host "项目启动成功，正在打开前端页面。" -ForegroundColor Green
                Start-Process $frontendUrl
                exit 0
            }
        }
        catch {
            # The API can briefly reject connections while models are loading.
        }
        Start-Sleep -Seconds 3
    } while ((Get-Date) -lt $deadline)

    Write-Host "服务在 3 分钟内未就绪，下面显示 Agent 最近日志：" -ForegroundColor Red
    docker compose -f $composeFile logs --tail=100 agent
    Read-Host "按 Enter 键退出"
    exit 1
}
catch {
    Write-Host "启动失败：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host "请确认 Docker Desktop 已启动，然后重新运行本脚本。" -ForegroundColor Yellow
    Read-Host "按 Enter 键退出"
    exit 1
}
