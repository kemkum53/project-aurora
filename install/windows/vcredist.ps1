# The Microsoft Visual C++ runtime (2015-2022, x64): speech recognition's ctranslate2.dll needs its MSVCP140.dll,
# which Python does not bring and a clean Windows does not have. AuroraSetup runs this elevated before the hub and
# Aurora PC; it downloads Microsoft's installer only when the runtime is missing and checks its signature.
#
#   powershell -ExecutionPolicy Bypass -File vcredist.ps1

$ErrorActionPreference = "Stop"
$logDir = Join-Path $env:ProgramData "Aurora"
New-Item -ItemType Directory -Force $logDir | Out-Null
$logFile = Join-Path $logDir "install.log"
function Log($m) {
  $line = "$(Get-Date -Format s) vcredist: $m"; Write-Output $line
  try { Add-Content -Path $logFile -Value $line -Encoding utf8 -ErrorAction Stop } catch { }
}

$key = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\X64" -ErrorAction SilentlyContinue
if ($key -and $key.Installed -eq 1 -and (Test-Path (Join-Path $env:SystemRoot "System32\msvcp140.dll"))) {
  Log "the Visual C++ runtime $($key.Version) is here"; exit 0
}

$exe = Join-Path $env:TEMP "aurora_vc_redist.x64.exe"
try {
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  Log "downloading the Visual C++ runtime from Microsoft (25 MB)"
  $ProgressPreference = "SilentlyContinue"     # Windows PowerShell's progress bar makes a download many times slower
  Invoke-WebRequest "https://aka.ms/vs/17/release/vc_redist.x64.exe" -OutFile $exe -UseBasicParsing
  $sig = Get-AuthenticodeSignature $exe
  if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "O=Microsoft Corporation") {
    throw "the download is not signed by Microsoft ($($sig.Status))"
  }
  Log "installing it (a minute or two)"
  $p = Start-Process $exe -ArgumentList "/install", "/quiet", "/norestart" -Wait -PassThru
  # 3010: installed, a restart finishes it; 1638: a newer one is installed
  if ($p.ExitCode -notin 0, 3010, 1638) { throw "its installer ended with $($p.ExitCode)" }
  Log "installed the Visual C++ runtime ($($p.ExitCode))"
} catch {
  # Not fatal: everything but speech recognition works without it.
  Log "could not install the Visual C++ runtime: $_ (speech recognition will not load; install it from https://aka.ms/vs/17/release/vc_redist.x64.exe)"
} finally {
  Remove-Item $exe -ErrorAction SilentlyContinue
}
