# Build Aurora PC's payload from this repository (AuroraSetup.exe takes it):
#
#   powershell -ExecutionPolicy Bypass -File pc\install\build.ps1
#
# 1. pc\dist\payload: app\ (the PC code, its plugins, the page built from web\apps\pc, the adp package, speech
#    recognition, VERSION),
#    requirements*.txt, install.ps1, user.ps1 and uv.exe (the only binary: Python and the packages are
#    downloaded at install time, so the installer stays small).
# 2. AuroraSetup.exe (install\windows\build.ps1) puts this payload next to the hub's.

param([switch]$NoInstaller)     # kept for pc\update.ps1: this script only makes the payload now
$ErrorActionPreference = "Stop"
$pc = Split-Path $PSScriptRoot -Parent
$repo = Split-Path $pc -Parent
$dist = Join-Path $pc "dist"
$payload = Join-Path $dist "payload"
$app = Join-Path $payload "app"
if (Test-Path $payload) { Remove-Item $payload -Recurse -Force }
New-Item -ItemType Directory -Force $app | Out-Null

foreach ($f in Get-ChildItem (Join-Path $pc "*.py")) { Copy-Item $f.FullName $app }
Copy-Item (Join-Path $pc "PLUGINS.md") $app
foreach ($d in "plugins", "voices", "engines") { Copy-Item (Join-Path $pc $d) (Join-Path $app $d) -Recurse }
# the page: web\ (React) built here, so building needs Node.js; the installed app only serves the files
$web = Join-Path $repo "web"
Push-Location $web
try {
  if (-not (Test-Path (Join-Path $web "node_modules"))) { & npm ci --no-audit --no-fund | Out-Host; if ($LASTEXITCODE) { throw "npm ci failed" } }
  & npm run build:pc | Out-Host; if ($LASTEXITCODE) { throw "the page did not build (web\, npm run build:pc)" }
} finally { Pop-Location }
Copy-Item (Join-Path $web "dist\pc") (Join-Path $app "web") -Recurse
Copy-Item (Join-Path $repo "packages\adp\adp") (Join-Path $app "adp") -Recurse
Copy-Item (Join-Path $repo "packages\stt\aurora_stt.py") $app
Copy-Item (Join-Path $repo "packages\plugin\aurora_plugin.py") $app
Copy-Item (Join-Path $repo "packages\lang\aurora_lang.py") $app
Copy-Item (Join-Path $repo "packages\lang\locales") (Join-Path $app "locales") -Recurse
Copy-Item (Join-Path $repo "packages\wakewords") (Join-Path $app "wakewords") -Recurse
New-Item -ItemType Directory -Force (Join-Path $app "install") | Out-Null
Copy-Item (Join-Path $PSScriptRoot "user.ps1") (Join-Path $app "install")
Get-ChildItem $app -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force

$version = (Select-String -Path (Join-Path $pc "agent.py") -Pattern '^VERSION = "([^"]+)"').Matches[0].Groups[1].Value
Set-Content (Join-Path $app "VERSION") $version -Encoding ascii

foreach ($f in "requirements.txt", "requirements-cuda.txt", "install.ps1", "user.ps1") {
  Copy-Item (Join-Path $PSScriptRoot $f) $payload
}
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = Join-Path $env:USERPROFILE ".local\bin\uv.exe" }
if (-not (Test-Path $uv)) { throw "uv.exe not found (https://docs.astral.sh/uv/)" }
Copy-Item $uv (Join-Path $payload "uv.exe")
Write-Output "payload: $payload (Aurora PC $version)"
# The installer (AuroraSetup.exe: the hub, this PC, or both) is built by install\windows/build.ps1 from this payload.
