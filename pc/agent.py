"""Aurora PC: the app that lets the Aurora hub use this computer (standard: PLUGINS.md). Windows, and Linux
(Ubuntu/GNOME first: system.py holds what differs; the screen tools are Windows only for now).

Everything it can do comes from plugins (MCP servers with a plugin.json): the built-in ones in
plugins/ next to this file, the user's own in <home>/plugins. The app starts the plugins that
are switched on and offers all their tools to the hub over ADP (adplink.py, docs/adp-v1-level2.md), with
every result passed through the privacy filter (secrets masked, private zones withheld, screenshots
OCR-masked). The PC dials the hub; nothing on the network can reach this app:

    GET  /              this PC's own page (127.0.0.1 only), /api/... behind it with the page's key
    POST /local/v1/...  the local broker for this PC's other processes (broker.py), with local.key

<home> is common.aurora_home(): %LOCALAPPDATA%/Aurora on Windows, ~/.local/share/aurora-pc on Linux. Settings:
<home>/config.json; the ADP identity: <home>/adp (sealed with DPAPI on Windows).
"""

import html
import json
import logging
import os
import pathlib
import io
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import aurora_home  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))   # the adp package is copied next to the app
import elevated  # noqa: E402
import lang  # noqa: E402
import signin  # noqa: E402
import wol  # noqa: E402

HOME = aurora_home()
APP = pathlib.Path(__file__).resolve().parent
# The plugin kit (aurora_plugin) on every plugin's path: copied next to the app, in packages/plugin in the repository.
SDK = APP if (APP / "aurora_plugin.py").is_file() else APP.parent / "packages" / "plugin"
# The page (web/apps/pc, built into web/dist/pc): installed next to the app as "web", or in the repository.
WEB = next((d for d in (APP / "web", APP.parent / "web" / "dist" / "pc") if (d / "index.html").is_file()), APP / "web")
WEB_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".png": "image/png",
             ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2", ".json": "application/json"}
CONFIG_FILE = HOME / "config.json"
TOKEN_FILE = HOME / "hub_token"           # the old shared hub key: deleted once ADP is paired
USER_PLUGINS = HOME / "plugins"
# A plugin folder copied from the app's short-lived catalog (2026-11-22): see tidy_catalog().
CATALOG_MARK = ".aurora-catalog"
LOGS = HOME / "logs"
PLUGIN_ID = re.compile(r"^[a-z][a-z0-9]*$")
# No hub address and no device id here: the hub is found or typed when pairing, and the hub gives the id.
DEFAULTS = {"name": socket.gethostname(), "primary": True, "port": 8790, "voice": True, "plugins": {},
            "capabilities": {},
            # speech recognition in the app (aurora_stt): device auto|cuda|cpu, model auto|<size>|<repo or folder>;
            # offer: Aurora may send other devices' speech here (the GPU is faster than the hub's CPU)
            "stt": {"device": "auto", "model": "auto", "offer": True},
            # Aurora's voice made here (tts_engine.py): engine "" (none) | xtts | chatterbox, the chosen voice id,
            # offer: Aurora may use this PC's graphics card for its spoken replies
            "tts": {"engine": "", "voice": "", "offer": True}}
# What the assistant may do on this PC, switched on and off in Capabilities. Plugins name the ones they use
# ("capabilities") and the tools that need them ("tools"); a plugin may add its own ("custom_capabilities").
CAPABILITIES = {
    "mic": ("Microphone", "Listening for the wake word and voice commands", "sound"),
    "speaker": ("Speaker", "Spoken replies, announcements and the alert sound", "sound"),
    "screen": ("Seeing the screen", "Taking screenshots, reading the screen", "see"),
    "input": ("Mouse and keyboard", "Clicking, typing, shortcuts, clipboard", "see"),
    "browser": ("Opening sites and searches", "Sites, searches and tabs in the browser", "apps"),
    "apps": ("Apps", "Opening apps, managing windows and processes", "apps"),
    "media": ("Sound and media", "Volume, play, pause, music volume", "apps"),
    "notify": ("Notification", "Showing a Windows notification", "apps"),
    "shell": ("PowerShell and command line", "Running commands and scripts", "system"),
    "files": ("Writing files", "Creating, editing and deleting files", "system"),
    "system": ("Registry", "Reading and writing the Windows registry", "system"),
    "power": ("Lock, sleep, shut down", "Locking, sleeping and shutting down the PC", "system"),
    "tasks": ("Saved tasks", "Saving repeated jobs as tasks, optimizing them, and remembering and running them "
              "when told 'do that'", "system"),
    "web": ("Internet", "Web searches and page reading by the agents", "net"),
    "wake": ("Remote wake", "The hub turning this PC on over the network when it is off (Wake-on-LAN)", "net"),
    "messages": ("Sending messages and mail", "A rule given to the agents; not blocked inside the app", "net"),
}
VERSION = "1.1.2"

HOME.mkdir(parents=True, exist_ok=True)
LOGS.mkdir(exist_ok=True)
# Under run.py stderr is agent.err.log, kept for crashes: the log is not copied there too.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                    handlers=[logging.FileHandler(HOME / "agent.log", encoding="utf-8")]
                    + ([] if os.environ.get("AURORA_SUPERVISED") else [logging.StreamHandler()]))
log = logging.getLogger("aurora-pc")
import system  # noqa: E402  (Windows or Linux: idle time, notifications, processes)


# settings ------------------------------------------------------------------------------------

def load_config():
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    except ValueError as e:
        log.error("config.json unreadable (%s): defaults", e)
    for old in ("hub_url", "pc_id"):            # the old hub link's keys
        cfg.pop(old, None)
    return cfg


STT = None            # aurora_stt.Engine: this PC's own speech recognition (None without faster-whisper)


def start_stt():
    """Load the speech recognition in the background; Aurora hears about it (its card, the service) once ready."""
    global STT
    try:
        import aurora_stt
    except ImportError:
        return
    if not aurora_stt.available():
        log.info("speech recognition: faster-whisper is not installed")
        return
    cfg = {**DEFAULTS["stt"], **(CFG.get("stt") or {})}
    STT = aurora_stt.Engine(cfg["device"], cfg["model"], cache=HOME / "models")
    STT.start()

    def announce():
        STT._loading.join()
        if ADP is not None:
            ADP.refresh_tools()
            ADP.settings_changed()
    threading.Thread(target=announce, name="stt-ready", daemon=True).start()


TTS = None            # tts_engine.Voice: a natural voice on this PC's graphics card (installed on request)


def start_tts():
    global TTS
    import tts_engine
    CFG.setdefault("tts", dict(DEFAULTS["tts"]))
    TTS = tts_engine.Voice(APP, HOME, CFG["tts"], save_config)

    def changed():
        if ADP is not None:
            ADP.refresh_tools()
    TTS.on_change = changed
    TTS.start()


def tts_apply(b):
    """A change of the voice, from this PC's Voice page or from Aurora's settings (ADP, adplink voice_admin):
    install / remove an engine, add / remove a recording, the engine, a voice per language, offering it."""
    if b.get("install"):
        TTS.install(str(b["install"]), bool(b.get("accept")))
    if b.get("remove"):
        TTS.remove(str(b["remove"]))
    if b.get("remove_voice"):
        TTS.remove_voice(str(b["remove_voice"]))
    if b.get("add_voice"):
        v = b["add_voice"]
        TTS.add_voice(str(v.get("name") or "My voice"), str(v.get("gender") or ""), str(v.get("audio") or ""))
    if isinstance(b.get("voices"), dict):
        # the voices per language (Aurora's settings): the ones not named keep theirs
        TTS.cfg.setdefault("voices", {}).update({str(k)[:12]: str(v or "") for k, v in b["voices"].items()})
        save_config()
    if "voice" in b and b.get("language"):
        TTS.cfg.setdefault("voices", {})[str(b["language"])] = str(b.get("voice") or "")
        save_config()
    restart = False
    for k in ("engine", "offer"):
        if k in b:
            if k == "engine" and str(b[k]) != TTS.cfg.get("engine"):
                restart = True
            TTS.cfg[k] = bool(b[k]) if k == "offer" else str(b[k] or "")
    if any(k in b for k in ("engine", "offer")):
        save_config()
    if restart:
        TTS.start()
    elif ADP is not None:
        ADP.refresh_tools()


def tts_sample(voice, language, text=""):
    """A sample of a voice: the pack's recorded preview when it is in that language and engine, else spoken now."""
    engine = TTS.state.get("engine") or TTS.cfg.get("engine") or ""
    if not text and language == (TTS.pack()[1].get("preview_lang") or "tr"):
        v = next((x for x in TTS.voices(engine) if x["id"] == voice), None)
        f = TTS.preview_file(((v or {}).get("previews") or {}).get(engine) or "") if v else None
        if f is not None:
            return f.read_bytes()
    if not TTS.ready():
        raise RuntimeError("the voice engine is not ready")
    return TTS.say(text or lang.aurora_lang.get(language).t("Hello, I am {name}. This is how I sound.", name="Aurora"),
                   language, voice or None)


def tts_state():
    if TTS is None:
        return None
    st = STT.status() if STT is not None else {}
    return TTS.status(2600 if st.get("device") == "cuda" else 0, lang.L().code)


def stt_state():
    """For the settings page: the engine's state and the user's choices."""
    if STT is None:
        return None
    import aurora_stt
    st = STT.status()
    return {**st, "label": aurora_stt.describe(st) if st.get("model") else "",
            "cfg": {**DEFAULTS["stt"], **(CFG.get("stt") or {})}}


def local_stt(pcm):
    """This PC's microphone, recognised here, with Aurora's language and hotwords."""
    hints = ADP.stt_hints() if ADP is not None else {}
    text = STT.transcribe(pcm, hints.get("language") or lang.L().code, hints.get("hotwords") or "")
    if ADP is not None:
        import aurora_stt
        ADP.stt_sample(pcm, text, STT.state.get("last_ms"), aurora_stt.describe(STT.status()))
    return text


def device_id():
    """This PC's id on the hub (given when it was paired), else a name from the computer's own."""
    ident = ADP.dev.identity if ADP is not None else None
    if ident:
        return ident.device_id
    return re.sub(r"[^a-z0-9]", "", socket.gethostname().lower())[:20] or "pc"


CFG = load_config()
CFG.setdefault("capabilities", {})
_cfg_lock = threading.Lock()
ADP = None                                # adplink.Link: the channel to the hub
TRAY = None                               # tray.Tray: the notification-area icon (None without a desktop)
PAGE_KEY = __import__("secrets").token_urlsafe(24)   # this page's key, new at every start (CSRF)


def can(capability):
    if capability in ("mic", "speaker") and TRAY is not None and TRAY.paused():
        return False                        # "Pause for 1 hour" in the tray
    return CFG["capabilities"].get(capability, True) is not False


def hears():
    """The voice loop listens only when both say so: this PC's own Microphone switch (tray, this page) and
    Aurora's "Listen" for this PC (the hub's mute, kept on the hub across reconnects)."""
    return can("mic") and (ADP is None or ADP.listen is not False)


def voice_can(capability):
    return hears() if capability == "mic" else can(capability)


def tools_changed():
    if ADP is not None:
        ADP.refresh_tools()


# Plugin keys (an MCP server's API key, a remote server's Authorization header) live in Aurora's vault on the hub.
# plugin.json says «secret:<name>»; the value is asked once when the server starts and kept in memory for this run,
# never written to disk here. A restart or a crashed server does not ask again.
SECRET_REF = re.compile(r"«secret:([\w.-]+)»")
_SECRETS = {}


class NeedsHub(Exception):
    """A key is in the vault and the hub is not reachable now: the plugin waits and starts when it is."""


class MissingKey(Exception):
    """The vault has no such key: the user enters it on the plugin's card."""


def get_secret(name, plugin="", label=None):
    """One vault value, from this run's memory or the hub. NeedsHub / MissingKey(label) when it cannot be had."""
    if name not in _SECRETS:
        if ADP is None or not ADP.dev.connected:
            raise NeedsHub(name)
        import adp
        try:
            _SECRETS[name] = ADP.dev.request("secret", {"name": name, "purpose": f"mcp {plugin}", "task": plugin},
                                             90)["value"]
        except adp.AdpError as e:
            if "no secret" in str(e):
                raise MissingKey(label or name) from None
            raise RuntimeError(f"{label or name}: Aurora did not give the key ({e})") from None
    return _SECRETS[name]


def resolve_secrets(values, plugin=""):
    """{k: "…«secret:name»…"} -> the same with the vault's values."""
    out = {}
    for k, v in (values or {}).items():
        v = str(v)
        for name in SECRET_REF.findall(v):
            v = v.replace(f"«secret:{name}»", get_secret(name, plugin, str(k)))
        out[str(k)] = v
    return out


def forget_secrets(names):
    """A removed plugin's keys out of the vault. Hub not reachable: kept in config.json and done when it is."""
    names = sorted(set(names) | set(CFG.get("vault_forget") or []))
    for n in names:
        _SECRETS.pop(n, None)
    if not names:
        return
    if ADP is not None and ADP.dev.connected:
        try:
            gone = ADP.dev.request("secret_delete", {"names": names}, 30).get("deleted") or []
            log.info("vault: removed plugin keys %s", gone)
            CFG.pop("vault_forget", None)
            save_config()
            return
        except Exception as e:
            log.warning("vault: removing keys failed (%s), trying again later", e)
    CFG["vault_forget"] = names
    save_config()


def put_secret(name, value):
    """A plugin key into Aurora's vault (and this run's memory)."""
    if ADP is None or not ADP.dev.connected:
        raise RuntimeError("Not connected to Aurora: the key could not be put in the vault")
    ADP.dev.request("secret_put", {"name": name, "value": value, "kind": "mcp"}, 30)
    _SECRETS[name] = value


def _headers_helper(cmd):
    """Claude Code's headersHelper: a command that prints the headers as JSON (run each time the server starts)."""
    # shell=True on purpose: a headersHelper is a shell command (Claude Code's format). It is set only from the local,
    # key-protected UI and has the same trust as the plugin's own "command".
    r = subprocess.run(cmd, shell=True, capture_output=True, timeout=30, creationflags=system.NO_WINDOW)
    try:
        d = json.loads(r.stdout.decode("utf-8", "replace"))
        return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except ValueError:
        raise RuntimeError(f"headersHelper gave no JSON (exit {r.returncode})") from None


def kick():
    """Tell the hub the desk state now (a plugin or Wake-on-LAN changed)."""
    if ADP is not None:
        ADP.kick()


def save_config():
    with _cfg_lock:
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(CFG, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CONFIG_FILE)


# desktop state the core needs (the heartbeat, the microphone) --------------------------------

def idle_seconds():
    return system.idle_seconds()


def front_title():
    return system.front_title()


def toast(title, text):
    return system.notify(title, text)


_mac = {"at": 0.0, "value": None}


def local_ip():
    """This PC's address toward the hub."""
    ident = ADP.dev.identity if ADP is not None else None
    addr = ident.hub_addr if ident else CFG.get("adp_hub") or ""
    if not addr:
        raise OSError("not paired with a hub yet")
    host = re.sub(r"^\w+://", "", addr).split("/")[0].rsplit(":", 1)[0] if addr.count(":") <= 2 else addr
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((host, 9))
        return s.getsockname()[0]


WOL = {"busy": False}


def wol_state(fresh=False):
    """Wake-on-LAN readiness, cached; a check runs in the background (PowerShell takes several seconds)."""
    stale = wol._cache["value"] is None or time.time() - wol._cache["at"] > 3600
    if (fresh or stale) and not WOL["busy"]:
        WOL["busy"] = True

        def run():
            try:
                wol.status(local_ip(), fresh=True)
            except OSError as e:
                log.warning("wake-on-lan check: %s", e)
            finally:
                WOL["busy"] = False
                kick()               # the hub hears the new state at once
        threading.Thread(target=run, name="wol-check", daemon=True).start()
    return {**(wol._cache["value"] or {}), "checking": WOL["busy"], "on": can("wake")}


# elevated rights (Connection > Elevated rights) -----------------------------------------------

PIN_REJECTED = ("'{name}' in the vault is not this account's Windows password. A Windows Hello PIN is tied to the "
                "device and does not replace the password at sign-in; add the Microsoft account password to the vault.")


def elevated_state():
    st = elevated.status()
    want = CFG.get("elevated") or {}
    import broker
    try:
        names = broker.call("vault_names", {}, 5).get("names") or []
    except broker.BrokerError:
        names = []
    scopes = (ADP.status().get("scopes") or []) if ADP is not None else []
    policy = None
    if "ticket:elevate" in scopes and ADP.dev.connected:
        try:
            policy = ADP.dev.request("elevate_policy", {}, 10).get("policy")
        except Exception as e:      # noqa: BLE001
            log.warning("elevate policy: %s", e)
    return {**st, "elevate_policy": policy, "chrome_wanted": bool(want.get("chrome")), "secret": want.get("secret") or "", "secrets": names,
            # on here, linked to this hub, and the permission given on Aurora's card
            "approve": bool(want.get("approve")) and st["helper_linked"], "unlock": bool(want.get("unlock")) and st["helper_linked"],
            "granted": {"approve": "ticket:elevate" in scopes, "unlock": "ticket:unlock" in scopes}}


def helper_link():
    """The elevated helper trusts this hub's tickets for this PC (one Windows prompt, only when not yet)."""
    h = elevated.helper_hello()
    if not h:
        return {"ok": False, "error": "The administrator helper is not installed: install Aurora PC with the installer"}
    if ADP is None or not ADP.dev.connected:
        return {"ok": False, "error": "Not connected to Aurora"}
    key = ADP.dev.request("ticket_key", {}, 15)["key"]
    if h.get("hub_key") == key and h.get("device") == device_id():
        return {"ok": True}
    log.info("linking the elevated helper to this hub (Windows asks once)")
    return elevated.pin(device_id(), key)


def elevated_set(key, on, secret_name=""):
    """Switch one of the three; approve and autologon ask Windows once (its prompt), chrome waits for Chrome
    to be closed."""
    want = CFG.setdefault("elevated", {})
    if key == "chrome":
        want["chrome"] = bool(on)
        save_config()
        done = elevated.set_chrome_hello(not on)
        log.info("chrome Windows Hello before filling: %s (%s)", "off" if on else "on",
                 "done" if done else "when Chrome is closed")
        return {**elevated_state(), "pending": not done}
    if key == "elevate_policy":
        # Kept on the hub (a program here could flip it here); looser asks the user out loud there.
        import adp
        try:
            ADP.dev.request("elevate_policy", {"set": str(secret_name)}, 90)
            out = {"ok": True}
        except (adp.AdpError, RuntimeError) as e:
            out = {"error": "Aurora did not approve" if "approve" in str(e) else str(e)}
    elif key in ("approve", "unlock"):
        # The helper is installed with the app; switching on links it to this hub (one Windows prompt the first
        # time) and lets this PC ask for those tickets. The hub decides each one (and asks first for approve).
        out = helper_link() if on else {"ok": True}
        if out.get("ok"):
            want[key] = bool(on)
            save_config()
            if ADP is not None:
                ADP.helper_changed()
    elif key == "autologon":
        name = str(secret_name or want.get("secret") or "")
        if not on:
            wanted = want.get("passwordless_orig")
            out = elevated.apply({"autologon": False, "passwordless": wanted})
            if not out.get("error"):
                want.pop("passwordless_orig", None)
                save_config()
        else:
            # Windows Hello only sign-in hides the password option and stops autologon; its value is kept
            # so switching off puts it back.
            want["passwordless_orig"] = signin.passwordless()
            save_config()
            # Checked here first, so a wrong password costs no Windows prompt (and only one lockout count).
            try:
                password = elevated._hub_secret(name)
            except Exception:
                return {**elevated_state(), "error": f"No '{name}' in the vault"}
            user, domain = elevated._account()
            right = elevated._logon_ok(user, domain, password)
            del password
            if not right:
                return {**elevated_state(), "error": PIN_REJECTED.format(name=name)}
            want["secret"] = name
            save_config()
            out = elevated.apply({"autologon": True, "secret": name})
    else:
        return {"error": "unknown"}
    log.info("elevated %s %s: %s", key, "on" if on else "off", out.get("error") or "done")
    return {**elevated_state(), **{k: v for k, v in out.items() if k in ("error", "done")}}


def elevated_watch():
    """Chrome rewrites its profile while it runs: the wanted Windows Hello setting is applied once it is closed."""
    while True:
        time.sleep(60)
        want = (CFG.get("elevated") or {}).get("chrome")
        if want is None:
            continue
        try:
            # set_chrome_hello writes only the profiles that differ, so it is safe to repeat.
            if elevated.chrome_profiles() and not elevated.chrome_running():
                elevated.set_chrome_hello(not want)
        except OSError as e:
            log.warning("chrome setting: %s", e)


def mac_address():
    """The MAC of the network card that reaches the hub, for Wake-on-LAN."""
    if time.time() - _mac["at"] < 3600:
        return _mac["value"]
    try:
        ip = local_ip()
        _mac["value"] = system.mac_for(ip)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("no MAC address: %s", e)
    _mac["at"] = time.time()
    return _mac["value"]


# plugins -------------------------------------------------------------------------------------

def _defaults(schema):
    return {k: v["default"] for k, v in (schema or {}).get("properties", {}).items() if "default" in v}


class PluginProc:
    """One plugin's MCP server as a child process (JSON-RPC lines on stdin/stdout)."""

    def __init__(self, pid, manifest, folder):
        self.id, self.manifest, self.dir = pid, manifest, folder
        self.proc = None
        self.state, self.error = "stopped", None
        self.tools = []
        self.has_context = False
        self.instructions = ""     # what the server says it is for (MCP initialize "instructions")
        self.remote = None         # mcpremote.Remote for a server with an address
        self.www = ""              # its last WWW-Authenticate (where to sign in)
        self.waiting = {}
        self.ids = iter(range(1, 1 << 62))
        self.lock = threading.Lock()

    def settings(self):
        return {**_defaults(self.manifest.get("settings")), **(CFG["plugins"].get(self.id, {}).get("settings") or {})}

    def _keys_or_wait(self, values):
        """resolve_secrets, with the plugin's state set when a key cannot be had now. None: do not start."""
        try:
            return resolve_secrets(values, self.id)
        except NeedsHub:
            self.state, self.error = "waiting", "Starts once connected to Aurora (its key is in the vault)"
        except MissingKey as e:
            self.state, self.error = "error", f"key needed: {e}"
        except Exception as e:
            self.state, self.error = "error", str(e)[:300]
        log.warning("plugin %s: %s", self.id, self.error)
        return None

    def _handshake(self):
        init = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                           "clientInfo": {"name": "aurora-pc", "version": VERSION}}, 30)
        self._write({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.has_context = "resources" in (init or {}).get("capabilities", {})
        if self.has_context:
            # Only a server that lists aurora://context is asked for it on every turn: Fleet offers resources but
            # not this one, and each turn waited for its "Unknown resource" over the internet (2026-11-23).
            try:
                listed = (self.request("resources/list", {}, 10) or {}).get("resources") or []
                self.has_context = any(r.get("uri") == "aurora://context" for r in listed if isinstance(r, dict))
            except RuntimeError as e:
                log.info("plugin %s: resources/list: %s", self.id, e)
        self.instructions = str((init or {}).get("instructions") or "")[:1500]
        self.tools = (self.request("tools/list", {}, 30) or {}).get("tools", [])
        self.state = "running"
        log.info("plugin %s: %d tools", self.id, len(self.tools))

    def refresh_tools(self):
        """The plugin says its tools changed (a plugin that wraps another app, once that app's tools are reachable)."""
        try:
            self.tools = (self.request("tools/list", {}, 30) or {}).get("tools", [])
        except RuntimeError as e:
            log.warning("plugin %s: tools/list: %s", self.id, e)
            return
        log.info("plugin %s: %d tools", self.id, len(self.tools))
        tools_changed()

    LOGIN = "Sign-in needed: sign in with “Sign in” on its card"

    def _oauth(self):
        """The plugin's OAuth record from the vault, refreshed if it expired. None: the state says why."""
        import mcpimport
        import mcpoauth
        name = mcpimport.secret_name(self.id, "oauth")
        try:
            rec = json.loads(get_secret(name, self.id))
        except NeedsHub:
            self.state, self.error = "waiting", "Starts once connected to Aurora (its session is in the vault)"
            return None
        except (MissingKey, ValueError):
            self.state, self.error = "login", self.LOGIN
            return None
        if mcpoauth.expired(rec):
            try:
                rec = mcpoauth.refresh(rec)
                put_secret(name, json.dumps(rec))
            except Exception as e:
                self.state, self.error = "login", f"{self.LOGIN} ({e})"
                return None
        return rec

    def _reauth(self):
        """The server refused the token: refresh it once (mcpremote sends the message again)."""
        import mcpimport
        import mcpoauth
        name = mcpimport.secret_name(self.id, "oauth")
        try:
            rec = mcpoauth.refresh(json.loads(get_secret(name, self.id)))
            put_secret(name, json.dumps(rec))
            self.remote.headers["Authorization"] = "Bearer " + rec["access_token"]
            log.info("plugin %s: token refreshed", self.id)
            return True
        except Exception as e:
            log.warning("plugin %s: token refresh failed: %s", self.id, e)
            return False

    def _save_manifest(self):
        (self.dir / "plugin.json").write_text(json.dumps(self.manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    def _start_remote(self, srv):
        import mcpremote
        headers = self._keys_or_wait(srv.get("headers") or {})
        if headers is None:
            return
        oauth = srv.get("auth") == "oauth"
        if oauth:
            rec = self._oauth()
            if rec is None:
                log.warning("plugin %s: %s", self.id, self.error)
                return
            headers["Authorization"] = "Bearer " + rec["access_token"]
        self.state, self.error = "starting", None
        try:
            if srv.get("headers_helper"):
                headers.update(_headers_helper(srv["headers_helper"]))
            self.remote = mcpremote.Remote(srv["url"], srv.get("transport") or "http", headers,
                                           lambda method, params: on_notification(self.id, method, params), self.id,
                                           reauth=self._reauth if oauth else None)
            self.remote.open()
            self._handshake()
        except mcpremote.RemoteError as e:
            self.stop()
            self.www = e.www or self.www
            given = any(k.lower() == "authorization" for k in headers) and not oauth
            if e.status == 401 and not given:
                # No key of its own: it wants a sign-in. Said once in plugin.json, so the card offers it next time too.
                if not oauth:
                    srv["auth"] = "oauth"
                    self._save_manifest()
                self.state, self.error = "login", self.LOGIN
                log.info("plugin %s: the server wants a sign-in (OAuth)", self.id)
            else:
                self.state, self.error = "error", str(e)[:300]
                log.error("plugin %s (remote) failed to start: %s", self.id, e)
        except Exception as e:
            self.state, self.error = "error", str(e)[:300]
            log.error("plugin %s (remote) failed to start: %s", self.id, e)
            self.stop()

    def start(self, env_extra):
        srv = self.manifest.get("server") or {}
        if srv.get("url") and not srv.get("command"):
            return self._start_remote(srv)
        keys = self._keys_or_wait(srv.get("env") or {})
        if keys is None:
            return
        cmd = [srv.get("command") or "python", *srv.get("args", [])]
        if cmd[0] == "python":
            cmd[0] = sys.executable
        else:
            # "npx", "uvx", "node" from an MCP's README: Popen without a shell does not try npx.cmd
            found = shutil.which(cmd[0])
            if not found:
                need = {"npx": "Node.js", "node": "Node.js", "uvx": "uv", "uv": "uv", "docker": "Docker"}
                self.state, self.error = "error", (f"'{cmd[0]}' is not on this PC"
                                                   + (f": install {need[cmd[0].lower()]}" if cmd[0].lower() in need else ""))
                log.error("plugin %s: %s", self.id, self.error)
                return
            cmd[0] = found
        env = {**os.environ, **keys,
               "AURORA_PLUGIN_ID": self.id, "AURORA_PLUGIN_SETTINGS": json.dumps(self.settings()),
               "AURORA_HOME": str(HOME), "AURORA_APP": str(APP), "AURORA_PC_ID": device_id(),
               "AURORA_PYTHON": str(pathlib.Path(sys.executable).with_name("python.exe")) if system.WINDOWS
                                else sys.executable,
               "PYTHONPATH": os.pathsep.join([str(APP), str(SDK), os.environ.get("PYTHONPATH", "")]).strip(os.pathsep),
               "PYTHONIOENCODING": "utf-8", **env_extra}
        self.state, self.error = "starting", None
        try:
            self.proc = subprocess.Popen(cmd, cwd=str(self.dir), env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=open(LOGS / f"{self.id}.log", "ab"),
                                         **system.popen_kwargs())
            threading.Thread(target=self._read, args=(self.proc,), name=f"plugin-{self.id}", daemon=True).start()
            self._handshake()
        except Exception as e:
            self.state, self.error = "error", str(e)[:300]
            log.error("plugin %s failed to start: %s", self.id, e)
            self.stop()

    def _read(self, proc):
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if "id" in msg and msg.get("id") in self.waiting:
                slot = self.waiting[msg["id"]]
                slot[1] = msg
                slot[0].set()
            elif "method" in msg and "id" not in msg:
                threading.Thread(target=on_notification, args=(self.id, msg["method"], msg.get("params") or {}),
                                 daemon=True).start()
            elif "method" in msg:
                threading.Thread(target=self._host_request, args=(msg,), daemon=True).start()
        for slot in list(self.waiting.values()):
            slot[0].set()
        set_waits(self.id, [])
        if self.state == "running":
            self.state, self.error = "error", f"exited ({proc.poll()})"
            log.error("plugin %s exited", self.id)

    def _host_request(self, msg):
        """The plugin asks the app (aurora_plugin.Plugin.host): answered on its stdin."""
        try:
            reply = {"jsonrpc": "2.0", "id": msg["id"],
                     "result": host_request(self.id, msg["method"], msg.get("params") or {})}
        except Exception as e:      # noqa: BLE001
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32000, "message": str(e)[:300]}}
        try:
            self._write(reply)
        except (OSError, ValueError, AttributeError):
            pass                    # the plugin has gone

    def _write(self, msg):
        if self.remote is not None:
            return self.remote.notify(msg["method"], msg.get("params"))
        with self.lock:
            self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
            self.proc.stdin.flush()

    def request(self, method, params, timeout=60):
        if self.remote is not None:
            try:
                return self.remote.request(method, params, timeout)
            except RuntimeError as e:
                import mcpremote
                if self.remote.closed and self.state == "running":
                    self.state, self.error = "error", str(e)[:300]
                # the same kind of error: a 401 keeps its status and WWW-Authenticate (the sign-in starts from it)
                raise mcpremote.RemoteError(f"plugin {self.id}: {e}", getattr(e, "status", None),
                                            getattr(e, "www", "")) from None
        if self.proc is None or self.proc.poll() is not None:
            raise RuntimeError(f"plugin {self.id} is not running")
        rid = next(self.ids)
        slot = [threading.Event(), None]
        self.waiting[rid] = slot
        try:
            self._write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            if not slot[0].wait(timeout):
                raise RuntimeError(f"plugin {self.id}: no answer in {timeout} s")
        finally:
            self.waiting.pop(rid, None)
        if slot[1] is None:
            raise RuntimeError(f"plugin {self.id} exited")
        if "error" in slot[1]:
            raise RuntimeError(str(slot[1]["error"])[:300])
        return slot[1].get("result")

    def stop(self):
        if self.remote is not None:
            self.remote.close()
            self.remote = None
        if self.proc and self.proc.poll() is None:
            # The whole tree: a venv's python.exe is a launcher, the real interpreter is its child and
            # kept the plugin folder locked after terminate() (removing a plugin failed, 2026-11-14).
            system.kill_tree(self.proc)
        if self.state not in ("error", "login", "waiting"):
            self.state = "stopped"
        set_waits(self.id, [])


def _auto_skill(p):
    """A SKILL.md for an MCP server without one: when to use it (its name, its own instructions, its tools)."""
    m = p.manifest
    offered = [t for t in p.tools if not PLUGINS.blocked(m, t["name"])]
    first = lambda d: " ".join(str(d or "").split())[:160]     # noqa: E731
    about = first(p.instructions) or "; ".join(first(t.get("description")).split(". ")[0] for t in offered[:6])
    name = m.get("name") or p.id
    lines = [f"- {p.id}_{t['name']}: {first(t.get('description'))}" for t in offered[:40]]
    notes = str(m.get("description") or "").strip()       # plugin.json's word for the assistant (mcpimport.KNOWN)
    return (f"---\nname: {p.id}\ndescription: {name} on the user's PC (an MCP server): {about}"[:400]
            + f". Use when a request is about {name}.\n---\n\n# {name}\n\n"
            + (f"{p.instructions}\n\n" if p.instructions else "")
            + (f"{notes}\n\n" if notes else "")
            + "Tools on the PC:\n" + "\n".join(lines) + "\n")


class Plugins:
    def __init__(self):
        self.found = {}      # id -> (manifest, folder, builtin)
        self.procs = {}      # id -> PluginProc
        self.lock = threading.Lock()

    def discover(self):
        found = {}
        reserved = builtin_ids()
        for root, builtin in ((APP / "plugins", True), (USER_PLUGINS, False)):
            for mf in sorted(root.glob("*/plugin.json")) if root.is_dir() else []:
                try:
                    m = json.loads(mf.read_text(encoding="utf-8"))
                except (OSError, ValueError) as e:
                    log.error("%s unreadable: %s", mf, e)
                    continue
                if not PLUGIN_ID.match(str(m.get("id") or "")):
                    log.error("%s: id must be lower-case letters and digits", mf)
                    continue
                if not builtin and m["id"] in reserved:
                    log.error("%s skipped: %r is the id of a plugin that comes with Aurora PC", mf, m["id"])
                    continue
                if "pc" not in runs_on(m):
                    log.info("plugin %s runs on the hub, not on a PC", m["id"])
                    continue
                systems = m.get("systems")          # "windows", "linux", "macos"; none: every system
                if systems and system.NAME not in systems:
                    log.info("plugin %s is for %s, not %s", m["id"], ", ".join(systems), system.NAME)
                    continue
                found[m["id"]] = (m, mf.parent, builtin)
                lang.aurora_lang.add_locales(mf.parent / "locales")     # its card's and settings' texts
        self.found = found
        return found

    def enabled(self, pid):
        m, _, builtin = self.found[pid]
        return CFG["plugins"].get(pid, {}).get("enabled", builtin)

    def _env(self):
        on = {pid: str(f) for pid, (m, f, b) in self.found.items() if self.enabled(pid)}
        return {"AURORA_PLUGINS": json.dumps(on)}

    def _uses_env(self, pid):
        uses = {}
        for other in self.found[pid][0].get("uses") or []:
            if other in self.found and self.enabled(other):
                p = self.procs.get(other) or PluginProc(other, *self.found[other][:2])
                uses[other] = {"dir": str(self.found[other][1]), "settings": p.settings()}
        return {"AURORA_USES": json.dumps(uses)}

    def start(self, pid):
        with self.lock:
            old = self.procs.pop(pid, None)
        if old:
            old.stop()
        if pid not in self.found or not self.enabled(pid):
            return
        p = PluginProc(pid, *self.found[pid][:2])
        with self.lock:
            self.procs[pid] = p
        p.start({**self._env(), **self._uses_env(pid)})

    def start_waiting(self):
        """The hub is back: the plugins that waited for a key from the vault start now (and keys of plugins
        removed while it was away leave the vault)."""
        if CFG.get("vault_forget"):
            threading.Thread(target=forget_secrets, args=([],), daemon=True).start()
        with self.lock:
            waiting = [pid for pid, p in self.procs.items() if p.state == "waiting"]
        for pid in waiting:
            threading.Thread(target=self.start, args=(pid,), daemon=True).start()
        if waiting:
            log.info("plugins waiting for the hub start: %s", waiting)

            def later():
                time.sleep(5)
                tools_changed()
            threading.Thread(target=later, daemon=True).start()

    def start_all(self):
        self.discover()
        threads = [threading.Thread(target=self.start, args=(pid,), daemon=True) for pid in self.found]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)

    def restart_dependents(self, pid):
        for other, (m, _, _) in self.found.items():
            if pid in (m.get("uses") or []) and self.enabled(other):
                threading.Thread(target=self.start, args=(other,), daemon=True).start()

    def running(self):
        with self.lock:
            return [p for p in self.procs.values() if p.state == "running"]

    @staticmethod
    def blocked(manifest, tool):
        """The switched-off capabilities this tool needs (manifest "tools": {tool: [capability, ...]}). A manifest
        "offer" list keeps the rest of a big MCP server's tools from the assistant (some have dozens)."""
        offer = manifest.get("offer")
        if offer and tool not in offer:
            return ["not offered"]
        spec = script_tool(manifest, tool)
        if spec is not None and not spec.get("assistant"):
            return [SCRIPT_ONLY]        # a tool for saved-task scripts only (manifest "script_tools")
        return [c for c in (manifest.get("tools") or {}).get(tool, []) if not can(c)]

    def tools(self):
        out = []
        for p in self.running():
            m = p.manifest
            for t in p.tools:
                if self.blocked(m, t["name"]):
                    continue
                out.append({**t, "name": f"{p.id}_{t['name']}",
                            "_meta": {"aurora/plugin": p.id, "aurora/expose": m.get("expose", "skill"),
                                      "aurora/builtin": bool(self.found.get(p.id, (None, None, False))[2]),
                                      "aurora/slow": t["name"] in (m.get("slow") or []),
                                      "aurora/read_only": t["name"] in (m.get("read_only") or []),
                                      "aurora/caps": (m.get("tools") or {}).get(t["name"], [])}})
        return out

    def features(self):
        """Each running plugin's feature groups (manifest "features"), with the tool names the hub sees: one
        card per plugin on the hub's Capabilities page (PLUGINS.md)."""
        out = []
        for p in self.running():
            m = p.manifest
            offered = {t["name"] for t in p.tools if not self.blocked(m, t["name"])}
            for f in m.get("features") or [{"id": "main", "title": m.get("name") or p.id, "tools": sorted(offered)}]:
                names = [f"{p.id}_{n}" for n in f.get("tools") or [] if n in offered]
                out.append({**f, "id": f"{p.id}.{f['id']}", "tools": names, "card": p.id,
                            "card_title": m.get("name") or p.id, "icon": f.get("icon") or m.get("icon")})
        return out

    def call(self, name, args):
        pid, _, tool = name.partition("_")
        p = next((x for x in self.running() if x.id == pid), None)
        if p is None:
            return {"content": [{"type": "text", "text": f"plugin {pid} is not running on this PC"}], "isError": True}
        off = self.blocked(p.manifest, tool)
        if off:
            names = ", ".join(capability_title(c) for c in off)
            return {"content": [{"type": "text", "text": f"switched off on this PC: {names}"}], "isError": True}
        try:
            result = p.request("tools/call", {"name": tool, "arguments": args or {}}, timeout=120) or {}
        except RuntimeError as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        return privacy.filter_result(name, result)

    def refresh_tools(self):
        """Tool lists again (their schemas follow the capabilities), after a capability changed."""
        for p in self.running():
            try:
                p.tools = (p.request("tools/list", {}, 20) or {}).get("tools", [])
            except RuntimeError as e:
                log.warning("plugin %s tools: %s", p.id, e)
        tools_changed()

    def custom_capabilities(self):
        out = {}
        for m, _, _ in self.found.values():
            for cid, c in (m.get("custom_capabilities") or {}).items():
                if PLUGIN_ID.match(cid) and cid not in CAPABILITIES:
                    out[cid] = (c.get("title") or cid, c.get("summary") or "", "plugins")
        return out

    def custom_risks(self):
        """{capability: low|medium|high} the plugins give their own capabilities (default low)."""
        return {cid: c["risk"] for m, _, _ in self.found.values()
                for cid, c in (m.get("custom_capabilities") or {}).items()
                if isinstance(c, dict) and c.get("risk") in ("low", "medium", "high") and cid not in CAPABILITIES}

    def context(self):
        parts = []
        for p in self.running():
            if not p.has_context:
                continue
            try:
                r = p.request("resources/read", {"uri": "aurora://context"}, 5) or {}
                text = "\n".join(c.get("text", "") for c in r.get("contents", [])).strip()
                if text:
                    parts.append(text)
            except RuntimeError as e:
                if "nknown resource" in str(e) or "-32602" in str(e) or "no method" in str(e):
                    p.has_context = False         # it does not offer it: not asked again until it restarts
                    log.info("plugin %s offers no aurora://context; not asked again", p.id)
                else:
                    log.warning("plugin %s context: %s", p.id, e)
        return "\n".join(parts)

    def skills(self):
        """The main assistant's skills of the running plugins (plugin skills/<name>/SKILL.md). An MCP server added
        as it is (mcpimport) has none, and its tools reach the assistant only through a skill: one is written from
        what the server says about itself and its tools."""
        out = []
        for p in self.running():
            files = sorted((p.dir / "skills").glob("*/SKILL.md")) if (p.dir / "skills").is_dir() else []
            for f in files:
                out.append({"plugin": p.id, "file": f.parent.name, "text": f.read_text(encoding="utf-8")})
            if not files and p.manifest.get("expose", "skill") == "skill":
                out.append({"plugin": p.id, "file": p.id, "text": _auto_skill(p)})
        return out

    def status(self):
        out = []
        for pid, (m, folder, builtin) in sorted(self.found.items()):
            p = self.procs.get(pid)
            out.append({"id": pid, "name": m.get("name") or pid, "version": m.get("version"),
                        "summary": m.get("summary") or m.get("description", ""), "builtin": builtin,
                        "abilities": [a for a in m.get("abilities") or [] if isinstance(a, dict) and a.get("title")],
                        "folder": str(folder), "capabilities": m.get("capabilities") or [],
                        "enabled": self.enabled(pid), "state": p.state if p else "stopped",
                        "error": p.error if p else None,
                        "expose": m.get("expose", "skill"), "uses": m.get("uses") or [],
                        "keys": [k["key"] for k in _manifest_keys(m)],
                        "auth": (m.get("server") or {}).get("auth"),
                        "remote": (m.get("server") or {}).get("url") if not (m.get("server") or {}).get("command") else None,
                        "tools": [t["name"] for t in p.tools if not self.blocked(m, t["name"])]
                        if p and p.state == "running" else [],
                        "schema": m.get("settings") or {}, "settings": (p or PluginProc(pid, m, folder)).settings()})
        return out


PLUGINS = Plugins()


def set_capability(b):
    cid = str(b.get("id") or "")
    if cid not in CAPABILITIES and cid not in PLUGINS.custom_capabilities():
        return {"error": "no such capability"}
    CFG["capabilities"][cid] = bool(b.get("on"))
    save_config()
    log.info("capability %s %s", cid, "on" if b.get("on") else "off")
    PLUGINS.refresh_tools()          # the hub gets the new tool list at once
    if ADP is not None:
        ADP.settings_changed()       # and Aurora's card shows the switch
    return {"ok": True, "capabilities": capabilities_state()}


def capability_title(cid):
    return (CAPABILITIES.get(cid) or PLUGINS.custom_capabilities().get(cid) or (cid,))[0]


def capabilities_state():
    every = {**CAPABILITIES, **PLUGINS.custom_capabilities()}
    users = {"mic": ["Voice"], "speaker": ["Voice"]} if VOICE is not None else {}
    users["wake"] = ["Hub"]
    for pid, (m, _, _) in PLUGINS.found.items():
        if PLUGINS.enabled(pid):
            for c in m.get("capabilities") or []:
                users.setdefault(c, []).append(m.get("name") or pid)
    return [{"id": cid, "title": t, "summary": summ, "group": g, "on": can(cid), "used_by": users.get(cid, [])}
            for cid, (t, summ, g) in every.items()]


# installing plugins ------------------------------------------------------------------------------

TEMPLATE_SERVER = '''"""{name}: an Aurora plugin (standard: PLUGINS.md in the app folder)."""
from aurora_plugin import Plugin

p = Plugin()


@p.tool("Say hello to someone. Replace this with what your plugin does.",
        {{"name": {{"type": "string", "description": "who to greet"}}}}, required=["name"])
def hello(name):
    return {{"say": f"Hello {{name}}!"}}


p.run()
'''


def _manifest_in(folder):
    """The folder that holds plugin.json (a zip or repo may wrap it in one more folder)."""
    for cand in [folder, *[d for d in folder.iterdir() if d.is_dir()]]:
        if (cand / "plugin.json").exists():
            return cand
    raise ValueError("plugin.json not found")


def runs_on(manifest):
    """Where a plugin runs: "hub", "pc" or both (plugin.json "runs_on"; left out: both)."""
    where = manifest.get("runs_on") or ["hub", "pc"]
    return [where] if isinstance(where, str) else list(where)


def builtin_ids():
    """The ids of the plugins that come with Aurora PC (also those for another system): never a user plugin's."""
    ids = set()
    for mf in (APP / "plugins").glob("*/plugin.json") if (APP / "plugins").is_dir() else []:
        ids.add(mf.parent.name)
        try:
            ids.add(str(json.loads(mf.read_text(encoding="utf-8")).get("id") or ""))
        except (OSError, ValueError):
            pass
    return ids - {""}


def _place(src, replace=False):
    """Validate a plugin folder and move it into <AURORA_HOME>/plugins/<id>; returns the id."""
    root = _manifest_in(src)
    try:
        m = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    except ValueError as e:
        raise ValueError(f"plugin.json could not be read: {e}")
    pid = str(m.get("id") or "")
    if not PLUGIN_ID.match(pid):
        raise ValueError("A plugin id may only have lowercase letters and digits")
    if pid in builtin_ids():
        raise ValueError(f"{pid!r} is the id of a plugin that comes with Aurora PC: give this one another id")
    srv = m.get("server") or {}
    if not srv.get("command") and not re.match(r"^https?://", str(srv.get("url") or "")):
        raise ValueError("plugin.json has no server.command (or server.url for a remote server)")
    if "pc" not in runs_on(m):
        raise ValueError(f"{m.get('name') or pid} is a plugin for the hub, not a PC: add it on Aurora's Settings > "
                         "Plugins")
    if m.get("systems") and system.NAME not in m["systems"]:
        raise ValueError(f"{m.get('name') or pid} is for {', '.join(m['systems'])}, not {system.NAME}")
    dest = USER_PLUGINS / pid
    if dest.exists():
        if not replace:
            raise FileExistsError(pid)
        shutil.rmtree(dest)
    shutil.move(str(root), str(dest))
    CFG["plugins"].setdefault(pid, {})["enabled"] = False     # someone else's code: off until switched on
    save_config()
    PLUGINS.discover()
    log.info("plugin %s installed into %s", pid, dest)
    return pid


def install_zip(data, replace=False):
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if n.startswith(("/", "\\")) or ".." in pathlib.PurePosixPath(n).parts:
                    raise ValueError("invalid path in the zip")
            z.extractall(tmp)
        return _place(tmp, replace)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install_git(url, replace=False):
    if not re.match(r"^(https://|git@)[\w.@:/~-]+$", url or ""):
        raise ValueError("Not a valid git address")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    try:
        r = subprocess.run(["git", "clone", "--depth", "1", url, str(tmp / "repo")], capture_output=True, text=True,
                           timeout=180, creationflags=system.NO_WINDOW)
        if r.returncode:
            raise ValueError("git clone failed: " + (r.stderr or r.stdout).strip().splitlines()[-1][:200])
        shutil.rmtree(tmp / "repo" / ".git", ignore_errors=True)
        return _place(tmp / "repo", replace)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install_mcp(b):
    """Any existing MCP server (a command line) as a plugin."""
    pid = str(b.get("id") or "")
    parts = str(b.get("command") or "").strip()
    if not parts:
        raise ValueError("The command is empty")
    import shlex
    cmd = shlex.split(parts, posix=False)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    m = {"id": pid, "name": b.get("name") or pid, "version": "1.0.0", "summary": b.get("summary") or "",
         "description": b.get("description") or b.get("summary") or "",
         "server": {"command": cmd[0], "args": cmd[1:]}, "expose": b.get("expose") or "skill",
         "capabilities": b.get("capabilities") or []}
    (tmp / "plugin.json").write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
    return _place(tmp)


def _manifest_keys(m):
    import mcpimport
    return mcpimport.keys(m)


def plugin_keys(pid):
    """A plugin's keys for its card: name, and whether the vault has it (the value is never shown)."""
    m = PLUGINS.found[pid][0]
    have = set()
    if ADP is not None and ADP.dev.connected:
        try:
            have = set(ADP.dev.request("vault_names", {}, 10).get("names") or [])
        except Exception as e:
            log.warning("vault names: %s", e)
    return [{"key": k["key"], "where": k["where"], "set": k["secret"] in have or k["secret"] in _SECRETS}
            for k in _manifest_keys(m)]


def oauth_redirect():
    return f"http://127.0.0.1:{CFG['port']}/oauth/callback"


def plugin_login(pid):
    """The sign-in page for a remote plugin that wants OAuth: opened in the browser, its address returned."""
    import mcpimport
    import mcpoauth
    import webbrowser
    m = PLUGINS.found[pid][0]
    srv = m.get("server") or {}
    if not srv.get("url"):
        raise ValueError("This plugin is not a remote server")
    proc = PLUGINS.procs.get(pid)
    old = None
    try:
        old = json.loads(_SECRETS.get(mcpimport.secret_name(pid, "oauth")) or "null")
    except ValueError:
        pass
    url = mcpoauth.check_url(mcpoauth.begin(pid, srv["url"], proc.www if proc else "", oauth_redirect(), old),
                             "sign-in page")             # the system opens it: https only, never file: or a program
    webbrowser.open(url)
    log.info("plugin %s: sign-in page opened", pid)
    return url


def oauth_callback(query):
    """The browser comes back from the sign-in page: the tokens go to the vault, the plugin starts. -> (ok, text)"""
    import mcpimport
    import mcpoauth
    import urllib.parse
    q = dict(urllib.parse.parse_qsl(query))
    if q.get("error"):
        return False, f"Not signed in: {q.get('error_description') or q['error']}"
    try:
        pid, rec = mcpoauth.finish(q.get("state") or "", q.get("code") or "")
        if pid not in PLUGINS.found:
            return False, "This plugin no longer exists"
        put_secret(mcpimport.secret_name(pid, "oauth"), json.dumps(rec))
    except Exception as e:
        log.warning("OAuth callback: %s", e)
        return False, f"Sign-in could not be finished: {e}"
    log.info("plugin %s: signed in", pid)
    name = PLUGINS.found[pid][0].get("name") or pid

    def go():
        PLUGINS.start(pid)
        tools_changed()
    threading.Thread(target=go, daemon=True).start()
    return True, f"Signed in to {name}. You can close this tab; Aurora can use it now."


def plugin_set_key(pid, key, value):
    """The user typed a plugin's key: into the vault, then the server starts again with it."""
    value = str(value or "").strip()
    if not value:
        raise ValueError("The key is empty")
    k = next((k for k in _manifest_keys(PLUGINS.found[pid][0]) if k["key"] == key), None)
    if k is None:
        raise ValueError(f"{key}: not a key of this plugin")
    if k["where"] == "headers":
        value = re.sub(r"^(Bearer|Basic|Token)\s+", "", value, flags=re.I)   # the prefix stays in plugin.json
    put_secret(k["secret"], value)
    log.info("plugin %s: key %s set in the vault", pid, key)
    if PLUGINS.enabled(pid):
        PLUGINS.start(pid)
        tools_changed()


def mcp_found():
    """MCP servers set up in other apps on this PC, with whether a plugin already runs each."""
    import mcpimport
    have = [m for m, _, _ in PLUGINS.found.values()]
    return [{**mcpimport.public(e), "i": i, "added": any(mcpimport.same(e, m) for m in have)}
            for i, e in enumerate(mcpimport.found())]


def mcp_add(b):
    """Add MCP servers as plugins, switched on (the user picked them): from pasted text or from mcp_found()'s list.
    b: {"text": ...} or {"found": [i, ...]}, optional "names" to take only some of the pasted ones."""
    import mcpimport
    if b.get("text"):
        entries = mcpimport.parse(str(b["text"]))
    else:
        every = mcpimport.found()
        entries = [every[i] for i in b.get("found") or [] if isinstance(i, int) and 0 <= i < len(every)]
    if b.get("names"):
        entries = [e for e in entries if e["name"] in b["names"]]
    added, skipped, missing = [], [], {}
    for e in entries:
        if not e["command"] and not e["url"]:
            skipped.append({"name": e["name"], "why": "no command or address"})
            continue
        if any(mcpimport.same(e, m) for m, _, _ in PLUGINS.found.values()):
            skipped.append({"name": e["name"], "why": "already added"})
            continue
        pid = mcpimport.slug(e["name"], set(PLUGINS.found))
        # Keys go to Aurora's vault first; plugin.json only names them.
        e, store, need = mcpimport.split_secrets(e, pid)
        try:
            for name, value in store.items():
                put_secret(name, value)
        except Exception as err:
            skipped.append({"name": e["name"], "why": f"its keys could not be put in the vault: {err}"})
            continue
        if need:
            missing[pid] = need
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
        (tmp / "plugin.json").write_text(json.dumps(mcpimport.manifest(e, pid), indent=2, ensure_ascii=False),
                                         encoding="utf-8")
        _place(tmp)
        CFG["plugins"].setdefault(pid, {})["enabled"] = True       # picked by the user: on at once
        save_config()
        added.append(pid)
    for pid in added:
        PLUGINS.start(pid)
    if added:
        tools_changed()
    log.info("MCP servers added: %s; skipped: %s", added, [x["name"] for x in skipped])
    return {"added": [{"id": pid, "state": PLUGINS.procs[pid].state, "error": PLUGINS.procs[pid].error,
                       "tools": len(PLUGINS.procs[pid].tools), "missing": missing.get(pid) or []}
                      for pid in added if pid in PLUGINS.procs],
            "skipped": skipped}


def install_new(b):
    """A starting point for the user's own plugin."""
    pid = str(b.get("id") or "")
    name = str(b.get("name") or pid)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    m = {"id": pid, "name": name, "version": "0.1.0", "summary": b.get("summary") or "",
         "description": b.get("summary") or "", "server": {"command": "python", "args": ["server.py"]},
         "expose": "always", "capabilities": [], "settings": {"type": "object", "properties": {}}}
    (tmp / "plugin.json").write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
    (tmp / "server.py").write_text(TEMPLATE_SERVER.format(name=name), encoding="utf-8")
    return _place(tmp)


def tidy_catalog():
    """For a PC that had the app's catalog for a day (2026-11-22): the browser plugin is built in again, so the user's
    copy goes (its settings are in the config and stay); the other plugins are the user's own now, the
    catalog's mark goes and they are not updated with the app any more."""
    for mark in USER_PLUGINS.glob(f"*/{CATALOG_MARK}") if USER_PLUGINS.is_dir() else []:
        folder = mark.parent
        try:
            if (APP / "plugins" / folder.name / "plugin.json").is_file():
                shutil.rmtree(folder)
                log.info("plugin %s: the user's copy removed, the built-in one is used", folder.name)
            else:
                mark.unlink()
        except OSError as e:
            log.error("plugin %s not tidied: %s", folder.name, e)


def remove_plugin(pid):
    m, folder, builtin = PLUGINS.found[pid]
    if builtin:
        raise ValueError("A built-in plugin cannot be removed, only turned off")
    import mcpimport
    forget_secrets([k["secret"] for k in _manifest_keys(m)]
                   + ([mcpimport.secret_name(pid, "oauth")] if (m.get("server") or {}).get("auth") == "oauth" else [])
                   + list((CFG["plugins"].get(pid) or {}).get("secrets") or []))
    CFG["plugins"].pop(pid, None)
    save_config()
    PLUGINS.start(pid)            # stops it (no longer enabled)
    for attempt in range(10):     # Windows frees the files a moment after the process ends
        try:
            shutil.rmtree(folder)
            break
        except FileNotFoundError:
            break
        except OSError:
            if attempt == 9:
                raise
            time.sleep(0.3)
    PLUGINS.discover()
    tools_changed()
    log.info("plugin %s removed", pid)


def start_menu_shortcut():
    """"Aurora PC" in the Start menu (Windows) or the app grid (Linux) opens the settings page."""
    if not system.WINDOWS:
        return _desktop_entry()
    try:
        folder = pathlib.Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        link = folder / "Aurora PC.url"
        icon = next((p for p in (WEB / "aurora.ico", HOME / "aurora.ico") if p.exists()), WEB / "aurora.ico")
        text = f"[InternetShortcut]\nURL=http://127.0.0.1:{CFG['port']}/\n" + \
            (f"IconFile={icon}\nIconIndex=0\n" if icon.exists() else "")
        if not link.exists() or link.read_text() != text:
            link.write_text(text)
    except OSError as e:
        log.warning("start menu shortcut: %s", e)


def _desktop_entry():
    """Linux: ~/.local/share/applications/aurora-pc.desktop, opening the settings page in the browser."""
    try:
        apps = pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share") / "applications"
        apps.mkdir(parents=True, exist_ok=True)
        icon = next((p for p in (WEB / "aurora-192.png", WEB / "favicon.png", HOME / "aurora.png") if p.exists()), None)
        text = ("[Desktop Entry]\nType=Application\nName=Aurora PC\nComment=Aurora on this computer: its settings\n"
                f"Exec=xdg-open http://127.0.0.1:{CFG['port']}/\nTerminal=false\nCategories=Utility;\n"
                + (f"Icon={icon}\n" if icon else ""))
        link = apps / "aurora-pc.desktop"
        if not link.exists() or link.read_text(encoding="utf-8") != text:
            link.write_text(text, encoding="utf-8")
    except OSError as e:
        log.warning("app grid entry: %s", e)


import mcp_privacy as privacy  # noqa: E402  (reads the hub address from config.json)


def on_notification(pid, method, params):
    """A plugin tells the user something later, or reports work in the background."""
    # Handled here on the PC, with or without the hub (the waits are sent with the next desk state).
    if method == "aurora/waits":
        return set_waits(pid, params.get("waits"))
    if method == "notifications/tools/list_changed":
        proc = PLUGINS.procs.get(pid)
        return proc.refresh_tools() if proc is not None else None
    try:
        if ADP is None:
            raise ConnectionError("no hub link")
        if method == "aurora/task" and not params.get("kind"):
            params = {**params, "kind": pid}
        ADP.notification(method, params)
    except Exception as e:
        log.warning("%s from %s not delivered: %s", method, pid, e)


WAITS = {}         # plugin id -> what it waits for from the user now (aurora/waits): the hub's "waiting for you"


def set_waits(pid, waits):
    """A plugin's waits (replacing its last ones); the hub hears of a change at once."""
    waits = [{**w, "plugin": pid} for w in waits if isinstance(w, dict)][:10] if isinstance(waits, list) else []
    if WAITS.get(pid, []) != waits:
        if waits:
            WAITS[pid] = waits
        else:
            WAITS.pop(pid, None)
        kick()


def all_waits():
    return [w for ws in list(WAITS.values()) for w in ws]


def mcp_secret_name(pid, name):
    """A plugin's own vault name: <plugin id>_<name>."""
    import mcpimport
    name = str(name or "").strip()
    if not name:
        raise ValueError("a secret needs a name")
    return mcpimport.secret_name(pid, name)


SCRIPT_ONLY = "only for saved-task scripts"


def script_tool(manifest, tool):
    """A tool's entry in a manifest's "script_tools" ({tool: {"secret": [arg, ...], "assistant": bool}}), or None:
    the tools a plugin offers to saved-task scripts (taskscripts "plugin" step)."""
    spec = (manifest.get("script_tools") or {}).get(tool) if isinstance(manifest.get("script_tools"), dict) else None
    return spec if isinstance(spec, dict) else ({} if spec is True else None)


def host_request(pid, method, params):
    """A plugin asks the app. aurora/call_tool: a tool of a running plugin named in the caller's "uses" (a plugin
    reads another plugin's server this way), with the same switched-off checks as the assistant's calls.
    aurora/save_settings: some of the plugin's own settings (from its manifest), kept like the card's.
    aurora/secret_get, aurora/secret_put: the plugin's own secrets in the vault ("<plugin id>_<name>")."""
    if method == "aurora/call_tool":
        target, name = str(params.get("plugin") or ""), str(params.get("name") or "")
        manifest = PLUGINS.found.get(target, ({},))[0]
        # a plugin in "uses", or the tool another plugin offers as an agent ("provides_agent": a coding-chat
        # plugin takes project work from the agents plugin), or one it offers to saved-task scripts ("script_tools",
        # run by the agents plugin)
        offered = ((manifest.get("provides_agent") or {}).get("tool"))
        script = script_tool(manifest, name) if pid == "agents" else None
        if target not in (PLUGINS.found.get(pid, ({},))[0].get("uses") or []) and not (offered and name == offered) \
                and script is None:
            if pid == "agents":
                raise PermissionError(f"{name} is not a script tool of plugin '{target}'")
            raise PermissionError(f"'{target}' is not in the \"uses\" of plugin '{pid}'")
        # A secret value (a script's _name) only for the fields the tool declares secret
        secret = [str(a) for a in params.get("secret_args") or []]
        bad = sorted(set(secret) - set((script or {}).get("secret") or []))
        if bad:
            raise PermissionError(f"{target}_{name} takes no secret value in {', '.join(bad)}")
        p = PLUGINS.procs.get(target)
        if p is None or p.state != "running":
            raise RuntimeError(f"plugin {target} is not running")
        if [c for c in PLUGINS.blocked(p.manifest, name) if not (script is not None and c == SCRIPT_ONLY)]:
            raise PermissionError(f"{target}_{name} is switched off")
        timeout = min(max(float(params.get("timeout") or 20), 1), 300 if script is not None else 120)
        return p.request("tools/call", {"name": name, "arguments": params.get("arguments") or {}}, timeout)
    if method == "aurora/script_tools":
        # what the installed plugins offer to saved-task scripts, for the agents plugin's script format
        out = {}
        for p in PLUGINS.running():
            for t in p.tools:
                spec = script_tool(p.manifest, t.get("name"))
                if spec is not None and not [c for c in PLUGINS.blocked(p.manifest, t["name"]) if c != SCRIPT_ONLY]:
                    out.setdefault(p.id, {})[t["name"]] = {"description": t.get("description") or "",
                                                           "inputSchema": t.get("inputSchema") or {},
                                                           "secret": list(spec.get("secret") or [])}
        return out
    if method in ("aurora/secret_get", "aurora/secret_put"):
        # The plugin's own secrets in Aurora's vault (a session it signed in itself): only names "<plugin id>_...".
        name = mcp_secret_name(pid, params.get("name"))
        if method == "aurora/secret_get":
            try:
                return {"value": get_secret(name, pid)}
            except MissingKey:
                return {"value": None}
            except NeedsHub:
                raise RuntimeError("not connected to Aurora: its vault cannot be read yet") from None
        put_secret(name, str(params.get("value") or ""))
        own = CFG["plugins"].setdefault(pid, {}).setdefault("secrets", [])
        if name not in own:                 # removing the plugin takes it out of the vault too
            own.append(name)
            save_config()
        return {"ok": True}
    if method in ("aurora/show", "aurora/hide"):
        # a panel on Aurora's home screen (docs/SCREEN.md), sent over this PC's channel in the plugin's name
        if ADP is None or not ADP.dev.connected:
            raise RuntimeError("not connected to Aurora")
        name = str((PLUGINS.found.get(pid, ({},))[0]).get("name") or pid)
        body = params if method == "aurora/show" else {"id": str(params.get("id") or "")}
        return ADP.dev.request("show" if method == "aurora/show" else "hide",
                               {"plugin": pid, "plugin_name": name, "panel": body}, 15)
    if method == "aurora/save_settings":
        # The plugin keeps a choice the user made by voice ("always use Codex"): the same settings its card edits.
        values = params.get("settings") if isinstance(params.get("settings"), dict) else {}
        props = ((PLUGINS.found.get(pid, ({},))[0].get("settings") or {}).get("properties") or {})
        unknown = [k for k in values if k not in props]
        if unknown:
            raise ValueError(f"not a setting of plugin '{pid}': {', '.join(unknown)}")
        CFG["plugins"].setdefault(pid, {}).setdefault("settings", {}).update(values)
        save_config()
        return {"ok": True}
    raise LookupError(f"no method {method}")


def context_text():
    """aurora://context: what the assistant always knows about this PC and its plugins."""
    text = PLUGINS.context()
    off = [c["title"] for c in capabilities_state() if not c["on"]]
    if off:
        # Without this the assistant went around a switched-off screen with an agent task (2026-11-14).
        text = (f"Switched off on PC '{CFG['name']}' by the user: {', '.join(off)}. When a request needs one "
                "of these, say it is switched off in Aurora PC; do not work around it with another tool or "
                "an agent task.\n" + text).strip()
    return text


VOICE = None


# HTTP -------------------------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _local(self, api=False):
        """This PC only, and for /api/* the page's own key: a web site open in the browser can send requests
        to 127.0.0.1 but cannot read the page to learn the key (CSRF), and a DNS name pointed at 127.0.0.1
        fails the Host check (DNS rebinding)."""
        import secrets as _s
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if self.client_address[0] not in ("127.0.0.1", "::1") or host not in ("127.0.0.1", "localhost", "::1"):
            self._json({"error": "the settings page is only for this PC"}, 403)
            return False
        if api and not _s.compare_digest(self.headers.get("X-Aurora-Key") or "", PAGE_KEY):
            self._json({"error": "reload the page"}, 403)
            return False
        return True

    def _broker(self):
        """/local/v1/<op>: this PC's other processes asking the hub through the channel (broker.py)."""
        import broker
        if self.client_address[0] not in ("127.0.0.1", "::1") or ADP is None or \
                not ADP.local_ok(self.headers.get("Authorization")):
            return self._json({"error": "unauthorized"}, 401)
        op = self.path[len("/local/v1/"):]
        if op.startswith("mcp/"):
            return self._broker_mcp(op[4:])
        try:
            return self._json(ADP.local(op, self._body()))
        except (ValueError, broker.BrokerError) as e:
            return self._json({"error": str(e)[:300]}, 400)

    def _broker_mcp(self, server):
        """A desktop task's MCP client (Claude Code) talking to the hub's memory through the channel."""
        import broker
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8", "replace") if n else ""
        try:
            r = ADP.local("mcp", {"server": server, "body": body, "method": self.command,
                                  "session": self.headers.get("Mcp-Session-Id") or "",
                                  "protocol": self.headers.get("MCP-Protocol-Version") or ""})
        except broker.BrokerError as e:
            return self._json({"error": str(e)[:300]}, 502)
        data = (r.get("body") or "").encode("utf-8")
        self.send_response(int(r.get("status") or 200))
        self.send_header("Content-Type", r.get("content_type") or "application/json")
        if r.get("session"):
            self.send_header("Mcp-Session-Id", r["session"])
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_DELETE(self):
        if self.path.startswith("/local/v1/mcp/"):
            return self._broker()
        return self._json({"error": "not found"}, 404)

    def _install(self, fn):
        try:
            pid = fn()
        except FileExistsError as e:
            return self._json({"error": f"A plugin with the id '{e}' already exists", "exists": str(e)}, 409)
        except (ValueError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
            return self._json({"error": str(e)[:300]}, 400)
        return self._json({"ok": True, "id": pid, "plugin": next(x for x in PLUGINS.status() if x["id"] == pid)})

    def _body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            if self._local():
                page = (WEB / "index.html").read_text(encoding="utf-8").replace("__AURORA_PAGE_KEY__", PAGE_KEY)
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            return
        if self.path.startswith("/oauth/callback"):
            if self._local():
                ok, text = oauth_callback(self.path.partition("?")[2])
                page = (f'<!doctype html><meta charset="utf-8"><title>Aurora</title><body style="font:16px system-ui;'
                        f'background:#0b1020;color:#e5e7eb;display:grid;place-items:center;height:90vh">'
                        f'<div style="max-width:520px;text-align:center"><h2>{"✓" if ok else "✗"} Aurora PC</h2>'
                        f'<p>{html.escape(text)}</p></div>')
                self._send(200 if ok else 400, page.encode("utf-8"), "text/html; charset=utf-8")
            return
        if self.path.startswith("/voices/previews/"):
            path = TTS.preview_file(self.path.split("?")[0].rsplit("/", 1)[1]) if TTS is not None else None
            if path is None:
                return self._json({"error": "not found"}, 404)
            return self._send(200, path.read_bytes(), "audio/ogg")
        if self.path.startswith("/assets/") or self.path in ("/logo.png", "/aurora.ico"):
            # the page's built files (no key in them); only names inside WEB
            path = (WEB / self.path.split("?")[0].lstrip("/")).resolve()
            if WEB.resolve() not in path.parents or not path.is_file():
                return self._json({"error": "not found"}, 404)
            return self._send(200, path.read_bytes(), WEB_TYPES.get(path.suffix, "application/octet-stream"))
        if not self.path.startswith("/api/"):
            return self._json({"error": "not found"}, 404)
        if not self._local(api=True):
            return
        if self.path.startswith("/api/wol"):
            self._json(wol_state(fresh="fresh=1" in self.path))
        elif self.path == "/api/elevated":
            self._json(elevated_state())
        elif self.path == "/api/browser":
            import browserlink
            self._json({**browserlink.LINK.status(), "list": browserlink.browsers()})
        elif self.path == "/api/mcp/found":
            self._json({"servers": mcp_found()})
        elif self.path == "/api/setup":
            import setup
            paired = bool(ADP is not None and ADP.dev.identity)
            done = CFG.get("setup_done")
            self._json({
                # A fresh install opens the wizard by itself; a PC that was already paired does not (Connection opens it).
                "open": done is False or (done is None and not paired),
                "audio": setup.audio_devices(), "mic": (CFG.get("voice_cfg") or {}).get("mic") or "",
                "level": round(getattr(VOICE, "level_db", -120.0), 1) if VOICE is not None else None,
                "voice": VOICE is not None})
        elif self.path == "/api/state":
            self._json({"config": {k: v for k, v in CFG.items() if k not in ("plugins", "capabilities")},
                        "version": VERSION, "now": time.time(), "adp": ADP.status() if ADP else {"state": "unpaired"},
                        "plugins": PLUGINS.status(), "capabilities": capabilities_state(),
                        "user_plugins": str(USER_PLUGINS), "stt": stt_state(), "tts": tts_state(),
                        "ui": lang.ui(CFG.get("ui_language") or "")})
        else:
            self._json({"error": "not found"}, 404)

    def _browser(self):
        """/local/browser: this PC's other processes (the task tools) using the browser through the extension."""
        import browserlink
        if self.client_address[0] not in ("127.0.0.1", "::1") or ADP is None or                 not ADP.local_ok(self.headers.get("Authorization")):
            return self._json({"error": "unauthorized"}, 401)
        b = self._body()
        try:
            return self._json({"ok": True, "data": browserlink.LINK.call(str(b.get("op") or ""), b.get("args") or {},
                                                                     float(b.get("timeout") or 40))})
        except browserlink.BrowserError as e:
            return self._json({"ok": False, "error": str(e)})
        except Exception as e:      # noqa: BLE001 - the browser's own error
            return self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        if self.path.startswith("/local/v1/"):
            return self._broker()
        if self.path == "/local/browser":
            return self._browser()
        if not self.path.startswith("/api/"):
            return self._json({"error": "not found"}, 404)
        if not self._local(api=True):
            return
        if self.path.startswith("/api/install/zip"):
            data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            return self._install(lambda: install_zip(data, "replace=1" in self.path))
        b = self._body()
        if self.path == "/api/adp/pair":
            hub = str(b.get("hub") or "").strip()
            if not re.match(r"^[\w.\-\[\]:]{1,100}$", hub):
                return self._json({"error": "Invalid hub address"}, 400)
            CFG["adp_hub"] = hub
            save_config()
            ADP.dev.pair(hub)
            return self._json({"ok": True})
        if self.path == "/api/adp/cancel":
            ADP.dev._pair_addr = None
            ADP.dev._kick()
            return self._json({"ok": True})
        if self.path == "/api/adp/repair":
            # the hub was set up again (state hub_changed): pair again with the same address
            try:
                ADP.dev.repair()
            except Exception as e:      # noqa: BLE001
                return self._json({"error": str(e)[:200]}, 400)
            return self._json({"ok": True})
        if self.path == "/api/adp/unpair":
            try:
                ADP.dev.unpair()
            except Exception as e:      # noqa: BLE001
                return self._json({"error": str(e)[:200]}, 400)
            return self._json({"ok": True})
        if self.path == "/api/capability":
            return self._json(set_capability(b))
        if self.path == "/api/wol/fix":
            # Windows shows its permission prompt; the settings are applied in one elevated run.
            try:
                out = wol.fix(local_ip())
            except OSError as e:
                return self._json({"error": str(e)})
            kick()
            return self._json({**out, "on": can("wake"), "checking": False})
        if self.path == "/api/elevated":
            return self._json(elevated_set(str(b.get("key") or ""), bool(b.get("on")), str(b.get("secret") or "")))
        if self.path == "/api/browser/install":
            import browserlink
            try:
                return self._json(browserlink.install(str(b.get("id") or "")))
            except (ValueError, OSError) as e:
                return self._json({"error": str(e)[:300]}, 400)
        if self.path == "/api/install/git":
            return self._install(lambda: install_git(str(b.get("url") or "").strip(), bool(b.get("replace"))))
        if self.path == "/api/mcp/parse":
            import mcpimport
            try:
                entries = mcpimport.parse(str(b.get("text") or ""))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            have = [m for m, _, _ in PLUGINS.found.values()]
            return self._json({"entries": [{**mcpimport.public(e), "added": any(mcpimport.same(e, m) for m in have)}
                                           for e in entries]})
        if self.path == "/api/mcp/key":
            pid = str(b.get("id") or "")
            if pid not in PLUGINS.found:
                return self._json({"error": "no such plugin"}, 404)
            try:
                plugin_set_key(pid, str(b.get("key") or ""), b.get("value"))
            except (ValueError, RuntimeError) as e:
                return self._json({"error": str(e)}, 400)
            return self._json({"ok": True, "keys": plugin_keys(pid),
                               "plugin": next(x for x in PLUGINS.status() if x["id"] == pid)})
        if self.path == "/api/mcp/login":
            pid = str(b.get("id") or "")
            if pid not in PLUGINS.found:
                return self._json({"error": "no such plugin"}, 404)
            try:
                return self._json({"ok": True, "url": plugin_login(pid)})
            except Exception as e:
                return self._json({"error": str(e)}, 400)
        if self.path == "/api/mcp/keys":
            pid = str(b.get("id") or "")
            if pid not in PLUGINS.found:
                return self._json({"error": "no such plugin"}, 404)
            return self._json({"keys": plugin_keys(pid)})
        if self.path == "/api/mcp/add":
            try:
                return self._json(mcp_add(b))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        if self.path == "/api/install/mcp":
            return self._install(lambda: install_mcp(b))
        if self.path == "/api/install/new":
            return self._install(lambda: install_new(b))
        if self.path == "/api/remove":
            try:
                remove_plugin(str(b.get("id") or ""))
                return self._json({"ok": True})
            except (KeyError, ValueError, OSError) as e:
                return self._json({"error": str(e)}, 400)
        if self.path == "/api/open":
            pid = str(b.get("id") or "")
            folder = PLUGINS.found[pid][1] if pid in PLUGINS.found else USER_PLUGINS
            system.open_folder(folder)
            return self._json({"ok": True})
        if self.path == "/api/setup/find":
            import setup
            return self._json({"hubs": setup.find_hubs()})
        if self.path == "/api/setup/mic":
            name = str(b.get("mic") or "")[:120]
            CFG.setdefault("voice_cfg", {})["mic"] = name
            save_config()
            if VOICE is not None:
                VOICE.cfg["mic"] = name                 # the voice loop opens it at once
            log.info("microphone: %s", name or "Windows default")
            return self._json({"ok": True})
        if self.path == "/api/setup/test_sound":
            import setup
            threading.Thread(target=setup.test_sound, daemon=True).start()
            return self._json({"ok": True})
        if self.path == "/api/setup/done":
            CFG["setup_done"] = bool(b.get("done", True))
            save_config()
            log.info("setup wizard %s", "finished" if CFG["setup_done"] else "opened again")
            return self._json({"ok": True})
        if self.path == "/api/config":
            for k in ("name", "place"):
                if isinstance(b.get(k), str):
                    CFG[k] = b[k].strip()[:64]
            if "primary" in b:
                CFG["primary"] = bool(b["primary"])
            if isinstance(b.get("ui_language"), str):
                # the page's own language only ("" = Aurora's); Aurora's language is set in Aurora's settings
                CFG["ui_language"] = b["ui_language"] if b["ui_language"] in lang.aurora_lang.available() else ""
            save_config()
            if ADP is not None:
                ADP.dev.name, ADP.dev.place = CFG["name"], CFG.get("place") or ""
                ADP.dev.refresh()
                ADP.kick()
            log.info("settings saved from the settings page")
            return self._json({"ok": True})
        if self.path == "/api/stt":
            if STT is None or ADP is None:
                return self._json({"error": "speech recognition is not installed"}, 404)
            changed = {f"stt_{k}": b[k] for k in ("offer", "device", "model") if k in b}
            ADP.apply(changed)
            ADP.settings_changed()                  # Aurora's card shows it too
            return self._json({"ok": True, "stt": stt_state()})
        if self.path == "/api/tts":
            if TTS is None:
                return self._json({"error": "the voice is not available"}, 404)
            try:
                tts_apply(b)
            except (ValueError, OSError) as e:
                return self._json({"error": str(e)[:300]}, 400)
            return self._json({"ok": True, "tts": tts_state()})
        if self.path == "/api/tts/try":
            if TTS is None or not TTS.ready():
                return self._json({"error": "the voice engine is not ready"}, 400)
            try:
                wav = tts_sample(str(b.get("voice") or ""), str(b.get("language") or lang.L().code),
                                 str(b.get("text") or ""))
            except RuntimeError as e:
                return self._json({"error": str(e)[:300]}, 400)
            import base64
            return self._json({"ok": True, "audio": base64.b64encode(wav).decode(), "ms": TTS.state.get("last_ms")})
        if self.path == "/api/plugin":
            pid = str(b.get("id") or "")
            if pid not in PLUGINS.found:
                return self._json({"error": "no such plugin"}, 404)
            entry = CFG["plugins"].setdefault(pid, {})
            if "enabled" in b:
                entry["enabled"] = bool(b["enabled"])
            if isinstance(b.get("settings"), dict):
                entry["settings"] = b["settings"]
            save_config()
            log.info("plugin %s: %s", pid, "on" if PLUGINS.enabled(pid) else "off")
            PLUGINS.start(pid)
            PLUGINS.restart_dependents(pid)
            tools_changed()
            return self._json({"ok": True, "plugin": next(x for x in PLUGINS.status() if x["id"] == pid)})
        if self.path == "/api/rescan":
            before = set(PLUGINS.found)
            PLUGINS.discover()
            for pid in set(PLUGINS.found) - before:
                PLUGINS.start(pid)
            return self._json({"ok": True, "new": sorted(set(PLUGINS.found) - before)})
        return self._json({"error": "not found"}, 404)


class Server(ThreadingHTTPServer):
    # One app per PC: on Windows SO_REUSEADDR let a second copy bind the same port, so two of them
    # listened to the microphone and ran every plugin twice (2026-11-14).
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _forget_old_key():
    """The old shared hub key goes once ADP is connected: no process here may hold a key the hub accepts."""
    while not ADP.dev.connected:
        time.sleep(5)
    if TOKEN_FILE.exists():
        TOKEN_FILE.unlink()
        log.info("the old hub key is deleted (ADP is connected)")


def main():
    global VOICE
    if not CONFIG_FILE.exists():
        save_config()
    try:
        # Loopback only: the hub is reached over ADP, which this PC dials (docs/adp-v1-level2.md §1).
        server = Server(("127.0.0.1", CFG["port"]), Handler)
    except OSError as e:
        log.error("port %d is taken (%s): Aurora PC is already running", CFG["port"], e)
        sys.exit(3)                          # run.py: another copy runs, do not start this one again
    # run.py keeps stderr in agent.err.log: a crash in a native library leaves its stack there.
    if sys.stderr is not None:
        import faulthandler
        faulthandler.enable(sys.stderr)
    threading.excepthook = lambda a: log.error("thread %s died: %s", a.thread.name if a.thread else "?",
                                               a.exc_value, exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    USER_PLUGINS.mkdir(exist_ok=True)
    start_menu_shortcut()
    global ADP
    import adplink
    tidy_catalog()
    PLUGINS.start_all()
    ADP = adplink.Link(sys.modules[__name__])
    start_stt()
    start_tts()
    if CFG.get("voice", True):
        from voice import Voice
        VOICE = Voice(ADP.voice_call, idle_seconds, toast, sat=device_id(), can=voice_can,
                      stt=local_stt if STT is not None else None)
        for k, v in (CFG.get("voice_cfg") or {}).items():
            VOICE.cfg[k] = v
        threading.Thread(target=VOICE.run, name="voice", daemon=True).start()
    ADP.start()
    # AuroraSetup with the hub on this computer: ask that hub to pair once (the setup approves it, no code to compare)
    pair_now = CFG.pop("adp_pair_now", None)
    if pair_now:
        save_config()
        if not ADP.dev.identity:
            CFG["adp_hub"] = str(pair_now)
            save_config()
            ADP.dev.pair(str(pair_now))
            log.info("pairing with the hub on this computer (%s)", pair_now)
    threading.Thread(target=elevated_watch, name="elevated-watch", daemon=True).start()
    import browserlink
    use = (CFG["plugins"].get("browser", {}).get("settings") or {})
    if use.get("use") == "firefox" and browserlink.exe("firefox") is None and browserlink.exe("zen") is not None:
        use["use"] = "zen"                          # Zen was shown as Firefox for an hour (2026-11-22)
        save_config()
    browserlink.LINK.prefer = lambda: (CFG["plugins"].get("browser", {}).get("settings") or {}).get("use") or ""
    try:
        browserlink.refresh()                         # a Chromium folder from an older app: the new extension
    except OSError as e:
        log.error("browser extension folder: %s", e)
    browserlink.LINK.start()                          # the browser extension: tabs used in the background
    threading.Thread(target=_forget_old_key, name="old-key", daemon=True).start()
    log.info("aurora pc (%s) on 127.0.0.1:%d, ADP %s, plugins: %s", CFG["name"], CFG["port"],
             ADP.dev.status()["state"], ", ".join(p.id for p in PLUGINS.running()) or "none")
    import tray
    if CFG.get("tray", True) and tray.available():
        global TRAY
        TRAY = tray.Tray(sys.modules[__name__])
        threading.Thread(target=server.serve_forever, name="http", daemon=True).start()
        # The main thread: the icon's message loop, until Quit (which ends the process itself). A loop that ends
        # otherwise (Explorer restarted) ended main() and the app with it, silently (2026-11-19): the app stays,
        # and the icon is made again.
        for attempt in range(1000):
            TRAY.run()
            log.warning("the tray icon's loop ended (Explorer restarted?); the icon is made again")
            time.sleep(min(30, 2 + attempt * 2))      # run() makes the icon anew; the pause and state stay
    else:
        server.serve_forever()


if __name__ == "__main__":
    main()
