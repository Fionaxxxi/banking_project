param([string[]]$RetryRequestId = @('EN-063-r2'))
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '../..')
$baseFiles = @('-f','deploy/docker-compose.production.yml','-f','deploy/docker-compose.finance-en.yml','-f','deploy/docker-compose.m2.yml','-f','deploy/docker-compose.m3.yml')
try {
    & docker compose @baseFiles -f deploy/docker-compose.m3-preview-m2-control.yml up -d --no-deps agent
    if ($LASTEXITCODE -ne 0) { throw 'Accepted M2 control activation failed' }
    & docker cp deploy/docker-compose.finance-en.yml deploy-agent-1:/app/deploy/docker-compose.finance-en.yml
    if ($LASTEXITCODE -ne 0) { throw 'Control profile copy failed' }
    & docker cp deploy/docker-compose.m3.yml deploy-agent-1:/app/deploy/docker-compose.m3.yml
    if ($LASTEXITCODE -ne 0) { throw 'Control profile copy failed' }
    $retryArgs = @()
    foreach ($requestId in $RetryRequestId) { $retryArgs += @('--retry-request-id', $requestId) }
    & docker exec deploy-agent-1 python /app/eval/upgrade/run_m3_qwen37_final_control.py --thinking on @retryArgs
    if ($LASTEXITCODE -ne 0) { throw 'Matched M2 control failed; all attempts retained' }
}
finally {
    & docker compose @baseFiles up -d --no-deps agent
    if ($LASTEXITCODE -ne 0) { throw 'M3 restoration failed' }
    & docker cp deploy/docker-compose.finance-en.yml deploy-agent-1:/app/deploy/docker-compose.finance-en.yml
    & docker cp deploy/docker-compose.m3.yml deploy-agent-1:/app/deploy/docker-compose.m3.yml
}
