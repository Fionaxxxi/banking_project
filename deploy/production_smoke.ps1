$ErrorActionPreference = "Stop"
$base = "http://localhost:8000"
$health = Invoke-WebRequest -UseBasicParsing "$base/health"
$ready = Invoke-WebRequest -UseBasicParsing "$base/ready"
if ($health.StatusCode -ne 200 -or $ready.StatusCode -ne 200) { throw "Agent health check failed" }
$readyBody = $ready.Content | ConvertFrom-Json
if (-not $readyBody.retrieval_ready -or -not $readyBody.intent_ready) { throw "Agent is not ready" }
docker compose -f D:\bank_agent\deploy\docker-compose.production.yml ps
Write-Output "Production smoke check passed"
