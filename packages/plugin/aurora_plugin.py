"""The kit for Aurora plugins written in Python, the same on the hub and on Aurora PC (guide: tutorials/plugins;
reference: docs/PLUGINS.md). The app puts it on the path of every plugin it starts with "python".

    from aurora_plugin import Plugin
    p = Plugin()

    @p.tool("Pause or resume the music.")
    def play_pause():
        return {"say": "OK."}

    p.run()

Tools return a dict or list (sent as JSON text), a str, ("image", mime, base64) or
("content", [MCP content items]). Requests are answered in parallel threads.
"""

import itertools
import json
import os
import pathlib
import re
import sys
import threading
import traceback


def ps_quote(text, limit=None):
    """Text for inside a PowerShell '...' string (Windows plugins). PowerShell also ends a string at the curly
    quotes U+2018-U+201B, so escaping only the ASCII ' would let text break out of the string. Cut before
    escaping: a cut doubled quote would end the string too."""
    s = str(text if text is not None else "")
    if limit:
        s = s[:limit]
    s = re.sub("[‘’‚‛]", "'", s)
    return s.replace("'", "''")


def aurora_home():
    """Aurora's folder (for this plugin's own files): $AURORA_HOME when the app sets it, else %LOCALAPPDATA%\\Aurora
    on Windows and ~/.aurora elsewhere."""
    if os.environ.get("AURORA_HOME"):
        return pathlib.Path(os.environ["AURORA_HOME"])
    if os.name == "nt":
        return pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home() / "AppData" / "Local") / "Aurora"
    return pathlib.Path.home() / ".aurora"


CONTEXT_URI = "aurora://context"
LABEL_RE = re.compile(r"«secret:([\w.-]+)»")


class Plugin:
    def __init__(self, plugin_id=None):
        self.id = plugin_id or os.environ.get("AURORA_PLUGIN_ID", "plugin")
        self.settings = json.loads(os.environ.get("AURORA_PLUGIN_SETTINGS") or "{}")
        self.home = aurora_home()
        self.tools = {}
        self.context = None
        self._out = threading.Lock()
        self._in_f = self._out_f = None
        self._ids = itertools.count(1)
        self._pending = {}        # our request id -> [Event, reply]: requests to the app (host)
        self._on_action = None    # fn(panel id, button id, label): a button pressed on one of its panels

    # plugin-facing ------------------------------------------------------------------------

    def tool(self, description, properties=None, required=None, name=None):
        """description and properties may be functions: they are read at every tools/list, so a tool can
        follow the capabilities the user switched on (an action list without the switched-off actions)."""
        def wrap(fn):
            n = name or fn.__name__
            self.tools[n] = (fn, {"name": n, "description": description,
                                  "inputSchema": {"type": "object", "properties": properties or {},
                                                  "required": required or []}})
            return fn
        return wrap

    _caps = {"mtime": None, "off": set()}

    def can(self, capability):
        """Whether the user left this capability on (Aurora PC > Capabilities); read live, no restart.
        Re-read whenever config.json changes: a 2 s cache missed a switch made right after another one
        and a switched-off "lock" still locked the PC (2026-11-14)."""
        c = Plugin._caps
        path = self.home / "config.json"
        try:
            mtime = path.stat().st_mtime_ns
            if mtime != c["mtime"]:
                cfg = json.loads(path.read_text(encoding="utf-8"))
                c["off"] = {k for k, v in (cfg.get("capabilities") or {}).items() if v is False}
                c["mtime"] = mtime
        except FileNotFoundError:
            return True           # no switches here (a hub plugin): everything is on
        except (OSError, ValueError):
            c["mtime"] = None
            return False          # unreadable settings: nothing that may be switched off runs
        return capability not in c["off"]

    def uses(self, plugin_id):
        """{"dir": ..., "settings": {...}} of a plugin named in this one's "uses", or None."""
        return json.loads(os.environ.get("AURORA_USES") or "{}").get(plugin_id)

    @staticmethod
    def enabled_plugins():
        """{id: folder} of every plugin switched on."""
        return json.loads(os.environ.get("AURORA_PLUGINS") or "{}")

    def notify(self, method, params):
        self._write({"jsonrpc": "2.0", "method": method, "params": params})

    def announce(self, text, result=None, task=None, summarize=False):
        """Say something to the user later (a long job finished). summarize: the hub says a long result's outcome in
        its own words instead of text (an agent's long reply)."""
        self.notify("aurora/announce", {"text": text, "result": result, "task": task,
                                        **({"summarize": True} if summarize else {})})

    def task_started(self, task, kind, goal):
        self.notify("aurora/task", {"task": task, "kind": kind, "goal": goal})

    def progress(self, task, **info):
        self.notify("aurora/progress", {"task": task, **info})

    def set_waits(self, waits):
        """What this plugin waits for from the user now (replaces the last list; [] when nothing). Shown in the hub's
        and the phone's "waiting for you". Each: {"id": the plugin's own id for it, "kind": "question|approval|secret|
        ...", "text": what to show, "app": where it is answered ("Dev Chat"), "reply": a tool of this plugin taking
        (id, answer), only when it can be answered from the phone; the text's "Options: a, b." become buttons}."""
        self.notify("aurora/waits", {"waits": list(waits or [])})

    def host(self, method, params=None, timeout=30):
        """A request to the app that runs this plugin, the hub or Aurora PC (JSON-RPC from the plugin): its secrets,
        its settings, other plugins' tools. Raises RuntimeError on an error or no answer, and at once when no Aurora
        runs it (tutorials/plugins/try.py)."""
        if os.environ.get("AURORA_HOST") == "none":
            raise RuntimeError(f"{method}: no Aurora runs this plugin (try.py)")
        rid = f"p{next(self._ids)}"
        slot = [threading.Event(), None]
        self._pending[rid] = slot
        try:
            self._write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
            if not slot[0].wait(timeout):
                raise RuntimeError(f"{method}: no answer in {timeout} s")
        finally:
            self._pending.pop(rid, None)
        if "error" in slot[1]:
            raise RuntimeError(str((slot[1]["error"] or {}).get("message") or slot[1]["error"])[:300])
        return slot[1].get("result")

    def show(self, panel):
        """A panel on Aurora's home screen (docs/SCREEN.md): {"id", "title", "keep" | "pop", "blocks": [...]}.
        Returns {ok, key, errors}; the same id again updates it."""
        return self.host("aurora/show", panel, 15) or {}

    def widget(self, widget_id, title, blocks, sizes=None, icon=None, parts=None):
        """A widget for the home screen's grid (docs/SCREEN.md): the user adds it from the gallery and picks its size.
        sizes: {"xs": [0], "s": [0], "m": [0, 1], "l": [0, 1, 2]}, the blocks shown at each size (by place).
        parts: [{"id", "label", "block", "item"?}], what the user may hide (its content menu). Call again to update."""
        panel = {"id": widget_id, "title": title, "widget": True, "blocks": list(blocks)}
        if sizes:
            panel["sizes"] = sizes
        if parts:
            panel["parts"] = parts
        if icon:
            panel["icon"] = icon
        return self.show(panel)

    def hide(self, panel_id):
        return self.host("aurora/hide", {"id": panel_id}, 15) or {}

    def on_action(self, fn):
        """@p.on_action: fn(panel_id, button_id, label) when the user presses a button on one of its panels."""
        self._on_action = fn
        return fn

    def get_secret(self, name):
        """This plugin's own secret from Aurora's vault (None when there is none); RuntimeError while the PC is not
        connected to Aurora. Stored as "<plugin id>_<name>"."""
        return (self.host("aurora/secret_get", {"name": name}, 100) or {}).get("value")

    def put_secret(self, name, value):
        """Keep a secret of this plugin in Aurora's vault (removed with the plugin)."""
        self.host("aurora/secret_put", {"name": name, "value": value}, 40)

    def tools_changed(self):
        """Tell the app the tool list changed (tools added after the start); it reads tools/list again."""
        self.notify("notifications/tools/list_changed", {})

    def save_settings(self, values):
        """Keep some of this plugin's own settings (names from its manifest), as its card would; p.settings follows."""
        self.host("aurora/save_settings", {"settings": dict(values)})
        self.settings.update(values)

    def call_tool(self, plugin, name, arguments=None, timeout=20, secret_args=None):
        """A tool of another plugin named in this one's "uses" (through the app): its structured result, or its text
        (JSON-decoded when it is JSON). Raises RuntimeError when the tool reports an error. secret_args: the
        arguments that hold a secret value (a saved-task script's plugin step; the app checks the tool declares
        them secret)."""
        params = {"plugin": plugin, "name": name, "arguments": arguments or {}, "timeout": timeout}
        if secret_args:
            params["secret_args"] = list(secret_args)
        r = self.host("aurora/call_tool", params, timeout + 5) or {}
        if r.get("structuredContent") is not None:
            out = r["structuredContent"]
        else:
            text = "".join(c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text")
            try:
                out = json.loads(text)
            except ValueError:
                out = text
        if r.get("isError"):
            raise RuntimeError(str(out)[:300])
        return out

    # protocol -----------------------------------------------------------------------------

    def _isolate(self):
        """Keep the JSON-RPC pipes to ourselves: programs a tool starts would otherwise inherit them, read
        the requests meant for us (a CLI hung on stdin) or write into the replies. They get NUL as
        input; stray output (theirs and print()) goes to the plugin's log."""
        self._in_f = os.fdopen(os.dup(0), "rb", buffering=0)
        self._out_f = os.fdopen(os.dup(1), "wb", buffering=0)
        os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
        os.dup2(2, 1)
        sys.stdin = open(os.devnull)
        sys.stdout = sys.stderr

    def _write(self, msg):
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        with self._out:
            out = self._out_f or sys.stdout.buffer
            out.write(data)
            out.flush()

    @staticmethod
    def _content(out):
        if isinstance(out, tuple) and out and out[0] == "image":
            return [{"type": "image", "mimeType": out[1], "data": out[2]}]
        if isinstance(out, tuple) and out and out[0] == "content":
            return out[1]
        if isinstance(out, str):
            return [{"type": "text", "text": out}]
        return [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]

    def handle(self, msg):
        method, params = msg.get("method"), msg.get("params") or {}
        if method == "initialize":
            caps = {"tools": {}, **({"resources": {}} if self.context else {})}
            return {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": caps,
                    "serverInfo": {"name": self.id, "version": "1"}}
        if method == "tools/list":
            def live(schema):
                d, props = schema["description"], schema["inputSchema"]["properties"]
                return {**schema, "description": d() if callable(d) else d,
                        "inputSchema": {**schema["inputSchema"], "properties": props() if callable(props) else props}}
            return {"tools": [live(schema) for _, schema in self.tools.values()]}
        if method == "tools/call":
            fn = self.tools.get(params.get("name"), (None,))[0]
            if fn is None:
                return {"content": [{"type": "text", "text": f"unknown tool {params.get('name')}"}], "isError": True}
            try:
                return {"content": self._content(fn(**(params.get("arguments") or {})))}
            except Exception as e:
                traceback.print_exc(file=sys.stderr)
                return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"[:500]}], "isError": True}
        if method == "resources/list":
            return {"resources": [{"uri": CONTEXT_URI, "name": "context", "mimeType": "text/plain"}]
                    if self.context else []}
        if method == "resources/read":
            if params.get("uri") != CONTEXT_URI or not self.context:
                raise LookupError(params.get("uri"))
            return {"contents": [{"uri": CONTEXT_URI, "mimeType": "text/plain", "text": self.context() or ""}]}
        if method == "ping":
            return {}
        if method == "aurora/action":
            if self._on_action:
                self._on_action(str(params.get("panel") or ""), str(params.get("button") or ""),
                                str(params.get("label") or ""))
            return {"ok": True}
        raise LookupError(method)

    def _answer(self, msg):
        try:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": self.handle(msg)}
        except LookupError as e:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"no method {e}"}}
        self._write(reply)

    def run(self):
        self._isolate()
        for line in self._in_f:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict) or "id" not in msg:
                continue
            if "method" in msg:
                threading.Thread(target=self._answer, args=(msg,), daemon=True).start()
            elif msg["id"] in self._pending:          # the app's answer to self.host()
                slot = self._pending[msg["id"]]
                slot[1] = msg
                slot[0].set()


def unmask(text):
    """Vault labels back to their values, for typing them on this PC (the hub answers only PCs). On the hub, and
    anywhere without Aurora PC's broker, the text stays as it is."""
    if not LABEL_RE.search(text or ""):
        return text
    try:
        import broker
    except ImportError:
        return text

    def value(m):
        try:
            return broker.secret(m.group(1), purpose="type")
        except broker.BrokerError:
            return m.group(0)
    return LABEL_RE.sub(value, text)
