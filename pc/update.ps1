# Update Aurora PC on this computer from this repository (a developer's update; users get updates from the hub):
#
#   powershell -ExecutionPolicy Bypass -File pc\update.ps1
#
# The app is installed in Program Files (pc\install: install.ps1 + user.ps1), which only administrators may
# change, so this builds the installer's payload, runs install.ps1 elevated (one Windows prompt) and then user.ps1,
# which restarts the app. Settings, the device key and the user's plugins (%LOCALAPPDATA%\Aurora) are kept.
# Check first that no task runs on this PC: the app is stopped.

$ErrorActionPreference = "Stop"
$install = Join-Path $PSScriptRoot "install"
& (Join-Path $install "build.ps1") -NoInstaller | Out-Host
$payload = Join-Path $PSScriptRoot "dist\payload"
$prefix = Join-Path $env:ProgramFiles "Aurora PC"
$p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList @(
  "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$payload\install.ps1`"", "-Source", "`"$payload`"", "-Prefix", "`"$prefix`"")
if ($p.ExitCode -ne 0) {
  Get-Content (Join-Path $env:ProgramData "Aurora\install.log") -Tail 5 | Out-Host
  throw "install.ps1 failed ($($p.ExitCode))"
}
& (Join-Path $payload "user.ps1") -Prefix $prefix | Out-Host
Write-Output "updated Aurora PC in $prefix"
