param(
    [ValidateSet('direct','enterprise','personal','both')][string]$Profile = 'direct',
    [string]$Receipt,
    [switch]$ValidateOnly
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if ($Profile -ne 'direct') {
    if (-not $Receipt) { throw 'An accepted M6 report is required before enabling gray traffic.' }
    $report = Get-Content -LiteralPath $Receipt -Raw -Encoding utf8 | ConvertFrom-Json
    $protocolPath = Join-Path $projectRoot 'evals\upgrade\m6\frozen_protocol.json'
    $protocolHash = (Get-FileHash -LiteralPath $protocolPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($report.stage -ne 'M6' -or $report.release_eligible -ne $true -or $report.protocol_sha256 -ne $protocolHash) {
        throw 'M6 acceptance is missing, failed, or bound to another protocol.'
    }
    if (-not $report.checks -or @($report.checks | Where-Object { $_.passed -ne $true }).Count) {
        throw 'Every M6 gate must pass before gray traffic is enabled.'
    }
    $protocol = Get-Content -LiteralPath $protocolPath -Raw -Encoding utf8 | ConvertFrom-Json
    foreach ($name in $protocol.required_evidence) {
        if (@($report.checks | Where-Object { $_.name -eq $name -and $_.passed -eq $true }).Count -ne 1) {
            throw "Required M6 gate missing or duplicated: $name"
        }
    }
    if (@($report.artifact_sha256.PSObject.Properties).Count -eq 0) { throw 'M6 evidence manifest is empty.' }
    foreach ($property in $report.artifact_sha256.PSObject.Properties) {
        $path = [IO.Path]::GetFullPath((Join-Path $projectRoot $property.Name))
        if (-not $path.StartsWith($projectRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Evidence path escapes the workspace.'
        }
        if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $property.Value) {
            throw "M6 evidence changed: $($property.Name)"
        }
    }
    foreach ($name in @('final-runtime.json','final-web-runtime.json')) {
        $relative = 'datasets/m6_acceptance/' + $name
        if (-not $report.artifact_sha256.$relative) { throw "Runtime source receipt is missing: $name" }
        $runtime = Get-Content -LiteralPath (Join-Path $projectRoot $relative) -Raw -Encoding utf8 | ConvertFrom-Json
        foreach ($map in @($runtime.code_sha256,$runtime.host_deployment_config_sha256)) {
            if ($null -eq $map) { continue }
            foreach ($property in $map.PSObject.Properties) {
                $path = [IO.Path]::GetFullPath((Join-Path $projectRoot $property.Name))
                if (-not $path.StartsWith($projectRoot + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'Source path escapes the workspace.' }
                if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $property.Value) { throw "Accepted source changed: $($property.Name)" }
            }
        }
    }
}
if ($ValidateOnly) { Write-Output 'M6 acceptance, evidence and current source hashes verified; deployment unchanged.'; return }
$flags = @{
    M6_ENTERPRISE_ONLINE = $(if ($Profile -in @('enterprise','both')) {'true'} else {'false'})
    M6_PERSONAL_ONLINE = $(if ($Profile -in @('personal','both')) {'true'} else {'false'})
    M6_PERSONAL_MEMORY = $(if ($Profile -in @('personal','both')) {'true'} else {'false'})
    # Research V5 has a shared switch; enable only when both scopes are accepted.
    M6_RESEARCH_ONLINE = $(if ($Profile -eq 'both') {'true'} else {'false'})
}
$previous = @{}
foreach ($key in $flags.Keys) {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key,'Process')
    [Environment]::SetEnvironmentVariable($key,$flags[$key],'Process')
}
try {
    $compose = @()
    foreach ($file in @('production','finance-en','m2','m3','m4','m5','m6')) {
        $compose += @('-f',(Join-Path $PSScriptRoot "docker-compose.$file.yml"))
    }
    docker compose @compose up -d --no-build agent research-worker
    if ($LASTEXITCODE -ne 0) { throw 'M6 profile deployment failed.' }
    Write-Output "M6 profile deployed: $Profile. Authorization, tombstones and source validation stay enabled."
}
finally {
    foreach ($key in $flags.Keys) { [Environment]::SetEnvironmentVariable($key,$previous[$key],'Process') }
}
