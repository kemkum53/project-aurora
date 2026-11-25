"""Wake-on-LAN readiness of this PC: whether the hub can turn it on over the network, and the settings
that can be fixed from here (one elevated PowerShell run, Windows asks for permission).

Checked: the network card that reaches the hub is wired (Wi-Fi cards rarely wake), the card wakes on a
magic packet (and from shutdown where the driver has that setting), the card may wake the computer, and
Windows' Fast Startup is off (with it, "shut down" is a hibernation the card does not wake from). The
BIOS setting (Wake on LAN, Power on by PCI-E, ErP off) cannot be read from Windows: it stays a manual step.
"""
import base64
import json
import logging
import subprocess
import time

from common import ps_quote

log = logging.getLogger("wol")

STATUS_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ip = Get-NetIPAddress -AddressFamily IPv4 -IPAddress '__IP__'
$a = Get-NetAdapter -InterfaceIndex $ip.InterfaceIndex
$adv = @(Get-NetAdapterAdvancedProperty -Name $a.Name | Where-Object { $_.RegistryKeyword -in '*WakeOnMagicPacket','S5WakeOnLan','WakeOnLink' } |
  ForEach-Object { @{ key = $_.RegistryKeyword; value = $_.DisplayValue; reg = "$($_.RegistryValue)" } })
$armed = @(powercfg /devicequery wake_armed)
$hb = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power').HiberbootEnabled
@{ name = $a.Name; description = $a.InterfaceDescription; mac = $a.MacAddress; media = "$($a.PhysicalMediaType)";
   advanced = $adv; armed = ($armed -contains $a.InterfaceDescription); fast_startup = ($hb -eq 1) } | ConvertTo-Json -Depth 4 -Compress
"""

FIX_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$a = Get-NetAdapter -Name '__NAME__'
foreach ($k in '*WakeOnMagicPacket','S5WakeOnLan') {
  if (Get-NetAdapterAdvancedProperty -Name $a.Name -RegistryKeyword $k) { Set-NetAdapterAdvancedProperty -Name $a.Name -RegistryKeyword $k -RegistryValue 1 -NoRestart }
}
powercfg /deviceenablewake "$($a.InterfaceDescription)"
Set-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' -Name HiberbootEnabled -Value 0 -Type DWord
"""

_cache = {"at": 0.0, "value": None}


def _ps(script, timeout=30):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stdout.strip()


def status(ip, fresh=False):
    """{"ready": bool, "adapter": ..., "checks": [{"id", "title", "ok", "fix"}], "manual": [...]}.
    ip: this PC's address toward the hub. Cached for an hour (the heartbeat asks)."""
    if not fresh and _cache["value"] and time.time() - _cache["at"] < 3600:
        return _cache["value"]
    try:
        raw = json.loads(_ps(STATUS_PS.replace("__IP__", ip)) or "{}")
    except (ValueError, subprocess.SubprocessError, OSError) as e:
        log.warning("wake-on-lan status: %s", e)
        raw = {}
    if not raw.get("name"):
        out = {"ready": False, "adapter": None, "checks": [], "error": "No network adapter connected to the hub was found"}
    else:
        adv = {x["key"]: x.get("reg") == "1" for x in raw.get("advanced") or []}
        wired = "802.3" in raw.get("media", "")
        checks = [
            {"id": "wired", "title": "Wired connection", "ok": wired, "fix": False},
            {"id": "magic", "title": "The network adapter wakes on a Magic Packet", "ok": adv.get("*WakeOnMagicPacket", True), "fix": True},
            {"id": "armed", "title": "The network adapter can wake the PC", "ok": bool(raw.get("armed")), "fix": True},
            {"id": "fast", "title": "Fast Startup is off", "ok": not raw.get("fast_startup"), "fix": True},
        ]
        if "S5WakeOnLan" in adv:
            checks.insert(2, {"id": "s5", "title": "Also wakes when shut down", "ok": adv["S5WakeOnLan"], "fix": True})
        out = {"ready": all(c["ok"] for c in checks), "checks": checks,
               "adapter": {"name": raw["name"], "description": raw.get("description"), "mac": raw.get("mac")}}
    out["manual"] = ["In the BIOS, Wake on LAN (Power On by PCI-E) must be on and ErP off. I cannot read this from Windows."]
    _cache.update(at=time.time(), value=out)
    return out


def fix(ip):
    """Apply the fixable settings in one elevated PowerShell run (UAC prompt), then check again."""
    st = status(ip, fresh=True)
    if not st.get("adapter"):
        return st
    script = FIX_PS.replace("__NAME__", ps_quote(st["adapter"]["name"]))
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    launcher = ("Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden "
                f"-ArgumentList '-NoProfile','-EncodedCommand','{encoded}'")
    try:
        _ps(launcher, timeout=180)
    except subprocess.SubprocessError as e:
        log.warning("wake-on-lan fix: %s", e)
    out = status(ip, fresh=True)
    log.info("wake-on-lan fix: ready %s", out["ready"])
    return out
