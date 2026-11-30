# Aurora PC, the machine-wide part (run elevated: the installer does, or by hand for a test):
#
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Source <payload folder> [-Prefix <dir>] [-Uninstall]
#
# The payload folder (build.ps1 makes it) holds app\ (the code), requirements*.txt and uv.exe.
#
# What it does, every step safe to run again (an update runs it too):
#   1. Aurora's own Python and its packages in "C:\Program Files\Aurora PC" (uv; not the Python of the user's own,
#      which sits in a folder the user can write: the SYSTEM helper must never run code a program could replace).
#      An NVIDIA card adds the CUDA libraries speech recognition uses.
#   2. The app's code into Program Files\Aurora PC\app (only administrators can change it).
#   3. The elevated helper (helper.py): a task that runs as SYSTEM from boot, acting only on tickets the hub
#      signed; its keys in %ProgramData%\Aurora\helper, readable by SYSTEM and administrators only.
#   4. The old pieces go: the "Elevated helper" and "Unlock helper" tasks, the UAC prompt moved to the plain
#      desktop for them (put back on the secure desktop).
# The per-user part (starting at sign-in) is user.ps1, run as the user.

param(
  [string]$Source = $PSScriptRoot,
  [string]$Prefix = (Join-Path $env:ProgramFiles "Aurora PC"),
  [switch]$Uninstall
)
$ErrorActionPreference = "Stop"
$data = Join-Path $env:ProgramData "Aurora"
$logFile = Join-Path $data "install.log"
function Log($m) {
  $line = "$(Get-Date -Format s) $m"; Write-Output $line
  # A log that cannot be written (another program holds it) must not stop the install.
  try { Add-Content -Path $logFile -Value $line -Encoding utf8 -ErrorAction Stop } catch { }
}
# A program's output into the log, and its exit code. Windows PowerShell turns every stderr line of a program into
# an error record, and with "Stop" the first one (uv's progress) ended the install (2026-11-19): not here.
function Run([string]$exe, [string[]]$argv) {
  $ErrorActionPreference = "Continue"
  & $exe @argv 2>&1 | ForEach-Object { Log "  $_" } | Out-Host
  return $LASTEXITCODE
}

# Every failure into the log with its line (the installer runs this hidden).
trap { Log "FAILED: $($_.Exception.Message) at line $($_.InvocationInfo.ScriptLineNumber): $($_.InvocationInfo.Line.Trim())"; exit 1 }
Remove-Item (Join-Path $Prefix "installed.ok") -ErrorAction SilentlyContinue
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw "install.ps1 must run as an administrator"
}

# %ProgramData%\Aurora and its helper and cache folders: a standard user may create folders in %ProgramData% first
# and, as their owner, change the ACL back after it is set. Before each is used: a link put in its place is removed
# (only the link), Administrators made the owner (takeown /A takes it even when the user's ACL leaves them out),
# then the ACL set. hub.ps1 does the same for the folder and the cache. Every run (an update too).
function Test-Link([string]$p) {
  (Test-Path -LiteralPath $p) -and [bool]((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)
}
function Test-AdminOwned([string]$p) {
  try { (Get-Acl -LiteralPath $p -ErrorAction Stop).GetOwner([Security.Principal.SecurityIdentifier]).Value -in "S-1-5-32-544", "S-1-5-18" }
  catch { $false }
}
function Lock-Dir([string]$dir, [string[]]$grant, [switch]$Inside) {
  $ErrorActionPreference = "Continue"        # stderr from icacls is not an error here
  if (Test-Link $dir) { cmd /c rmdir "$dir" 2>&1 | Out-Null }
  New-Item -ItemType Directory -Force $dir -ErrorAction Stop | Out-Null
  takeown /F $dir /A 2>&1 | Out-Null
  $all = @(if ($Inside) { "/T" })
  icacls $dir /setowner "*S-1-5-32-544" /C /L /Q @all 2>&1 | Out-Null
  icacls $dir (@("/inheritance:r", "/grant:r") + $grant) 2>&1 | Out-Null
  # what is inside: only what the folder gives (/L: a link inside is changed itself, never followed)
  if ($Inside) { icacls (Join-Path $dir "*") /reset /T /C /L /Q 2>&1 | Out-Null }
}
# uv's downloads: a folder a user made first is thrown away before uv uses it (rd never follows a link)
function Lock-Cache([string]$dir) {
  $ErrorActionPreference = "Continue"
  foreach ($d in $dir, (Join-Path $dir "uv")) {
    if (Test-Link $d) { cmd /c rmdir "$d" 2>&1 | Out-Null }
    elseif ((Test-Path -LiteralPath $d) -and -not (Test-AdminOwned $d)) { cmd /c rd /s /q "$d" 2>&1 | Out-Null }
  }
  Lock-Dir $dir @("*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F")
}
# Users may read (update.ps1 shows install.log), not create
Lock-Dir $data @("*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-32-545:(OI)(CI)RX")

$taskPath = "\Aurora\"
$helperTask = "Helper"

function Remove-OldPieces {
  foreach ($t in "Elevated helper", "Unlock helper") {
    if (Get-ScheduledTask -TaskPath $taskPath -TaskName $t -ErrorAction SilentlyContinue) {
      Unregister-ScheduledTask -TaskPath $taskPath -TaskName $t -Confirm:$false
      Log "removed the old task $t"
      if ($t -eq "Elevated helper") {
        # The old helper moved the UAC prompt to the plain desktop; the new one answers it on the secure desktop.
        # Only the value, never New-Item -Force on this key (it once wiped the whole UAC policy key).
        $pol = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System"
        if ((Get-ItemProperty -Path $pol -Name PromptOnSecureDesktop -ErrorAction SilentlyContinue).PromptOnSecureDesktop -eq 0) {
          Set-ItemProperty -Path $pol -Name PromptOnSecureDesktop -Value 1 -Type DWord
          Log "the UAC prompt is on the secure desktop again"
        }
      }
    }
  }
}

if ($Uninstall) {
  if (Get-ScheduledTask -TaskPath $taskPath -TaskName $helperTask -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskPath $taskPath -TaskName $helperTask -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskPath $taskPath -TaskName $helperTask -Confirm:$false
  }
  Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($Prefix.ToLower()) } |
    ForEach-Object { taskkill /PID $_.ProcessId /T /F | Out-Null }
  Remove-OldPieces
  Remove-Item (Join-Path $data "helper") -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item (Join-Path $data "cache") -Recurse -Force -ErrorAction SilentlyContinue
  foreach ($d in "app", "venv", "python") { Remove-Item (Join-Path $Prefix $d) -Recurse -Force -ErrorAction SilentlyContinue }
  Log "uninstalled (the users' own folders, %LOCALAPPDATA%\Aurora, are kept)"
  exit 0
}

# 1. Python and packages ---------------------------------------------------------------------------------------
# "STEP <key>" lines: AuroraSetup's progress page shows the steps (its own words for each key)
Log "STEP pc-python"
New-Item -ItemType Directory -Force $Prefix | Out-Null
$uv = Join-Path $Prefix "uv.exe"
$uvNew = Join-Path $Source "uv.exe"
if (-not (Test-Path $uv) -or (Get-FileHash $uv).Hash -ne (Get-FileHash $uvNew).Hash) {
  foreach ($i in 1..10) {          # the antivirus may hold a file it just saw for a moment
    try { Copy-Item $uvNew $uv -Force; break } catch { if ($i -eq 10) { throw }; Start-Sleep -Seconds 2 }
  }
}
# A run stopped half way leaves uv's lock and a half-made Python behind.
$pyDir = Join-Path $Prefix "python"
if ((Test-Path (Join-Path $pyDir ".lock")) -and -not (Test-Path (Join-Path $Prefix "venv\Scripts\python.exe"))) {
  Remove-Item $pyDir -Recurse -Force -ErrorAction SilentlyContinue
}
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Prefix "python"
Lock-Cache (Join-Path $data "cache")          # before uv uses it, not after
$env:UV_CACHE_DIR = Join-Path $data "cache\uv"
$env:UV_NO_CONFIG = "1"
$env:UV_LINK_MODE = "copy"
$venv = Join-Path $Prefix "venv"
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
  Log "Python 3.12 (Aurora's own) into $($env:UV_PYTHON_INSTALL_DIR)"
  $rc = Run $uv @("venv", $venv, "--python", "3.12", "--managed-python", "--seed")
  if ($rc -ne 0 -or -not (Test-Path $py)) { throw "Python could not be installed (uv venv: $rc)" }
}

$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name })
$nvidia = [bool]($gpus | Where-Object { $_ -match "NVIDIA" })
Log "graphics: $($gpus -join ', ')$(if ($nvidia) { ' (CUDA libraries for speech recognition)' })"
$reqs = @("-r", (Join-Path $Source "requirements.txt"))
if ($nvidia) { $reqs += @("-r", (Join-Path $Source "requirements-cuda.txt")) }
Log "STEP pc-packages$(if ($nvidia) { '-cuda' })"
Log "packages$(if ($nvidia) { ' with the graphics card''s CUDA libraries for speech recognition (about 2 GB the first time)' })"
$rc = Run $uv (@("pip", "install", "--python", $py) + $reqs)
if ($rc -ne 0) { throw "the packages could not be installed (uv pip: $rc)" }

# The venv's pythonw.exe from uv is a console program (the same launcher as python.exe): every start opened a
# console, a Windows Terminal window that stayed while the app ran (2026-11-19). The base Python's own pythonw
# (GUI) with its DLLs in Scripts\ works as the venv's (Python finds ..\pyvenv.cfg itself).
$base = (Get-Content (Join-Path $venv "pyvenv.cfg") | Where-Object { $_ -match "^home\s*=" }) -replace "^home\s*=\s*", ""
$scripts = Join-Path $venv "Scripts"
foreach ($f in "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll") {
  $src = Join-Path $base.Trim() $f
  $dst = Join-Path $scripts $f
  if (-not (Test-Path $src)) { continue }
  if ((Test-Path $dst) -and (Get-FileHash $dst).Hash -eq (Get-FileHash $src).Hash) { continue }
  if (Test-Path $dst) {       # a running program's file cannot be replaced, but it can be renamed away
    $old = "$dst.old"
    Remove-Item $old -Force -ErrorAction SilentlyContinue
    Rename-Item $dst (Split-Path $old -Leaf)
  }
  Copy-Item $src $dst
}
Get-ChildItem $scripts -Filter "*.old" | Remove-Item -Force -ErrorAction SilentlyContinue
Log "pythonw.exe without a console window"

# 2. The code ---------------------------------------------------------------------------------------------------
Log "STEP pc-files"
$app = Join-Path $Prefix "app"
Log "the app into $app"
robocopy (Join-Path $Source "app") $app /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copying the app failed (robocopy $LASTEXITCODE)" }
$global:LASTEXITCODE = 0
$version = (Get-Content (Join-Path $app "VERSION") -ErrorAction SilentlyContinue | Select-Object -First 1)

# 3. The elevated helper ---------------------------------------------------------------------------------------
$helperDir = Join-Path $data "helper"
# SYSTEM and administrators only, nothing inherited: its private key and the hub's pinned ticket key live here.
Lock-Dir $helperDir @("*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F") -Inside
$pyw = Join-Path $venv "Scripts\pythonw.exe"
$a = New-ScheduledTaskAction -Execute $pyw -Argument "`"$app\helper.py`" serve" -WorkingDirectory $app
$t = New-ScheduledTaskTrigger -AtStartup
$p = New-ScheduledTaskPrincipal -UserId "S-1-5-18" -LogonType ServiceAccount -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
       -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -StartWhenAvailable
if (Get-ScheduledTask -TaskPath $taskPath -TaskName $helperTask -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskPath $taskPath -TaskName $helperTask -ErrorAction SilentlyContinue
}
Register-ScheduledTask -TaskPath $taskPath -TaskName $helperTask -Action $a -Trigger $t -Principal $p -Settings $s `
  -Description "Aurora PC: elevated actions (UAC approval, typing into elevated windows, the lock screen), on tickets the hub signed" -Force | Out-Null
Start-ScheduledTask -TaskPath $taskPath -TaskName $helperTask
Log "the helper task runs as SYSTEM"

# 4. Old pieces -------------------------------------------------------------------------------------------------
Remove-OldPieces

@{ version = $version; python = (& $py -c "import sys; print(sys.version.split()[0])"); nvidia = $nvidia; gpus = $gpus;
   at = (Get-Date -Format s) } | ConvertTo-Json | Set-Content (Join-Path $Prefix "install.json") -Encoding utf8
# user.ps1 runs only after this: it stops and restarts the app, so never on a broken install.
Set-Content (Join-Path $Prefix "installed.ok") $version -Encoding ascii
Log "installed Aurora PC $version"
