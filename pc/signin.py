"""Signing in by itself at start-up (Connection > Elevated rights > "Sign in by itself when Aurora turns the PC on"):
a small companion to `elevated.py`, off until the user turns it on.

The screen in front of a restart is the lock screen, and it lives in another session than Aurora: keystrokes
sent from here never reach it, so Aurora cannot type the PIN there. What works is Windows signing in by
itself, and the safe way to set that up is Sysinternals' Autologon: it keeps the password in Windows' own
encrypted store (the LSA secret DefaultPassword) instead of the registry. It is downloaded once, on the
machine, when the switch is turned on, and the companion is removed again on off.

The password must be the account's Windows password. A Windows Hello PIN is device bound and `LogonUser`
refuses it, so the switch is only offered for a vault entry Windows accepts.
"""

import json
import logging
import os
import pathlib
import subprocess
import tempfile
import urllib.request
import zipfile

from elevated import LSA_UNICODE_STRING, _account, _logon_ok, _lsa_store, _ps, NO_WINDOW

log = logging.getLogger("signin")

AUTOLOGON_URL = "https://live.sysinternals.com/Autologon64.exe"
WINLOGON = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
PASSWORDLESS = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\PasswordLess\Device"
DEFAULT_PASSWORD = "DefaultPassword"


def _set(name, value, kind="String"):
    # Not `New-Item -Force`: on an existing key it recreates it empty (it wiped the UAC policy key, 2026-11-15).
    _ps(f"if (-not (Test-Path 'HKLM:\\{WINLOGON}')) {{ New-Item -Path 'HKLM:\\{WINLOGON}' | Out-Null }}; "
        f"Set-ItemProperty -Path 'HKLM:\\{WINLOGON}' -Name {name} -Value '{value}' -Type {kind}")


def _signed_by_microsoft(path):
    """Authenticode: a valid signature whose signer is Microsoft (Sysinternals ships signed by Microsoft)."""
    out = _ps("$s = Get-AuthenticodeSignature -LiteralPath '" + str(path).replace("'", "''") + "'; "
              "\"$($s.Status)|$($s.SignerCertificate.Subject)\"")
    status, _, subject = out.partition("|")
    return status == "Valid" and "O=Microsoft Corporation" in subject


def _autologon_exe():
    """Autologon64.exe from Sysinternals, downloaded once into the app's own folder. It runs with the
    account's password, so it is used only with a valid Microsoft signature (checked every time)."""
    from elevated import APP
    exe = APP / "Autologon64.exe"
    if exe.is_file():
        if _signed_by_microsoft(exe):
            return exe
        log.warning("Autologon64.exe is not signed by Microsoft: downloading it again")
        exe.unlink()
    with urllib.request.urlopen(AUTOLOGON_URL, timeout=60) as r:
        data = r.read()
    tmp = pathlib.Path(tempfile.gettempdir()) / "autologon-download"
    tmp.write_bytes(data)
    if zipfile.is_zipfile(tmp):                     # newer packages ship it zipped
        with zipfile.ZipFile(tmp) as z:
            for name in z.namelist():
                if name.lower().endswith(".exe"):
                    exe.write_bytes(z.read(name))
                    break
        tmp.unlink()
    else:
        exe.write_bytes(tmp.read_bytes())
        tmp.unlink()
    if not exe.is_file():
        raise OSError("Autologon64.exe could not be unpacked")
    if not _signed_by_microsoft(exe):
        exe.unlink()
        raise OSError("the downloaded Autologon64.exe has no valid Microsoft signature")
    return exe


def install(user, password):
    """Hand the sign-in to Autologon: it checks the password and stores it in Windows' encrypted store."""
    exe = _autologon_exe()
    # /accepteula first run, then the real call; the password on the command line is fine, it is ours
    r = subprocess.run([str(exe), "/accepteula"], capture_output=True, creationflags=NO_WINDOW)
    out = subprocess.run([str(exe), user, os.environ.get("USERDOMAIN", "") or ".", password],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         creationflags=NO_WINDOW, timeout=120)
    ok = str(_read_winlogon("AutoAdminLogon")) == "1"
    if not ok:
        raise OSError((out.stdout + out.stderr).strip()[-300:] or "Autologon did not take")
    log.info("autologon installed for %s", user)


def _read_winlogon(name):
    from elevated import _reg
    return _reg(WINLOGON, name, "")


def remove():
    """Back to manual sign-in."""
    _set("AutoAdminLogon", "0")
    try:
        _lsa_store(DEFAULT_PASSWORD, None)
    except OSError as e:
        log.warning("DefaultPassword could not be cleared: %s", e)
    for name in ("DefaultUserName", "DefaultDomainName", "DefaultPassword"):
        _ps(f"Remove-ItemProperty -Path 'HKLM:\\{WINLOGON}' -Name {name} -ErrorAction SilentlyContinue")
    log.info("autologon removed")


def passwordless():
    """Windows' "only Windows Hello" sign-in hides the password option and blocks autologon; its value is kept
    so switching off can put it back."""
    from elevated import _reg
    return int(_reg(PASSWORDLESS, "DevicePasswordLessBuildVersion", 2))


def set_passwordless(value):
    _ps(f"if (-not (Test-Path 'HKLM:\\{PASSWORDLESS}')) {{ New-Item -Path 'HKLM:\\{PASSWORDLESS}' | Out-Null }}; "
        f"Set-ItemProperty -Path 'HKLM:\\{PASSWORDLESS}' -Name DevicePasswordLessBuildVersion -Value {int(value)} -Type DWord")


def is_on():
    return str(_read_winlogon("AutoAdminLogon")) == "1" and bool(_read_winlogon("DefaultUserName"))


def user():
    return _read_winlogon("DefaultUserName") if is_on() else ""


def enable(secret_name):
    """The switch. The password is checked first, so a wrong entry costs no restart to find out."""
    from elevated import _hub_secret
    try:
        password = _hub_secret(secret_name)
    except Exception:
        return {"error": f"No '{secret_name}' in the vault"}
    user_name, domain = _account()
    if not _logon_ok(user_name, domain, password):
        return {"error": f"'{secret_name}' in the vault is not this account's Windows password. A PIN is tied to the device, "
                         f"so a Windows Hello PIN does not work here; the Microsoft account password is needed."}
    set_passwordless(0)
    try:
        install(user_name, password)
    except (OSError, subprocess.SubprocessError, urllib.error.URLError) as e:
        return {"error": f"Automatic sign-in could not be set up: {e}"}
    return {"done": "autologon"}


def disable(restore_passwordless=None):
    remove()
    if restore_passwordless is not None:
        set_passwordless(restore_passwordless)
    return {"done": "autologon"}
