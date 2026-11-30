# Removes one part of Aurora: "Aurora Hub" or "Aurora PC", each its own entry under Settings > Apps (AuroraSetup.iss
# writes them; the setup's own "Aurora" entry is hidden). The last part removed also runs the setup's uninstaller,
# which takes the rest (the setup's files in Program Files\Aurora).
#
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Part hub|pc [-Quiet] [-Purge]
#
# Not elevated (Settings > Apps starts it as the user): it asks for administrator rights itself. -Quiet asks nothing
# and keeps the data unless -Purge.

param(
  [ValidateSet("hub", "pc")][string]$Part = "pc",
  [switch]$Quiet,
  [switch]$Purge
)
$ErrorActionPreference = "Continue"
$here = $PSScriptRoot
$tr = (Get-UICulture).TwoLetterISOLanguageName -eq "tr"
function T($en, $trText) { if ($tr) { $trText } else { $en } }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  $a = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", "`"$PSCommandPath`"", "-Part", $Part)
  if ($Quiet) { $a += "-Quiet" }; if ($Purge) { $a += "-Purge" }
  try { Start-Process powershell.exe -Verb RunAs -ArgumentList $a -Wait } catch { }    # "No" on the UAC prompt: nothing
  exit 0
}

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$name = if ($Part -eq "hub") { "Aurora Hub" } else { "Aurora PC" }
$arp = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
$hubPrefix = Join-Path $env:ProgramFiles "Aurora Hub"
$pcPrefix = Join-Path $env:ProgramFiles "Aurora PC"

if (-not $Quiet) {
  $what = if ($Part -eq "hub") {
    T "Aurora Hub (Aurora's brain) is removed from this computer. Phones, PCs and satellites that use it stop working until a hub runs again." `
      "Aurora Hub (Aurora'nın beyni) bu bilgisayardan kaldırılacak. Onu kullanan telefon, PC ve uydu cihazlar, yeniden bir hub çalışana kadar çalışmaz."
  } else {
    T "Aurora PC is removed from this computer. Its settings in your user folder stay." `
      "Aurora PC bu bilgisayardan kaldırılacak. Kullanıcı klasörünüzdeki ayarları kalır."
  }
  $r = [Windows.Forms.MessageBox]::Show($what, (T "Remove $name" "$name kaldırılsın mı"), "OKCancel", "Question")
  if ($r -ne "OK") { exit 0 }
  if ($Part -eq "hub") {
    $r = [Windows.Forms.MessageBox]::Show(
      (T "Delete Aurora's data too (settings, memory, devices and the vault)?`n`nNo keeps it for a new install." `
         "Aurora'nın verileri de silinsin mi (ayarlar, hafıza, cihazlar ve kasa)?`n`nHayır derseniz yeni bir kurulum için saklanır."),
      $name, "YesNo", "Warning", "Button2")
    $Purge = $r -eq "Yes"
  }
}

# The work, in a hidden PowerShell while a small window says what happens (the hub's removal takes a while)
$cmd = if ($Part -eq "hub") {
  "& '$here\hub.ps1' -Uninstall -Prefix '$hubPrefix'$(if ($Purge) { ' -Purge' })"
} else {
  @"
& '$here\pc\install.ps1' -Uninstall -Prefix '$pcPrefix'
foreach (`$f in 'python', 'venv', 'app') { Remove-Item (Join-Path '$pcPrefix' `$f) -Recurse -Force -ErrorAction SilentlyContinue }
foreach (`$f in 'uv.exe', 'install.json', 'installed.ok') { Remove-Item (Join-Path '$pcPrefix' `$f) -Force -ErrorAction SilentlyContinue }
Remove-Item '$pcPrefix' -ErrorAction SilentlyContinue
Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'Aurora PC' -ErrorAction SilentlyContinue
Remove-Item (Join-Path ([Environment]::GetFolderPath('Programs')) 'Aurora PC.url') -Force -ErrorAction SilentlyContinue
"@
}
$job = Start-Process powershell.exe -WindowStyle Hidden -PassThru -ArgumentList @(
  "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $cmd)

if (-not $Quiet) {
  $form = New-Object Windows.Forms.Form
  $form.Text = $name; $form.Width = 420; $form.Height = 150; $form.FormBorderStyle = "FixedDialog"
  $form.StartPosition = "CenterScreen"; $form.MaximizeBox = $false; $form.MinimizeBox = $false; $form.ControlBox = $false
  $label = New-Object Windows.Forms.Label
  $label.Text = T "Removing $name..." "$name kaldırılıyor..."
  $label.SetBounds(20, 20, 370, 24)
  $bar = New-Object Windows.Forms.ProgressBar
  $bar.Style = "Marquee"; $bar.SetBounds(20, 56, 365, 18)
  $form.Controls.AddRange(@($label, $bar))
  $timer = New-Object Windows.Forms.Timer
  $timer.Interval = 300
  $timer.Add_Tick({ if ($job.HasExited) { $timer.Stop(); $form.Close() } })
  $form.Add_Shown({ $timer.Start() })
  [void]$form.ShowDialog()
}
$job.WaitForExit()
Remove-Item (Join-Path $arp $(if ($Part -eq "hub") { "AuroraHub" } else { "AuroraPC" })) -Recurse -Force -ErrorAction SilentlyContinue

# The last part gone: the setup's own uninstaller takes the rest (it runs nothing again: both entries are gone)
$other = Join-Path $arp $(if ($Part -eq "hub") { "AuroraPC" } else { "AuroraHub" })
if (-not (Test-Path $other)) {
  $inno = Get-ItemProperty (Join-Path $arp "{E5D715BF-3E0B-4485-80BD-6E53D7F80EDF}_is1") -ErrorAction SilentlyContinue
  if ($inno -and $inno.UninstallString) {
    $exe = $inno.UninstallString.Trim('"')
    if (Test-Path $exe) { Start-Process $exe -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" }
  }
}
if (-not $Quiet) {
  [void][Windows.Forms.MessageBox]::Show((T "$name is removed." "$name kaldırıldı."), $name, "OK", "Information")
}
