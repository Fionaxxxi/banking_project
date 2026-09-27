param([string]$ProjectRoot = "D:\bank_agent")

$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath($ProjectRoot)
$targets = Get-ChildItem -LiteralPath $root -Force -Directory -Recurse -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -eq ".pytest_cache" -or
        $_.Name -like ".pytest_runtime-*" -or
        $_.Name -like ".test-runtime*" -or
        $_.Name -eq ".test-tmp" -or
        $_.Name -eq "test-runtime" -or
        $_.Name -like "test-tmp-*"
    } |
    Sort-Object FullName -Unique

foreach ($item in $targets) {
    $full = [IO.Path]::GetFullPath($item.FullName)
    if (-not $full.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unsafe cleanup target: $full"
    }
    takeown.exe /F $full /R /D Y | Out-Null
    icacls.exe $full /grant "${env:USERNAME}:(OI)(CI)F" /T /C /Q | Out-Null
    Remove-Item -LiteralPath $full -Recurse -Force
    Write-Host "Removed: $full"
}

Write-Host "Pytest artifact cleanup complete. Removed $($targets.Count) directories."
