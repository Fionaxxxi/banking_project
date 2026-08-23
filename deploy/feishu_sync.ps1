param(
  [Parameter(Mandatory=$true)][string]$SpaceId,
  [int]$IntervalSeconds = 0
)

$Python = "D:\miniconda3\envs\htc_project\python.exe"
$Arguments = @("data-pipeline\feishu_sync.py", $SpaceId)
if ($IntervalSeconds -gt 0) { $Arguments += @("--interval-seconds", "$IntervalSeconds") }
& $Python @Arguments
exit $LASTEXITCODE
