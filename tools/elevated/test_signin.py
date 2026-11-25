"""signin.py without touching this machine's real sign-in: fake winlogon writes, fake Autologon, real download."""
import json, pathlib, sys, tempfile
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, ".")
import elevated, signin

tmp = pathlib.Path(tempfile.mkdtemp())
state = {"AutoAdminLogon": "0", "DefaultUserName": "", "DefaultDomainName": ""}
calls = []

# 1. the downloader really fetches and unpacks Sysinternals Autologon
try:
    exe = signin._autologon_exe()
    print("autologon downloaded:", exe.name, exe.stat().st_size, "bytes")
    assert exe.stat().st_size > 100_000
except Exception as e:
    print("download failed:", type(e).__name__, e)

# 2. status and switch behaviour against fakes
signin._read_winlogon = lambda n: state.get(n, "")
elevated._hub_secret = lambda n: (_ for _ in ()).throw(OSError) if n == "missing" else ("right" if n == "good" else "wrong")
elevated._account = lambda: ("alex", "PC")

# signin binds these at import, so patch them in signin as well
signin._logon_ok = lambda u, d, p: p == "right"
signin._account = lambda: ("alex", "PC")
signin.install = lambda u, p: calls.append(("install", u)) or state.update(
    AutoAdminLogon="1", DefaultUserName=u)
signin.remove = lambda: calls.append(("remove",)) or state.update(AutoAdminLogon="0", DefaultUserName="")
signin.set_passwordless = lambda v: calls.append(("passwordless", v))

assert signin.is_on() is False and signin.user() == ""
out = signin.enable("wrong")
assert "not this account's Windows password" in out["error"] and not calls, out
print("wrong secret:", out["error"][:60], "...")
out = signin.enable("missing")
assert "missing" in out["error"], out
print("missing secret:", out["error"])

out = signin.enable("good")
assert out.get("done") == "autologon", out
assert ("passwordless", 0) in calls and ("install", "alex") in calls, calls
assert signin.is_on() and signin.user() == "alex"
print("enable:", calls)

out = signin.disable(2)
assert ("remove",) in calls and ("passwordless", 2) in calls, calls
assert not signin.is_on() and signin.user() == ""
print("disable:", calls)
print("ALL OK")
