"""This computer's system, for Aurora PC's core: the few things that differ between Windows and Linux (made and tested
for Ubuntu/GNOME; macOS is in progress). Everything else in the core is the same on both.

    system.idle_seconds()        how long the user has not touched the keyboard or mouse
    system.front_title()         the title of the window in front ("" where the desktop does not tell, e.g. Wayland)
    system.notify(title, text)   a desktop notification
    system.open_folder(path)     the folder in the file manager
    system.kill_tree(proc)       a process and everything it started
    system.popen_kwargs()        Popen arguments for a background process (no console window; its own group)
    system.ui_language()         the desktop's language code ("tr", "en")
    system.ask_yes_no(t, text)   a yes/no question in a small window (True, False, or None when none can be shown)
    system.mac_for(ip)           the MAC address of the network card with that address (for Wake-on-LAN)
"""

import ctypes
import locale
import os
import shutil
import signal
import subprocess
import sys

WINDOWS = os.name == "nt"
LINUX = sys.platform.startswith("linux")
MACOS = sys.platform == "darwin"
NAME = "windows" if WINDOWS else "linux" if LINUX else "macos" if MACOS else sys.platform
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)       # creationflags: 0 outside Windows


def _run(args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, errors="replace",
                              creationflags=NO_WINDOW).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def popen_kwargs():
    """For subprocess.Popen of a helper or plugin: no console window on Windows; its own process group elsewhere, so
    kill_tree() ends its children too."""
    return {"creationflags": NO_WINDOW} if WINDOWS else {"start_new_session": True}


def kill_tree(proc, timeout=5):
    """End a process and its children (a venv's python on Windows is a launcher whose child is the interpreter)."""
    if proc is None or proc.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)          # the group popen_kwargs() made
        except (ProcessLookupError, PermissionError):
            proc.terminate()
    try:
        proc.wait(timeout)
    except subprocess.TimeoutExpired:
        proc.kill()


def pid_alive(pid):
    """The process is running. On Windows by the API, not tasklist: a program started while Windows shuts down
    fails to start and shows an error box (tasklist.exe 0xc0000142, 2026-12-06)."""
    if not WINDOWS:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, int(pid))         # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.GetLastError() == 5               # access denied: it exists
    try:
        code = ctypes.c_ulong()
        return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259     # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def running(exe):
    """A process with this file name (e.g. "chrome.exe") is running; Windows only, by the API (see pid_alive)."""
    import ctypes.wintypes as wt

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snap = k.CreateToolhelp32Snapshot(0x2, 0)          # TH32CS_SNAPPROCESS
    if snap in (None, wt.HANDLE(-1).value):
        return False
    try:
        e = Entry()
        e.dwSize = ctypes.sizeof(Entry)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == exe.lower():
                return True
            ok = k.Process32NextW(snap, ctypes.byref(e))
        return False
    finally:
        k.CloseHandle(snap)


# the user at the desk -----------------------------------------------------------------------------------------

def idle_seconds():
    if WINDOWS:
        from ctypes import wintypes as wt

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]
        info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
        return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0
    # GNOME (X11 and Wayland): Mutter's idle monitor answers "(uint64 1234,)" in milliseconds
    out = _run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path",
                "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"])
    digits = "".join(c for c in out.split(",")[0] if c.isdigit())
    if digits:
        return int(digits) / 1000.0
    out = _run(["xprintidle"])                          # other X11 desktops
    return int(out) / 1000.0 if out.isdigit() else 0.0


def front_title():
    if WINDOWS:
        user32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 512)
        return buf.value
    if os.environ.get("DISPLAY") and shutil.which("xdotool"):       # X11; Wayland does not tell other programs
        return _run(["xdotool", "getactivewindow", "getwindowname"])
    return ""


def notify(title, text):
    if WINDOWS:
        from common import ps_quote
        t, b = ps_quote(title, 80), ps_quote(text, 300)
        script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                  "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
                  "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                  f"$t = $x.GetElementsByTagName('text'); $t.Item(0).InnerText = '{t}'; $t.Item(1).InnerText = '{b}';"
                  "$n = [Windows.UI.Notifications.ToastNotification]::new($x);"
                  "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Aurora').Show($n)")
        _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=20)
    elif shutil.which("notify-send"):
        _run(["notify-send", "--app-name=Aurora", str(title)[:80], str(text)[:300]])
    return {"ok": True}


def open_folder(path):
    if WINDOWS:
        subprocess.Popen(["explorer.exe", str(path)])
    else:
        subprocess.Popen(["xdg-open" if not MACOS else "open", str(path)], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ui_language():
    """The desktop's language, as a two-letter code."""
    if WINDOWS:
        return locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "en")[:2]
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var, "")
        if v and v not in ("C", "POSIX") and not v.startswith("C."):
            return v.split(":")[0][:2].lower()
    return "en"


def ask_yes_no(title, text):
    if WINDOWS:
        return ctypes.windll.user32.MessageBoxW(None, str(text), str(title), 0x4 | 0x20 | 0x40000) == 6   # yes/no, ?, topmost
    if shutil.which("zenity"):
        try:
            return subprocess.run(["zenity", "--question", f"--title={title}", f"--text={text}"],
                                  timeout=600).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return None
    return None


def mac_for(ip):
    """"AA-BB-CC-DD-EE-FF" on Windows (as Get-NetAdapter shows it), "aa:bb:cc:dd:ee:ff" elsewhere, or None."""
    if WINDOWS:
        return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     f"(Get-NetIPAddress -IPAddress {ip} | Get-NetAdapter).MacAddress"], timeout=20) or None
    for line in _run(["ip", "-o", "-4", "addr", "show"]).splitlines():      # "2: eth0    inet 192.168.1.5/24 ..."
        parts = line.split()
        if len(parts) > 3 and parts[3].split("/")[0] == ip:
            try:
                with open(f"/sys/class/net/{parts[1]}/address", encoding="ascii") as f:
                    return f.read().strip() or None
            except OSError:
                return None
    return None


# sound: a short WAV (the chime, a spoken reply) on the default speaker -------------------------------------------

def play_wav(wav, wait=True):
    """Play a WAV (bytes or a path). wait=False returns at once; stop_sound() ends it."""
    if WINDOWS:
        import winsound
        if isinstance(wav, (bytes, bytearray)):
            winsound.PlaySound(bytes(wav), winsound.SND_MEMORY | (0 if wait else winsound.SND_ASYNC))
        else:
            winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_NODEFAULT |
                               (0 if wait else winsound.SND_ASYNC))
        return
    import io
    import wave

    import numpy as np
    import sounddevice as sd
    with wave.open(io.BytesIO(bytes(wav)) if isinstance(wav, (bytes, bytearray)) else str(wav)) as w:
        width, rate, channels = w.getsampwidth(), w.getframerate(), w.getnchannels()
        frames = w.readframes(w.getnframes())
    dtype = {1: np.uint8, 2: np.int16, 4: np.int32}.get(width, np.int16)
    data = np.frombuffer(frames, dtype=dtype).reshape(-1, channels)
    sd.play(data, rate)
    if wait:
        sd.wait()


def stop_sound():
    if WINDOWS:
        import winsound
        winsound.PlaySound(None, 0)
        return
    try:
        import sounddevice as sd
        sd.stop()
    except Exception:       # noqa: BLE001  (no sound device: nothing plays)
        pass
