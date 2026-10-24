$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '../..')
$baseFiles = @('-f', 'deploy/docker-compose.production.yml', '-f', 'deploy/docker-compose.finance-en.yml', '-f', 'deploy/docker-compose.m2.yml')
$failedReviews = Get-Content -LiteralPath datasets/finance_en_v1/evaluation/runs/en_m2_control_qwenmax_m1/retained_failed_adjudications.json -Raw | ConvertFrom-Json
$retryArgs = @()
foreach ($review in $failedReviews) {
    if ($review.answer_correct -ne $false) { throw 'Only retained failed requests may be retried' }
    $retryArgs += @('--retry-request-id', $review.request_id)
}
if ($retryArgs.Count -eq 0) { throw 'No failed requests supplied' }
try {
    & docker compose @baseFiles -f deploy/docker-compose.m2-qwenmax-m1-control.yml up -d --no-deps agent
    if ($LASTEXITCODE -ne 0) { throw 'Control activation failed' }
    & docker exec deploy-agent-1 python /app/eval/upgrade/run_m2_qwenmax_control.py --thinking off @retryArgs
    if ($LASTEXITCODE -ne 0) { throw 'Control retest failed; all attempts retained' }
}
finally {
    & docker compose @baseFiles up -d --no-deps agent
    if ($LASTEXITCODE -ne 0) { throw 'M2 restoration failed' }
    & docker cp deploy/docker-compose.finance-en.yml deploy-agent-1:/app/deploy/docker-compose.finance-en.yml
}
