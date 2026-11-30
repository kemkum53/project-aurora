# Aurora on Windows: what is wrong? Collects the setup's log, the hub's state and its logs into one text file on the
# desktop (aurora-diagnose.txt) to send to whoever helps. Nothing is changed. Run in PowerShell as administrator
# (the hub's folder is for administrators only):
#   irm https://raw.githubusercontent.com/kemkum53/project-aurora/main/install/windows/diagnose.ps1 | iex
# No settings, keys or the vault are read; the hub's own log masks known secrets.
$ErrorActionPreference = "Continue"
$out = Join-Path ([Environment]::GetFolderPath("Desktop")) "aurora-diagnose.txt"
$data = Join-Path $env:ProgramData "Aurora\hub"
$lines = New-Object System.Collections.Generic.List[string]
function Say($t) { $lines.Add("$t") }
function Section($t) { Say ""; Say "==== $t ====" }
function Tail($f, [int]$n = 150) {
  if (Test-Path -LiteralPath $f) { Say "--- $f ($((Get-Item -LiteralPath $f).LastWriteTime))"; Get-Content -LiteralPath $f -Tail $n -ErrorAction SilentlyContinue | ForEach-Object { Say $_ } }
  else { Say "--- ${f}: not there" }
}

Section "this computer"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Say "time $(Get-Date -Format s), administrator: $admin"
if (-not $admin) { Say "NOTE: not run as administrator: the hub's logs cannot be read" }
$os = Get-CimInstance Win32_OperatingSystem
Say "$($os.Caption) $($os.Version), RAM $([math]::Round($os.TotalVisibleMemorySize/1MB,1)) GB, free $([math]::Round($os.FreePhysicalMemory/1MB,1)) GB"
Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Used -ne $null } | ForEach-Object { Say "drive $($_.Name): free $([math]::Round($_.Free/1GB,1)) GB" }
# speech recognition picks the GPU or the CPU from these
Get-CimInstance Win32_Processor | Select-Object -First 1 | ForEach-Object { Say "CPU $($_.Name.Trim()), $($_.NumberOfLogicalProcessors) threads" }
Get-CimInstance Win32_VideoController | ForEach-Object { Say "GPU $($_.Name), driver $($_.DriverVersion)" }
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) { & nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>&1 | ForEach-Object { Say "nvidia-smi: $_" } }

Section "what is installed"
foreach ($p in "$env:ProgramFiles\Aurora Hub", "$env:ProgramFiles\Aurora PC", $data) { Say "$p : $(Test-Path -LiteralPath $p)" }
Tail (Join-Path $env:ProgramFiles "Aurora Hub\setup.json") 20
$py = Join-Path $env:ProgramFiles "Aurora Hub\venv\Scripts\python.exe"
Say "hub python: $(Test-Path $py)"

Section "the setup's log"
$il = Join-Path $env:ProgramData "Aurora\hub-install.log"
if (Test-Path -LiteralPath $il) {
  # Docker's download progress fills the log: left out
  $keep = Get-Content -LiteralPath $il | Where-Object { $_ -notmatch "\s(Downloading|Extracting|Waiting|Verifying Checksum|Pulling fs layer|Download complete|Pull complete)" }
  Say "--- $il ($((Get-Item -LiteralPath $il).LastWriteTime)), $($keep.Count) lines without download progress"
  $keep | Select-Object -Last 300 | ForEach-Object { Say $_ }
} else { Say "--- ${il}: not there" }

Section "the service"
$svc = Get-CimInstance Win32_Service -Filter "Name='AuroraHub'" -ErrorAction SilentlyContinue
if ($svc) { Say "AuroraHub: $($svc.State), start $($svc.StartMode), account $($svc.StartName), exit $($svc.ExitCode)" } else { Say "no AuroraHub service (a Docker install, or the setup stopped before it)" }
Get-WinEvent -FilterHashtable @{ LogName = "System"; ProviderName = "Service Control Manager"; StartTime = (Get-Date).AddDays(-3) } -ErrorAction SilentlyContinue |
  Where-Object { $_.Message -match "Aurora" } | Select-Object -First 15 | ForEach-Object { Say "$($_.TimeCreated) $($_.Message)" }

Section "ports"
foreach ($port in 8090, 8443, 8097) {
  $l = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($l) { $proc = (Get-Process -Id $l.OwningProcess -ErrorAction SilentlyContinue).ProcessName; Say "${port} listening: $proc ($($l.OwningProcess))" } else { Say "${port}: nobody listens" }
}
foreach ($u in "http://127.0.0.1:8090/", "https://127.0.0.1:8443/") {
  try {
    if ($u -like "https*") { [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true } }
    $r = Invoke-WebRequest $u -UseBasicParsing -TimeoutSec 8 -MaximumRedirection 0 -ErrorAction Stop; Say "$u -> $($r.StatusCode)"
  } catch { Say "$u -> $($_.Exception.Message)" }
}

Section "the hub's logs"
if (Test-Path -LiteralPath (Join-Path $data "logs")) {
  Get-ChildItem -LiteralPath (Join-Path $data "logs") -File | Sort-Object LastWriteTime -Descending | Select-Object -First 4 | ForEach-Object { Tail $_.FullName 250 }
} else { Say "no log folder: $data\logs" }

Section "the services' logs (memory, voice)"
$sl = Join-Path $data "state\logs"
if (Test-Path -LiteralPath $sl) {
  Get-ChildItem -LiteralPath $sl -File | Sort-Object LastWriteTime -Descending | Select-Object -First 4 | ForEach-Object { Tail $_.FullName 120 }
} else { Say "no log folder: $sl" }

Section "crashes Windows saw (the hub's Python, last 3 days)"
# a crash in native code (a GPU library while loading speech recognition) ends the hub without a Python error
Get-WinEvent -FilterHashtable @{ LogName = "Application"; Id = 1000, 1001, 1026; StartTime = (Get-Date).AddDays(-3) } -ErrorAction SilentlyContinue |
  Where-Object { $_.Message -match "python|Aurora" } | Select-Object -First 12 |
  ForEach-Object { Say "$($_.TimeCreated) [$($_.Id)] $(($_.Message -split "`r?`n" | Where-Object { $_ } | Select-Object -First 8) -join ' | ')" }

Section "Docker (a Docker Desktop install)"
$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($docker) {
  docker version --format "client {{.Client.Version}}, server {{.Server.Version}}" 2>&1 | ForEach-Object { Say $_ }
  # only Aurora's own containers (the compose project "aurora"), never the computer's other ones
  docker ps -a --filter "label=com.docker.compose.project=aurora" --format "{{.Names}}  {{.Status}}  {{.Ports}}" 2>&1 | ForEach-Object { Say $_ }
  $c = docker ps -a --filter "label=com.docker.compose.project=aurora" --filter "label=com.docker.compose.service=hub" --format "{{.Names}}" 2>$null | Select-Object -First 1
  if ($c) { Say "--- docker logs $c"; docker logs --tail 200 $c 2>&1 | ForEach-Object { Say $_ } }
} else { Say "docker: not installed" }

$lines | Set-Content -LiteralPath $out -Encoding utf8
Write-Host "Written: $out" -ForegroundColor Green
Write-Host "Send this file. It has no keys or passwords; it may have the home network's addresses and the one-time setup code."
