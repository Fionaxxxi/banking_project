param(
    [Parameter(Mandatory=$true)][string]$BackupDirectory,
    [switch]$ConfirmRestore,
    [string]$ComposeFile = "deploy\docker-compose.production.yml"
)

$ErrorActionPreference = "Stop"
if (-not $ConfirmRestore) { throw "Restore overwrites database state. Re-run with -ConfirmRestore." }
$dump = Join-Path (Resolve-Path $BackupDirectory) "postgres.sql"
if (-not (Test-Path $dump -PathType Leaf)) { throw "postgres.sql not found in backup directory" }
Get-Content -Raw $dump | docker compose -f $ComposeFile exec -T postgres psql -v ON_ERROR_STOP=1 -U agent_user -d bank_agent
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL restore failed" }
$objects = Join-Path (Resolve-Path $BackupDirectory) "objects.tar.gz"
if (Test-Path $objects -PathType Leaf) {
    docker compose -f $ComposeFile stop object-store
    docker run --rm --volume "deploy_bank_agent_objects:/target" --volume "$(Resolve-Path $BackupDirectory):/backup:ro" alpine sh -c "find /target -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + && tar xzf /backup/objects.tar.gz -C /target"
    if ($LASTEXITCODE -ne 0) { throw "Object storage restore failed" }
    docker compose -f $ComposeFile start object-store
}
Write-Host "Database restored. Restart workers and run deploy\production_check.ps1 before serving traffic."
