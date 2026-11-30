# Build AuroraSetup.exe, the one Windows setup (the hub, Aurora PC, or both):
#
#   powershell -ExecutionPolicy Bypass -File install\windows\build.ps1 [-NoInstaller]
#
# install\windows\dist\payload:
#   hub\          the hub's code, laid out as the Docker image's /app (hub/app + the packages it uses)
#   docker\       docker-compose.yml, .dockerignore and the sources the hub image is built from (Docker mode)
#   pc\           Aurora PC's payload (pc\install\build.ps1 makes it)
#   requirements.txt (the hub's), uv.exe, WinSW-x64.exe, hub.ps1, pair.ps1, vcredist.ps1
# then, with Inno Setup 6, install\windows\dist\AuroraSetup-<version>.exe from AuroraSetup.iss.

param([switch]$NoInstaller)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$repo = Split-Path (Split-Path $here -Parent) -Parent
$dist = Join-Path $here "dist"
$payload = Join-Path $dist "payload"
$cache = Join-Path $here "cache"
if (Test-Path $payload) { Remove-Item $payload -Recurse -Force }
New-Item -ItemType Directory -Force $payload, $cache | Out-Null

# WinSW runs the hub as a Windows service (MIT, github.com/winsw/winsw). Downloaded once, checked by its hash.
$winsw = Join-Path $cache "WinSW-x64.exe"
$winswSha = "05B82D46AD331CC16BDC00DE5C6332C1EF818DF8CEEFCD49C726553209B3A0DA"
if (-not (Test-Path $winsw) -or (Get-FileHash $winsw).Hash -ne $winswSha) {
  Invoke-WebRequest "https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe" -OutFile $winsw -UseBasicParsing
  if ((Get-FileHash $winsw).Hash -ne $winswSha) { Remove-Item $winsw; throw "WinSW-x64.exe does not match its hash" }
}
Copy-Item $winsw $payload

# Aurora PC
& (Join-Path $repo "pc\install\build.ps1") -NoInstaller | Out-Host
Copy-Item (Join-Path $repo "pc\dist\payload") (Join-Path $payload "pc") -Recurse
$version = (Get-Content (Join-Path $payload "pc\app\VERSION") | Select-Object -First 1).Trim()

# The hub, as the image's /app (hub/Dockerfile)
$hub = Join-Path $payload "hub"
Copy-Item (Join-Path $repo "hub\app") $hub -Recurse
Copy-Item (Join-Path $repo "packages\adp\adp") (Join-Path $hub "adp") -Recurse
foreach ($f in "packages\stt\aurora_stt.py", "packages\plugin\aurora_plugin.py", "packages\lang\aurora_lang.py") {
  Copy-Item (Join-Path $repo $f) $hub
}
Copy-Item (Join-Path $repo "packages\lang\locales") (Join-Path $hub "locales") -Recurse
New-Item -ItemType Directory -Force (Join-Path $hub "wakewords") | Out-Null
Get-ChildItem (Join-Path $repo "packages\wakewords") -Include *.onnx, *.tflite, *.json -File -Recurse |
  Copy-Item -Destination (Join-Path $hub "wakewords")
Copy-Item (Join-Path $repo "hub\requirements.txt") $payload
# The hub's pages (web\apps\hud and settings, React). pc\install\build.ps1 above ran npm ci in web\ already.
Push-Location (Join-Path $repo "web")
try {
  & npm run build:hub | Out-Host; if ($LASTEXITCODE) { throw "the hub's pages did not build (web\, npm run build:hub)" }
} finally { Pop-Location }
New-Item -ItemType Directory -Force (Join-Path $hub "web") | Out-Null
foreach ($a in "hud", "settings") { Copy-Item (Join-Path $repo "web\dist\$a") (Join-Path $hub "web\$a") -Recurse }

# Docker mode: what docker compose builds the image from
$docker = Join-Path $payload "docker"
New-Item -ItemType Directory -Force $docker | Out-Null
foreach ($f in "docker-compose.yml", ".dockerignore") { Copy-Item (Join-Path $repo $f) $docker }
robocopy (Join-Path $repo "hub") (Join-Path $docker "hub") /E /XD __pycache__ /XF *.bak* /NFL /NDL /NJH /NJS /NP | Out-Null
foreach ($p in "adp", "stt", "plugin", "lang", "wakewords") {
  robocopy (Join-Path $repo "packages\$p") (Join-Path $docker "packages\$p") /E /XD __pycache__ tests .pytest_cache /NFL /NDL /NJH /NJS /NP | Out-Null
}
# the pages' sources: the image builds them itself (hub/Dockerfile's web stage)
robocopy (Join-Path $repo "web") (Join-Path $docker "web") /E /XD node_modules dist /NFL /NDL /NJH /NJS /NP | Out-Null
$global:LASTEXITCODE = 0

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = Join-Path $env:USERPROFILE ".local\bin\uv.exe" }
if (-not (Test-Path $uv)) { throw "uv.exe not found (https://docs.astral.sh/uv/)" }
Copy-Item $uv $payload -Force
foreach ($f in "hub.ps1", "pair.ps1", "vcredist.ps1", "uninstall.ps1") { Copy-Item (Join-Path $here $f) $payload }
Get-ChildItem $payload -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Write-Output "payload: $payload (Aurora $version)"

$iscc = @((Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source,
          "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if ($NoInstaller) { return }
if (-not $iscc) { throw "Inno Setup 6 not found (jrsoftware.org/isinfo.php)" }
& $iscc "/DAppVersion=$version" "/DPayload=$payload" "/O$dist" (Join-Path $here "AuroraSetup.iss") | Out-Host
if ($LASTEXITCODE -ne 0) { throw "ISCC failed ($LASTEXITCODE)" }
Write-Output "installer: $(Join-Path $dist "AuroraSetup-$version.exe")"
