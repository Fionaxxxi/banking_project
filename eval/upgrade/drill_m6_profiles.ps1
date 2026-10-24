$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$compose = @()
foreach ($name in @('production','finance-en','m2','m3','m4','m5','m6')) {
    $compose += @('-f',(Join-Path $projectRoot "deploy/docker-compose.$name.yml"))
}
# Controlled fixtures only; this is an acceptance drill, not the release operator.
foreach ($profile in @('enterprise','personal','direct')) {
    $env:M6_ENTERPRISE_ONLINE = $(if ($profile -eq 'enterprise') {'true'} else {'false'})
    $env:M6_PERSONAL_ONLINE = $(if ($profile -eq 'personal') {'true'} else {'false'})
    $env:M6_PERSONAL_MEMORY = $(if ($profile -eq 'personal') {'true'} else {'false'})
    $env:M6_RESEARCH_ONLINE = 'false'
    docker compose @compose up -d --no-build agent research-worker
    if ($LASTEXITCODE -ne 0) { throw "Deployment failed: $profile" }
    docker exec deploy-agent-1 python /app/eval/upgrade/probe_m6_profile.py --profile $profile
    if ($LASTEXITCODE -ne 0) { throw "Profile probe failed: $profile" }
}
