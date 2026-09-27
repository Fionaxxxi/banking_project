param(
    [string]$Concurrency = "10,50,100",
    [int]$RequestsPerLevel = 0,
    [int]$TimeoutSeconds = 240,
    [int]$CooldownSeconds = 35
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$Config = @{}
Get-Content "agent\.env" | ForEach-Object {
    if ($_ -match '^([^#=]+)=(.*)$') {
        $Config[$matches[1].Trim()] = $matches[2].Trim().Trim('"').Trim("'")
    }
}
$env:POSTGRES_PASSWORD = $Config["POSTGRES_PASSWORD"]
$env:REDIS_PASSWORD = $Config["REDIS_PASSWORD"]

docker compose -f "data-persistence\docker-compose.yml" up -d
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
docker compose -f "deploy\docker-compose.production.yml" up -d
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$Python = "D:\miniconda3\envs\htc_project\python.exe"
& $Python "deploy\production_e2e_eval.py" --skip-chat
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $Python "deploy\online_load_test.py" --concurrency $Concurrency --requests-per-level $RequestsPerLevel --timeout $TimeoutSeconds --cooldown-seconds $CooldownSeconds
exit $LASTEXITCODE
