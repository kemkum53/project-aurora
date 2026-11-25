# Aurora PC, the part for the signed-in user (the installer runs it as the user after install.ps1):
#
#   powershell -ExecutionPolicy Bypass -File user.ps1 [-Prefix <dir>] [-NoStart] [-PairHub 127.0.0.1]
#
#   1. Stops the app. The user's Aurora folder is %LOCALAPPDATA%\Aurora: settings, the device key, plugins, logs,
#      models, tasks.
#   2. Starts at sign-in from Program Files (the "Aurora PC" Run value).
#   3. Starts the app. -PairHub: the hub installed on this computer (AuroraSetup "hub and this PC"): the app asks it
#      to pair at start, and the setup approves the request (pair.ps1).

param(
  [string]$Prefix = (Join-Path $env:ProgramFiles "Aurora PC"),
  [switch]$NoStart,
  [string]$PairHub = ""
)
$ErrorActionPreference = "Stop"
$new = Join-Path $env:LOCALAPPDATA "Aurora"
$pyw = Join-Path $Prefix "venv\Scripts\pythonw.exe"
$agent = Join-Path $Prefix "app\run.py"        # starts agent.py, and again if it stops on its own
# Nothing is stopped unless the machine-wide part finished (install.ps1 writes installed.ok last).
if (-not (Test-Path (Join-Path $Prefix "installed.ok")) -or -not (Test-Path $pyw)) {
  throw "Aurora PC is not installed in $Prefix (install.ps1 did not finish): nothing was changed"
}
New-Item -ItemType Directory -Force $new | Out-Null
$logFile = Join-Path $new "install.log"
function Log($m) {
  $line = "$(Get-Date -Format s) $m"; Write-Output $line
  # A log that cannot be written (another program holds it) must not stop the install.
  try { Add-Content -Path $logFile -Value $line -Encoding utf8 -ErrorAction Stop } catch { }
}

# 1. Stop the app, wherever it runs from -------------------------------------------------------------------------
$roots = @($Prefix, $new)
$procs = @(Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
  Where-Object { $cl = "$($_.CommandLine) $($_.ExecutablePath)".ToLower()
                 $ours = [bool]($roots | Where-Object { $cl.Contains($_.ToLower()) })
                 $ours -and ($cl.Contains("agent.py") -or $cl.Contains("run.py")) })
foreach ($p in $procs | Where-Object { $procs.ProcessId -notcontains $_.ParentProcessId }) {
  Log "stopping $($p.Name) $($p.ProcessId)"
  taskkill /PID $p.ProcessId /T /F | Out-Null
}
if ($procs) { Start-Sleep -Seconds 2 }

# 2. Start at sign-in --------------------------------------------------------------------------------------------
$run = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
Set-ItemProperty -Path $run -Name "Aurora PC" -Value "`"$pyw`" `"$agent`""

if ($PairHub) {           # read once by the app at its next start (agent.py: adp_pair_now)
  # with the app's Python: a JSON round trip through PowerShell changes lists and empty objects in the settings
  $py = Join-Path $Prefix "venv\Scripts\python.exe"
  $code = "import json,pathlib,sys; p=pathlib.Path(sys.argv[1]); c=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}; " +
          "c['adp_pair_now']=sys.argv[2]; p.write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding='utf-8')"
  & $py -c $code (Join-Path $new "config.json") $PairHub
  if ($LASTEXITCODE -ne 0) { throw "the pairing request could not be saved" }
  Log "will pair with the hub on $PairHub"
}

# 3. Start -------------------------------------------------------------------------------------------------------
if (-not $NoStart) {
  # Through WMI, not Start-Process: a child of this PowerShell kept its console open (with Windows Terminal as the
  # default terminal the installer's hidden PowerShell got a visible tab that stayed until the app ended, 2026-11-19).
  $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine = "`"$pyw`" `"$agent`""; CurrentDirectory = (Join-Path $Prefix "app") }
  Log "Aurora PC started (pid $($r.ProcessId), result $($r.ReturnValue))"
}
