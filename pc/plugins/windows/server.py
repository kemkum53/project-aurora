"""Windows plugin: the browser (sites, searches, tabs), apps, media keys and the players' own
volumes, notifications, lock / sleep / shut down, the screen and the mouse and keyboard."""

import base64
import ctypes
import ctypes.wintypes as wt
import io
import json
import logging
import os
import pathlib
import re
import subprocess
import threading
import time
import urllib.parse
import webbrowser

import lang
from aurora_plugin import Plugin, unmask
from common import ps_quote      # part of the app: the app's folder is on this plugin's path

p = Plugin("windows")
S = p.settings
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("windows")
logging.getLogger("comtypes").setLevel(logging.WARNING)
user32 = ctypes.windll.user32
# Per-monitor DPI aware: screenshot pixels and cursor positions are the same coordinates.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except OSError:
    user32.SetProcessDPIAware()


# desktop state -------------------------------------------------------------------------

class _WTSINFOEX(ctypes.Structure):
    # The level-1 data is a union holding LARGE_INTEGERs: 8-byte aligned, so 4 bytes of padding after Level.
    _fields_ = [("Level", wt.DWORD), ("_pad", wt.DWORD), ("SessionId", wt.ULONG), ("SessionState", ctypes.c_int),
                ("SessionFlags", ctypes.c_long)]


def locked():
    """True while this session is behind the lock screen (or not on the screen at all). The lock screen
    lives on another desktop: clicks and keys sent from here never reach it. 2026-11-17: the assistant
    'typed' the PIN there, saw the windows behind the lock and told the user the PC was open."""
    buf, size = ctypes.c_void_p(), wt.DWORD()
    wts = ctypes.windll.wtsapi32
    if not wts.WTSQuerySessionInformationW(None, wt.DWORD(0xFFFFFFFF), 25, ctypes.byref(buf), ctypes.byref(size)):
        return False
    try:
        info = ctypes.cast(buf, ctypes.POINTER(_WTSINFOEX)).contents
        return info.SessionFlags == 0 or info.SessionState != 0      # WTS_SESSIONSTATE_LOCK / not WTSActive
    finally:
        wts.WTSFreeMemory(buf)


LOCKED = ("The PC is at the lock screen. Nothing can be seen or typed there from here (it is another desktop), "
          "so do not type a PIN or look at the screen. Use windows_action unlock: it clears the lock when the "
          "user has allowed it, otherwise tell the user it must be unlocked by hand. Only seeing and clicking on the "
          "screen stop: everything else still works while locked (media keys and volumes, music, starting or "
          "closing an app, notifications, sleep, shut down, agent tasks), so do those and never refuse them because "
          "of the lock (2026-12-02: 'close Spotify' was refused untried).")


def unlock():
    if not locked():
        return {"ok": True, "was_locked": False}
    import elevated
    r = elevated.unlock()
    if r.get("error") == "off":
        return {"ok": False, "error": "unlock_off", "say": lang.t(
            "I am not allowed to unlock the lock screen, so I cannot type the PIN there. If you turn on Aurora PC > "
            "Connection > Elevated rights > 'Let Aurora unlock the lock screen', I can; for now unlock it by hand.")}
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error")}
    for _ in range(16):
        time.sleep(0.5)
        if not locked():
            return {"ok": True, "unlocked": True}
    return {"ok": False, "error": "the lock screen is still there"}


def idle_seconds():
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0


def active_window():
    hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return {"title": buf.value, "pid": pid.value}


def _ps(script, timeout=20):
    # Without this PowerShell writes the OEM code page and Turkish app names broke
    # the UTF-8 decode (launch failed for every app, 2026-11-11).
    script = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + script
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    return r.stdout.strip()


# actions -------------------------------------------------------------------------------

KEYS = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD, "play_pause": 0xB3, "next": 0xB0,
        "previous": 0xB1, "stop": 0xB2}


def press_key(name, times=1):
    vk = KEYS[name]
    for _ in range(max(1, min(int(times), 25))):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.03)


BROWSERS = {
    "chrome": [pathlib.Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
               pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"],
    "edge": [pathlib.Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe"],
    "zen": [pathlib.Path(os.environ.get("ProgramFiles", "")) / "Zen Browser/zen.exe"],
}


def browser_exe(name):
    for key, paths in BROWSERS.items():
        if key in _fold(name or ""):
            return next((p for p in paths if p.exists()), None)
    return None


def open_in(url, browser=None, monitor=None):
    """Open a URL in the named browser (chrome, edge, zen) or the default one. With a monitor (left,
    middle, right): a new tab in that browser's window on that monitor, or a new window moved there
    when it has none. Every "open it on the right screen" used to start a new window (2026-11-13)."""
    exe = browser_exe(browser) if browser else None
    if monitor and not exe:
        import desk
        exe = browser_exe(_browser(None) or desk.default_browser())   # by path, so its window can be found
    if not exe:
        webbrowser.open(url)
        return {"ok": True, "url": url, "browser": "default"}
    out = {"ok": True, "url": url, "browser": exe.stem}
    chromium = exe.stem.lower() in ("chrome", "msedge")
    if monitor:
        hwnd = _browser_window_on(exe.stem.lower(), monitor)
        if hwnd:
            # The browser opens a plain URL argument as a tab in its last active window.
            _front(hwnd)
            subprocess.Popen([str(exe), url] if chromium else [str(exe), "-new-tab", url])
            out.update(monitor=monitor, tab=True)
            return out
        subprocess.Popen([str(exe), "--new-window" if chromium else "-new-window", url])
        out.update(monitor=monitor, moved=_to_monitor(monitor))
        return out
    subprocess.Popen([str(exe), url] if chromium else [str(exe), "-new-tab", url])
    return out


def _windows():
    """Visible top-level windows: [(hwnd, class, (l, t, r, b))], front to back."""
    out, cls, rect = [], ctypes.create_unicode_buffer(64), wt.RECT()
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(h, lp):
        if user32.IsWindowVisible(h) and not user32.IsIconic(h) and user32.GetWindowTextLengthW(h):
            user32.GetClassNameW(h, cls, 64)
            user32.GetWindowRect(h, ctypes.byref(rect))
            out.append((h, cls.value, (rect.left, rect.top, rect.right, rect.bottom)))
        return True
    user32.EnumWindows(proc(cb), 0)
    return out


def _browser_window_on(stem, which):
    """The front-most window of this browser whose centre is on that monitor."""
    rect = monitor_rect(which)
    if not rect:
        return None
    l, t, r, b = rect
    want = "zen" if stem not in ("chrome", "msedge") else "chrome"
    for h, cls, (wl, wt_, wr, wb) in _windows():
        if BROWSER_CLASSES.get(cls) != want:
            continue
        cx, cy = (wl + wr) // 2, (wt_ + wb) // 2
        if l <= cx < r and t <= cy < b:
            return h
    return None


def _front(hwnd):
    # Windows refuses SetForegroundWindow from a background process unless a key event came first.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)


def _to_monitor(which):
    """Move the browser window that just came to the front onto a monitor and maximise it."""
    rect = monitor_rect(which)
    if not rect:
        return False
    l, t, r, b = rect
    cls = ctypes.create_unicode_buffer(64)
    deadline = time.time() + 4
    while time.time() < deadline:
        time.sleep(0.4)
        hwnd = user32.GetForegroundWindow()
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value in BROWSER_CLASSES:
            user32.ShowWindow(hwnd, 9)                                   # restore
            user32.SetWindowPos(hwnd, 0, l, t, r - l, b - t, 0x0004 | 0x0040)
            user32.ShowWindow(hwnd, 3)                                   # maximise on that monitor
            return True
    return False


_apps = {"at": 0.0, "list": []}


def start_apps():
    if time.monotonic() - _apps["at"] > 600:
        out = _ps("Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress", timeout=40)
        _apps["list"] = json.loads(out) if out else []
        _apps["at"] = time.monotonic()
    return _apps["list"]


def _fold(s):
    return lang.L().fold(s)


def launch(name):
    exe = browser_exe(name)
    if exe:
        subprocess.Popen([str(exe)])
        return {"ok": True, "app": exe.stem}
    want = _fold(name).strip()
    apps = start_apps()
    best = None
    for a in apps:
        n = _fold(a["Name"])
        score = 3 if n == want else 2 if n.startswith(want) else 1 if want in n else 0
        if score and (best is None or score > best[0] or (score == best[0] and len(n) < len(best[1]["Name"]))):
            best = (score, a)
    if not best:
        return {"error": f"no app named {name!r}"}
    app = best[1]
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"])
    return {"ok": True, "app": app["Name"]}


def monitors():
    """Monitor rectangles (virtual screen coordinates) from left to right."""
    rects = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(h, dc, r, lp):
        rects.append((r.contents.left, r.contents.top, r.contents.right, r.contents.bottom))
        return 1
    user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return sorted(rects)


def monitor_rect(which):
    """left / middle / right: the desk monitors (the row of the primary one, at y 0); tv: a screen
    outside that row. A 4K TV above the desk joined as a fourth monitor (2026-11-13), and "middle"
    as the middle of all four only matched by luck."""
    mons = monitors()
    desk = sorted(m for m in mons if m[1] <= 0 < m[3]) or mons
    if which == "tv":
        other = [m for m in mons if m not in desk]
        return max(other, key=lambda m: (m[2] - m[0]) * (m[3] - m[1])) if other else None
    if which == "all":
        return (min(m[0] for m in desk), min(m[1] for m in desk), max(m[2] for m in desk), max(m[3] for m in desk))
    if not desk:
        return None
    return desk[{"left": 0, "right": -1}.get(which, len(desk) // 2)]


# Where the last screenshot came from, so click coordinates in that image map back to the screen.
_shot = {"left": 0, "top": 0, "scale": 1.0}
MAX_SHOT_W = 1568   # larger images are shrunk by the model anyway, then its coordinates drift


def screenshot(which="active", max_w=MAX_SHOT_W):
    """which: active (window), left / middle / right (monitor), all."""
    from PIL import ImageGrab
    mons = monitors()
    vx, vy = min(m[0] for m in mons), min(m[1] for m in mons)
    full = ImageGrab.grab(all_screens=True)    # origin at (vx, vy)
    if which in ("left", "middle", "right", "tv", "all") and mons:
        box = monitor_rect(which)
    elif which == "active":
        rect = wt.RECT()
        user32.GetWindowRect(user32.GetForegroundWindow(), ctypes.byref(rect))
        box = (rect.left, rect.top, rect.right, rect.bottom) if rect.right > rect.left else None
    else:
        box = None
    if box:
        img = full.crop((box[0] - vx, box[1] - vy, box[2] - vx, box[3] - vy))
        left, top = box[0], box[1]
    else:
        img, left, top = full, vx, vy
    scale = min(1.0, max_w / img.width)
    if scale < 1.0:
        img = img.resize((round(img.width * scale), round(img.height * scale)))
    _shot.update(left=left, top=top, scale=scale)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=82)
    return {"ok": True, "window": active_window()["title"], "width": img.width, "height": img.height,
            "jpeg": base64.b64encode(buf.getvalue()).decode()}


# browser tabs (UI Automation: Chrome and Zen expose their tab strips) -----------------------

BROWSER_CLASSES = {"Chrome_WidgetWin_1": "chrome", "MozillaWindowClass": "zen"}
TAB_NOISE = re.compile(r"\s+-\s+(High\s+)?[Mm]emory usage\s+-\s+[\d.,]+\s*[KMG]B$")
WALK = ("PaneControl", "GroupControl", "TabControl", "ToolBarControl", "CustomControl")


# Real browsers by their program: Electron apps (Discord, Slack, Riot Client) share Chrome's window class and
# each cost about 1.1 s to search for a slider or tabs (7.4 s for "set the music volume to 50%", 2026-11-18).
BROWSER_EXES = {"chrome", "msedge", "brave", "vivaldi", "opera", "arc", "zen", "firefox", "librewolf", "floorp",
                "waterfox"}


def _browser_windows():
    """[(browser, window control)]: visible top-level windows of real browsers, front-most first. Listed with
    EnumWindows (UIA's root children took 1.1 s)."""
    import uiautomation as auto
    import desk
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def each(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        browser = BROWSER_CLASSES.get(cls.value)
        if browser and user32.GetWindowTextLengthW(hwnd) > 0 \
                and desk._process_name(hwnd)[0].lower() in BROWSER_EXES:
            found.append((browser, hwnd))
        return True
    user32.EnumWindows(proc(each), 0)
    return [(b, auto.ControlFromHandle(h)) for b, h in found]


def _browser_tabs():
    """[(browser, window control, [tab controls])] for every browser window."""
    out = []
    for browser, w in _browser_windows():
        tabs = []

        def walk(c, depth):
            if depth > 12:
                return
            for ch in c.GetChildren():
                if ch.ControlTypeName == "TabItemControl":
                    tabs.append(ch)
                elif ch.ControlTypeName in WALK:
                    walk(ch, depth + 1)
        walk(w, 0)
        if tabs:
            out.append((browser, w, tabs))
    return out


def _tab_shown(w, name, wait_s=1.0):
    import desk
    words = desk.query_words(name)[:4]
    until = time.monotonic() + wait_s
    while time.monotonic() < until:
        if words and desk.match_score(words, w.Name or ""):
            return True
        time.sleep(0.1)
    return False


def _is_front(w):
    return user32.GetForegroundWindow() == w.NativeWindowHandle


def tabs():
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        return {"ok": True, "windows": [
            {"browser": b, "window": w.Name[:80], "tabs": [TAB_NOISE.sub("", t.Name)[:80] for t in ts]}
            for b, w, ts in _browser_tabs()]}


def switch_tab(query, browser=None):
    """Bring the best matching open tab to the front. Misheard names match ("Optima" -> "OPTIMI ..."); a tab the
    tab strip does not list (Zen's pinned and essential tabs) is found by the window titles, the browser's own tab
    search and the vertical tab panel on screen (desk.tab) before giving up."""
    import uiautomation as auto
    import desk
    words = desk.query_words(query)
    with auto.UIAutomationInitializerInThread():
        best, score = None, 0.0
        for b, w, ts in _browser_tabs():
            if browser and b != browser:
                continue
            for t in ts:
                sc = desk.match_score(words, TAB_NOISE.sub("", t.Name))
                if sc > score:
                    best, score = (b, w, t), sc
        if not best:
            try:
                return {**desk.tab(query, browser=browser), "browser": browser or desk.default_browser()}
            except desk.DeskError:
                return {"error": f"no open tab matches {query!r} (tab strip, window titles, tab search and the "
                                 f"tab panel on screen were tried)"}
        b, w, t = best
        name = TAB_NOISE.sub("", t.Name)
        w.SetActive()
        try:
            t.GetSelectionItemPattern().Select()
        except Exception:
            pass
        # Zen took Select() without switching and the agent still said ok (2026-11-11):
        # the window title shows the active tab, so check it.
        if _tab_shown(w, name):
            return {"ok": True, "browser": b, "tab": name[:80], "front": _is_front(w)}
        if _is_front(w):
            t.Click(simulateMove=False)
            if _tab_shown(w, name):
                return {"ok": True, "browser": b, "tab": name[:80], "front": True}
        return {"error": f"could not switch to {name[:60]!r}: "
                         f"{'the tab did not respond' if _is_front(w) else 'another app is in front (a game?)'}"}


# The player's own volume (YouTube Music, YouTube), not Windows: "set the music volume to 20%" took an
# agent 1 min 40 s of screenshots and pixel measuring (2026-11-13). The slider is in the browser's
# accessibility tree with its value; Zen ignores setting it there, but arrow keys on the focused
# slider move it one step, and the new value can be read back.
PLAYER_SLIDERS = {"music": ("YouTube Music", {"AutomationId": "volume-slider"}),
                  "youtube": ("YouTube", None)}


def _slider_ways(site):
    """How to find the player's slider: YouTube Music's by its id; YouTube's by its name, which the page gives in
    the browser's language (the Windows display language; language pack: youtube_volume_slider)."""
    title, how = PLAYER_SLIDERS.get(site, PLAYER_SLIDERS["music"])
    if how is not None:
        return [how]
    return [{"Name": n} for n in reversed(lang.windows().words("youtube_volume_slider"))]
_PLAYER_AT = {}         # site -> the window handle its slider was in last time (searched first)


PLAYER_TABS = {"music": "music.youtube.com", "youtube": "youtube.com/watch"}
VOLUME_JS = """
const p = window.wrappedJSObject.document.getElementById('movie_player');
const v = document.querySelector('video');
if (!p || !p.setVolume) return {error: 'no player'};
const before = p.getVolume();
p.setVolume(args.target);
if (args.target > 0 && p.isMuted && p.isMuted()) p.unMute();
return {before, volume: p.getVolume(), playing: !!(v && !v.paused)};
"""


def _volume_in_background(target, site):
    """The player's own volume through the browser extension: the tab is not shown, the browser stays where it is,
    nothing is typed (2026-11-19). None when the extension cannot do it (then the slider on screen, as before)."""
    try:
        import browserclient
        tabs = browserclient.call("tabs", 10, query=PLAYER_TABS[site], limit=10)["tabs"]
        if site == "youtube":
            tabs = [t for t in tabs if "music.youtube" not in (t.get("url") or "")]
        if not tabs:
            return None
        r = browserclient.call("script", 15, tab=tabs[0]["id"], code=VOLUME_JS, args={"target": target})["result"]
        if not isinstance(r, dict) or r.get("error"):
            return None
        return {"ok": True, "site": site, "volume": r["volume"], "was": r["before"], "how": "background"}
    except Exception as e:      # noqa: BLE001 - no extension, an old one, a page without the player
        log.info("background volume: %s", e)
        return None


def media_volume(value, site="music"):
    done = _volume_in_background(max(0, min(100, int(float(value)))), site)
    if done:
        return done
    import uiautomation as auto
    title, _ = PLAYER_SLIDERS.get(site, PLAYER_SLIDERS["music"])
    ways = _slider_ways(site)
    target = max(0, min(100, int(float(value))))
    with auto.UIAutomationInitializerInThread():
        def find():
            def title_match(w):
                name = (w.Name or "").lower()
                return title.lower() in name and (site != "youtube" or "youtube music" not in name)
            # The window it was in last time, then the ones with the player in the title, then the rest.
            wins = [w for _, w in _browser_windows()]
            wins.sort(key=lambda w: (w.NativeWindowHandle != _PLAYER_AT.get(site), not title_match(w)))
            for w in wins:
                # YouTube Music's slider has a unique AutomationId, so it is found even when the page is a Zen
                # essential / pinned / split tab whose title is not in the window title (the old title-only
                # match reported "not open" while music was playing in the background, 2026-11-16). YouTube's
                # "Volume" slider is generic, so that one still needs the title to avoid the wrong window.
                if title_match(w) or site == "music":
                    for how in ways:
                        sl = w.SliderControl(searchDepth=40, **how)
                        if sl.Exists(1 if title_match(w) else 0):
                            _PLAYER_AT[site] = w.NativeWindowHandle
                            return w, sl
            return None, None
        w, sl = find()
        if sl is None:
            r = switch_tab(title)              # the player tab is not the active one in its window
            if r.get("error"):
                return {"error": f"no {title} tab is open"}
            w, sl = find()
            if sl is None:
                return {"error": f"the {title} volume slider was not found"}
        val = lambda: sl.GetRangeValuePattern().Value  # noqa: E731
        start, prev = val(), user32.GetForegroundWindow()
        try:
            hwnd = w.NativeWindowHandle
            if user32.GetForegroundWindow() != hwnd:
                _front(hwnd)
            sl.SetFocus()
            time.sleep(0.15)
            if start == target:
                return {"ok": True, "site": site, "volume": start}
            key = "{Right}" if target > start else "{Left}"
            auto.SendKeys(key, waitTime=0.12)
            step = abs(val() - start)
            if step == 0:
                # the player is a background / split / essential tab (Zen): the slider has no keyboard focus.
                # Click the track at the target position — that focuses the pane and sets it roughly — then the
                # keys fine-tune it (2026-11-16: YouTube Music playing in a Zen split/essential tab).
                r = sl.BoundingRectangle
                if r.right > r.left:
                    user32.SetCursorPos(int(r.left + (r.right - r.left) * target / 100.0), int((r.top + r.bottom) / 2))
                    time.sleep(0.05)
                    down, up = MOUSE["left"]
                    user32.mouse_event(down, 0, 0, 0, 0)
                    user32.mouse_event(up, 0, 0, 0, 0)
                    time.sleep(0.2)
                    now = val()
                    for _ in range(8):
                        if abs(now - target) < 1.5:
                            break
                        auto.SendKeys("{Right}" if target > now else "{Left}", waitTime=0.07)
                        now = val()
                    if abs(val() - target) <= 6:
                        return {"ok": True, "site": site, "volume": round(val()), "was": round(start), "via": "click"}
                # the player is open but its slider took neither keys nor a click: usually another window holds
                # the foreground (a fullscreen game), so bring the player's tab to the front and try again.
                return {"error": f"{title} is open but its volume could not be set now (another app, e.g. a "
                                  f"fullscreen game, is in front); bring the player to the front and retry",
                        "volume": round(val())}
            n = max(0, round(abs(target - val()) / step))
            for _ in range(min(n, 100)):
                auto.SendKeys(key, waitTime=0.04)
            time.sleep(0.2)
            for _ in range(3):                   # one step off after rounding: correct it
                now = val()
                if abs(now - target) < step / 2 + 0.01:
                    break
                auto.SendKeys("{Right}" if target > now else "{Left}", waitTime=0.1)
            return {"ok": True, "site": site, "volume": round(val()), "was": round(start), "step": step}
        finally:
            if prev and prev != w.NativeWindowHandle:
                _front(prev)


# mouse and keyboard ---------------------------------------------------------------------

MOUSE = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010)}
VK = {"enter": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21,
      "pagedown": 0x22, "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "f11": 0x7A, "f5": 0x74}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def type_text(text):
    """Unicode typing (Turkish letters too), independent of the keyboard layout."""
    for ch in text[:500]:
        for flags in (0x0004, 0x0004 | 0x0002):     # KEYEVENTF_UNICODE, then key up
            inp = _INPUT(type=1)
            inp.ki = _KEYBDINPUT(0, ord(ch), flags, 0, 0)
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.004)


def key_combo(combo):
    """'enter', 'ctrl+l', 'alt+tab', 'f', 'space'."""
    keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
    codes = [VK[k] if k in VK else ord(k.upper()) if len(k) == 1 else None for k in keys]
    if None in codes:
        return {"error": f"unknown key in {combo!r}"}
    for c in codes:
        user32.keybd_event(c, 0, 0, 0)
    for c in reversed(codes):
        user32.keybd_event(c, 0, 2, 0)
    return {"ok": True}


def control(a):
    """Mouse/keyboard: click, double_click, right_click, move (x, y in the last screenshot's
    pixels), type (text), key (combo), scroll (amount, + is down)."""
    act = a.get("op")
    if act in ("click", "double_click", "right_click", "move"):
        x = _shot["left"] + float(a.get("x", 0)) / _shot["scale"]
        y = _shot["top"] + float(a.get("y", 0)) / _shot["scale"]
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        if act != "move":
            down, up = MOUSE["right" if act == "right_click" else "left"]
            for _ in range(2 if act == "double_click" else 1):
                user32.mouse_event(down, 0, 0, 0, 0)
                user32.mouse_event(up, 0, 0, 0, 0)
                time.sleep(0.06)
        return {"ok": True, "screen_x": int(x), "screen_y": int(y)}
    if act == "type":
        type_text(str(a.get("text") or ""))
        return {"ok": True}
    if act == "key":
        return key_combo(str(a.get("key") or ""))
    if act == "scroll":
        user32.mouse_event(0x0800, 0, 0, int(-120 * float(a.get("amount") or 3)), 0)
        return {"ok": True}
    return {"error": f"unknown control op {act!r}"}


def toast(title, text):
    t = ps_quote(title, 80)
    b = ps_quote(text, 300)
    _ps("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        f"$t = $x.GetElementsByTagName('text'); $t.Item(0).InnerText = '{t}'; $t.Item(1).InnerText = '{b}';"
        "$n = [Windows.UI.Notifications.ToastNotification]::new($x);"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Aurora').Show($n)")
    return {"ok": True}


# music ---------------------------------------------------------------------------------------

PLAYING_JS = """
const v = document.querySelector('video');
const t = document.querySelector('ytmusic-player-bar .title');
return {playing: !!(v && !v.paused && v.currentTime > 0), title: t ? t.textContent.trim() : document.title};
"""


def _songs(links):
    """The search page's songs and videos in their order: the top result first."""
    out, seen = [], set()
    for x in links or []:
        m = re.search(r"[?&]v=([\w-]{6,})", x.get("href") or "")
        if m and "music.youtube.com" in (x.get("href") or "") and m.group(1) not in seen and (x.get("text") or "").strip():
            seen.add(m.group(1))
            out.append({"id": m.group(1), "title": x["text"].strip()})
    return out


def play_music(what, browser=None, monitor=None):
    """A song on YouTube Music without touching the screen (2026-11-25: "play Firestarter" went to an agent task
    that asked "Claude Code or Codex?"). The user's YouTube Music tab (else Aurora's own) searches it and opens the
    top result; a page may not start sound by itself, so the media key starts it when it waits. Without the browser
    extension the search opens on the screen."""
    if not what.strip():
        return press_key("play_pause") or {"ok": True}
    search = "https://music.youtube.com/search?q=" + urllib.parse.quote_plus(what)
    try:
        import browserclient
        browserclient.TAB_KEY = "music"
        tabs = browserclient.call("tabs", 10, query="music.youtube.com", limit=10, browser=browser)["tabs"]
        tab = tabs[0]["id"] if tabs else None
        r = browserclient.call("open", 30, url=search, tab=tab, browser=browser)
        tab = (r.get("tab") or r).get("id", tab)
        songs = []
        for _ in range(12):             # the results come in after the page loaded
            read = browserclient.call("read", 15, tab=tab, mode="links", max=20000, browser=browser)
            songs = _songs(read.get("links"))
            if songs:
                break
            time.sleep(0.5)
        if not songs:
            return {"error": f"YouTube Music found nothing for {what!r}"}
        browserclient.call("open", 30, url=f"https://music.youtube.com/watch?v={songs[0]['id']}", tab=tab,
                           browser=browser)
        state = {}
        for i in range(10):
            time.sleep(1)
            state = browserclient.call("script", 10, tab=tab, code=PLAYING_JS, browser=browser).get("result") or {}
            if state.get("playing"):
                break
            if i in (2, 6):
                press_key("play_pause")     # a key the browser takes from the user: the page may start sound
        return {"ok": True, "playing": bool(state.get("playing")), "song": state.get("title") or songs[0]["title"],
                **({} if state.get("playing") else {"note": "the song is open but did not start; it starts with "
                                                              "play_pause or a click on the page"})}
    except Exception as e:      # noqa: BLE001 - no extension, an old one: the search on the screen
        log.info("music in the background: %s", e)
        return open_in(search, _browser(browser), monitor)


# tools ---------------------------------------------------------------------------------------

ACTIONS = ["open_url", "search", "youtube", "music", "tabs", "switch_tab", "launch", "volume_up", "volume_down",
           "mute", "play_pause", "next", "previous", "music_volume", "youtube_volume", "notify", "lock", "unlock", "sleep",
           "shutdown", "cancel_shutdown"]
MONITORS = ["left", "middle", "right", "tv"]
# Which capability (Aurora PC > Capabilities) each action needs.
NEEDS = {**{a: "browser" for a in ("open_url", "search", "youtube", "music", "tabs", "switch_tab")}, "launch": "apps",
         **{a: "media" for a in ("volume_up", "volume_down", "mute", "play_pause", "next", "previous", "music_volume",
                                 "youtube_volume")},
         "notify": "notify", **{a: "power" for a in ("lock", "unlock", "sleep", "shutdown", "cancel_shutdown")}}


def allowed():
    return [a for a in ACTIONS if p.can(NEEDS[a])]


def _browser(browser):
    if browser:
        return browser
    return None if S.get("default_browser", "system") == "system" else S.get("default_browser")


@p.tool("Quick action on this PC. Use it first when one fits exactly: open a site or search (with browser and "
        "monitor when named; tabs and switch_tab before opening a site that may already be open), start an app, "
        "play a song, an artist or an album (music: on YouTube Music, in the background, value = what to play), "
        "media keys and volumes, a notification, lock, unlock (the lock screen; never type a PIN), sleep, shut down. 'The music volume' / 'YouTube Music's volume' "
        "is music_volume (the player's own volume, Windows untouched); a YouTube video's own volume is "
        "youtube_volume; 'the PC's volume' is volume_up / volume_down. Anything else on the PC goes to an agent "
        "task.",
        lambda: {"action": {"type": "string", "enum": allowed()},
         "value": {"type": "string", "description": "url, search words, what to play (music), tab title words "
                                                    "(switch_tab), 0-100 for "
                                                    "music_volume and youtube_volume, app name, notification text, "
                                                    "volume steps or shutdown delay in minutes"},
         "browser": {"type": "string", "enum": ["chrome", "zen", "edge"],
                     "description": "for open_url/search/youtube when the user names a browser"},
         "monitor": {"type": "string", "enum": MONITORS,
                     "description": "for open_url/search/youtube when the user names a screen: left, middle (main), "
                                    "right, tv (television)"},
         "confirmed": {"type": "boolean", "description": "only after the user said yes to the confirmation"}},
        required=["action"])
def action(action, value=None, browser=None, monitor=None, confirmed=False):
    v = unmask(str(value or ""))
    if action not in NEEDS:
        return {"error": f"unknown action {action!r}"}
    if not p.can(NEEDS[action]):
        return {"error": f"{action} is switched off on this PC (capability {NEEDS[action]})"}
    if action == "shutdown" and not confirmed:
        return {"needs_confirmation": True, "say": lang.t("Shall I shut down the PC?")}
    if action in ("volume_up", "volume_down"):
        press_key(action, max(1, min(25, int(v) // 2)) if v.isdigit() else 5)
        return {"ok": True}
    if action in ("mute", "play_pause", "next", "previous"):
        press_key(action)
        return {"ok": True}
    if action in ("music_volume", "youtube_volume"):
        # The player's own slider (YouTube Music / YouTube), not Windows: about 3 s instead of an agent.
        return media_volume(int(float(v)) if v.replace(".", "").isdigit() else 50,
                            "music" if action == "music_volume" else "youtube")
    if action == "tabs":
        return tabs()
    if action == "switch_tab":
        return switch_tab(v, browser)
    if action == "open_url":
        return open_in(v if re.match(r"^https?://", v) else "https://" + v, _browser(browser), monitor)
    if action == "music":
        return play_music(v, browser, monitor)
    if action in ("search", "youtube"):
        q = urllib.parse.quote_plus(v)
        url = f"https://www.youtube.com/results?search_query={q}" if action == "youtube" else \
            f"https://www.google.com/search?q={q}"
        return open_in(url, _browser(browser), monitor)
    if action == "launch":
        return launch(v)
    if action == "notify":
        return toast("Aurora", v)
    if action == "lock":
        user32.LockWorkStation()
        return {"ok": True}
    if action == "unlock":
        return unlock()
    if action == "sleep":
        threading.Timer(2, lambda: subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])).start()
        return {"ok": True}
    if action == "shutdown":
        minutes = max(0, int(v) if v.isdigit() else 0)
        subprocess.run(["shutdown", "/s", "/t", str(max(30, minutes * 60))])
        return {"ok": True, "in_s": max(30, minutes * 60)}
    if action == "cancel_shutdown":
        subprocess.run(["shutdown", "/a"])
        return {"ok": True}
    return {"error": f"unknown action {action!r}"}


def screens_note():
    """The screen layout for the tool's description: the user's own words (setting "screens"), else what Windows
    reports (no layout is assumed, 2026-11-18)."""
    if (S.get("screens") or "").strip():
        return S["screens"].strip()
    try:
        mons = monitors()
    except Exception:       # noqa: BLE001
        return "the screens of this PC"
    desk = sorted(m for m in mons if m[1] <= 0 < m[3]) or mons
    names = {1: ["middle (main)"], 2: ["left", "right"]}.get(
        len(desk), ["left", "middle (main)", "right"])
    text = (f"{len(desk)} monitor{'s side by side: ' + ', '.join(names) if len(desk) > 1 else ': ' + names[0]}")
    if len(mons) > len(desk):
        text += ", and a screen outside that row (tv)"
    return text


@p.tool("See this PC's screen (an image after this call). " + screens_note() + ". Pick the one the user "
        "names. Never just because earlier turns looked.",
        {"which": {"type": "string", "enum": MONITORS + ["active", "all"],
                   "description": "one monitor, the active window, or all monitors (default all)"}})
def screen(which="all"):
    if locked():
        return {"error": "locked", "note": LOCKED}
    shot = screenshot(which or "all")
    note = (f"This is the PC screen now ({which}, {shot['width']}x{shot['height']} pixels; active window: "
            f"{shot['window']}). windows_control x/y use this image's pixels.")
    return ("content", [{"type": "text", "text": note},
                        {"type": "image", "mimeType": "image/jpeg", "data": shot["jpeg"]}])


@p.tool("Use this PC's mouse and keyboard. x and y are pixel coordinates in the last screen image. Look at the one "
        "monitor first (not all, too small to click), then act; look again to check when it matters. For more "
        "than a few steps use an agent task instead.",
        {"op": {"type": "string", "enum": ["click", "double_click", "right_click", "move", "type", "key", "scroll"]},
         "x": {"type": "number"}, "y": {"type": "number"},
         "text": {"type": "string", "description": "for type"},
         "key": {"type": "string", "description": "for key, e.g. enter, space, ctrl+l, alt+tab, f"},
         "amount": {"type": "number", "description": "for scroll: notches, positive is down"}},
        required=["op"])
def control_tool(op, **a):
    if locked():
        return {"error": "locked", "note": LOCKED}
    if a.get("text"):
        a["text"] = unmask(a["text"])
    r = control({"op": op, **a})
    if r.get("ok") and op != "type":
        time.sleep(0.6)   # let the click land before a following look
    return r


p.tools["control"] = (control_tool, {**p.tools.pop("control_tool")[1], "name": "control"})


# The fast desktop tools (desk.py) the agent's tasks have, for the assistant itself: it looked at Steam with
# screenshots and clicked a guessed point (2026-11-16) where one call reads the window's text in 0.1 s.

def _desk(fn, *a, **k):
    if locked():
        return {"error": "locked", "note": LOCKED}
    import desk
    try:
        return fn(desk)(*a, **k)
    except desk.DeskError as e:
        return {"error": str(e)}


@p.tool("Read this PC without a picture, in under a second. windows: every open window with its monitor and "
        "whether it is in front; read: the visible text of one window; find: elements with a text in one window "
        "and where they are; elements: the buttons, fields and links of one window. Use it before screen: a "
        "screenshot only when the text does not tell (a picture, a layout). Steam is read with OCR and must be "
        "uncovered.",
        {"op": {"type": "string", "enum": ["windows", "read", "find", "elements"]},
         "window": {"type": "string", "description": "a word of its title or the app (zen, steam); default the "
                                                     "front window"},
         "text": {"type": "string", "description": "find: the text to look for"}},
        required=["op"])
def look_desk(op, window=None, text=None):
    if op == "windows":
        return _desk(lambda d: lambda: {"windows": [d._public(w) for w in d.windows()]})
    if op == "read":
        return _desk(lambda d: d.read_text, window, 3000)
    if op == "find":
        return _desk(lambda d: d.find, text or "", window)
    if op == "elements":
        return _desk(lambda d: d.elements, window, None, 80)
    return {"error": f"unknown op {op!r}"}


@p.tool("Act on this PC by names, not coordinates: focus an app (starts it if needed), tab: switch the browser "
        "to a tab by title words or open a url, click an element by its text in a window (near: the one in the "
        "row of that name, e.g. text 'ID' near 'LastUpdate'), type into the focused field, press keys, wait until "
        "a text appears, tray: a tray icon and its menu item. One or two quick steps; more is an agent task or a "
        "script.",
        {"op": {"type": "string", "enum": ["focus", "tab", "click", "type", "key", "wait", "tray"]},
         "app": {"type": "string", "description": "focus: the app"},
         "window": {"type": "string"}, "text": {"type": "string", "description": "click / type / wait: the text"},
         "near": {"type": "string"}, "url": {"type": "string"}, "match": {"type": "string"},
         "keys": {"type": "string", "description": "key: e.g. enter, ctrl+l"},
         "enter": {"type": "boolean"}, "timeout": {"type": "number"},
         "icon": {"type": "string"}, "item": {"type": "string"}},
        required=["op"])
def desk_act(op, app=None, window=None, text=None, near=None, url=None, match=None, keys=None, enter=False,
             timeout=20, icon=None, item=None):
    if op == "focus":
        return _desk(lambda d: d.focus, app or window or "")
    if op == "tab":
        return _desk(lambda d: d.tab, match or text, url, _browser(None))
    if op == "click":
        return _desk(lambda d: d.click, text, window, near=near)
    if op == "type":
        return _desk(lambda d: d.type_text, unmask(text or ""), bool(enter))
    if op == "key":
        return _desk(lambda d: d.key, keys or text or "")
    if op == "wait":
        return _desk(lambda d: d.wait_text, text or "", window, float(timeout or 20))
    if op == "tray":
        return _desk(lambda d: d.tray, icon or "", item)
    return {"error": f"unknown op {op!r}"}


p.tools["desk"] = (desk_act, {**p.tools.pop("desk_act")[1], "name": "desk"})


# Told to the assistant with every request while it holds: it knows before it tries to look or type.
p.context = lambda: ("The PC is at the lock screen now: " + LOCKED) if locked() else ""

if __name__ == "__main__":
    import widgets
    widgets.start(p)                # this PC's status and what is playing, as widgets for Aurora's screen
    p.run()
