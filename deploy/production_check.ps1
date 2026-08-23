param(
  [string]$EnvFile = "D:\bank_agent\agent\.env.production"
)

$required = @("AUTH_MODE", "JWT_SECRET", "JWT_ISSUER", "JWT_AUDIENCE", "DATABASE_URL", "REDIS_URL")
if (-not (Test-Path -LiteralPath $EnvFile)) { throw "Missing production env file: $EnvFile" }
$values = @{}
Get-Content -LiteralPath $EnvFile | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)=(.*)$') { $values[$matches[1].Trim()] = $matches[2].Trim() }
}
foreach ($key in $required) {
  if (-not $values.ContainsKey($key) -or [string]::IsNullOrWhiteSpace($values[$key]) -or $values[$key] -like "REPLACE_*") { throw "Missing or placeholder production value: $key" }
}
if ($values["AUTH_MODE"] -ne "jwt") { throw "AUTH_MODE must be jwt in production" }
if ($values["JWT_SECRET"].Length -lt 40) { throw "JWT_SECRET is too short" }
Write-Output "Production configuration shape is valid. External connectivity still needs verification."
