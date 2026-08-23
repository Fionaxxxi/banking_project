$ErrorActionPreference = "Stop"
$token = & D:\miniconda3\envs\htc_project\python.exe D:\bank_agent\deploy\generate_test_jwt.py --admin
$headers = @{ Authorization = "Bearer $token" }
$ok = Invoke-WebRequest -UseBasicParsing -Headers $headers http://localhost:8000/api/admin/users
if ($ok.StatusCode -ne 200) { throw "Admin JWT verification failed" }
$denied = $false
try { Invoke-WebRequest -UseBasicParsing http://localhost:8000/api/admin/users | Out-Null } catch { $denied = ([int]$_.Exception.Response.StatusCode -eq 401) }
if (-not $denied) { throw "Unauthenticated admin request was not rejected" }
Write-Output "Admin JWT verification passed"
