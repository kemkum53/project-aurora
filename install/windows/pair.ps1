# One computer with the hub and Aurora PC: approve this PC's pairing request on the local hub, so the user does not
# compare codes with themselves (AuroraSetup runs it elevated, after Aurora PC asked to pair with 127.0.0.1).
#
#   powershell -ExecutionPolicy Bypass -File pair.ps1 [-Prefix <hub folder>] [-WaitSeconds 120]
#
# The hub's key is in its settings, readable by administrators only; the request approved is the newest PC request
# of the last 10 minutes that comes from this computer (a loopback or own address, or this computer's name: in
# Docker Desktop the request comes from Docker's own network). With more than one such request nothing is
# approved: the user approves on Settings > Devices.

param(
  [string]$Prefix = (Join-Path $env:ProgramFiles "Aurora Hub"),
  [int]$WaitSeconds = 120
)
$ErrorActionPreference = "Stop"
$logFile = Join-Path $env:ProgramData "Aurora\hub-install.log"
function Log($m) {
  $line = "$(Get-Date -Format s) $m"; Write-Output $line
  try { Add-Content -Path $logFile -Value $line -Encoding utf8 -ErrorAction Stop } catch { }
}

# The hub's settings: the service's in %ProgramData%, the Docker hub's in its volume
$cfg = Join-Path $env:ProgramData "Aurora\hub\state\aurora.json"
$json = if (Test-Path $cfg) { Get-Content $cfg -Raw } elseif (Get-Command docker -ErrorAction SilentlyContinue) {
  $ErrorActionPreference = "Continue"
  (& docker run --rm -v aurora-state:/state aurora-hub cat /state/aurora.json 2>$null) -join "`n"
  $ErrorActionPreference = "Stop"
} else { "" }
if (-not $json) { Log "pair: no local hub"; exit 1 }
$token = ($json | ConvertFrom-Json).hub_token
if (-not $token) { Log "pair: the hub has no key yet"; exit 1 }
$headers = @{ Authorization = "Bearer $token" }

# The hub's own certificate is for its LAN address: plain HTTP on the same port answers the API on this machine.
$base = $null
foreach ($b in "http://127.0.0.1:8443", "http://127.0.0.1:8090") {
  try { Invoke-RestMethod "$b/hello" -TimeoutSec 3 | Out-Null; $base = $b; break } catch { }
}
if (-not $base) { Log "pair: the hub does not answer on 127.0.0.1"; exit 1 }

$own = @("127.0.0.1", "::1", "localhost") + @(Get-NetIPAddress -ErrorAction SilentlyContinue | ForEach-Object { $_.IPAddress })
$host_ = $env:COMPUTERNAME.ToLower()
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
  $st = Invoke-RestMethod "$base/api/hub/adp" -Headers $headers -TimeoutSec 10
  $mine = @($st.pending | Where-Object {
      $_.kind -eq "pc" -and $_.state -eq "pending" -and $_.age_s -lt 600 -and
      (($own -contains (($_.source -split '%')[0])) -or ("$($_.name)".ToLower() -eq $host_)) })
  if ($mine.Count -gt 1) { Log "pair: $($mine.Count) PC requests: approve this PC on Settings > Devices"; exit 2 }
  if ($mine.Count -eq 1) {
    $r = Invoke-RestMethod "$base/api/hub/adp/approve" -Method Post -Headers $headers -ContentType "application/json" `
      -Body (@{ pair_id = $mine[0].pair_id } | ConvertTo-Json) -TimeoutSec 15
    if ($r.ok) { Log "pair: approved $($mine[0].name) as $($r.device_id)"; exit 0 }
    Log "pair: $($r.error)"; exit 1
  }
  Start-Sleep -Seconds 2
}
Log "pair: no pairing request from this PC came in $WaitSeconds s: approve it on Settings > Devices"
exit 3
