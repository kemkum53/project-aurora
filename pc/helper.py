"""Aurora PC's elevated helper (docs/adp-v1-level2.md §4): runs as SYSTEM from boot (install.ps1 registers the
task \\Aurora\\Helper), from Program Files, which only administrators can change.

It trusts nothing from the user's session. It acts only on a ticket the hub signed with its ticket key:
- the key was pinned by an administrator (`helper.py pin`, one UAC prompt) into %ProgramData%\\Aurora\\helper,
  which only SYSTEM and administrators can read or write, together with this PC's device id;
- the ticket is for this device, not expired (60 s), and its nonce was never seen.

Actions:
  elevate  press Yes on the UAC prompt that names the ticket's app (also on the secure desktop: the helper runs
           the answering script as SYSTEM inside the user's session, where it may open that desktop)
  type     type a secret into an elevated window: the secret is in the ticket, sealed to the helper's own key
           (made here; its public half goes into the PC's ADP manifest as helper_key), so the app never sees it
  unlock   clear the lock screen of the console session (tsdiscon + tscon, which SYSTEM may do without a password)

At start-up, with automatic sign-in on, it locks the session Windows opened by itself unless the firmware says the
network card turned the PC on (Wake-on-LAN): a PC the user turned on meets the lock screen (boot_guard).

    helper.py serve                        the task: listen on 127.0.0.1:8791
    helper.py pin <device id> <hub key>    elevated, once per pairing: trust this hub's tickets for this device
    helper.py type-child                   (internal) type stdin into the focused window

The app talks to it with one JSON line per connection: {"op": "hello"} or {"op": "run", "ticket": …, "sig": …}.
"""

import base64
import json
import logging
import os
import pathlib
import socketserver
import subprocess
import sys
import threading
import time

APP = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(APP))
DATA = pathlib.Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Aurora" / "helper"
KEY = DATA / "helper.key"
PIN = DATA / "pin.json"
SEEN = DATA / "nonces.json"
ADDR = ("127.0.0.1", 8791)
MAX_LINE = 64 * 1024
MAX_TTL_S = 120
NO_WINDOW = 0x08000000
log = logging.getLogger("helper")
_seen_lock = threading.Lock()


# keys ---------------------------------------------------------------------------------------------------------

def helper_key():
    """The helper's own P-256 key (secrets in `type` tickets are sealed to it); made on first use."""
    from adp import crypto
    if KEY.exists():
        return crypto.key_from_pem(KEY.read_bytes())
    k = crypto.new_key()
    KEY.write_bytes(crypto.key_to_pem(k))
    return k


def public_b64():
    from adp import crypto
    return base64.b64encode(crypto.public_der(helper_key())).decode()


def pinned():
    try:
        return json.loads(PIN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def pin(device, hub_key):
    """Elevated (the app asks Windows for it): trust this hub's ticket key for this device from now on."""
    raw = base64.b64decode(hub_key)
    if len(raw) != 32 or not device:
        sys.exit("bad hub key or device id")
    DATA.mkdir(parents=True, exist_ok=True)
    PIN.write_text(json.dumps({"device": device, "hub_key": hub_key, "at": time.time()}), encoding="utf-8")
    helper_key()
    print("pinned")


# tickets ------------------------------------------------------------------------------------------------------

class Refused(Exception):
    pass


def check(ticket_b64, sig_b64):
    """The ticket's body if the pinned hub signed it for this PC, it is fresh, and it was not used before."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    p = pinned()
    if not p:
        raise Refused("the helper is not linked to an Aurora hub yet")
    try:
        raw, sig = base64.b64decode(ticket_b64), base64.b64decode(sig_b64)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(p["hub_key"])).verify(sig, raw)
        t = json.loads(raw)
    except (InvalidSignature, ValueError, TypeError):
        raise Refused("the ticket's signature is not the hub's") from None
    now = time.time()
    if t.get("v") != 1 or t.get("device") != p["device"]:
        raise Refused("the ticket is for another device")
    if not (now < float(t.get("exp") or 0) <= now + MAX_TTL_S):
        raise Refused("the ticket expired")
    nonce = str(t.get("nonce") or "")
    with _seen_lock:
        try:
            seen = {k: v for k, v in json.loads(SEEN.read_text(encoding="utf-8")).items() if v > now}
        except (OSError, ValueError):
            seen = {}
        if not nonce or nonce in seen:
            raise Refused("the ticket was used already")
        seen[nonce] = float(t["exp"])
        SEEN.write_text(json.dumps(seen), encoding="utf-8")
    return t


# doing it in the user's session -------------------------------------------------------------------------------

def run_in_session(args, data=b"", timeout=40):
    """Run a program as SYSTEM inside the console session (its desktop, its windows): (exit code, output).
    data goes to its stdin; nothing is on its command line."""
    import win32api
    import win32con
    import win32event
    import win32file
    import win32pipe
    import win32process
    import win32security
    import win32ts
    session = win32ts.WTSGetActiveConsoleSessionId()
    if session in (0, 0xFFFFFFFF):
        raise Refused("no one is signed in at the console")
    tok = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.MAXIMUM_ALLOWED)
    dup = win32security.DuplicateTokenEx(tok, win32security.SecurityImpersonation, win32con.MAXIMUM_ALLOWED,
                                         win32security.TokenPrimary)
    win32security.SetTokenInformation(dup, win32security.TokenSessionId, session)
    sa = win32security.SECURITY_ATTRIBUTES()
    sa.bInheritHandle = True
    in_r, in_w = win32pipe.CreatePipe(sa, 0)
    out_r, out_w = win32pipe.CreatePipe(sa, 0)
    win32api.SetHandleInformation(in_w, win32con.HANDLE_FLAG_INHERIT, 0)
    win32api.SetHandleInformation(out_r, win32con.HANDLE_FLAG_INHERIT, 0)
    si = win32process.STARTUPINFO()
    si.lpDesktop = "winsta0\\default"
    si.dwFlags = win32con.STARTF_USESTDHANDLES
    si.hStdInput, si.hStdOutput, si.hStdError = in_r, out_w, out_w
    cmd = subprocess.list2cmdline([str(a) for a in args])
    hp, ht, _, _ = win32process.CreateProcessAsUser(dup, None, cmd, None, None, True, NO_WINDOW, None, str(APP), si)
    in_r.Close()
    out_w.Close()
    try:
        if data:
            win32file.WriteFile(in_w, data)
        in_w.Close()
        chunks = []

        def drain():
            while True:
                try:
                    _, b = win32file.ReadFile(out_r, 65536)
                except Exception:       # noqa: BLE001  (the pipe closed)
                    return
                if not b:
                    return
                chunks.append(b)
        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        if win32event.WaitForSingleObject(hp, int(timeout * 1000)) != win32event.WAIT_OBJECT_0:
            win32process.TerminateProcess(hp, 1)
            raise Refused("it took too long")
        reader.join(2)
        return win32process.GetExitCodeProcess(hp), b"".join(chunks).decode("utf-8", "replace")
    finally:
        for h in (hp, ht, out_r):
            try:
                h.Close()
            except Exception:       # noqa: BLE001
                pass


def do_elevate(t):
    import elevated
    from common import ps_quote
    expect = ps_quote(str(t.get("expect") or "").strip(), 80)
    if not expect:
        raise Refused("elevate needs the app's name")
    script = elevated.APPROVE_PS.replace("__EXPECT__", expect)
    # Encoded (its here-string C# block does not survive being read line by line from stdin); nothing secret in it.
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    code, out = run_in_session(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                               b"", 40)
    try:
        r = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
    except ValueError:
        r = {}
    log.info("elevate %r: %s %s", expect, "pressed Yes" if r.get("ok") else r.get("error") or code,
             str(r.get("prompt") or "")[:200])
    return {"ok": bool(r.get("ok")), **({} if r.get("ok") else {"error": r.get("error") or "no prompt naming it"})}


def do_type(t):
    from adp import crypto
    try:
        value = crypto.unseal(helper_key(), base64.b64decode(t.get("sealed") or ""), t["device"], t["nonce"])
    except crypto.CryptoError:
        raise Refused("the secret was not sealed to this helper") from None
    py = pathlib.Path(sys.executable).with_name("python.exe")
    code, out = run_in_session([py, APP / "helper.py", "type-child"], value, 60)
    del value
    log.info("typed %s into an elevated window: %s", t.get("name"), code == 0)
    return {"ok": code == 0, **({} if code == 0 else {"error": out.strip()[-200:]})}


def do_unlock(t):
    """tsdiscon then tscon of the console session (a plain tscon on the session it is on is refused)."""
    import ctypes
    console = ctypes.windll.kernel32.WTSGetActiveConsoleSessionId()
    if console in (0, 0xFFFFFFFF):
        raise Refused("no console session")
    subprocess.run(["tsdiscon", str(console)], capture_output=True, creationflags=NO_WINDOW, timeout=20)
    time.sleep(1.5)
    r = subprocess.run(["tscon", str(console), "/dest:console"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=NO_WINDOW, timeout=20)
    log.info("unlock session %s: tscon rc=%s %s", console, r.returncode, (r.stdout + r.stderr).strip()[:200])
    return {"ok": r.returncode == 0, **({} if r.returncode == 0 else {"error": (r.stdout + r.stderr).strip()[:200]})}


ACTIONS = {"elevate": do_elevate, "type": do_type, "unlock": do_unlock}


# signing in by itself only when Aurora turned the PC on -------------------------------------------------------
#
# Winlogon decides on autologon before anything of ours runs, so it cannot be switched per start. Instead, on a
# start that was not a Wake-on-LAN (the user pressed the power button, a restart), the session autologon opened
# is locked at once: the user meets the lock screen as without autologon, and Aurora PC still starts behind it.

WINLOGON = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
BOOT = DATA / "boot.json"
BOOT_WINDOW_S = 600
WAKE_TYPES = {1: "other", 2: "unknown", 3: "APM timer", 4: "modem ring", 5: "LAN remote", 6: "power switch",
              7: "PCI PME#", 8: "AC power restored"}


def wake_type():
    """What turned the PC on, from the firmware's SMBIOS System Information (type 1) table: 5 = LAN remote."""
    import ctypes
    k = ctypes.windll.kernel32
    rsmb = 0x52534D42
    n = k.GetSystemFirmwareTable(rsmb, 0, None, 0)
    if not n:
        return None
    buf = ctypes.create_string_buffer(n)
    if k.GetSystemFirmwareTable(rsmb, 0, buf, n) != n:
        return None
    raw = buf.raw
    data = raw[8:8 + int.from_bytes(raw[4:8], "little")]
    i = 0
    while i + 4 <= len(data):
        kind, length = data[i], data[i + 1]
        if kind == 1:
            return data[i + 0x18] if length > 0x18 else None
        if kind == 127 or length < 4:
            break
        j = i + length                      # the strings after the structure end with two zero bytes
        while j + 1 < len(data) and data[j:j + 2] != b"\0\0":
            j += 1
        i = j + 2
    return None


def _autologon_on():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WINLOGON) as k:
            return str(winreg.QueryValueEx(k, "AutoAdminLogon")[0]) == "1"
    except OSError:
        return False


def boot_guard():
    """Once per start, right after it: lock the autologon session unless the network card woke the PC."""
    import ctypes
    import win32ts
    uptime = ctypes.windll.kernel32.GetTickCount64() / 1000
    if uptime > BOOT_WINDOW_S or not _autologon_on():
        return
    booted = time.time() - uptime
    try:
        if abs(json.loads(BOOT.read_text(encoding="utf-8")).get("boot", 0) - booted) < 120:
            return                          # this start was handled already (the helper restarted)
    except (OSError, ValueError):
        pass
    BOOT.write_text(json.dumps({"boot": booted}), encoding="utf-8")
    wt = wake_type()
    if wt == 5:
        log.info("started by Wake-on-LAN: the automatic sign-in stays")
        return
    log.info("started by %s: the automatic sign-in is locked", WAKE_TYPES.get(wt, wt))
    while ctypes.windll.kernel32.GetTickCount64() / 1000 < BOOT_WINDOW_S:
        session = win32ts.WTSGetActiveConsoleSessionId()
        if session not in (0, 0xFFFFFFFF):
            try:
                user = win32ts.WTSQuerySessionInformation(None, session, win32ts.WTSUserName)
                state = win32ts.WTSQuerySessionInformation(None, session, win32ts.WTSConnectState)
            except Exception:       # noqa: BLE001  (the session is still being made)
                user, state = "", None
            if user and state == win32ts.WTSActive:
                r = subprocess.run(["tsdiscon", str(session)], capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", creationflags=NO_WINDOW, timeout=20)
                log.info("locked session %s of %s: rc=%s %s", session, user, r.returncode,
                         (r.stdout + r.stderr).strip()[:200])
                return
        time.sleep(0.3)
    log.info("no one was signed in by itself after the start")


def handle(msg):
    op = msg.get("op")
    if op == "hello":
        p = pinned() or {}
        return {"ok": True, "helper_key": public_b64(), "device": p.get("device"), "hub_key": p.get("hub_key"),
                "version": (APP / "VERSION").read_text().strip() if (APP / "VERSION").exists() else ""}
    if op == "run":
        t = check(msg.get("ticket") or "", msg.get("sig") or "")
        fn = ACTIONS.get(t.get("action"))
        if fn is None:
            raise Refused(f"no action {t.get('action')!r}")
        return fn(t)
    raise Refused("unknown request")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            line = self.rfile.readline(MAX_LINE + 1)
            if len(line) > MAX_LINE:
                raise Refused("too long")
            out = handle(json.loads(line))
        except Refused as e:
            log.warning("refused: %s", e)
            out = {"ok": False, "error": str(e)}
        except Exception as e:      # noqa: BLE001
            log.exception("request failed")
            out = {"ok": False, "error": type(e).__name__}
        self.wfile.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


def serve():
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(DATA / "helper.log"), level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    helper_key()

    def guard():
        try:
            boot_guard()
        except Exception:       # noqa: BLE001
            log.exception("boot guard")
    threading.Thread(target=guard, name="boot-guard", daemon=True).start()
    for attempt in range(30):              # just after boot the port may still be held by the last run
        try:
            srv = Server(ADDR, Handler)
            break
        except OSError as e:
            log.warning("port %s: %s", ADDR[1], e)
            time.sleep(2)
    else:
        sys.exit(1)
    log.info("helper listening on %s:%s (pinned: %s)", *ADDR, bool(pinned()))
    srv.serve_forever()


def type_child():
    """Inside the user's session as SYSTEM: the secret from stdin into the focused window, then nothing printed."""
    import secret
    value = sys.stdin.buffer.read().decode("utf-8")
    secret.type_unicode(value)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "serve":
        serve()
    elif len(sys.argv) == 4 and sys.argv[1] == "pin":
        pin(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 2 and sys.argv[1] == "type-child":
        type_child()
    else:
        sys.exit("usage: helper.py serve | pin <device id> <hub ticket key> | type-child")
