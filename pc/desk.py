"""Fast desktop helpers: windows, focus, elements, clicks and keys straight from Win32 and UI
Automation, without screenshots.

Measured on 20 agent runs (2026-11-16): switching to an app took 1.8 s typically but hung for 680 s
while a game was in front, a whole-desktop Snapshot took 10-54 s, and fixed waits added minutes.
Everything here is scoped to one window, has a time limit and answers in well under a second.

Used by desk_mcp.py (tools for the agent's tasks) and taskscripts.py (saved-task scripts).
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import pathlib
import re
import subprocess
import time

import lang

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)     # pixels of UIA rectangles = cursor pixels
except OSError:
    user32.SetProcessDPIAware()


class DeskError(Exception):
    pass


def fold(s):
    """The loose matching form in Aurora's language (case and accents folded)."""
    return lang.L().fold(s or "")


# monitors -------------------------------------------------------------------------------

def monitors():
    rects = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(h, dc, r, lp):
        rects.append((r.contents.left, r.contents.top, r.contents.right, r.contents.bottom))
        return 1
    user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return sorted(rects)


def monitor_names():
    """{rect: name}: the row of the primary monitor is left / middle / right, anything else tv."""
    mons = monitors()
    desk = sorted(m for m in mons if m[1] <= 0 < m[3]) or mons
    names = {m: "tv" for m in mons}
    names[desk[0]] = "left"
    names[desk[-1]] = "right"
    names[desk[len(desk) // 2]] = "middle"      # one or two monitors: the right-hand one is the middle
    return names


def monitor_of(rect):
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    for m, name in monitor_names().items():
        if m[0] <= cx < m[2] and m[1] <= cy < m[3]:
            return name
    return None


def monitor_rect(name):
    return next((m for m, n in monitor_names().items() if n == name), None)


# windows --------------------------------------------------------------------------------

def _process_name(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "", pid.value
    try:
        buf, size = ctypes.create_unicode_buffer(520), wt.DWORD(520)
        kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        return pathlib.Path(buf.value).stem, pid.value
    finally:
        kernel32.CloseHandle(h)


def _cloaked(hwnd):
    val = ctypes.c_int(0)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(val), ctypes.sizeof(val))
    except OSError:
        return False
    return bool(val.value)


NOT_APPS = {"textinputhost", "applicationframehost", "shellexperiencehost", "razerappengine", "nvidia overlay",
            "nvidia share"}      # invisible overlays that sit on top of everything


def windows():
    """Top-level app windows, front to back: hwnd, title, app (process), monitor, state."""
    out, rect, title = [], wt.RECT(), ctypes.create_unicode_buffer(512)
    front = user32.GetForegroundWindow()
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(h, lp):
        # InternalGetWindowText reads the title without a message to the window: GetWindowText waits for an
        # app that is busy (the Harvester right after "Update now": a focus took 9.5 s, 2026-11-16).
        if not user32.IsWindowVisible(h) or _cloaked(h) or not user32.InternalGetWindowText(h, title, 512):
            return True
        if user32.GetWindow(h, 4):                  # GW_OWNER: dialogs and tool windows of another window
            return True
        user32.GetWindowRect(h, ctypes.byref(rect))
        r = (rect.left, rect.top, rect.right, rect.bottom)
        minimized = bool(user32.IsIconic(h))
        app, pid = _process_name(h)
        if app.lower() in NOT_APPS or title.value in ("Program Manager", "RzMonitorForegroundWindow"):
            return True
        out.append({"hwnd": h, "title": title.value, "app": app, "pid": pid,
                    "monitor": None if minimized else monitor_of(r),
                    "state": "front" if h == front else "minimized" if minimized else
                    "maximized" if user32.IsZoomed(h) else "normal", "rect": r})
        return True
    user32.EnumWindows(proc(cb), 0)
    return out


def front():
    h = user32.GetForegroundWindow()
    return next((w for w in windows() if w["hwnd"] == h), {"hwnd": h, "title": "", "app": "", "state": "front"})


def match_window(name, wins=None):
    """The front-most window whose title or app name contains name (accents and case ignored)."""
    if not name:
        return front()
    want = fold(name).strip()
    wins = windows() if wins is None else wins
    for test in (lambda w: fold(w["app"]) == want, lambda w: want in fold(w["title"]),
                 lambda w: want in fold(w["app"])):
        hit = next((w for w in wins if test(w)), None)
        if hit:
            return hit
    return None


def _bring(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                              # SW_RESTORE
    fg = user32.GetForegroundWindow()
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(fg, None)
    # A background process may not take the foreground unless it shares input with the front thread
    # or a key event came first; both, and never a blocking call (the 680 s hang).
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    attached = other and other != me and user32.AttachThreadInput(me, other, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, other, False)


def focus(name, launch_if_missing=True, wait_s=20.0):
    """Bring an app's window to the front. When it has no window (not running, or only in the tray
    like Steam) it is started and its window awaited."""
    w = match_window(name)
    if w is None:
        if not launch_if_missing:
            raise DeskError(f"no window matches {name!r}")
        launch(name)
        deadline = time.monotonic() + wait_s
        while w is None and time.monotonic() < deadline:
            time.sleep(0.5)
            w = match_window(name)
        if w is None:
            raise DeskError(f"{name!r} was started but no window appeared in {wait_s:.0f} s")
    for _ in range(3):
        _bring(w["hwnd"])
        time.sleep(0.15)
        if user32.GetForegroundWindow() == w["hwnd"]:
            _aim(w["hwnd"], w.get("app", ""))
            return {**_public(w), "state": "front"}
    fg = front()
    raise DeskError(f"could not bring {w['title']!r} to the front; {fg.get('title') or fg.get('app')!r} keeps "
                    f"it (a full-screen game?)")


def _public(w):
    return {k: w[k] for k in ("title", "app", "monitor", "state") if k in w}


# The window the task works in: keys and typing go there and nowhere else. 2026-11-19: focus had moved to a chat app
# (the user was typing there) and a ctrl+l + address + Enter meant for Zen was added to the user's draft and sent.
# Shared through a small file with the other input tools (windows-mcp behind mcp_privacy.py run in another process).
TARGET_S = 180.0
_TARGET = {"hwnd": 0, "pid": 0, "app": "", "at": 0.0}


def _target_file():
    try:
        from common import aurora_home
        return aurora_home() / "desk-target.json"
    except Exception:       # noqa: BLE001 - no home: this process only
        return None


TARGET_FILE = _target_file()


def _load_target():
    if TARGET_FILE is None:
        return
    try:
        t = json.loads(TARGET_FILE.read_text(encoding="utf-8"))
        if float(t.get("at") or 0) > _TARGET["at"]:
            _TARGET.update({k: t[k] for k in ("hwnd", "pid", "app", "at") if k in t})
    except (OSError, ValueError):
        pass


def _pid(hwnd):
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _aim(hwnd, app=""):
    """Remember the window the task chose (focus, click, tab)."""
    if hwnd:
        _TARGET.update(hwnd=hwnd, pid=_pid(hwnd), app=app or _TARGET["app"], at=time.time())
        if TARGET_FILE is not None:
            try:
                TARGET_FILE.write_text(json.dumps(_TARGET), encoding="utf-8")
            except OSError:
                pass


def _guard(window=None):
    """Before keys or typing: the window in front must be the one the task works in (or one of the same app: its
    dialog). Another app in front (the user's own window, a notification) is never typed into: ours is brought
    back once, else nothing is sent."""
    if window:
        w = match_window(window)
        if w is None:
            raise DeskError(f"no window matches {window!r}: nothing typed")
        if user32.GetForegroundWindow() != w["hwnd"] and _pid(user32.GetForegroundWindow()) != _pid(w["hwnd"]):
            focus(window, launch_if_missing=False)
        _aim(w["hwnd"], w.get("app", ""))
        return
    _load_target()
    t = _TARGET
    if not t["hwnd"] or time.time() - t["at"] > TARGET_S:
        return                                     # nothing chosen lately: the front window, as asked
    fg = user32.GetForegroundWindow()
    if fg == t["hwnd"] or (t["pid"] and _pid(fg) == t["pid"]):
        t["at"] = time.time()
        return
    if user32.IsWindow(t["hwnd"]):
        _bring(t["hwnd"])
        time.sleep(0.15)
        if user32.GetForegroundWindow() == t["hwnd"]:
            t["at"] = time.time()
            return
    now = front()
    raise DeskError(f"the keyboard is on {now.get('title') or now.get('app')!r}, not on {t['app'] or 'the task window'}: "
                    f"nothing typed. Bring the right window to the front (focus, or window=) and try again.")


# launching ------------------------------------------------------------------------------

KNOWN_EXES = {
    "steam": [pathlib.Path(os.environ.get("ProgramFiles(x86)", "")) / "Steam/steam.exe"],
    "zen": [pathlib.Path(os.environ.get("ProgramFiles", "")) / "Zen Browser/zen.exe"],
    "chrome": [pathlib.Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
               pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"],
}
_apps = {"at": 0.0, "list": []}


def _start_apps():
    if time.monotonic() - _apps["at"] > 600 or not _apps["list"]:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | Select-Object Name,AppID"
                            " | ConvertTo-Json -Compress"], capture_output=True, text=True, encoding="utf-8",
                           timeout=40, creationflags=subprocess.CREATE_NO_WINDOW)
        data = json.loads(r.stdout or "[]")
        _apps.update(list=data if isinstance(data, list) else [data], at=time.monotonic())
    return _apps["list"]


def launch(name):
    want = fold(name).strip()
    for key, paths in KNOWN_EXES.items():
        if key in want:
            exe = next((p for p in paths if p.exists()), None)
            if exe:
                subprocess.Popen([str(exe)], creationflags=subprocess.CREATE_NO_WINDOW)
                return {"ok": True, "app": exe.stem}
    best = None
    for a in _start_apps():
        n = fold(a.get("Name"))
        score = 3 if n == want else 2 if n.startswith(want) else 1 if want in n else 0
        if score and (best is None or score > best[0] or (score == best[0] and len(n) < len(fold(best[1]["Name"])))):
            best = (score, a)
    if not best:
        raise DeskError(f"no app named {name!r}")
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{best[1]['AppID']}"])
    return {"ok": True, "app": best[1]["Name"]}


# UI Automation --------------------------------------------------------------------------

_UIA = {}
ROLE = {50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "hyperlink", 50006: "image",
        50007: "listitem", 50008: "list", 50009: "menu", 50010: "menubar", 50011: "menuitem", 50013: "radio",
        50015: "slider", 50018: "tab", 50019: "tabitem", 50020: "text", 50021: "toolbar", 50023: "tree",
        50024: "treeitem", 50025: "custom", 50026: "group", 50028: "datagrid", 50029: "dataitem",
        50030: "document", 50032: "window", 50033: "pane", 50036: "table"}
ACTIVE = {"button", "checkbox", "combobox", "edit", "hyperlink", "listitem", "menuitem", "radio", "slider",
          "tabitem", "treeitem", "dataitem"}


def _uia():
    """The IUIAutomation COM object, one per thread."""
    import threading
    key = threading.get_ident()
    if key not in _UIA:
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation
        _UIA[key] = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)
    return _UIA[key]


def _element(e, wrect=None):
    r = e.CurrentBoundingRectangle
    role = ROLE.get(e.CurrentControlType, str(e.CurrentControlType))
    out = {"name": (e.CurrentName or "")[:120], "role": role, "x": (r.left + r.right) // 2,
           "y": (r.top + r.bottom) // 2, "w": r.right - r.left, "h": r.bottom - r.top}
    if e.CurrentAutomationId:
        out["id"] = e.CurrentAutomationId[:60]
    try:
        v = e.GetCurrentPropertyValue(30045)                   # ValuePattern.Value
        if v and isinstance(v, str) and v != out["name"]:
            out["value"] = v[:200]
    except Exception:
        pass
    return out


def _root(window):
    w = match_window(window) if window else front()
    if w is None:
        raise DeskError(f"no window matches {window!r}")
    return w, _uia().ElementFromHandle(w["hwnd"])


# Apps built on CEF (Steam) expose no accessibility tree: four empty panes. Their text is read with
# Windows' own OCR instead (about 0.2 s a window, on the CPU, no model).

def _tree_empty(root):
    return root.FindAll(4, _uia().CreateTrueCondition()).Length < 8


def window_image(hwnd):
    """The window's own picture, also when other windows cover it (PrintWindow with PW_RENDERFULLCONTENT, which
    Chromium/CEF windows such as Steam's draw for). -> (PIL image, its screen rect) or None."""
    from PIL import Image
    gdi32 = ctypes.windll.gdi32
    r = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)) or user32.IsIconic(hwnd):
        return None
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        return None
    hdc = user32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mdc, bmp)
    try:
        if not user32.PrintWindow(hwnd, mdc, 2):
            return None

        class BMI(ctypes.Structure):
            _fields_ = [("size", wt.DWORD), ("w", wt.LONG), ("h", wt.LONG), ("planes", wt.WORD), ("bits", wt.WORD),
                        ("comp", wt.DWORD), ("img", wt.DWORD), ("xp", wt.LONG), ("yp", wt.LONG), ("used", wt.DWORD),
                        ("imp", wt.DWORD)]
        bi = BMI(ctypes.sizeof(BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0):
            return None
        img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(hwnd, hdc)
    if not img.getbbox():
        return None                    # all black: the window did not draw itself
    return img, (r.left, r.top, r.right, r.bottom)


def ocr(window=None, rect=None):
    """Lines of text in a window (or a screen rectangle) with screen coordinates of every word. A window is read
    from its own picture, so a window behind others is read, not what covers it (2026-11-21: a check for STOP on
    Steam, which was behind a chat app, read STOP in the chat in front and skipped an account)."""
    import asyncio
    import io
    from PIL import ImageGrab
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream
    img = None
    if rect is None:
        w = window if isinstance(window, dict) else match_window(window) if window else front()
        if not w or "rect" not in w:
            raise DeskError(f"no window matches {window!r}")
        shot = window_image(w["hwnd"]) if w.get("hwnd") else None
        if shot:
            img, rect = shot
        else:
            rect = w["rect"]
    if img is None:
        img = ImageGrab.grab(bbox=rect, all_screens=True)
    png = io.BytesIO()
    img.save(png, "PNG")

    async def run():
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(png.getvalue())
        await writer.store_async()
        stream.seek(0)
        bitmap = await (await BitmapDecoder.create_async(stream)).get_software_bitmap_async()
        return await OcrEngine.try_create_from_user_profile_languages().recognize_async(bitmap)
    lines = []
    for line in asyncio.run(run()).lines:
        words = [(wd.text, (rect[0] + int(wd.bounding_rect.x), rect[1] + int(wd.bounding_rect.y),
                            int(wd.bounding_rect.width), int(wd.bounding_rect.height))) for wd in line.words]
        if words:
            lines.append(words)
    return lines


def ocr_find(text, window=None, limit=20, exact=False):
    """Words or word runs matching text in a window's OCR, as elements with their centre. exact: the whole
    word(s), not inside another ("STOP" is not in "without stopping")."""
    want = fold(text).strip()
    out = []
    for words in ocr(window):
        for i in range(len(words)):
            for j in range(i + 1, min(len(words), i + 8) + 1):
                run = " ".join(t for t, _ in words[i:j])
                if (fold(run).strip(" .,:;!?'\"()") == want) if exact else want in fold(run):
                    xs = [b for _, b in words[i:j]]
                    l, t = min(b[0] for b in xs), min(b[1] for b in xs)
                    r, btm = max(b[0] + b[2] for b in xs), max(b[1] + b[3] for b in xs)
                    out.append({"name": run, "role": "text", "x": (l + r) // 2, "y": (t + btm) // 2,
                                "w": r - l, "h": btm - t, "source": "ocr"})
                    break
            if len(out) >= limit:
                break
    out.sort(key=lambda el: (fold(el["name"]) != want, el["y"], el["x"]))
    return out


def find(text, window=None, role=None, exact=False, limit=20, include_hidden=False):
    """Elements in one window (default: the front one) whose name contains text, front to back by
    on-screen position. Runs inside the app's accessibility provider: no tree walk, no image. A window
    without an accessibility tree (Steam) is read with OCR."""
    uia = _uia()
    w, root = _root(window)
    if _tree_empty(root):
        return {"window": _public(w), "found": ocr_find(text, w, limit, exact), "source": "ocr"}
    flags = 1 if exact else 3                                   # 1 ignore case, 2 match substring
    cond = uia.CreatePropertyConditionEx(30005, text, flags)
    found = root.FindAll(4, cond)                               # TreeScope_Descendants
    out = []
    for i in range(found.Length):
        e = found.GetElement(i)
        try:
            if not include_hidden and e.CurrentIsOffscreen:
                continue
            el = _element(e)
        except Exception:
            continue
        if el["w"] <= 0 or el["h"] <= 0 or (role and el["role"] != role):
            continue
        out.append(el)
        if len(out) >= limit:
            break
    want = fold(text)
    out.sort(key=lambda el: (fold(el["name"]) != want, el["role"] not in ACTIVE, el["y"], el["x"]))
    return {"window": _public(w), "found": out}


def elements(window=None, roles=None, limit=150):
    """What a person can act on in one window: named buttons, fields, links, items, with positions
    and field values. The fast replacement for a whole-desktop Snapshot."""
    uia = _uia()
    w, root = _root(window)
    if _tree_empty(root):
        found = [{"name": " ".join(t for t, _ in words), "role": "text",
                  "x": words[0][1][0] + (words[-1][1][0] + words[-1][1][2] - words[0][1][0]) // 2,
                  "y": words[0][1][1] + words[0][1][3] // 2, "source": "ocr"} for words in ocr(w)]
        return {"window": _public(w), "elements": found[:limit], "more": len(found) > limit, "source": "ocr"}
    want = set(roles or ACTIVE)
    found = root.FindAll(4, uia.CreatePropertyCondition(30022, False))           # IsOffscreen = false
    out, seen = [], set()
    deadline = time.monotonic() + 3.0
    for i in range(found.Length):
        if time.monotonic() > deadline or len(out) >= limit:
            break
        try:
            el = _element(found.GetElement(i))
        except Exception:
            continue
        if el["role"] not in want or el["w"] <= 0 or not (el["name"] or el.get("value")):
            continue
        key = (el["name"], el["x"], el["y"])
        if key in seen:
            continue
        seen.add(key)
        out.append(el)
    return {"window": _public(w), "elements": out, "more": found.Length > len(out)}


def _rows(root, details=False, within=None):
    """(y, x, text) of the visible text and data elements under root; with details also an element's description
    (a web page's title="..." tooltip: "Token expired"). within (l, t, r, b): every element inside that
    rectangle, also the ones the browser calls offscreen: Zen marks a page's floating hover card so (2026-11-19)."""
    uia = _uia()
    found = root.FindAll(4, uia.CreateTrueCondition() if within else uia.CreatePropertyCondition(30022, False))
    rows = []
    for i in range(found.Length):
        e = found.GetElement(i)
        try:
            el = _element(e)
        except Exception:
            continue
        t = el.get("value") or el["name"]
        if details:
            try:
                d = e.GetCurrentPropertyValue(30159) or e.GetCurrentPropertyValue(30013)    # FullDescription, HelpText
            except Exception:
                d = None
            if d and isinstance(d, str) and d.strip() and d.strip() != t:
                t = f"{t} [{d.strip()[:200]}]" if t else f"[{d.strip()[:200]}]"
        if within and not (within[0] <= el["x"] <= within[2] and within[1] <= el["y"] <= within[3]):
            continue
        if not t or el["w"] <= 0 or el["role"] in ("window", "pane", "group", "custom") and not el.get("value") \
                and not (details and t.startswith("[")):
            continue
        rows.append((el["y"], el["x"], t))
    rows.sort()
    return rows


def read_text(window=None, limit=4000, details=False):
    """The visible text of one window, top to bottom (names of text and data elements). details: with each
    element's description too (tooltips of a web page)."""
    w, root = _root(window)
    if _tree_empty(root):
        text = "\n".join(" ".join(t for t, _ in words) for words in ocr(w))
        return {"window": _public(w), "text": text[:limit], "source": "ocr"}
    rows, size = _rows(root, details), 0
    lines, last = [], None
    for y, x, t in rows:
        if t == last:
            continue
        last = t
        lines.append(t)
        size += len(t) + 1
        if size > limit:
            lines.append("…")
            break
    return {"window": _public(w), "text": "\n".join(lines)}


def wait_text(text, window=None, timeout=30.0, gone=False, role=None):
    """Return as soon as an element with this text appears (or disappears with gone=True)."""
    timeout = max(0.5, min(float(timeout), 180.0))
    start = time.monotonic()
    last_err = None
    while True:
        try:
            hits = find(text, window, role=role, limit=1)["found"]
            if bool(hits) != bool(gone):
                return {"ok": True, "after_s": round(time.monotonic() - start, 1), **({"at": hits[0]} if hits else {})}
        except DeskError as e:          # the window is not there yet
            last_err = str(e)
        if time.monotonic() - start > timeout:
            raise DeskError(f"{text!r} {'still there' if gone else 'did not appear'} after {timeout:.0f} s"
                            + (f" ({last_err})" if last_err else ""))
        time.sleep(0.4)


# mouse and keyboard ---------------------------------------------------------------------

def _mouse(x, y, button="left", double=False):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    down, up = {"left": (2, 4), "right": (8, 16), "middle": (32, 64)}[button]
    for _ in range(2 if double else 1):
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.03)
        user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.06)


def _norm_name(s):
    """An account or row name to compare: no '#1234' tag, no case, accents or punctuation."""
    return re.sub(r"[^a-z0-9]", "", fold(re.sub(r"#\d+\s*$", "", s or "")))


def _page(root):
    """In a browser only the page on show: background tabs keep their pages in the tree (a Kick chat's names were
    candidates, 2026-11-16), and the window's own buttons are not the page (their tooltips came up as a hover
    card, 2026-11-19). Other windows: root itself."""
    docs = root.FindAll(4, _uia().CreatePropertyCondition(30003, 50030))
    for i in range(docs.Length):
        d = docs.GetElement(i)
        if not d.CurrentIsOffscreen:
            return d
    return root


def find_name(name, window=None):
    """The one element whose text is this name, allowing a misheard spelling (lilgrande -> LilGranade):
    exact, else the only one containing it, else the clearly closest. Never a guess between two."""
    import difflib
    uia = _uia()
    w, root = _root(window)
    root = _page(root)
    # Rows scrolled out of view count too (a long list): the chosen one is scrolled into view.
    found = root.FindAll(4, uia.CreateTrueCondition())
    cands = {}
    for i in range(found.Length):
        e = found.GetElement(i)
        try:
            label = e.CurrentName or ""
        except Exception:
            continue
        n = _norm_name(label)
        if n and len(label) <= 60 and n not in cands:
            cands[n] = e
    want = _norm_name(name)
    if not want:
        raise DeskError("empty name")
    pick = cands.get(want)
    if pick is None:
        inside = [n for n in cands if want in n or (len(n) >= 4 and n in want)]
        if len(inside) == 1:
            pick = cands[inside[0]]
    if pick is None:
        scored = sorted(((difflib.SequenceMatcher(None, want, n).ratio(), n) for n in cands), reverse=True)
        if scored and scored[0][0] >= 0.8 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08):
            pick = cands[scored[0][1]]
        else:
            raise DeskError(f"no row named {name!r}; closest: {[cands[n].CurrentName for _, n in scored[:3]]}")
    if pick.CurrentIsOffscreen:
        try:
            import comtypes.gen.UIAutomationClient as C
            pick.GetCurrentPattern(10017).QueryInterface(C.IUIAutomationScrollItemPattern).ScrollIntoView()
            time.sleep(0.3)
        except Exception:
            pass
    el = _element(pick)
    if el["w"] <= 0 or pick.CurrentIsOffscreen:
        raise DeskError(f"the row {el['name']!r} is not on screen and could not be scrolled to")
    return el


def click(text=None, window=None, role=None, nth=1, button="left", double=False, x=None, y=None, exact=False,
          near=None):
    """Click an element by its text in one window (its window comes to the front first), or a point. With
    near: the element with exactly this text in the same row as the name near (the ID button of one
    account's row), the name matched as find_name does."""
    if window:              # first: an OCR read needs the window uncovered, and the click must land on it
        w = match_window(window)
        if w and user32.GetForegroundWindow() != w["hwnd"]:
            focus(window, launch_if_missing=False)
        if w:
            _aim(w["hwnd"], w.get("app", ""))
    if text and near:
        anchor = find_name(near, window)
        hits = [h for h in find(text, window, role=role, exact=True, limit=200)["found"]
                if fold(h["name"]) == fold(text)]
        row = [h for h in hits if abs(h["y"] - anchor["y"]) <= max(12, anchor["h"])]
        if not row:
            raise DeskError(f"no {text!r} in the row of {anchor['name']!r}")
        el = min(row, key=lambda h: (abs(h["y"] - anchor["y"]), abs(h["x"] - anchor["x"])))
        _mouse(el["x"], el["y"], button, double)
        return {"ok": True, "clicked": {**el, "row": anchor["name"]}}
    if text:
        hits = find(text, window, role=role, exact=exact, limit=max(1, int(nth)))["found"]
        if len(hits) < int(nth):
            raise DeskError(f"no {role or 'element'} {text!r} in {window or 'the front window'}")
        el = hits[int(nth) - 1]
        x, y = el["x"], el["y"]
    elif x is None or y is None:
        raise DeskError("click needs text or x and y")
    else:
        el = None
    _mouse(x, y, button, double)
    return {"ok": True, "clicked": el or {"x": x, "y": y}}


def _move(x, y):
    """The pointer onto a point with a real move event: a page's hover (onMouseEnter) needs one."""
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(0x0001, 1, 0, 0, 0)
    user32.mouse_event(0x0001, -1, 0, 0, 0)


def hover(texts, window=None, wait_s=2.0):
    """Rest the pointer on each element (an account name: misheard spellings allowed, as find_name) and read what
    appears while it is there: a hover card or a tooltip ("Token 23 h 0 min"). Many names in one call, without
    opening any page. Returns [{"name", "appeared": [lines], "text": the lines joined}] in order."""
    if isinstance(texts, str):
        texts = [texts]
    if window:
        w = match_window(window)
        if w and user32.GetForegroundWindow() != w["hwnd"]:
            focus(window, launch_if_missing=False)
    w, root = _root(window)
    root = _page(root)
    home = ctypes.wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(home))
    box = w.get("rect")
    if box:                     # off the page (the window's top edge): no card is showing for the "before"
        _move((box[0] + box[2]) // 2, box[1] + 3)
        time.sleep(0.3)
    base = {(t2, x // 4, y // 4) for y, x, t2 in _rows(root, True, box)}
    out = []
    for name in texts[:40]:
        try:
            el = find_name(name, window)
        except DeskError as e:
            out.append({"name": name, "error": str(e)})
            continue
        _move(el["x"], el["y"])
        new, deadline = [], time.monotonic() + wait_s
        while not new and time.monotonic() < deadline:
            time.sleep(0.25)
            fresh = [(y, x, t2) for y, x, t2 in _rows(root, True, box) if (t2, x // 4, y // 4) not in base]
            # one line of the card at a time, label before value (a value sits a pixel or two higher)
            new = [t2 for y, x, t2 in sorted(fresh, key=lambda r: (round(r[0] / 10), r[1]))]
        out.append({"name": el["name"], "appeared": new[:30], "text": " ".join(new)[:600]})
    user32.SetCursorPos(home.x, home.y)
    return {"window": _public(w), "hovered": out}


class _KI(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


def send_keys(events):
    """[(vk, scan, flags)] through SendInput, one by one."""
    for vk, scan, flags in events:
        inp = _INPUT(type=1)
        inp.ki = _KI(vk, scan, flags, 0, 0)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.01)


KEYUP, UNICODE, EXTENDED = 0x0002, 0x0004, 0x0001
VK = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "return": 0x0D,
      "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21,
      "pagedown": 0x22, "insert": 0x2D, **{f"f{i}": 0x6F + i for i in range(1, 13)}}
EXT = {0x2E, 0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x2D, 0x5B}


def _vk(name):
    name = name.strip().lower()
    if name in VK:
        return VK[name]
    if len(name) == 1 and name.isalnum():
        return ord(name.upper())
    raise DeskError(f"unknown key {name!r}")


def key(combo, times=1, window=None):
    """'ctrl+l', 'enter', 'alt+f4', 'ctrl+shift+t'. Only into the task's window (_guard)."""
    vks = [_vk(k) for k in combo.split("+")]
    _guard(window)
    for _ in range(max(1, min(int(times), 30))):
        ev = [(v, 0, EXTENDED if v in EXT else 0) for v in vks]
        ev += [(v, 0, KEYUP | (EXTENDED if v in EXT else 0)) for v in reversed(vks)]
        send_keys(ev)
        time.sleep(0.03)
    return {"ok": True, "pressed": combo, "front": _public(front())}


def type_text(text, enter=False, clear=False, window=None):
    """Type into the field that has the focus: no click. Only into the task's window (_guard)."""
    _guard(window)
    keys = []
    if clear:
        keys += [(0x11, 0, 0), (0x41, 0, 0), (0x41, 0, KEYUP), (0x11, 0, KEYUP), (0x08, 0, 0), (0x08, 0, KEYUP)]
    text = str(text or "").replace("\r\n", "\n")
    for ch in text:
        if ch == "\n":
            keys += [(0x0D, 0, 0), (0x0D, 0, KEYUP)]
            continue
        units = ch.encode("utf-16-le")
        for k in range(0, len(units), 2):
            u = int.from_bytes(units[k:k + 2], "little")
            keys += [(0, u, UNICODE), (0, u, UNICODE | KEYUP)]
    if enter:
        keys += [(0x0D, 0, 0), (0x0D, 0, KEYUP)]
    send_keys(keys)
    return {"ok": True, "typed": len(text), "into": _public(front())}


# browser tabs ---------------------------------------------------------------------------

BROWSER_APPS = {"zen": "zen", "chrome": "chrome", "msedge": "msedge", "firefox": "firefox"}
TAB_NOISE = re.compile(r"\s+-\s+(High\s+)?[Mm]emory usage\s+-\s+[\d.,]+\s*[KMG]B$")
TITLE_SUFFIX = re.compile(r"\s+[—–-]\s+(Zen Browser|Google Chrome|Mozilla Firefox|Microsoft\W*Edge|Brave)$")
# A spoken name is often a letter off: "Optima" for the tab "OPTIMI All Random" (2026-11-18). A query word matches a
# word of the title when one contains the other or they are this similar (difflib ratio; optima/optimi 0.83,
# cat/car 0.67).
FUZZY = 0.75


def query_words(text):
    return [fold(x) for x in re.findall(r"\w{3,}", text or "")]


def _similar(q, n):
    if q in n or (len(n) >= 4 and n in q):
        return 1.0
    import difflib
    return difflib.SequenceMatcher(None, q, n).ratio()


def _switch_entry(name):
    """Whether a browser list item is the 'Switch to tab' entry; the browser names it in Windows' language."""
    W = lang.windows()
    n = W.fold(name)
    return any(W.fold(w) in n for w in W.words("windows_switch_to_tab"))


def match_score(words, text):
    """0 when a query word is missing from text, else 0..1: how well all of them match (misheard spellings
    allowed). words: query_words()."""
    names = re.findall(r"\w{2,}", fold(text))
    if not words or not names:
        return 0.0
    per = [max(_similar(q, n) for n in names) for q in words]
    return sum(per) / len(per) if min(per) >= FUZZY else 0.0


def tab_title(title):
    """A browser window's title without the browser's name: the active tab."""
    return TITLE_SUFFIX.sub("", TAB_NOISE.sub("", title or "")).strip()


def tabs(browser=None):
    """[(window, [(tab name, element)])] for every window of the browser (all browsers by default).
    Zen's compact mode hides the tab strip on screen, but its tabs stay in the accessibility tree."""
    uia = _uia()
    cond = uia.CreatePropertyCondition(30003, 50019)                    # ControlType = TabItem
    out = []
    for w in windows():
        if w["app"].lower() not in BROWSER_APPS.values() or (browser and fold(browser) not in fold(w["app"])):
            continue
        found = uia.ElementFromHandle(w["hwnd"]).FindAll(4, cond)
        items = []
        for i in range(found.Length):
            e = found.GetElement(i)
            name = TAB_NOISE.sub("", e.CurrentName or "")
            if name:
                items.append((name, e))
        if items:
            out.append((w, items))
    return out


def _select(e):
    import comtypes.gen.UIAutomationClient as C
    pat = e.GetCurrentPattern(10010)                                    # SelectionItemPattern
    pat.QueryInterface(C.IUIAutomationSelectionItemPattern).Select()


def _shows(words, wait_s=1.5):
    """Whether the front window's title (the active tab) has all the words (misheard spellings allowed), within
    wait_s."""
    deadline = time.monotonic() + wait_s
    while True:
        t = front()["title"]
        if match_score(words, tab_title(t)):
            return t
        if time.monotonic() > deadline:
            return None
        time.sleep(0.1)


def default_browser():
    """The browser Windows opens links with (its https handler): zen, chrome, msedge or firefox. No browser is
    assumed (2026-11-18)."""
    # The program behind the handler: Zen registers itself as "FirefoxURL-...", so the name alone misleads.
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations"
                                                      r"\https\UserChoice") as k:
            prog = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog + r"\shell\open\command") as k:
            command = winreg.QueryValueEx(k, "")[0].lower()
    except OSError:
        return "msedge"
    exe = pathlib.Path(command.split('"')[1] if command.startswith('"') else command.split()[0]).stem
    return {"zen": "zen", "chrome": "chrome", "msedge": "msedge", "firefox": "firefox"}.get(exe, "chrome")


def tab(match=None, url=None, browser=None):
    """_tab, and the browser window it ends in is where the task's keys go next."""
    out = _tab(match, url, browser)
    _aim(user32.GetForegroundWindow(), browser or default_browser())
    return out


def _tab(match=None, url=None, browser=None):
    """Switch to the open tab whose title matches, else open url in a new tab of that browser's window
    (never a new window). Each way is checked on the window title (= the active tab):
    1. the tab strip (UIA tab items); 2. the address bar's tab search ('% words', Firefox/Zen): Zen
    shows no tab buttons for other workspaces and pinned tabs, and focusing their loaded page does not
    switch to it, but the search lists them all (about 1.5 s); 3. the url. In Zen ctrl+t opens only
    the floating address bar, no tab until Enter: a ctrl+w after it closes the tab that was shown."""
    browser = browser or default_browser()
    words = query_words(match)
    if words:
        if _shows(words, 0):
            return {"ok": True, "tab": front()["title"][:100], "switched": False}
        # The active tab of every browser window (its title): Zen leaves pinned and essential tabs out of the
        # tab strip's accessibility tree, but the one shown is in the title (2026-11-18).
        wins = [w for w in windows() if w["app"].lower() in BROWSER_APPS.values()]
        titled = max(wins, key=lambda w: match_score(words, tab_title(w["title"])), default=None)
        if titled and match_score(words, tab_title(titled["title"])):
            _bring(titled["hwnd"])
            if _shows(words):
                return {"ok": True, "tab": front()["title"][:100], "switched": True, "how": "window title"}
        best, score = None, 0.0
        for w, items in tabs(browser):
            for name, e in items:
                sc = match_score(words, name)
                if sc > score:
                    best, score = (w, name, e), sc
        if best:
            w, name, e = best
            _bring(w["hwnd"])
            try:
                _select(e)
            except Exception:
                pass
            if _shows(words):
                return {"ok": True, "tab": front()["title"][:100], "switched": True, "how": "tab strip"}
        if fold(browser) in ("zen", "firefox"):
            # The address bar's tab search lists every open tab, other workspaces included, as
            # '<title> — Switch to Tab'. Enter does not pick the first one (2026-11-16): click it.
            # The browser's search matches whole spellings, so it gets the start of each word ("optim" for a
            # misheard "optima"); the list is then matched loosely.
            focus(browser, launch_if_missing=False)
            key("ctrl+l")
            time.sleep(0.2)
            stems = [x[:max(3, len(x) - 2)] for x in re.findall(r"\w{3,}", match)]
            type_text("% " + " ".join(stems))
            hit, deadline = None, time.monotonic() + 2.5
            while hit is None and time.monotonic() < deadline:
                time.sleep(0.2)
                for el in find(stems[0], browser, role="listitem")["found"]:
                    if _switch_entry(el["name"]) and match_score(words, el["name"]):
                        hit = el
                        break
            if hit:
                _mouse(hit["x"], hit["y"])
                if _shows(words):
                    return {"ok": True, "tab": front()["title"][:100], "switched": True, "how": "tab search"}
            key("esc")
            key("esc")
            # Last: read the vertical tab panel on the left of the window (pinned tabs, the sidebar) and click
            # the line that matches.
            got = _sidebar_tab(words, browser)
            if got:
                return got
    if not url:
        raise DeskError(f"no open tab matches {match!r} and no url to open")
    focus(browser, launch_if_missing=True)
    key("ctrl+t")
    time.sleep(0.4)
    type_text(url, enter=True)
    time.sleep(1.0)
    return {"ok": True, "tab": front()["title"][:100], "opened": url}


def _sidebar_tab(words, browser):
    """OCR the left third of the browser's front window (Zen's vertical tabs) and click the best matching line."""
    w = match_window(browser)
    if not w or "rect" not in w:
        return None
    l, t, r, b = w["rect"]
    try:
        lines = ocr(rect=(l, t, l + max(200, (r - l) // 3), b))
    except Exception:       # noqa: BLE001 - no OCR on this Windows
        return None
    best, score = None, 0.0
    for line in lines:
        sc = match_score(words, " ".join(x for x, _ in line))
        if sc > score:
            best, score = line, sc
    if not best:
        return None
    x0, y0, ww, hh = best[0][1]
    _bring(w["hwnd"])
    _mouse(x0 + ww // 2, y0 + hh // 2)
    if _shows(words):
        return {"ok": True, "tab": front()["title"][:100], "switched": True, "how": "tab panel (read on screen)"}
    return None


# tray -----------------------------------------------------------------------------------

def tray(icon, item=None, button="right"):
    """Click a notification-area icon by its name (the hidden ones under the ^ arrow too), then
    optionally a menu item by its name."""
    def icon_hit():
        for win in ("Shell_TrayWnd", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"):
            h = user32.FindWindowW(win, None)
            if not h or not user32.IsWindowVisible(h):
                continue
            root = _uia().ElementFromHandle(h)
            found = root.FindAll(4, _uia().CreatePropertyConditionEx(30005, icon, 3))
            for i in range(found.Length):
                el = _element(found.GetElement(i))
                if el["w"] > 0:
                    return el
        return None
    el = icon_hit()
    if el is None:
        h = user32.FindWindowW("Shell_TrayWnd", None)
        root = _uia().ElementFromHandle(h)
        arrow = None
        for name in lang.windows().words("windows_hidden_icons"):     # Windows' own name, in its language
            found = root.FindAll(4, _uia().CreatePropertyConditionEx(30005, name, 3))
            if found.Length:
                arrow = _element(found.GetElement(0))
                break
        if arrow is None:
            raise DeskError("the tray's hidden-icons arrow was not found")
        _mouse(arrow["x"], arrow["y"])
        deadline = time.monotonic() + 3
        while el is None and time.monotonic() < deadline:
            time.sleep(0.25)
            el = icon_hit()
        if el is None:
            key("esc")
            raise DeskError(f"no tray icon named {icon!r}")
    _mouse(el["x"], el["y"], button)
    if not item:
        return {"ok": True, "icon": el["name"]}
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        time.sleep(0.25)
        for h in _menus():
            found = _uia().ElementFromHandle(h).FindAll(4, _uia().CreatePropertyConditionEx(30005, item, 3))
            if found.Length:
                m = _element(found.GetElement(0))
                _mouse(m["x"], m["y"])
                return {"ok": True, "icon": el["name"], "item": m["name"]}
    key("esc")
    raise DeskError(f"the {el['name']!r} menu has no item {item!r}")


def _menus():
    out = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    cls = ctypes.create_unicode_buffer(64)

    def cb(h, lp):
        if user32.IsWindowVisible(h):
            user32.GetClassNameW(h, cls, 64)
            if cls.value in ("#32768", "Xaml_WindowedPopupClass") or "menu" in cls.value.lower():
                out.append(h)
        return True
    user32.EnumWindows(proc(cb), 0)
    return out or [user32.GetForegroundWindow()]


# a picture, only when text is not enough ----------------------------------------------

def look(window=None, monitor=None, max_w=1400):
    """A JPEG of one window (default the front one) or one monitor."""
    import base64
    import io
    from PIL import ImageGrab
    if monitor:
        box = monitor_rect(monitor)
        if not box:
            raise DeskError(f"no monitor {monitor!r}")
    else:
        w = match_window(window) if window else front()
        if not w or "rect" not in w:
            raise DeskError(f"no window matches {window!r}")
        box = w["rect"]
    img = ImageGrab.grab(bbox=box, all_screens=True)
    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode(), {"left": box[0], "top": box[1],
                                                       "scale": round(img.width / (box[2] - box[0]), 4)}
