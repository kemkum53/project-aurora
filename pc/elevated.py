"""Elevated rights for Aurora PC (Connection > Elevated rights): each switch is off until the user turns it on.

Windows keeps three things away from ordinary programs, and so from Aurora's tasks:

  approve    the administrator prompt (UAC). A task asks with `python secret.py approve "<app>"`: the app asks the
             hub for a ticket (the hub asks the user first unless told to allow), and the elevated helper
             (helper.py, SYSTEM, installed with the app) presses Yes only when the prompt names that app, on the
             secure desktop too. An ordinary program cannot press it (Windows blocks input to higher windows).
  unlock     the lock screen, cleared by the same helper on an unlock ticket.
  chrome     Chrome asks the Windows Hello PIN before it fills a saved password, in a window no program may
             type into. The profile setting is switched off while Chrome is closed (Chrome rewrites the file
             while it runs).
  autologon  Windows signs in by itself after a restart, so Aurora PC starts without anyone at the keyboard.
             Only a Wake-on-LAN start (Aurora turned the PC on) stays signed in: on any other start the helper
             locks that session at once (helper.boot_guard), so the user meets the lock screen.
             The password comes from the hub's vault, is checked with Windows first and is kept in Windows'
             own encrypted store (LSA secret DefaultPassword), never in a file or the registry.

    python elevated.py apply <base64 json>     (elevated, started by apply(): autologon)

The helper only acts on tickets the hub signed (docs/adp-v1-level2.md §4); this module asks for them (broker op
`ticket`) and hands them over (127.0.0.1:8791). Linking the helper to this hub (pin) is one Windows prompt.
"""

import base64
import ctypes
import socket
import ctypes.wintypes as wt
import json
import logging
import os
import pathlib
import subprocess
import sys
import time

from common import aurora_home, ps_quote

log = logging.getLogger("elevated")

HOME = aurora_home()
APP = pathlib.Path(__file__).resolve().parent
QUEUE = HOME / "elevated"
HELPER = ("127.0.0.1", 8791)
POLICY = r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System"
WINLOGON = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
PASSWORDLESS = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\PasswordLess\Device"
CHROME = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data"
NO_WINDOW = 0x08000000


def _ps(script, timeout=60):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)
    return r.stdout.strip()


def _reg(path, name, default=None):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


# state --------------------------------------------------------------------------------------

def chrome_profiles():
    """Preferences files of the Chrome profiles that use the password manager."""
    if not CHROME.is_dir():
        return []
    return [p / "Preferences" for p in CHROME.iterdir()
            if (p.name == "Default" or p.name.startswith("Profile ")) and (p / "Preferences").is_file()]


def chrome_hello():
    """True when a profile asks Windows Hello before filling passwords, None without Chrome."""
    files = chrome_profiles()
    if not files:
        return None
    for f in files:
        try:
            pm = json.loads(f.read_text(encoding="utf-8")).get("password_manager") or {}
        except (OSError, ValueError):
            continue
        if pm.get("biometric_authentication_filling", False):
            return True
    return False


def chrome_running():
    return "chrome.exe" in subprocess.run(["tasklist", "/fi", "imagename eq chrome.exe", "/nh"], capture_output=True,
                                          text=True, creationflags=NO_WINDOW).stdout.lower()


def set_chrome_hello(on):
    """Only while Chrome is closed; True when every profile has the wanted value."""
    if chrome_running():
        return False
    for f in chrome_profiles():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pm = d.setdefault("password_manager", {})
        if pm.get("biometric_authentication_filling", False) != on:
            pm["biometric_authentication_filling"] = on
            tmp = f.with_suffix(".aurora-tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, f)
            log.info("chrome %s: Windows Hello before filling passwords %s", f.parent.name, "on" if on else "off")
    return chrome_hello() in (None, on)


def helper_call(msg, timeout=60):
    """One JSON line to the elevated helper and its answer; None when it is not running (not installed)."""
    try:
        with socket.create_connection(HELPER, timeout=3) as c:
            c.settimeout(timeout)
            c.sendall((json.dumps(msg) + "\n").encode("utf-8"))
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = c.recv(65536)
                if not chunk:
                    break
                buf += chunk
        return json.loads(buf) if buf else None
    except (OSError, ValueError):
        return None


def helper_hello():
    """{"helper_key", "device", "hub_key", "version"} of the running helper, or None."""
    h = helper_call({"op": "hello"}, 5)
    return h if h and h.get("ok") else None


def status():
    h = helper_hello()
    return {
        "helper": bool(h),
        "helper_linked": bool(h and h.get("hub_key")),
        "chrome": chrome_hello() is False,
        "chrome_found": chrome_hello() is not None,
        "chrome_running": chrome_running(),
        "autologon": str(_reg(WINLOGON, "AutoAdminLogon", "0")) == "1" and bool(_reg(WINLOGON, "DefaultUserName")),
        "autologon_user": _reg(WINLOGON, "DefaultUserName") if str(_reg(WINLOGON, "AutoAdminLogon", "0")) == "1" else "",
    }


# applying (elevated) -------------------------------------------------------------------------

def pin(device, hub_key):
    """Link the helper to this hub: it trusts that hub's tickets for this device. One Windows prompt; the helper
    (Program Files, next to this file) writes it where only administrators can."""
    py = pathlib.Path(sys.executable).with_name("python.exe")
    script = (f"Start-Process -FilePath '{py}' -Verb RunAs -Wait -WindowStyle Hidden "
              f"-ArgumentList '\"{APP / 'helper.py'}\"','pin','{ps_quote(device, 60)}','{ps_quote(hub_key, 80)}'")
    try:
        _ps(script, timeout=180)
    except subprocess.SubprocessError as e:
        log.warning("helper pin: %s", e)
    h = helper_hello() or {}
    if h.get("hub_key") == hub_key and h.get("device") == device:
        return {"ok": True}
    return {"ok": False, "error": "Windows did not give permission" if h else "the helper is not running (Aurora PC setup needed)"}


def apply(want):
    """want: {"autologon": bool, "secret": vault name}. One Windows prompt, then the state.
    Nothing secret is on the command line: the elevated run fetches the password from the hub itself."""
    arg = base64.urlsafe_b64encode(json.dumps(want).encode()).decode()
    py = pathlib.Path(sys.executable).with_name("python.exe")
    QUEUE.mkdir(exist_ok=True)
    result = QUEUE / "apply.json"
    result.unlink(missing_ok=True)          # an old answer must not pass for this run's
    script = (f"Start-Process -FilePath '{py}' -Verb RunAs -Wait -WindowStyle Hidden "
              f"-ArgumentList '\"{APP / 'elevated.py'}\"','apply','{arg}'")
    try:
        _ps(script, timeout=180)
    except subprocess.SubprocessError as e:
        log.warning("elevated apply: %s", e)
    try:
        out = json.loads(result.read_text(encoding="utf-8"))
        result.unlink()
    except (OSError, ValueError):
        out = {"error": "Windows did not give permission"}
    return {**status(), **out}


class LSA_UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wt.USHORT), ("MaximumLength", wt.USHORT), ("Buffer", wt.LPWSTR)]


class LSA_OBJECT_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Length", wt.ULONG), ("RootDirectory", wt.HANDLE), ("ObjectName", ctypes.c_void_p),
                ("Attributes", wt.ULONG), ("SecurityDescriptor", ctypes.c_void_p),
                ("SecurityQualityOfService", ctypes.c_void_p)]


def _lsa_string(text):
    s = LSA_UNICODE_STRING()
    s.Buffer = text
    s.Length = len(text) * 2
    s.MaximumLength = s.Length + 2
    return s


def _lsa_store(name, value):
    """Windows' encrypted store (what Sysinternals Autologon uses); value None removes it."""
    advapi = ctypes.windll.advapi32
    attrs = LSA_OBJECT_ATTRIBUTES()
    attrs.Length = ctypes.sizeof(attrs)
    handle = wt.HANDLE()
    status_ = advapi.LsaOpenPolicy(None, ctypes.byref(attrs), 0x00000020 | 0x00000004, ctypes.byref(handle))
    if status_:
        raise OSError(f"LsaOpenPolicy {advapi.LsaNtStatusToWinError(status_)}")
    try:
        key = _lsa_string(name)
        data = _lsa_string(value) if value is not None else None
        status_ = advapi.LsaStorePrivateData(handle, ctypes.byref(key), ctypes.byref(data) if data else None)
        if status_:
            raise OSError(f"LsaStorePrivateData {advapi.LsaNtStatusToWinError(status_)}")
    finally:
        advapi.LsaClose(handle)


def _logon_ok(user, domain, password):
    """Windows says the password is right (interactive logon, then the token is closed)."""
    token = wt.HANDLE()
    ok = ctypes.windll.advapi32.LogonUserW(user, domain, password, 2, 0, ctypes.byref(token))
    if ok:
        ctypes.windll.kernel32.CloseHandle(token)
    return bool(ok)


def _account():
    """This Windows user as autologon names it. One check only: every wrong password counts towards the
    account lockout (10 in 10 minutes here). A Microsoft account signs in with its local name too."""
    return os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", ".")


def _hub_secret(name, purpose="elevated"):
    """A vault secret through Aurora PC's channel (broker.py); the hub decides by the secret's own setting."""
    import broker
    return broker.secret(name, purpose=purpose)


def _set(path, name, value, kind="String"):
    # Never `New-Item -Force` on a key that exists: it recreates the key empty. On 2026-11-15 that wiped the
    # whole UAC policy key (EnableLUA, ConsentPromptBehaviorAdmin, ...) and left only PromptOnSecureDesktop.
    _ps(f"if (-not (Test-Path '{path}')) {{ New-Item -Path '{path}' | Out-Null }}; "
        f"Set-ItemProperty -Path '{path}' -Name {name} -Value '{value}' -Type {kind}")


def run_apply(arg):
    """Elevated: switch autologon as asked, write the outcome for the ordinary process."""
    want = json.loads(base64.urlsafe_b64decode(arg))
    out = {"done": []}
    if "autologon" in want:
        # signin.py owns this one: Sysinternals Autologon stores the password in Windows' encrypted store
        import signin
        name = str(want.get("secret") or "")
        out.update(signin.enable(name) if want["autologon"]
                   else signin.disable(want.get("passwordless")))
    QUEUE.mkdir(exist_ok=True)
    (QUEUE / "apply.json").write_text(json.dumps(out), encoding="utf-8")


# The prompt lives on the secure desktop while it is up: a thread must first open that desktop and attach
# itself to it (OpenInputDesktop + SetThreadDesktop), otherwise UIA reaches only the ordinary one and the
# dialog looks empty. Then the Yes button is found by its AutomationId ("OkButton") and invoked. helper.py runs
# this as SYSTEM inside the user's session, which may open the secure desktop.
APPROVE_PS = r"""
Add-Type -ReferencedAssemblies 'UIAutomationClient','UIAutomationTypes' -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Automation;

public class AuroraConsent {
  [DllImport("user32.dll", SetLastError=true)] static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
  [DllImport("user32.dll", SetLastError=true)] static extern bool SetThreadDesktop(IntPtr desk);
  [DllImport("user32.dll", SetLastError=true)] static extern bool CloseDesktop(IntPtr desk);
  [DllImport("user32.dll")] static extern bool EnumDesktopWindows(IntPtr desk, EnumProc proc, IntPtr lp);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern bool IsWindow(IntPtr h);
  private delegate bool EnumProc(IntPtr h, IntPtr l);

  static readonly AutoResetEvent Done = new AutoResetEvent(false);
  static string result = "{\"ok\":false,\"error\":\"the helper thread did not answer\"}";

  // The consent dialog on the input desktop (what the user is looking at), none when there is not one.
  static IntPtr Dialog() {
    var found = IntPtr.Zero;
    var desk = OpenInputDesktop(0, false, 0x10000000);   // GENERIC_ALL: enumerate and attach
    if (desk == IntPtr.Zero) return IntPtr.Zero;
    var thread = new Thread(delegate() {
      try {
        if (!SetThreadDesktop(desk)) return;
        EnumDesktopWindows(desk, delegate(IntPtr h, IntPtr l) {
          if (!IsWindowVisible(h)) return true;
          var cls = new StringBuilder(256);
          GetClassName(h, cls, 256);
          if (cls.ToString() != "Credential Dialog Xaml Host") return true;
          uint pid;
          GetWindowThreadProcessId(h, out pid);
          try { if (System.Diagnostics.Process.GetProcessById((int)pid).ProcessName == "consent") { found = h; return false; } }
          catch {}
          return true;
        }, IntPtr.Zero);
      } finally { Done.Set(); }
    });
    thread.SetApartmentState(ApartmentState.MTA);
    thread.IsBackground = true;
    thread.Start();
    thread.Join(8000);
    CloseDesktop(desk);
    return found;
  }

  static AutomationElement Label(AutomationElement root, string id) {
    return root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id));
  }

  public static string Run(string expect) {
    var log = new StringBuilder();
    IntPtr dialog = IntPtr.Zero;
    for (var i = 0; i < 24 && dialog == IntPtr.Zero; i++) {          // the prompt takes a moment to show
      dialog = Dialog();
      if (dialog == IntPtr.Zero) Thread.Sleep(250);
    }
    if (dialog == IntPtr.Zero) return "{\"ok\":false,\"error\":\"no administrator prompt is open\"}";

    var desk = OpenInputDesktop(0, false, 0x10000000);
    if (desk == IntPtr.Zero) return "{\"ok\":false,\"error\":\"the input desktop cannot be opened\"}";
    var thread = new Thread(delegate() {
      try {
        if (!SetThreadDesktop(desk)) { result = "{\"ok\":false,\"error\":\"the thread cannot be attached to the desktop\"}"; return; }
        if (!IsWindow(dialog)) { result = "{\"ok\":false,\"error\":\"the prompt closed\"}"; return; }
        var root = AutomationElement.FromHandle(dialog);
        var lines = new List<string>();
        foreach (AutomationElement e in root.FindAll(TreeScope.Descendants, new PropertyCondition(
                   AutomationElement.ControlTypeProperty, ControlType.Text))) {
          var name = (e.Current.Name ?? "").Trim();
          if (name.Length > 0 && !e.Current.IsOffscreen) lines.Add(name);
        }
        foreach (AutomationElement e in root.FindAll(TreeScope.Descendants, new PropertyCondition(
                   AutomationElement.ControlTypeProperty, ControlType.Image))) {
          var name = (e.Current.Name ?? "").Trim();
          if (name.Length > 0) lines.Add(name);
        }
        var text = string.Join(" | ", lines.ToArray());
        if (expect.Length > 0 && text.IndexOf(expect, StringComparison.OrdinalIgnoreCase) < 0) {
          result = "{\"ok\":false,\"error\":\"the prompt is for another program\",\"prompt\":" + Quote(text) + "}";
          return;
        }
        var yes = Label(root, "OkButton");
        if (yes == null) yes = Label(root, "YesButton");
        if (yes == null) { result = "{\"ok\":false,\"error\":\"no Yes button\",\"prompt\":" + Quote(text) + "}"; return; }
        object pattern;
        if (!yes.TryGetCurrentPattern(InvokePattern.Pattern, out pattern)) {
          result = "{\"ok\":false,\"error\":\"the Yes button cannot be invoked\",\"prompt\":" + Quote(text) + "}";
          return;
        }
        ((InvokePattern)pattern).Invoke();
        result = "{\"ok\":true,\"prompt\":" + Quote(text) + "}";
      } catch (Exception e) {
        result = "{\"ok\":false,\"error\":" + Quote(e.Message) + "}";
      } finally { Done.Set(); }
    });
    thread.SetApartmentState(ApartmentState.MTA);
    thread.IsBackground = true;
    thread.Start();
    thread.Join(15000);
    CloseDesktop(desk);
    return result;
  }

  public static string Quote(string s) {
    if (s == null) return "null";
    var b = new StringBuilder("\"");
    foreach (var c in s) {
      if (c == '"' || c == '\\') b.Append('\\').Append(c);
      else if (c == '\n') b.Append("\\n");
      else if (c < ' ') b.Append(' ');
      else b.Append(c);
    }
    return b.Append('"').ToString();
  }
}
"@
[AuroraConsent]::Run('__EXPECT__')
"""


def _ticket_and_run(action, **fields):
    """A ticket from the hub (it decides, and may ask the user), then the helper does it."""
    import broker
    if not helper_hello():
        return {"ok": False, "error": "the administrator helper is not running (Aurora PC setup needed)"}
    try:
        t = broker.call("ticket", {"action": action, **fields}, 150)
    except broker.BrokerError as e:
        if str(e) == "off":
            return {"ok": False, "error": "off"}
        return {"ok": False, "error": f"Aurora did not allow it ({e})"}
    out = helper_call({"op": "run", "ticket": t["ticket"], "sig": t["sig"]}, 90)
    return out or {"ok": False, "error": "the helper did not answer"}


def unlock():
    """Clear the lock screen (on demand only, never automatic). {"ok": False, "error": "off"}: switched off."""
    return _ticket_and_run("unlock")


def ask(op, wait_s=20, **fields):
    """From a task: approve (press Yes on the UAC prompt naming fields["expect"]) or type (the vault secret
    fields["name"] into an elevated window)."""
    if op == "approve":
        return _ticket_and_run("elevate", expect=str(fields.get("expect") or ""))
    if op == "type":
        import broker
        return _ticket_and_run("type", name=str(fields.get("name") or ""), window=broker.front_title()[:120])
    return {"ok": False, "error": "unknown request"}


def foreground_elevated():
    """The window in front belongs to a process with higher rights (input from here does not reach it)."""
    user32, kernel32, advapi32 = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.advapi32
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    if not pid.value:                    # no window in front: the keys go to whatever takes focus
        return False
    proc = kernel32.OpenProcess(0x1000, False, pid.value)        # PROCESS_QUERY_LIMITED_INFORMATION
    if not proc:                         # an elevated process cannot even be asked: assume it is
        return True
    try:
        token = wt.HANDLE()
        if not advapi32.OpenProcessToken(proc, 0x0008, ctypes.byref(token)):   # TOKEN_QUERY
            return True
        try:
            elevated, size = wt.DWORD(), wt.DWORD()
            advapi32.GetTokenInformation(token, 20, ctypes.byref(elevated), 4, ctypes.byref(size))  # TokenElevation
            return bool(elevated.value)
        finally:
            kernel32.CloseHandle(token)
    finally:
        kernel32.CloseHandle(proc)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "apply":
        run_apply(sys.argv[2])
    else:
        sys.exit("usage: elevated.py apply <arg>")
