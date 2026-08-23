param(
  [string]$Space = "test",
  [int]$IntervalSeconds = 0
)

$Python = "D:\miniconda3\envs\htc_project\python.exe"
$Arguments = @("data-pipeline\confluence_sync.py", $Space)
if ($IntervalSeconds -gt 0) { $Arguments += @("--interval-seconds", "$IntervalSeconds") }
& $Python @Arguments
exit $LASTEXITCODE
