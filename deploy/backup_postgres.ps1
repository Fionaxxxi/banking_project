param(
  [string]$OutputDirectory = "D:\bank_agent\deploy\backups"
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$target = Join-Path $OutputDirectory "bank_agent-$stamp.sql"

docker compose -f D:\bank_agent\deploy\docker-compose.production.yml exec -T postgres `
  pg_dump -U agent_user -d bank_agent --no-owner --no-privileges | Out-File -Encoding utf8 $target

Write-Output "PostgreSQL backup created: $target"
