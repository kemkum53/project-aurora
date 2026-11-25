"""MCP servers are Aurora's hands: every ability (web search, camera, home, PC) is a server the hub
connects to, and skills (skills.py) tell the model how to use them.

Servers are listed in the same format Claude Code uses ({"mcpServers": {...}}): mcp.json next to
this file ships the built-in ones, /state/mcp.json adds or overrides servers for this home
("disabled": true turns one off). Per server, "expose" decides when its tools reach the model:
  "always"  every request (small, often used servers)
  "skill"   only after a skill that names this server is loaded (default), so a request that does
            not need it pays nothing for its tool definitions
  "slow"    true, or a list of tool names: Aurora says "On it." while these run
  "context" true: the server's aurora://context resource goes into every prompt (always on for
            builtin servers that have one): what Aurora should always know from it
Transports: stdio ("command" + "args"), streamable HTTP ("url" + "headers"), and "builtin": a
server living in the hub process (camera, home), registered at start-up with register(). Builtin
servers are listed fresh on every request, so live state in their descriptions stays current;
web.py serves them over HTTP too (/api/hub/mcp/<name>), so PC agents can use them.

The model sees a tool as "<server>__<tool>". Results come back as text plus images; the caller
masks secrets in the text (vault.redact) before the model sees it.
"""

import itertools
import json
import logging
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import paths

log = logging.getLogger("mcp")

PROTOCOL = "2025-06-18"
HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "mcp.json"
LOCAL_CONFIG = pathlib.Path(os.environ.get("MCP_CONFIG") or paths.STATE / "mcp.json")
# Hub plugins follow the same standard as Aurora PC's (docs/PLUGINS.md): a folder with plugin.json and an
# MCP server. Shipped ones in plugins/, the user's own in /state/plugins; switched on or off and set up in
# the hub's settings (state below).
PLUGIN_DIRS = [HERE / "plugins", pathlib.Path(os.environ.get("AURORA_PLUGINS") or paths.STATE / "plugins")]
# The plugin kit (aurora_plugin): copied next to the hub in the image, in packages/plugin in the repository.
SDK_PATH = os.pathsep.join(str(d) for d in (HERE, HERE.parent.parent / "packages" / "plugin") if d.is_dir())
PLUGIN_STATE = pathlib.Path(os.environ.get("AURORA_PLUGIN_STATE") or paths.STATE / "plugins.json")
PLUGIN_ID = re.compile(r"^[a-z][a-z0-9]*$")
SEP = "__"
INIT = {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "aurora-hub", "version": "1"}}


class MCPError(Exception):
    pass


class HttpServer:
    """Streamable HTTP: initialize once, keep the session id, reconnect when the server lost it."""

    def __init__(self, url, headers=None):
        self.url = url
        self.headers = dict(headers or {})
        self.session = None
        self.lock = threading.Lock()
        self.ids = itertools.count(1)

    def _post(self, payload, timeout=30):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": PROTOCOL, **self.headers}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            sid = r.headers.get("Mcp-Session-Id")
            if sid:
                self.session = sid
            body = r.read().decode("utf-8", "replace")
            ctype = r.headers.get("Content-Type", "")
        if not body.strip():
            return None
        if "text/event-stream" in ctype:
            msgs = [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:") and line[5:].strip()]
            msgs = [m for m in msgs if m.get("id") == payload.get("id")] or msgs
            return msgs[-1] if msgs else None
        return json.loads(body)

    def _connect(self):
        self.session = None
        r = self._post({"jsonrpc": "2.0", "id": next(self.ids), "method": "initialize", "params": INIT})
        if not r or "error" in r:
            raise MCPError(f"initialize failed: {r}")
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def request(self, method, params=None, timeout=30):
        with self.lock:
            for attempt in (1, 2):
                try:
                    if self.session is None:
                        self._connect()
                    r = self._post({"jsonrpc": "2.0", "id": next(self.ids), "method": method,
                                    "params": params or {}}, timeout)
                    if r and "error" in r:
                        raise MCPError(str(r["error"])[:300])
                    return (r or {}).get("result")
                except urllib.error.HTTPError as e:
                    # 404/400: the server lost the session (restart); open a new one once.
                    self.session = None
                    if attempt == 2:
                        raise MCPError(f"HTTP {e.code}")
                except OSError as e:
                    self.session = None
                    raise MCPError(str(e))

    def close(self):
        self.session = None


class StdioServer:
    """A child process speaking JSON-RPC, one message per line. Started on first use and again
    after it dies."""

    def __init__(self, command, args=(), env=None, cwd=None, on_request=None):
        self.cmd = [command, *args]
        self.env = {**os.environ, **(env or {})}
        self.cwd = cwd or str(HERE)
        self.proc = None
        self.lock = threading.Lock()        # one request at a time per server
        self.wlock = threading.Lock()       # lines from several threads (answers to the plugin's own requests)
        self.ids = itertools.count(1)
        self.waiting = {}                   # id -> [event, message]
        self.on_request = on_request        # (method, params) -> result: a plugin asking the hub (host_request)

    def _start(self):
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, cwd=self.cwd, env=self.env, bufsize=0)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self._errors, args=(self.proc,), daemon=True).start()
        self._send({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": INIT}, 20)
        self._write({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _read(self, proc):
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict) and "method" in msg and "id" in msg:
                # the plugin asks the hub (aurora_plugin's p.host()): answered in a thread, so its tool call that
                # waits for the answer does not stop this reader
                threading.Thread(target=self._answer, args=(msg,), daemon=True).start()
                continue
            slot = self.waiting.get(msg.get("id")) if isinstance(msg, dict) else None
            if slot:
                slot[1] = msg
                slot[0].set()
        for slot in list(self.waiting.values()):
            slot[0].set()                   # died: wake whoever waits

    def _answer(self, msg):
        try:
            if self.on_request is None:
                raise LookupError(f"no method {msg['method']}")
            reply = {"jsonrpc": "2.0", "id": msg["id"],
                     "result": self.on_request(msg["method"], msg.get("params") or {})}
        except Exception as e:      # noqa: BLE001  (every failure goes back to the plugin as its error)
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32000, "message": str(e)[:300]}}
        try:
            self._write(reply)
        except (OSError, AttributeError, ValueError):
            pass                    # it stopped meanwhile

    def _errors(self, proc):
        for line in proc.stderr:
            log.info("%s: %s", self.cmd[-1], line.decode("utf-8", "replace").rstrip()[:300])

    def _write(self, msg):
        with self.wlock:
            self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
            self.proc.stdin.flush()

    def _send(self, msg, timeout):
        slot = [threading.Event(), None]
        self.waiting[msg["id"]] = slot
        try:
            self._write(msg)
            if not slot[0].wait(timeout):
                raise MCPError(f"no answer in {timeout} s")
        finally:
            self.waiting.pop(msg["id"], None)
        if slot[1] is None:
            raise MCPError("server exited")
        if "error" in slot[1]:
            raise MCPError(str(slot[1]["error"])[:300])
        return slot[1].get("result")

    def request(self, method, params=None, timeout=30):
        with self.lock:
            for attempt in (1, 2):
                if self.proc is None or self.proc.poll() is not None:
                    try:
                        self._start()
                    except (OSError, MCPError) as e:
                        self.close()
                        self.proc = None
                        raise MCPError(f"cannot start {self.cmd}: {e}")
                try:
                    return self._send({"jsonrpc": "2.0", "id": next(self.ids), "method": method,
                                       "params": params or {}}, timeout)
                except (OSError, MCPError) as e:
                    # Still running: a real error or a slow tool, not worth a restart.
                    if attempt == 2 or self.proc.poll() is None:
                        raise MCPError(str(e))
                    log.warning("%s exited, restarting: %s", self.cmd[-1], e)

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


BUILTIN = {}             # name -> mcp_servers.mcpserve.Server living in this process
SECRET_NAME = re.compile(r"^[\w.-]{1,30}$")


def host_request(pid, method, params):
    """A hub plugin asks the hub (aurora_plugin's p.host()), as Aurora PC's plugins ask the app (pc/agent.py):
    aurora/secret_get, aurora/secret_put: the plugin's own secrets in the vault ("<plugin id>_<name>");
    aurora/save_settings: some of its own settings (names from its manifest), kept like its card's;
    aurora/call_tool: a tool of a running plugin named in its "uses"."""
    manifest = (discover_plugins().get(pid) or ({},))[0]
    if method in ("aurora/secret_get", "aurora/secret_put"):
        name = str(params.get("name") or "")
        if not SECRET_NAME.match(name):
            raise ValueError("a secret name: letters, digits, '.', '_' or '-'")
        import vault
        full = f"{pid}_{name}"
        if method == "aurora/secret_get":
            return {"value": vault.vault().get(full)}
        # never typed by a PC desktop task: it is the plugin's own key, not the user's
        vault.vault().set(full, str(params.get("value") or ""), "plugin", pc="never", by=f"plugin:{pid}")
        return {"ok": True}
    if method == "aurora/save_settings":
        values = params.get("settings") if isinstance(params.get("settings"), dict) else {}
        props = (manifest.get("settings") or {}).get("properties") or {}
        unknown = [k for k in values if k not in props]
        if unknown:
            raise ValueError(f"not a setting of plugin '{pid}': {', '.join(unknown)}")
        state = plugin_state()
        state.setdefault(pid, {}).setdefault("settings", {}).update(values)
        save_plugin_state(state)
        return {"ok": True}
    if method in ("aurora/show", "aurora/hide"):
        # a panel on the home screen (docs/SCREEN.md), named after the plugin
        import panels
        if panels.BOARD is None:
            raise RuntimeError("the screen is not running")
        if method == "aurora/hide":
            return {"ok": panels.BOARD.hide_from(f"plugin:{pid}", str(params.get("id") or ""))}
        return panels.BOARD.show(params, f"plugin:{pid}", str(manifest.get("name") or pid))
    if method == "aurora/call_tool":
        target, name = str(params.get("plugin") or ""), str(params.get("name") or "")
        if target not in (manifest.get("uses") or []):
            raise PermissionError(f"'{target}' is not in the \"uses\" of plugin '{pid}'")
        timeout = min(max(float(params.get("timeout") or 20), 1), 120)
        h = host()
        if target not in h.servers:
            raise RuntimeError(f"plugin {target} is not running")
        arguments = {k: v for k, v in (params.get("arguments") or {}).items() if k != "confirmed"}
        return h.servers[target].request("tools/call", {"name": name, "arguments": arguments}, timeout)
    raise LookupError(f"no method {method}")


def forget_plugin_secrets(pid):
    """A removed plugin's own secrets leave the vault."""
    import vault
    v = vault.vault()
    names = [r["name"] for r in v.names() if str(r["name"]).startswith(f"{pid}_")]
    return v.delete_by(names, "plugin", f"plugin:{pid}")


def register(name, server):
    BUILTIN[name] = server


class LocalServer:
    def __init__(self, name):
        self.name = name

    def request(self, method, params=None, timeout=30):
        srv = BUILTIN.get(self.name)
        if srv is None:
            raise MCPError(f"{self.name} is not running in this hub")
        try:
            return srv.handle({"method": method, "params": params or {}})
        except LookupError as e:
            raise MCPError(f"no method {e}")

    def close(self):
        pass


def plugin_state():
    try:
        return json.loads(PLUGIN_STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log.error("%s unreadable: %s", PLUGIN_STATE, e)
        return {}


def save_plugin_state(state):
    PLUGIN_STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PLUGIN_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)                 # plugin settings may hold passwords (mail app passwords)
    tmp.replace(PLUGIN_STATE)


def _props(manifest):
    return (manifest.get("settings") or {}).get("properties") or {}


def _row_secrets(spec):
    """Password fields of a list of objects (mail accounts), or None for other settings."""
    items = spec.get("items") or {}
    if spec.get("type") != "array" or items.get("type") != "object":
        return None
    return [k for k, v in (items.get("properties") or {}).items() if v.get("format") == "password"]


def mask_settings(manifest, settings):
    """(settings for the page, ["key" or "key.i.field" of the passwords saved]). Settings marked
    "format": "password", also inside a list of objects, stay on the hub: the page gets them empty."""
    props, out, saved = _props(manifest), {}, []
    for k, v in settings.items():
        spec, rows = props.get(k) or {}, None
        if spec.get("format") == "password":
            out[k] = ""
            if v:
                saved.append(k)
            continue
        secret = _row_secrets(spec)
        if secret and isinstance(v, list):
            rows = []
            for i, row in enumerate(v):
                row = dict(row) if isinstance(row, dict) else {}
                for f in secret:
                    if row.get(f):
                        saved.append(f"{k}.{i}.{f}")
                    row[f] = ""
                rows.append(row)
        out[k] = rows if rows is not None else v
    return out, saved


def merge_settings(manifest, new, old):
    """New settings from the page over the saved ones: an empty password keeps the saved one (the page never
    has it). In a list of objects a row keeps its password by its first other field (the address)."""
    props, out = _props(manifest), {}
    for k, v in new.items():
        spec = props.get(k) or {}
        if spec.get("format") == "password":
            out[k] = v or old.get(k, "")
            continue
        secret = _row_secrets(spec)
        if secret and isinstance(v, list):
            ident = next((f for f in (spec["items"].get("properties") or {}) if f not in secret), None)
            before = {str(r.get(ident) or "").strip().lower(): r for r in old.get(k) or [] if isinstance(r, dict)}
            rows = []
            for row in v:
                if not isinstance(row, dict) or not str(row.get(ident) or "").strip():
                    continue                      # an empty row the user added and left
                prev = before.get(str(row.get(ident) or "").strip().lower(), {})
                rows.append({**row, **{f: row.get(f) or prev.get(f, "") for f in secret}})
            out[k] = rows
            continue
        out[k] = v
    return out


def plugin_defaults(manifest):
    return {k: v["default"] for k, v in ((manifest.get("settings") or {}).get("properties") or {}).items()
            if "default" in v}


def runs_on(manifest):
    """Where a plugin runs: "hub", "pc" or both (plugin.json "runs_on"; left out: both)."""
    where = manifest.get("runs_on") or ["hub", "pc"]
    return [where] if isinstance(where, str) else list(where)


def discover_plugins():
    """id -> (manifest, folder, builtin) for every plugin folder."""
    found = {}
    for root in PLUGIN_DIRS:
        for mf in sorted(root.glob("*/plugin.json")) if root.is_dir() else []:
            try:
                m = json.loads(mf.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                log.error("%s unreadable: %s", mf, e)
                continue
            if not PLUGIN_ID.match(str(m.get("id") or "")):
                continue
            if "hub" not in runs_on(m):
                log.info("plugin %s runs on %s, not on the hub", m["id"], ", ".join(runs_on(m)))
                continue
            found[m["id"]] = (m, mf.parent, root == PLUGIN_DIRS[0])
    return found


def off_services():
    return {s for s in os.environ.get("AURORA_OFF_SERVICES", "").split(",") if s}


def _service_env():
    """What a service's own part (web search) takes from the hub's settings: the service's address and Aurora's
    language, so changing them under Settings changes it too."""
    try:
        import config
        return {"SEARXNG": str(config.get("searxng") or ""), "LANGUAGE": str(config.get("language") or "en"),
                # SearXNG needs Docker: an install without it searches DuckDuckGo
                "SEARCH_ENGINE": "searxng" if paths.DOCKER else "duckduckgo"}
    except Exception:   # noqa: BLE001  (outside the hub: the environment as it is)
        return {}


def plugin_servers():
    """The hub plugins switched on, as server entries (a plugin is on unless switched off; the user's own
    start off)."""
    state = plugin_state()
    out = {}
    for pid, (m, folder, builtin) in discover_plugins().items():
        entry = state.get(pid, {})
        core = builtin and m.get("core")         # part of a service (web search): on and off only with it
        if core:
            entry = {}
        if not core and not entry.get("enabled", builtin and m.get("default_enabled", True)):
            continue
        if m.get("service") in off_services():
            continue
        srv = m.get("server") or {}
        settings = {**plugin_defaults(m), **(entry.get("settings") or {})}
        shown = {"title": m.get("name"), "icon": m.get("icon"), "features": m.get("features")}
        if srv.get("url"):
            # An MCP server somewhere on the network (streamable HTTP), e.g. a home system's own.
            out[pid] = {"url": srv["url"], "headers": {k: str(v).format(**settings) for k, v in (srv.get("headers") or {}).items()},
                        "expose": m.get("expose", "always"), "slow": m.get("slow"), "context": bool(m.get("context")),
                        "plugin": True, "cwd": str(folder), **shown}
            continue
        cmd = srv.get("command") or "python"
        out[pid] = {"command": sys.executable if cmd in ("python", "python3") else cmd, "args": srv.get("args", []),
                    "cwd": str(folder), "expose": m.get("expose", "always"), "slow": m.get("slow"),
                    "context": bool(m.get("context")), "plugin": True, **shown,
                    "env": {**(_service_env() if core else {}),
                            "AURORA_PLUGIN_ID": pid, "AURORA_HOST": "hub", "PYTHONPATH": SDK_PATH,
                            "PYTHONIOENCODING": "utf-8",
                            "AURORA_PLUGIN_SETTINGS": json.dumps({**plugin_defaults(m), **(entry.get("settings") or {})})}}
    return out


def home_assistant():
    """Home Assistant's own MCP server (its "Model Context Protocol Server" integration, Assist API): the
    lights, switches, media players and lists the user exposed to Assist in Home Assistant."""
    url, token = os.environ.get("HA_URL", "").rstrip("/"), os.environ.get("HA_TOKEN", "")
    if not (url and token):
        return {}
    return {"home": {"url": f"{url}/api/mcp", "headers": {"Authorization": f"Bearer {token}"},
                     "expose": "skill",
                     # what is on in the home goes into every prompt; Home Assistant offers it as a tool
                     "context_tool": "homeassistant__GetLiveContext", "say": "ha_intent",
                     "title": "Home (Home Assistant)", "icon": "home", "features": HA_FEATURES}}


# Home Assistant's Assist tools, grouped for the HUD; the examples are the devices the user exposed.
HA_FEATURES = [
    {"id": "devices", "title": "Lights and devices", "domains": ["light", "switch", "fan", "cover", "input_boolean", "scene",
                                                                 "script", "climate", "lock", "vacuum"],
     "tools": ["intent__HassTurnOn", "intent__HassTurnOff", "light__HassLightSet", "homeassistant__GetLiveContext"]},
    {"id": "media", "title": "TV and music", "domains": ["media_player"],
     "tools": ["media_player__HassMediaPause", "media_player__HassMediaUnpause", "media_player__HassMediaNext",
               "media_player__HassMediaPrevious", "media_player__HassSetVolume", "media_player__HassSetVolumeRelative",
               "media_player__HassMediaPlayerMute", "media_player__HassMediaPlayerUnmute"]},
    {"id": "lists", "title": "Lists", "domains": ["todo"],
     "tools": ["todo__get_items", "todo__HassListAddItem", "todo__HassListCompleteItem", "todo__HassListRemoveItem"]},
    {"id": "other", "title": "Other", "tools": ["assist_satellite__HassBroadcast", "intent__HassCancelAllTimers", "llm__GetDateTime"],
     "examples": ["Announce at home", "Cancel the timers", "Date and time"]},
]


def load_config():
    """Built-in servers, Home Assistant, the hub plugins switched on, then this home's mcp.json (same name
    replaces)."""
    servers = {**home_assistant(), **plugin_servers()}
    for path in (DEFAULT_CONFIG, LOCAL_CONFIG):
        try:
            servers.update(json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {}))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.error("%s unreadable: %s", path, e)
    off = off_services()
    return {n: s for n, s in servers.items() if not s.get("disabled") and s.get("service") not in off}


class Host:
    """All configured servers, their tools (listed once, refreshed every TOOLS_TTL_S) and calls."""

    TOOLS_TTL_S = 300
    CONTEXT_TTL_S = 10
    RETRY_S = 60            # a server that failed is not tried again for this long

    def __init__(self, config=None):
        self.config = config if config is not None else load_config()
        self._context_cache = {}
        self.servers = {}
        self.tools = {}                     # server -> (listed at, [tool])
        self.failed = {}                    # server -> last failure
        self.resources = {}                 # (server, uri) -> (read at, text)
        self.lock = threading.Lock()
        for name, c in self.config.items():
            if c.get("builtin"):
                self.servers[name] = LocalServer(c["builtin"])
            elif c.get("url"):
                self.servers[name] = HttpServer(c["url"], c.get("headers"))
            elif c.get("command"):
                self.servers[name] = StdioServer(c["command"], c.get("args", []), c.get("env"), c.get("cwd"),
                                                 (lambda m, prm, pid=name: host_request(pid, m, prm))
                                                 if c.get("plugin") else None)
            else:
                log.error("mcp server %s has neither url nor command", name)

    def start(self):
        """List every server's tools once at start-up, so the first request does not wait for it."""
        for name in list(self.servers):       # devices are added meanwhile (ADP connects at once)
            try:
                n = len(self.list_tools(name))
                log.info("mcp %s: %d tools", name, n)
            except MCPError as e:
                log.warning("mcp %s unavailable: %s", name, e)

    def add(self, name, server, config):
        """A server that appears at run time (a PC that registered with the hub)."""
        with self.lock:
            old = self.servers.get(name)
            self.servers[name] = server
            self.config[name] = config
            self.tools.pop(name, None)
            self.failed.pop(name, None)
            self.resources = {k: v for k, v in self.resources.items() if k[0] != name}
        if old is not None and old is not server:
            old.close()

    def remove(self, name):
        with self.lock:
            srv = self.servers.pop(name, None)
            self.config.pop(name, None)
            self.tools.pop(name, None)
        if srv is not None:
            srv.close()

    def reload_plugins(self):
        """After a hub plugin was switched or set up: start, stop or restart its server."""
        wanted = plugin_servers()
        for name, c in list(self.config.items()):
            if c.get("plugin") and (name not in wanted or wanted[name] != c):
                self.remove(name)
        for name, c in wanted.items():
            if name not in self.servers:
                srv = HttpServer(c["url"], c.get("headers")) if c.get("url") else \
                    StdioServer(c["command"], c.get("args", []), c.get("env"), c.get("cwd"))
                self.add(name, srv, c)

    def names(self):
        return list(self.servers)

    def exposure(self, name):
        return self.config.get(name, {}).get("expose", "skill")

    def tool_meta(self, tool_name):
        """A tool's _meta (Aurora PC marks each tool with its plugin, exposure and slowness)."""
        server, _, tool = tool_name.partition(SEP)
        at, tools = self.tools.get(server, (0, None))
        return next((t.get("_meta") or {} for t in tools or [] if t.get("name") == tool), {})

    def is_slow(self, tool_name):
        server, _, tool = tool_name.partition(SEP)
        slow = self.config.get(server, {}).get("slow")
        return slow is True or (isinstance(slow, list) and tool in slow) or \
            bool(self.tool_meta(tool_name).get("aurora/slow"))

    def resource(self, name, uri, ttl=TOOLS_TTL_S):
        """A resource's text, cached like tool lists ("" when the server has none or is down)."""
        at, text = self.resources.get((name, uri), (0, None))
        if text is not None and time.time() - at < ttl:
            return text
        try:
            r = self.servers[name].request("resources/read", {"uri": uri}, timeout=10) or {}
            text = chr(10).join(c.get("text", "") for c in r.get("contents", []))
        except (MCPError, KeyError) as e:
            log.info("mcp %s %s: %s", name, uri, e)
            text = text or ""
        self.resources[(name, uri)] = (time.time(), text)
        return text

    def list_tools(self, name):
        if isinstance(self.servers.get(name), LocalServer):
            return (self.servers[name].request("tools/list") or {}).get("tools", [])
        at, tools = self.tools.get(name, (0, None))
        if tools is None or time.time() - at > self.TOOLS_TTL_S:
            failed_at = self.failed.get(name, 0)
            if time.time() - failed_at < self.RETRY_S:
                raise MCPError("unavailable, retried later")
            try:
                tools = (self.servers[name].request("tools/list", timeout=20) or {}).get("tools", [])
            except MCPError:
                self.failed[name] = time.time()
                raise
            self.failed.pop(name, None)
            self.tools[name] = (time.time(), tools)
        return tools

    def available(self, name):
        """Connected and answering (tools listed); a dead server's skills are not offered."""
        try:
            return name in self.servers and bool(self.list_tools(name))
        except MCPError:
            return False

    def context(self, name):
        """The server's always-known text (aurora://context, or a tool named in its "context_tool"), or ""."""
        srv = self.servers.get(name)
        tool = self.config.get(name, {}).get("context_tool")
        if srv is not None and tool:
            at, text = self._context_cache.get(name, (0.0, ""))
            if time.monotonic() - at < self.CONTEXT_TTL_S:
                return text
            r = self.call(name, tool, {}, timeout=5)
            if r["error"]:
                log.info("mcp %s context: %s", name, r["text"][:200])
                text = ""
            else:
                try:
                    text = json.loads(r["text"]).get("result") or r["text"]
                except (ValueError, AttributeError):
                    text = r["text"]
                text = text.strip()
            self._context_cache[name] = (time.monotonic(), text)
            return text
        if srv is None or not (isinstance(srv, LocalServer) or self.config.get(name, {}).get("context")):
            return ""
        if isinstance(srv, LocalServer):
            b = BUILTIN.get(srv.name)
            if b is None or not getattr(b, "context", None):
                return ""
        try:
            r = srv.request("resources/read", {"uri": "aurora://context"}, timeout=5) or {}
        except MCPError as e:
            log.warning("mcp %s context: %s", name, e)
            return ""
        return chr(10).join(c.get("text", "") for c in r.get("contents", [])).strip()

    def openai_tools(self, names, keep=None):
        """The tools of these servers as chat-completions function definitions; keep(server, tool) filters."""
        out = []
        for name in names:
            try:
                tools = self.list_tools(name)
            except MCPError as e:
                log.warning("mcp %s: %s", name, e)
                continue
            for t in tools:
                if keep and not keep(name, t):
                    continue
                out.append({"type": "function", "function": {
                    "name": f"{name}{SEP}{t['name']}"[:64],
                    "description": (t.get("description") or "")[:1024],
                    "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}})
        return out

    def call(self, server, tool, args=None, timeout=60):
        """-> {"text": str, "images": [(mime, base64)], "error": bool}"""
        if tool != self.config.get(server, {}).get("context_tool"):
            self._context_cache.pop(server, None)
        if server not in self.servers:
            return {"text": f"no MCP server {server}", "images": [], "error": True}
        try:
            r = self.servers[server].request("tools/call", {"name": tool, "arguments": args or {}}, timeout) or {}
        except MCPError as e:
            return {"text": f"{server} failed: {e}", "images": [], "error": True}
        content = r.get("content") or []
        texts = [c.get("text", "") for c in content if c.get("type") == "text"]
        if not texts and r.get("structuredContent") is not None:
            texts = [json.dumps(r["structuredContent"], ensure_ascii=False)]
        images = [(c.get("mimeType") or "image/png", c.get("data", "")) for c in content if c.get("type") == "image"]
        return {"text": "\n".join(texts), "images": images, "error": bool(r.get("isError"))}

    def call_named(self, name, args=None, timeout=60):
        """A model-facing name ('web__search') to a call."""
        server, _, tool = name.partition(SEP)
        return self.call(server, tool, args, timeout)

    def close(self):
        for s in self.servers.values():
            s.close()


HOST = None
_host_lock = threading.Lock()


def host():
    global HOST
    with _host_lock:
        if HOST is None:
            HOST = Host()
        return HOST
