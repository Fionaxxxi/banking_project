param(
  [string]$BaseUrl = "http://localhost:8000",
  [string]$Token = "",
  [string]$OutputDirectory = "D:\bank_agent\deploy\test-reports",
  [switch]$RunLiveChat,
  [switch]$RunResearch
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$results = [System.Collections.Generic.List[object]]::new()

function Test-Endpoint([string]$Name, [string]$Method, [string]$Path, [object]$Body = $null, [int[]]$Expected = @(200), [switch]$Authenticated) {
  $started = Get-Date
  try {
    $headers = @{}
    if ($Authenticated -and $Token) { $headers.Authorization = "Bearer $Token" }
    $params = @{ Uri = "$BaseUrl$Path"; Method = $Method; Headers = $headers; UseBasicParsing = $true }
    if ($null -ne $Body) { $params.ContentType = "application/json"; $params.Body = ($Body | ConvertTo-Json -Depth 8) }
    $response = Invoke-WebRequest @params
    $ok = $Expected -contains [int]$response.StatusCode
    $detail = $response.Content
    $status = [int]$response.StatusCode
  } catch {
    $status = 0
    if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
    $ok = $Expected -contains $status
    $detail = $_.Exception.Message
  }
  $results.Add([pscustomobject]@{ name=$Name; passed=$ok; status=$status; latency_ms=[math]::Round(((Get-Date)-$started).TotalMilliseconds, 1); detail=$detail })
}

Test-Endpoint "服务存活" GET "/health"
Test-Endpoint "检索与意图就绪" GET "/ready"
Test-Endpoint "未授权访问被拦截" GET "/api/tools" -Expected @(401, 403)

if ($Token) {
  Test-Endpoint "权限上下文访问工具目录" GET "/api/tools" -Authenticated
  if ($RunLiveChat) {
    Test-Endpoint "真实 Chat 与引用返回" POST "/api/chat" @{ query="请用一句话说明当前系统状态"; top_k=3; retrieval_mode="hybrid" } -Authenticated
  }
  if ($RunResearch) {
    Test-Endpoint "Research 创建" POST "/api/research/jobs" @{ query="系统能力验收"; source_scope=@("local"); require_approval=$false } -Authenticated
  }
} else {
  $results.Add([pscustomobject]@{ name="认证业务链路"; passed=$true; status=0; latency_ms=0; detail="未提供 -Token，已跳过需要 JWT 的测试" })
}

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$jsonPath = Join-Path $OutputDirectory "online-acceptance-$stamp.json"
$htmlPath = Join-Path $OutputDirectory "online-acceptance-$stamp.html"
$results | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 $jsonPath
$rows = ($results | ForEach-Object { $color = if ($_.passed) { "#16803c" } else { "#b42318" }; "<tr><td>$($_.name)</td><td style='color:$color'>$($_.passed)</td><td>$($_.status)</td><td>$($_.latency_ms)</td><td>$([System.Net.WebUtility]::HtmlEncode($_.detail))</td></tr>" }) -join "`n"
@"
<!doctype html><html><head><meta charset='utf-8'><title>Agent Online Acceptance</title><style>body{font-family:Arial;margin:24px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:8px;text-align:left}th{background:#f3f4f6}</style></head><body><h1>Agent 在线验收报告</h1><p>生成时间：$(Get-Date)</p><table><tr><th>测试项</th><th>通过</th><th>HTTP</th><th>耗时(ms)</th><th>详情</th></tr>$rows</table></body></html>
"@ | Set-Content -Encoding utf8 $htmlPath

$failed = @($results | Where-Object { -not $_.passed }).Count
Write-Output "JSON: $jsonPath"
Write-Output "HTML: $htmlPath"
Write-Output "Passed: $($results.Count - $failed) / $($results.Count)"
if ($failed -gt 0) { exit 1 }
