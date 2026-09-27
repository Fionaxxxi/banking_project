param(
    [string]$OutputRoot = "D:\bank_agent_backups",
    [string]$ComposeFile = "deploy\docker-compose.production.yml"
)

$ErrorActionPreference = "Stop"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$target = Join-Path $OutputRoot $stamp
New-Item -ItemType Directory -Path $target -Force | Out-Null

$postgresFile = Join-Path $target "postgres.sql"
docker compose -f $ComposeFile exec -T postgres pg_dump -U agent_user -d bank_agent --clean --if-exists | Set-Content -Path $postgresFile -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL backup failed" }
docker run --rm --volume "deploy_bank_agent_objects:/source:ro" --volume "${target}:/backup" alpine sh -c "cd /source && tar czf /backup/objects.tar.gz ."
if ($LASTEXITCODE -ne 0) { throw "Object storage backup failed" }

$metadata = @{
    created_at = (Get-Date).ToString("o")
    compose_file = $ComposeFile
    postgres_dump = "postgres.sql"
    object_store_archive = "objects.tar.gz"
    object_store_volume = "deploy_bank_agent_objects"
} | ConvertTo-Json -Depth 3
Set-Content -Path (Join-Path $target "manifest.json") -Value $metadata -Encoding utf8
Write-Host "Backup created: $target"
