# The Aurora hub on Windows, the machine-wide part (AuroraSetup.exe runs it elevated; by hand for a test):
#
#   powershell -ExecutionPolicy Bypass -File hub.ps1 -Source <payload> [-Mode service|docker] [-Address <ip>]
#       [-Language en|tr] [-Https] [-NoMemory] [-NoVoice]
#   powershell -ExecutionPolicy Bypass -File hub.ps1 -Uninstall [-Purge]
#
# The payload (install\windows\build.ps1 makes it) holds hub\ (the code in the Docker image's /app layout),
# requirements.txt, uv.exe, WinSW-x64.exe and docker\ (docker-compose.yml with the sources the image is built from).
#
# service: Aurora's own Python (uv) in Program Files\Aurora Hub, the code in app\, the data in
#   %ProgramData%\Aurora\hub (paths.py: AURORA_DATA; LocalService, SYSTEM and administrators only), the Windows
#   service "AuroraHub" (WinSW) running as LocalService, the firewall open for 8090, 8443 and 8097 on private
#   networks. Memory and voice are the hub's child processes (services.py).
# docker: Docker Desktop runs docker-compose.yml from Program Files\Aurora Hub\docker, with the data in Docker volumes
#   (aurora-state, aurora-tls, ...): Docker Desktop reads and writes Windows folders as the signed-in user, who may not
#   write in Program Files, and a volume keeps the vault key away from other users. Docker Desktop has no host
#   network by default, so the hub's ports are published instead: finding the phone on the Wi-Fi and waking PCs
#   (Wake-on-LAN) do not work in this mode.
# Both write <Prefix>\setup.json ({"url", "code"}) for the setup's last page. Every step is safe to run again.

param(
  [string]$Source = $PSScriptRoot,
  [string]$Prefix = (Join-Path $env:ProgramFiles "Aurora Hub"),
  [ValidateSet("service", "docker")][string]$Mode = "service",
  [string]$Address = "",
  [string]$Language = "en",
  [switch]$Https,
  [switch]$NoMemory,
  [switch]$NoVoice,
  [switch]$Uninstall,
  [switch]$Purge
)
$ErrorActionPreference = "Stop"
$data = Join-Path $env:ProgramData "Aurora\hub"
$logDir = Join-Path $env:ProgramData "Aurora"
$logFile = Join-Path $logDir "hub-install.log"
# The log and setup.json hold the first-start setup code: SYSTEM and administrators only. A standard user may create
# folders and files in %ProgramData% first and, as their owner, change the ACL back: Administrators are made the
# owner (takeown /A takes it even when the user's ACL leaves them out), then the ACL is set. Every run.
function Lock-Path([string]$path, [string[]]$grant) {
  $ErrorActionPreference = "Continue"        # stderr from icacls is not an error here
  takeown /F $path /A 2>&1 | Out-Null
  icacls $path /setowner "*S-1-5-32-544" /C /L /Q 2>&1 | Out-Null
  icacls $path (@("/inheritance:r", "/grant:r") + $grant) 2>&1 | Out-Null
}
function Lock-File([string]$f) {
  if (Test-Link $f) { Remove-Item -LiteralPath $f -Force }     # a link put in its place: never written through
  if (-not (Test-Path -LiteralPath $f)) { [IO.File]::WriteAllText($f, "") }
  Lock-Path $f @("*S-1-5-18:F", "*S-1-5-32-544:F")
}
function Test-Link([string]$p) {
  (Test-Path -LiteralPath $p) -and [bool]((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)
}
function Test-AdminOwned([string]$p) {
  try { (Get-Acl -LiteralPath $p -ErrorAction Stop).GetOwner([Security.Principal.SecurityIdentifier]).Value -in "S-1-5-32-544", "S-1-5-18" }
  catch { $false }
}
# uv's downloads (shared with Aurora PC's install.ps1): a folder a user made first is thrown away before uv uses it
# (rmdir and rd never follow a link), then it is SYSTEM and administrators only.
function Lock-Cache([string]$dir) {
  $ErrorActionPreference = "Continue"
  foreach ($d in $dir, (Join-Path $dir "uv")) {
    if (Test-Link $d) { cmd /c rmdir "$d" 2>&1 | Out-Null }
    elseif ((Test-Path -LiteralPath $d) -and -not (Test-AdminOwned $d)) { cmd /c rd /s /q "$d" 2>&1 | Out-Null }
  }
  New-Item -ItemType Directory -Force $dir -ErrorAction Stop | Out-Null
  Lock-Path $dir @("*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F")
}
function Log($m) {
  $line = "$(Get-Date -Format s) $m"; Write-Output $line
  try { Add-Content -Path $logFile -Value $line -Encoding utf8 -ErrorAction Stop } catch { }
}
function Run([string]$exe, [string[]]$argv) {   # a program's output into the log (stderr is not an error here)
  $ErrorActionPreference = "Continue"
  & $exe @argv 2>&1 | ForEach-Object { Log "  $_" } | Out-Host
  return $LASTEXITCODE
}
trap { Log "FAILED: $($_.Exception.Message) at line $($_.InvocationInfo.ScriptLineNumber): $($_.InvocationInfo.Line.Trim())"; exit 1 }
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw "hub.ps1 must run as an administrator"
}
if (Test-Link $logDir) { cmd /c rmdir "$logDir" | Out-Null }     # a link put in its place: only the link goes
New-Item -ItemType Directory -Force $logDir | Out-Null
# Users may read (Aurora PC's update.ps1 shows install.log), not create: install.ps1 sets the same.
Lock-Path $logDir @("*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-32-545:(OI)(CI)RX")
Lock-File $logFile

$svcExe = Join-Path $Prefix "service\AuroraHub.exe"
$dockerDir = Join-Path $Prefix "docker"
$fwName = "Aurora hub"
$volumes = @("aurora-state", "aurora-tls", "aurora-memory", "aurora-memory-config", "aurora-voice")
$voices = @{ "tr" = "tr_TR-dfki-medium" }

function Stop-Hub {
  if (Get-Service AuroraHub -ErrorAction SilentlyContinue) {
    # WinSW's "stop" returns before the hub has ended (it waits up to <stoptimeout> itself): wait for it, then
    # end anything left that runs from this folder, so the files can be replaced or removed
    if (Test-Path $svcExe) { Run $svcExe @("stop") | Out-Null } else { Stop-Service AuroraHub -ErrorAction SilentlyContinue }
    foreach ($i in 1..30) { if ((Get-Service AuroraHub).Status -eq "Stopped") { break }; Start-Sleep -Seconds 1 }
  }
  Get-CimInstance Win32_Process -Filter "Name like 'python%' or Name like 'basic-memory%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($Prefix.ToLower()) } |
    ForEach-Object { taskkill /PID $_.ProcessId /T /F 2>$null | Out-Null }
  if (Get-Service AuroraHub -ErrorAction SilentlyContinue) {
    if (Test-Path $svcExe) { Run $svcExe @("uninstall") | Out-Null } else { sc.exe delete AuroraHub | Out-Null }
    foreach ($i in 1..10) { if (-not (Get-Service AuroraHub -ErrorAction SilentlyContinue)) { break }; Start-Sleep -Seconds 1 }
  }
  if ((Test-Path (Join-Path $dockerDir "docker-compose.yml")) -and (Get-Command docker -ErrorAction SilentlyContinue)) {
    Push-Location $dockerDir
    try { Run "docker" @("compose", "down", "--remove-orphans") | Out-Null } finally { Pop-Location }
  }
  Get-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
}

if ($Uninstall) {
  Stop-Hub
  foreach ($d in "app", "venv", "python", "service", "docker") {
    Remove-Item (Join-Path $Prefix $d) -Recurse -Force -ErrorAction SilentlyContinue
  }
  Remove-Item (Join-Path $Prefix "uv.exe"), (Join-Path $Prefix "setup.json") -Force -ErrorAction SilentlyContinue
  Remove-Item (Join-Path $logDir "cache") -Recurse -Force -ErrorAction SilentlyContinue   # uv's downloads, not data
  if ($Purge) {
    Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
    if (Get-Command docker -ErrorAction SilentlyContinue) {
      $ErrorActionPreference = "Continue"
      $vols = @(& docker volume ls -q 2>$null | Where-Object { $volumes -contains $_ })
      if ($vols) { Run "docker" (@("volume", "rm") + $vols) | Out-Null }
      Run "docker" @("image", "rm", "aurora-hub") | Out-Null      # the image built here (the services' images stay)
    }
    Remove-Item $Prefix -Recurse -Force -ErrorAction SilentlyContinue
    Log "the hub and its data are removed"
  } else {
    Log "the hub is removed; its data stays (service: $data; Docker: the volumes $($volumes -join ', '))"
  }
  exit 0
}

if (-not $Address) {
  $Address = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | Select-Object -First 1).IPv4Address.IPAddress
  if (-not $Address) { $Address = "127.0.0.1" }
}
$port = if ($Https) { 8443 } else { 8090 }
$url = "$(if ($Https) { 'https' } else { 'http' })://${Address}:$port"
$voice = if ($voices.ContainsKey($Language)) { $voices[$Language] } else { "en_US-lessac-medium" }
New-Item -ItemType Directory -Force $Prefix | Out-Null
Remove-Item (Join-Path $Prefix "setup.json") -Force -ErrorAction SilentlyContinue
Log "hub install: $Mode, $url, language $Language, memory $(-not $NoMemory), voice $(-not $NoVoice)"

function Wait-Code([scriptblock]$read) {      # $read: the setup code, or "" while the hub has not written it
  $code = ""
  foreach ($i in 1..90) {
    $code = "$(& $read)".Trim(); if ($code) { break }
    if ($i % 5 -eq 0) { Log "waiting for the hub's first start ($($i * 2) s)" }
    Start-Sleep -Seconds 2
  }
  $setup = Join-Path $Prefix "setup.json"
  Lock-File $setup                          # locked before the code is in it (AuroraSetup reads it elevated)
  @{ url = $url; code = $code; mode = $Mode } | ConvertTo-Json | Set-Content $setup -Encoding utf8
  Log "the hub answers at $url$(if ($code) { ", setup code $code" } else { ' (no setup code yet: see the hub log)' })"
}

# ---- Docker Desktop ---------------------------------------------------------------------------------------------
if ($Mode -eq "docker") {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker Desktop is not installed (docker.com/products/docker-desktop)" }
  if ((Run "docker" @("info", "--format", "{{.ServerVersion}}")) -ne 0) { throw "Docker Desktop is not running: start it, then run the setup again" }
  Stop-Hub
  foreach ($p in @($port, 8097)) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { throw "port $p is used by $((Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName): stop it first" }
  }
  New-Item -ItemType Directory -Force $dockerDir | Out-Null
  robocopy (Join-Path $Source "docker") $dockerDir /E /XD __pycache__ state memory memory-config tls voice searxng /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "copying the hub failed (robocopy $LASTEXITCODE)" }
  $profiles = @(); if (-not $NoMemory) { $profiles += "memory" }; if (-not $NoVoice) { $profiles += "voice" }
  # the hub on Docker Desktop's own network: it reaches the services by their names, not on 127.0.0.1
  $conf = @(
    "# Aurora settings for docker compose (written by AuroraSetup $(Get-Date -Format s)).",
    "AURORA_MODE=docker", "COMPOSE_PROJECT_NAME=aurora", "COMPOSE_PROFILES=$($profiles -join ',')",
    "COMPOSE_FILE=docker-compose.yml;docker-compose.windows.yml",
    "HUB_URL=http://${Address}:$port", "LANGUAGE=$Language", "PIPER_VOICE=$voice",
    "MEMORY_URL=http://memory:8000/mcp", "TTS=piper:10200")
  Set-Content (Join-Path $dockerDir "aurora.conf") $conf -Encoding ascii
  Copy-Item (Join-Path $dockerDir "aurora.conf") (Join-Path $dockerDir ".env") -Force    # symbolic links need a privilege
  # Docker Desktop: the project's own network instead of the host's, published ports, the data in named volumes
  Set-Content (Join-Path $dockerDir "docker-compose.windows.yml") @"
# Docker Desktop on Windows (written by AuroraSetup): no host network, so the hub's ports are published; the data
# is in Docker volumes (Docker Desktop cannot write in Program Files as the signed-in user).
services:
  hub:
    network_mode: !reset null
    ports:
      - "${port}:${port}"
      - "8097:8097"
    volumes:
      - aurora-state:/state
      - aurora-tls:/tls:ro
      - aurora-memory:/memory:ro
  memory:
    volumes:
      - aurora-memory:/app/data
      - aurora-memory-config:/home/appuser/.basic-memory
  piper:
    volumes:
      - aurora-voice:/data
volumes:
  aurora-state: { name: aurora-state }
  aurora-tls: { name: aurora-tls }
  aurora-memory: { name: aurora-memory }
  aurora-memory-config: { name: aurora-memory-config }
  aurora-voice: { name: aurora-voice }
"@ -Encoding ascii
  Push-Location $dockerDir
  try {
    Log "STEP hub-image"
    Log "building the hub image (a few minutes)"
    if ((Run "docker" @("compose", "build", "hub")) -ne 0) { throw "the hub image did not build" }
    foreach ($v in $volumes) { Run "docker" @("volume", "create", $v) | Out-Null }
    $fr = @("run", "--rm", "-v", "aurora-tls:/tls", "aurora-hub", "python3", "firstrun.py", "--tls", "/tls")
    if ($Https) { $fr += @("--https", $Address) }
    if ((Run "docker" $fr) -ne 0) { throw "the vault key and certificate could not be made" }
    Log "STEP hub-start"
    if ((Run "docker" @("compose", "up", "-d", "--remove-orphans")) -ne 0) { throw "docker compose up failed" }
  } finally { Pop-Location }
  Wait-Code { $ErrorActionPreference = "Continue"; & docker run --rm -v aurora-state:/state aurora-hub cat /state/setup_code.txt 2>$null }
  exit 0
}

# ---- a Windows service ------------------------------------------------------------------------------------------
Stop-Hub
# The hub's ports must be free (with HTTPS the web is 8443 only, without it 8090; devices 8097)
foreach ($p in @($port, 8097)) {
  $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($c) {
    $who = (Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName
    throw "port $p is used by $who (process $($c.OwningProcess)): stop it, or choose $(if ($Https) { 'no HTTPS' } else { 'HTTPS' })"
  }
}
# 1. Python and packages (Aurora's own, as for Aurora PC: in a folder only administrators can change)
# "STEP <key>" lines: AuroraSetup's progress page shows the steps (its own words for each key)
Log "STEP hub-python"
$uv = Join-Path $Prefix "uv.exe"
Copy-Item (Join-Path $Source "uv.exe") $uv -Force
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Prefix "python"
Lock-Cache (Join-Path $logDir "cache")
$env:UV_CACHE_DIR = Join-Path $logDir "cache\uv"
$env:UV_NO_CONFIG = "1"
$env:UV_LINK_MODE = "copy"
$venv = Join-Path $Prefix "venv"
$py = Join-Path $venv "Scripts\python.exe"
# a venv whose Python is gone (a removal stopped half way) is made again
if ((Test-Path $py) -and (Run $py @("-c", "import sys")) -ne 0) {
  Log "the Python environment is broken: made again"
  Remove-Item $venv, (Join-Path $Prefix "python") -Recurse -Force -ErrorAction SilentlyContinue
}
if (-not (Test-Path $py)) {
  Log "Python 3.12 (Aurora's own)"
  if ((Run $uv @("venv", $venv, "--python", "3.12", "--managed-python", "--seed")) -ne 0 -or -not (Test-Path $py)) {
    throw "Python could not be installed"
  }
}
$reqs = Get-Content (Join-Path $Source "requirements.txt") | Where-Object {
  -not ($NoMemory -and $_ -match "^basic-memory") -and -not ($NoVoice -and $_ -match "^wyoming-piper") }
$reqFile = Join-Path $env:TEMP "aurora-hub-requirements.txt"
Set-Content $reqFile $reqs -Encoding ascii
Log "STEP hub-packages"
Log "packages (several minutes the first time)"
if ((Run $uv @("pip", "install", "--python", $py, "-r", $reqFile)) -ne 0) { throw "the packages could not be installed" }
Remove-Item $reqFile -Force

# 2. The code
Log "STEP hub-files"
$app = Join-Path $Prefix "app"
robocopy (Join-Path $Source "hub") $app /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copying the hub failed (robocopy $LASTEXITCODE)" }
$global:LASTEXITCODE = 0

# 3. The data: LocalService (the hub), SYSTEM and administrators only
foreach ($d in "", "state", "tls", "memory", "logs") { New-Item -ItemType Directory -Force (Join-Path $data $d) | Out-Null }
icacls $data /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-19:(OI)(CI)M" | Out-Null
$env:AURORA_DATA = $data
$fr = @((Join-Path $app "firstrun.py"), "--tls", (Join-Path $data "tls"))
if ($Https) { $fr += @("--https", $Address) }
if ((Run $py $fr) -ne 0) { throw "the vault key and certificate could not be made" }
Remove-Item (Join-Path $data "state\setup_code.txt") -Force -ErrorAction SilentlyContinue

# 4. The service (WinSW), as LocalService
Log "STEP hub-start"
New-Item -ItemType Directory -Force (Split-Path $svcExe) | Out-Null
Copy-Item (Join-Path $Source "WinSW-x64.exe") $svcExe -Force
$esc = { param($s) [Security.SecurityElement]::Escape($s) }
@"
<service>
  <id>AuroraHub</id>
  <name>Aurora hub</name>
  <description>Aurora's brain: devices, conversation, memory and plugins.</description>
  <executable>$(& $esc $py)</executable>
  <arguments>main.py</arguments>
  <workingdirectory>$(& $esc $app)</workingdirectory>
  <env name="AURORA_DATA" value="$(& $esc $data)"/>
  <env name="AURORA_MODE" value="service"/>
  <env name="HUB_URL" value="http://${Address}:$port"/>
  <env name="LANGUAGE" value="$Language"/>
  <env name="PYTHONIOENCODING" value="utf-8"/>
  <env name="PYTHONUNBUFFERED" value="1"/>
  <startmode>Automatic</startmode>
  <delayedAutoStart>true</delayedAutoStart>
  <onfailure action="restart" delay="10 sec"/>
  <resetfailure>1 hour</resetfailure>
  <stoptimeout>20 sec</stoptimeout>
  <logpath>$(& $esc (Join-Path $data 'logs'))</logpath>
  <log mode="roll-by-size"><sizeThreshold>10240</sizeThreshold><keepFiles>5</keepFiles></log>
</service>
"@ | Set-Content ([IO.Path]::ChangeExtension($svcExe, ".xml")) -Encoding utf8
if ((Run $svcExe @("install")) -ne 0) { throw "the service could not be installed" }
# LocalService through CIM: Windows PowerShell drops the empty password argument sc.exe needs ("password= ")
$r = Get-CimInstance Win32_Service -Filter "Name='AuroraHub'" |
  Invoke-CimMethod -MethodName Change -Arguments @{ StartName = "NT AUTHORITY\LocalService"; StartPassword = "" }
if ($r.ReturnValue -ne 0) { throw "the service account could not be set ($($r.ReturnValue))" }

# 5. The firewall: the home network may reach the hub (web, devices), public networks may not
New-NetFirewallRule -DisplayName $fwName -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8090, 8443, 8097 `
  -Profile Private, Domain -Program $py -Description "Aurora hub: web (8090/8443) and devices (8097)" | Out-Null

if ((Run $svcExe @("start")) -ne 0) { throw "the service did not start (see $data\logs)" }
Wait-Code { $f = Join-Path $data "state\setup_code.txt"; if (Test-Path $f) { Get-Content $f -Raw } }
Log "installed the Aurora hub as the AuroraHub service"
