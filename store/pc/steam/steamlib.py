"""Steam without the screen, for saved-task scripts (the Steam plugin, server.py): who is signed in, signing in as another account
(steam.exe -login, Steam restarted in the background: no window, no mouse), and opening a page of the Steam
client while the user's own window stays in front.

The login name and password come from the script's hidden values (a site's copy button, read by the browser
extension); they are given to steam.exe on its command line and are never logged or returned."""

import os
import pathlib
import re
import subprocess
import time
import winreg

STEAMID64_BASE = 76561197960265728


class SteamError(Exception):
    pass


def exe():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            path = winreg.QueryValueEx(k, "SteamExe")[0]
    except OSError:
        path = r"C:\Program Files (x86)\Steam\steam.exe"
    path = pathlib.Path(os.path.normpath(path))
    if not path.is_file():
        raise SteamError("Steam is not installed")
    return path


def running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq steam.exe", "/FO", "CSV", "/NH"], capture_output=True,
                         text=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout or ""
    return any(line.strip().lower().startswith('"steam.exe"') for line in out.splitlines())


def active_user():
    """The account id signed in to the running Steam client, 0 when none."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as k:
            return int(winreg.QueryValueEx(k, "ActiveUser")[0] or 0)
    except (OSError, ValueError):
        return 0


def known_accounts():
    """{login name (lower case): account id} of the accounts Steam has seen on this PC (loginusers.vdf)."""
    try:
        text = (exe().parent / "config" / "loginusers.vdf").read_text(encoding="utf-8", errors="replace")
    except (OSError, SteamError):
        return {}
    out = {}
    for m in re.finditer(r'"(\d{17})"\s*\{(.*?)\}', text, re.S):
        name = re.search(r'"AccountName"\s*"([^"]*)"', m.group(2))
        if name:
            out[name.group(1).lower()] = int(m.group(1)) - STEAMID64_BASE
    return out


def shutdown(timeout=40):
    if not running():
        return
    subprocess.run([str(exe()), "-shutdown"], creationflags=subprocess.CREATE_NO_WINDOW, timeout=30)
    end = time.time() + timeout
    while running():
        if time.time() > end:
            raise SteamError("Steam did not close")
        time.sleep(0.5)
    time.sleep(1.5)            # its helper processes let go of the login files


def sign_in(login, password, timeout=60, stopped=lambda: False):
    """Sign Steam in as login (restarting it in the background unless that account is already in). Returns
    {"account": id, "seconds": s, "already": bool}. A wrong password or a Steam Guard question shows Steam's
    sign-in window and ends here as an error after timeout."""
    login = (login or "").strip()
    if not login or not password:
        raise SteamError("no login name or password")
    t0 = time.time()
    want = known_accounts().get(login.lower())
    now = active_user()
    if want and now == want and running():
        return {"account": now, "seconds": 0, "already": True}
    shutdown()
    # Steam clears ActiveUser when it closes, so any account id from here on is the new sign-in (the same account
    # as before is fine: a login that is not in loginusers.vdf cannot be told apart beforehand).
    end = time.time() + 10
    while active_user() and time.time() < end:
        time.sleep(0.3)
    subprocess.Popen([str(exe()), "-silent", "-login", login, password],
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW)
    end = time.time() + timeout
    while time.time() < end and not stopped():
        acct = active_user()
        if acct and (not want or acct == want):
            return {"account": acct, "seconds": round(time.time() - t0, 1), "already": False}
        time.sleep(0.5)
    if stopped():
        raise SteamError("stopped by the user")
    raise SteamError("Steam did not sign in (a wrong password or a Steam Guard question: see the Steam window)")


def playing(account_id=None, timeout=10):
    """What the account is doing as Steam shows it to everyone (its public mini profile, no window, no key):
    {"state": "in-game" | "online" | "offline" | ..., "game": name or None}. An account playing on another PC shows
    in-game here too; one set to invisible, or with its game details hidden, does not."""
    import html
    import urllib.request
    acct = int(account_id or active_user())
    if not acct:
        raise SteamError("no Steam account signed in")
    req = urllib.request.Request(f"https://steamcommunity.com/miniprofile/{acct}",
                                 headers={"User-Agent": "Aurora-PC/1.0"})   # a bare "Mozilla/5.0 ..." gets HTTP 500
    for attempt in range(4):              # steamcommunity answers HTTP 500 now and then
        try:
            text = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
            break
        except OSError as e:
            if attempt == 3:
                raise SteamError(f"Steam profile not reachable: {e}") from None
            time.sleep(1.5)
    m = re.search(r'class="persona ([a-z_-]+)"', text)
    if not m:
        raise SteamError("Steam profile gave no state")
    game = re.search(r'class="miniprofile_game_name"[^>]*>([^<]+)<', text)
    return {"state": m.group(1), "game": html.unescape(game.group(1)).strip() if game else None}


def _steam_window(w):
    return "steam" in (w.get("app") or "").lower() or (w.get("title") or "") == "Steam"


def open_page(path, wait_text=None, timeout=15):
    """Open steam://<path> (e.g. nav/games/details/1808500) behind the user's windows: Steam raises its window
    when it opens a page, so the moment it takes the front it is sent to the bottom and the window that had the
    front gets it back (a blink at most). Its text is read from the window's own picture (desk.ocr), not the
    screen, so being behind is fine."""
    import desk
    if not re.match(r"^[a-z]+(/[A-Za-z0-9_.-]+)*$", path or ""):
        raise SteamError(f"not a Steam page: {path!r}")
    user32 = __import__("ctypes").windll.user32
    before = desk.front()
    mine = before.get("hwnd") if not _steam_window(before) else None

    def keep_back():
        fg = desk.front()
        if mine and fg.get("hwnd") != mine and _steam_window(fg):
            user32.SetWindowPos(fg["hwnd"], 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)   # bottom, no move/size/activate
            desk._bring(mine)
            return True
        return False

    # a watcher of its own, every 10 ms: the reading below takes ~0.3 s and Steam kept the front that long
    import threading
    done = threading.Event()

    def guard():
        while not done.is_set():
            keep_back()
            time.sleep(0.01)
        for _ in range(100):               # Steam may raise itself once more as the page settles
            keep_back()
            time.sleep(0.01)
    watcher = threading.Thread(target=guard, name="steam-keep-back", daemon=True)
    watcher.start()
    subprocess.Popen([str(exe()), f"steam://{path}"], creationflags=subprocess.CREATE_NO_WINDOW)
    end = time.time() + timeout
    shown = False
    try:
        while time.time() < end:
            try:
                if desk.find(wait_text, "Steam", limit=1)["found"] if wait_text else desk.match_window("Steam"):
                    shown = True
                    break
            except desk.DeskError:
                pass
            time.sleep(0.3)
    finally:
        done.set()
        watcher.join()
    if not shown:
        raise SteamError(f"the Steam page {path} did not show" + (f" {wait_text!r}" if wait_text else ""))
    return {"page": path}
