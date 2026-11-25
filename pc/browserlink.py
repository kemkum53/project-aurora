"""Aurora's link to its browser extension (the built-in "browser" plugin: pc/plugins/browser/extension): the browser is used
in the background, never brought to the front and without the mouse (2026-11-19: Aurora opened a new tab for every
search and moved the user's mouse).

The extension connects to ws://127.0.0.1:PORT/browser from a moz-extension:// or chrome-extension:// page and says
hello with the key the build wrote into it (browser.key in Aurora's home, made once). Any path is accepted, so an
extension built before the rename (it used /zen) still connects. More than one browser may be connected (Zen and
Chrome, say): a call goes to the one chosen in the plugin's settings, else to the one the user was in last.
Aurora's other processes ask through the agent's /local/browser endpoint with the local key (browserclient.py).

    LINK.call("open", {"url": "https://...", "key": "task-1"})     # Aurora's own tab for that task, reused

One extension source, two builds: Firefox and Zen (manifest v2, an .xpi the browser installs) and Chrome, Edge and
Brave (manifest v3, a folder loaded with "Load unpacked"; kept up to date by rebuilding the folder and reloading).
The Firefox build keeps its id zen@aurora.local: a new id would make Firefox treat it as another extension.
"""

import asyncio
import json
import logging
import os
import pathlib
import secrets
import shutil
import threading
import time
import zipfile

import lang
from common import aurora_home

log = logging.getLogger("browser")

PORT = 8792
KEY_FILE = "browser.key"
OLD_KEY_FILE = "zen.key"        # before 2026-11-24; the installed extensions carry its key
TIDY_S = 600
SRC = pathlib.Path(__file__).resolve().parent / "plugins" / "browser" / "extension"

# The browsers it is offered for on this PC: id -> (name, family, the program's places, the extensions page)
BROWSERS = {
    "zen": ("Zen", "firefox", ["%ProgramFiles%/Zen Browser/zen.exe", "%LOCALAPPDATA%/Programs/Zen Browser/zen.exe"], ""),
    "firefox": ("Firefox", "firefox", ["%ProgramFiles%/Mozilla Firefox/firefox.exe",
                                       "%ProgramFiles%/Firefox Developer Edition/firefox.exe",
                                       "%ProgramFiles%/Firefox Nightly/firefox.exe"], ""),
    "chrome": ("Google Chrome", "chromium", ["%ProgramFiles%/Google/Chrome/Application/chrome.exe",
                                             "%ProgramFiles(x86)%/Google/Chrome/Application/chrome.exe",
                                             "%LOCALAPPDATA%/Google/Chrome/Application/chrome.exe"], "chrome://extensions/"),
    "edge": ("Microsoft Edge", "chromium", ["%ProgramFiles(x86)%/Microsoft/Edge/Application/msedge.exe",
                                            "%ProgramFiles%/Microsoft/Edge/Application/msedge.exe"], "edge://extensions/"),
    "brave": ("Brave", "chromium", ["%ProgramFiles%/BraveSoftware/Brave-Browser/Application/brave.exe",
                                    "%LOCALAPPDATA%/BraveSoftware/Brave-Browser/Application/brave.exe"], "brave://extensions/"),
}


def key():
    """The extension's key, made once: the build puts it in config.js."""
    p, old = aurora_home() / KEY_FILE, aurora_home() / OLD_KEY_FILE
    if not p.exists() and old.exists():
        try:
            old.replace(p)                  # same key: the extensions already installed keep working
        except OSError:
            p = old
    try:
        k = p.read_text(encoding="utf-8").strip()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    k = secrets.token_urlsafe(32)
    p.write_text(k, encoding="utf-8")
    return k


def version():
    """The extension version this app brings."""
    try:
        return json.loads((SRC / "manifest.firefox.json").read_text(encoding="utf-8")).get("version") or ""
    except (OSError, ValueError):
        return ""


def browser_id(name):
    """The id of a browser from the name its extension reports ("Firefox", "Microsoft Edge", "Google Chrome"), when
    the program behind the link could not be told (program_of)."""
    n = (name or "").lower()
    for bid in ("zen", "firefox", "edge", "brave", "chrome"):
        if bid in n:
            return bid
    return "chromium" if n else "browser"


PROGRAMS = {"zen.exe": "zen", "firefox.exe": "firefox", "chrome.exe": "chrome", "msedge.exe": "edge",
            "brave.exe": "brave"}


def program_of(port):
    """The browser whose process holds the link from this local port: Zen says "Firefox" even in
    runtime.getBrowserInfo(), its program is zen.exe (netstat finds the process, Windows its file)."""
    import ctypes
    import subprocess
    from ctypes import wintypes
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=5,
                             creationflags=0x08000000).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.splitlines():
        f = line.split()
        if len(f) == 5 and f[1].endswith(f":{port}") and f[2].endswith(f":{PORT}") and f[4].isdigit():
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(f[4]))   # query limited information
            if not h:
                return ""
            try:
                buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                    return PROGRAMS.get(pathlib.Path(buf.value).name.lower(), "")
            finally:
                ctypes.windll.kernel32.CloseHandle(h)
    return ""


def exe(bid):
    for p in BROWSERS.get(bid, ("", "", [], ""))[2]:
        p = pathlib.Path(os.path.expandvars(p))
        if p.is_file():
            return p
    return None


def _vtuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return ()


class BrowserError(Exception):
    pass


class Link:
    def __init__(self):
        self.loop = None
        self.conns = {}          # browser id -> {"ws", "name", "family", "version", "since", "focus"}
        self.pending = {}
        self.prefer = lambda: ""            # the plugin's "use" setting (agent.py sets it)
        self._reloaded = {}
        self._ready = threading.Event()

    # the server (its own thread and loop) ------------------------------------------------------------------

    def start(self):
        threading.Thread(target=self._run, name="browserlink", daemon=True).start()
        self._ready.wait(5)

    def _run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._serve())
        except OSError as e:
            log.warning("browser link port %s: %s", PORT, e)
            self._ready.set()

    async def _serve(self):
        from websockets.asyncio.server import serve
        async with serve(self._handler, "127.0.0.1", PORT, max_size=32 * 1024 * 1024, origins=None):
            self._ready.set()
            while True:
                await asyncio.sleep(TIDY_S)
                # the tabs of finished tasks (each task has its own); the assistant's stays
                for bid in list(self.conns):
                    try:
                        await self._call("tidy", {"keep": ["assistant"], "older_s": 1800}, 20, bid)
                    except Exception as e:      # noqa: BLE001
                        log.debug("tidy %s: %s", bid, e)

    async def _handler(self, ws):
        origin = ws.request.headers.get("Origin") or ""
        if not origin.startswith("moz-extension://") and not origin.startswith("chrome-extension://"):
            await ws.close(4403, "browser extensions only")
            return
        try:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 10))
        except Exception:       # noqa: BLE001
            return
        if hello.get("t") != "hello" or not secrets.compare_digest(str(hello.get("key") or ""), key()):
            log.warning("browser extension with a wrong key from %s", origin)
            await ws.close(4401, "wrong key")
            return
        # an extension from before 0.2 says only its user agent
        name = str(hello.get("name") or "Firefox")
        try:
            bid = await self.loop.run_in_executor(None, program_of, ws.remote_address[1])
        except Exception:       # noqa: BLE001 - told from the name then
            bid = ""
        bid = bid or browser_id(name)
        name = BROWSERS[bid][0] if bid in BROWSERS else name
        family = str(hello.get("family") or ("chromium" if origin.startswith("chrome") else "firefox"))
        now = time.time()
        old = self.conns.get(bid)
        self.conns[bid] = {"ws": ws, "name": name, "family": family, "version": str(hello.get("version") or ""),
                           "since": now, "focus": now if hello.get("focused") else 0}
        if old is not None:
            await old["ws"].close(4409, "replaced")
        log.info("browser extension connected: %s %s", name, hello.get("version"))
        self.loop.create_task(self._maybe_reload(bid))
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if msg.get("t") == "focus":
                    if bid in self.conns:
                        self.conns[bid]["focus"] = time.time()
                    continue
                fut = self.pending.pop(msg.get("id"), None)
                if fut is not None and not fut.done():
                    fut.set_result(msg)
        finally:
            if self.conns.get(bid, {}).get("ws") is ws:
                self.conns.pop(bid, None)
                log.info("browser extension disconnected: %s", name)

    async def _maybe_reload(self, bid):
        """A Chromium extension older than the folder it was loaded from (an app update rebuilt it): reload it,
        at most once in ten minutes (a folder that is still old would ask again and again)."""
        c = self.conns.get(bid) or {}
        if c.get("family") != "chromium" or _vtuple(c.get("version")) >= _vtuple(version()):
            return
        if not (chromium_dir() / "manifest.json").is_file() or time.time() - self._reloaded.get(bid, 0) < 600:
            return
        self._reloaded[bid] = time.time()
        try:
            await self._call("reload", {}, 10, bid)
            log.info("browser extension in %s reloaded to %s", c.get("name"), version())
        except Exception as e:      # noqa: BLE001
            log.info("browser extension in %s not reloaded: %s", c.get("name"), e)

    def pick(self, want=None):
        """The browser a call goes to: the one asked for, the one chosen in the settings, else the one in use."""
        for bid in (want, self.prefer()):
            if bid and bid in self.conns:
                return bid
        if not self.conns:
            raise BrowserError("the Aurora extension is not connected in any browser (the browser closed, or the "
                           "extension not added: Aurora PC > Plugins > Browser)")
        return max(self.conns, key=lambda b: (self.conns[b]["focus"], self.conns[b]["since"]))

    async def _call(self, op, args, timeout, bid=None):
        bid = self.pick(bid)
        ws = self.conns[bid]["ws"]
        mid = secrets.token_hex(6)
        fut = self.loop.create_future()
        self.pending[mid] = fut
        try:
            await ws.send(json.dumps({"id": mid, "op": op, "args": {**args, "fold": fold_maps()}}))
            msg = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise BrowserError(f"the browser did not answer {op} in {timeout:.0f} s") from None
        finally:
            self.pending.pop(mid, None)
        if not msg.get("ok"):
            raise BrowserError(str(msg.get("error") or "failed"))
        return msg.get("data")

    # for the agent's threads ---------------------------------------------------------------------------------

    def call(self, op, args=None, timeout=40, browser=None):
        if self.loop is None:
            raise BrowserError("the browser link is not running")
        args = dict(args or {})
        bid = browser or args.pop("browser", None)
        return asyncio.run_coroutine_threadsafe(self._call(op, args, timeout, bid), self.loop).result(timeout + 5)

    def status(self):
        conns = [{"id": b, **{k: c[k] for k in ("name", "family", "version", "since", "focus")}}
                 for b, c in self.conns.items()]
        try:
            use = self.pick() if self.conns else ""
        except BrowserError:
            use = ""
        return {"connected": bool(self.conns), "browsers": conns, "using": use, "version": version()}


LINK = Link()


def fold_maps():
    """Aurora's language's folding for the extension, which cannot read the language packs: the letters whose
    lower case differs and the letters folded to ASCII (what aurora_lang's Language.fold does)."""
    L = lang.L()
    return L.maps()


def _config_js():
    return f"const AURORA = {json.dumps({'port': PORT, 'key': key()})};\n"


def chromium_dir():
    return aurora_home() / "browser" / "chromium"


def build(family="firefox"):
    """The extension with this PC's key and port. firefox: <home>/browser/aurora-firefox.xpi; chromium: the folder
    <home>/browser/chromium (loaded unpacked; rebuilt in place so the browser keeps it)."""
    out = aurora_home() / "browser"
    out.mkdir(parents=True, exist_ok=True)
    files = [f for f in sorted(SRC.iterdir()) if f.is_file() and not f.name.startswith("manifest.")]
    manifest = (SRC / f"manifest.{family}.json").read_bytes()
    if family == "firefox":
        xpi = out / "aurora-firefox.xpi"
        with zipfile.ZipFile(xpi, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                z.write(f, f.name)
            z.writestr("manifest.json", manifest)
            z.writestr("config.js", _config_js())
        return xpi
    d = chromium_dir()
    d.mkdir(parents=True, exist_ok=True)
    for old in d.iterdir():
        if old.is_file():
            old.unlink()
        else:
            shutil.rmtree(old)
    for f in files:
        shutil.copy2(f, d / f.name)
    (d / "manifest.json").write_bytes(manifest)
    (d / "config.js").write_text(_config_js(), encoding="utf-8")
    return d


def refresh():
    """At start: a Chromium folder from an older app is rebuilt (the browser reloads it when it connects)."""
    d = chromium_dir()
    try:
        have = json.loads((d / "manifest.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        return
    if have != version():
        build("chromium")
        log.info("the Chromium extension folder is now %s", version())


def browsers():
    """The browsers on this PC, with whether the extension is in them now: for the plugin's window."""
    on = LINK.conns
    out = []
    for bid, (name, family, _, page) in BROWSERS.items():
        path = exe(bid)
        if path is None and bid not in on:
            continue
        c = on.get(bid) or {}
        out.append({"id": bid, "name": name, "family": family, "found": path is not None, "connected": bid in on,
                    "version": c.get("version") or "", "old": bool(c) and _vtuple(c.get("version")) < _vtuple(version())})
    return out


def install(bid):
    """Add the extension to one browser. Firefox family: the .xpi opened in it (the browser asks to add it; a
    regular Firefox wants signed add-ons; Zen, Firefox Developer Edition and Nightly take it). Chromium: the folder built and
    the browser's extensions page opened, where it is loaded once ("Load unpacked")."""
    if bid not in BROWSERS:
        raise ValueError(f"unknown browser {bid}")
    name, family, _, page = BROWSERS[bid]
    path = exe(bid)
    import subprocess
    if family == "firefox":
        xpi = build("firefox")
        if path is None:
            return {"ok": True, "file": str(xpi), "note": "Open this file from the browser's Add-ons page"}
        subprocess.Popen([str(path), str(xpi)], creationflags=0x08000000)
        return {"ok": True, "file": str(xpi), "steps": ["Press Add in the window the browser shows"]}
    d = build("chromium")
    if path is not None:
        subprocess.Popen([str(path), page], creationflags=0x08000000)
    subprocess.Popen(["explorer.exe", str(d)])
    return {"ok": True, "folder": str(d), "steps": [
        "Switch on Developer mode (top right of the extensions page)",
        "Press Load unpacked",
        "Choose the folder that opened (its address is below)"]}
