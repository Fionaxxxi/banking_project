param([string]$TempRoot = "D:\pytest-temp")

$ErrorActionPreference = "Stop"
$resolved = [IO.Path]::GetFullPath($TempRoot)
if ($resolved -ne "D:\pytest-temp") {
    throw "Refusing unexpected pytest temp path: $resolved"
}

New-Item -ItemType Directory -Path $resolved -Force | Out-Null
takeown.exe /F $resolved /R /D Y | Out-Null
icacls.exe $resolved /inheritance:e | Out-Null
icacls.exe $resolved /grant "${env:USERNAME}:(OI)(CI)F" /T /C /Q | Out-Null
icacls.exe $resolved /grant "SYSTEM:(OI)(CI)F" /T /C /Q | Out-Null

[Environment]::SetEnvironmentVariable("TEMP", $resolved, "User")
[Environment]::SetEnvironmentVariable("TMP", $resolved, "User")
$env:TEMP = $resolved
$env:TMP = $resolved

$probe = Join-Path $resolved "permission-probe"
New-Item -ItemType Directory -Path $probe -Force | Out-Null
Set-Content -LiteralPath (Join-Path $probe "write.txt") -Value "ok" -Encoding ascii
Remove-Item -LiteralPath $probe -Recurse -Force

Write-Host "Pytest temp directory configured: $resolved"
Write-Host "User TEMP/TMP updated. Restart Codex and PowerShell to inherit them."
