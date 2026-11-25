"""The AI command-line tools on this PC and their logins (Claude Code, Codex, Gemini): is each one signed in,
and sign it in again when its login expired.

2026-11-17: the Claude Code login the agents use reached its time limit ("this login reached its time limit
and cannot be renewed. Run claude auth login"). Every task then died in 8 s and the raw English error was
read aloud. Signing in again needs the user once in the browser; the rest is done here: the login command
runs in a window on the screen, the browser opens the provider's page, and the login is checked until it
works.

A provider is one entry of PROVIDERS. Each entry gives its status check, its login command, and the words in
an error that mean "signed out".
"""

import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import threading
import time

log = logging.getLogger("logins")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HOME = pathlib.Path.home()


def _exe(name, setting=None):
    if setting:
        return os.path.expanduser(setting)
    found = shutil.which(name + ".cmd") or shutil.which(name)
    return found or name


def _env():
    """The user's own logins: a parent Claude Code session leaks variables that point elsewhere."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC", "CLAUDE"))}


def _run(cmd, timeout=20):
    # stdin: the plugin runs without a usable stdin handle; inheriting it failed with WinError 6 (2026-11-17,
    # the check after a successful login crashed, and a check that fails must not read as "signed out").
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, env=_env(), creationflags=NO_WINDOW)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _claude_status(exe):
    rc, out = _run([exe, "auth", "status"])
    try:
        d = json.loads(out[out.index("{"):])
    except ValueError:
        return False, out.strip()[:200]
    return bool(d.get("loggedIn")), d.get("authMethod") or "", d.get("loginExpiresAt")


def _codex_status(exe):
    rc, out = _run([exe, "login", "status"])
    line = next((x for x in out.splitlines() if "logged in" in x.lower()), out.strip()[-200:])
    return rc == 0 and "not logged in" not in out.lower(), line.strip()


def _gemini_status(exe):
    """Gemini keeps an OAuth refresh token and renews by itself; without one it must sign in."""
    try:
        d = json.loads((HOME / ".gemini" / "oauth_creds.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "no saved Google login"
    return bool(d.get("refresh_token")), "Google login saved"


PROVIDERS = {
    "claude": {
        "title": "Claude", "exe": "claude", "status": _claude_status, "login": ["auth", "login", "--claudeai"],
        "signed_out": r"Failed to authenticate|claude auth login|Please run /login|OAuth token (has )?expired|"
                      r"authentication_error",
    },
    "codex": {
        "title": "Codex", "exe": "codex", "status": _codex_status, "login": ["login"],
        "signed_out": r"codex login|Not logged in|refresh token (was )?(expired|revoked|invalid)|"
                      r"401 Unauthorized|could not be refreshed|log out and sign in again",
    },
    "gemini": {
        "title": "Gemini", "exe": "gemini", "status": _gemini_status, "login": [],
        "signed_out": r"(gemini|google).{0,40}(auth|login|sign in)",
    },
}
_exes = {}
_busy = {}
_lock = threading.Lock()


def configure(**exes):
    """Paths from settings, e.g. configure(claude='~/.local/bin/claude.exe')."""
    _exes.update({k: v for k, v in exes.items() if v})


def _path(pid):
    return _exe(PROVIDERS[pid]["exe"], _exes.get(pid))


def pick(name):
    f = str(name or "").lower()
    for pid, p in PROVIDERS.items():
        if pid in f or p["title"].lower() in f or (pid == "codex" and ("chatgpt" in f or "openai" in f)):
            return pid
    return None


def status(pid=None):
    """{provider: {title, signed_in, detail}}. A provider whose tool is not installed is left out."""
    out = {}
    for k, p in PROVIDERS.items():
        if pid and k != pid:
            continue
        exe = _path(k)
        if not (os.path.exists(exe) or shutil.which(exe)):
            continue
        try:
            ok, detail, *rest = p["status"](exe)
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, detail, rest = None, f"could not check: {e}"[:200], []      # unknown, not signed out
        out[k] = {"title": p["title"], "signed_in": ok, "detail": detail, "signing_in": k in _busy}
        if rest and rest[0]:
            out[k]["expires"] = rest[0]
            out[k]["days_left"] = _days_left(rest[0])
    return out


def _days_left(iso):
    from datetime import datetime, timezone
    try:
        end = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return round((end - datetime.now(timezone.utc)).total_seconds() / 86400, 1)


def expiring(days=2):
    """[(title, days_left)] of logins that end within `days` (a Claude login cannot be renewed by itself)."""
    return [(v["title"], v["days_left"]) for v in status().values()
            if v.get("days_left") is not None and v["days_left"] <= days]


def signed_out(text):
    """The provider whose 'signed out' error this is, or None."""
    for k, p in PROVIDERS.items():
        if re.search(p["signed_out"], text or "", re.I):
            return k
    return None


def login(pid, done=None, wait_s=300):
    """Start signing in: the provider's login command in a window on the screen (it opens the browser). A
    thread checks the login every few seconds and calls done(pid, ok) when it works or after wait_s."""
    p = PROVIDERS[pid]
    with _lock:
        if pid in _busy:
            return {"ok": True, "already": True}
        before = (HOME / ".gemini" / "oauth_creds.json").stat().st_mtime if pid == "gemini" and \
            (HOME / ".gemini" / "oauth_creds.json").exists() else 0
        exe = _path(pid)
        cmd = ["cmd", "/c", exe, *p["login"]] if exe.lower().endswith(".cmd") else [exe, *p["login"]]
        proc = subprocess.Popen(cmd, env=_env(), cwd=str(HOME), creationflags=subprocess.CREATE_NEW_CONSOLE)
        _busy[pid] = proc
    log.info("login %s started (pid %s)", pid, proc.pid)

    def check():
        try:
            return bool(p["status"](exe)[0])
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning("login %s: check failed: %s", pid, e)
            return False

    def watch():
        ok, deadline = False, time.time() + wait_s
        while time.time() < deadline:
            time.sleep(3)
            if pid == "gemini":
                f = HOME / ".gemini" / "oauth_creds.json"
                ok = f.exists() and f.stat().st_mtime > before and check()
            elif proc.poll() is not None:        # claude and codex exit when the browser step is done
                ok = proc.returncode == 0 and check()
                break
            if ok:
                break
        if pid == "gemini" or not ok:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=NO_WINDOW)
        with _lock:
            _busy.pop(pid, None)
        log.info("login %s: %s", pid, "signed in" if ok else "not finished")
        if done:
            done(pid, ok)

    threading.Thread(target=watch, name=f"login-{pid}", daemon=True).start()
    return {"ok": True}
