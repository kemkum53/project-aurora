"""MCP host and skills (no hub, no LLM): starts the web server as a child process.
Run: python tools/test_mcp.py"""
import os
import pathlib
import sys
import tempfile
import time

WORKER = pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"
sys.path.insert(0, str(WORKER))
import mcphost  # noqa: E402
import skills  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


os.environ.setdefault("HOME_LAT", "52.52")
os.environ.setdefault("HOME_LON", "13.40")
host = mcphost.Host({"web": {"command": sys.executable, "args": ["server.py"], "cwd": str(WORKER / "plugins" / "web"),
                             "env": {"PYTHONPATH": mcphost.SDK_PATH}, "expose": "skill"},
                     "broken": {"command": sys.executable, "args": ["-c", "import sys; sys.exit(3)"]}})
t0 = time.perf_counter()
tools = host.list_tools("web")
print(f"     start + tools/list: {(time.perf_counter() - t0) * 1000:.0f} ms")
check("web tools", sorted(t["name"] for t in tools), ["read_page", "search", "weather"])
fns = host.openai_tools(["web", "broken"])
check("openai names, broken server skipped", [f["function"]["name"] for f in fns],
      ["web__search", "web__read_page", "web__weather"])
check("available web", host.available("web"), True)
check("available broken", host.available("broken"), False)

t0 = time.perf_counter()
r = host.call_named("web__weather", {})
print(f"     weather call: {(time.perf_counter() - t0) * 1000:.0f} ms")
if r["error"] and os.environ.get("CI"):
    # the call went through the host and back; open-meteo itself turns GitHub's runners away now and then
    print(f"skip weather result (open-meteo from CI): {r['text'][:160]!r}")
else:
    check("weather result", (r["error"], '"current"' in r["text"]), (False, True))
t0 = time.perf_counter()
host.call("web", "read_page", {"url": "not a url"})
print(f"     local call round trip: {(time.perf_counter() - t0) * 1000:.1f} ms")
check("tool error comes back as text", host.call("web", "read_page", {"url": "ftp://x"})["text"],
      '{"error": "not an http(s) url"}')
check("unknown tool", host.call("web", "nope")["error"], True)
check("unknown server", host.call("nope", "x")["error"], True)

host.servers["web"].proc.kill()
host.servers["web"].proc.wait()
r = host.call("web", "read_page", {"url": "x"})
check("restarts after the process died", r["error"] is False and "error" in r["text"], True)

# skills
d = pathlib.Path(tempfile.mkdtemp())
(d / "a").mkdir()
(d / "a" / "SKILL.md").write_text("---\nname: alpha\ndescription: does a\nmcp: web\n---\nStep one.\n", encoding="utf-8")
(d / "b").mkdir()
(d / "b" / "SKILL.md").write_text("---\nname: beta\ndescription: needs x\nmcp: broken, web\n---\nB.\n", encoding="utf-8")
(d / "c").mkdir()
(d / "c" / "SKILL.md").write_text("no header", encoding="utf-8")
lib = skills.Library([WORKER / "plugins" / "web" / "skills", d])
check("parsed", sorted(lib.all()), ["alpha", "beta", "web-search"])
check("catalog hides skills of dead servers", [s.name for s in lib.usable(host.available)], ["web-search", "alpha"])
check("nothing loaded yet", lib.loaded(), [])
check("load", lib.load("alpha").body, "Step one.")
check("loaded", [s.name for s in lib.loaded()], ["alpha"])
lib.active["alpha"] -= skills.ACTIVE_S + 1
check("expires", lib.loaded(), [])
check("shipped skill names its server", lib.all()["web-search"].mcp, ["web"])
host.close()

# builtin servers (in the hub process): a pan-tilt camera and home, with stand-ins for the device and Home Assistant
import base64  # noqa: E402
import json  # noqa: E402
import threading  # noqa: E402
import types  # noqa: E402
sys.path.insert(0, str(WORKER))


class FakeCamera:
    """A device's MCP server as a pan-tilt camera serves it: actions answer {"say"}, a description with live
    state, an image tool, and the aurora://state and aurora://features resources."""

    def __init__(self, dev):
        self.d = dev

    def _blocked(self):
        return "The camera cannot move right now." if self.d.unit.privacy_on else None

    def _tools(self):
        names = ", ".join(p["name"] for p in self.d.unit.ptz.presets) or "none"
        return {"turn": "Turn the camera head.", "preset": f"Point the camera at a saved position. Saved now: {names}.",
                "privacy": "Privacy mode.", "setting": "Camera settings.", "find_me": "Turn to the user.",
                "look": "See the camera's current image."}

    def _call(self, name, a):
        u = self.d.unit
        if name in ("turn", "preset", "find_me") and self._blocked():
            return {"say": self._blocked()}
        if name == "turn":
            n = int(a.get("degrees") or 15)
            threading.Thread(target=u.tracker.step, args=(a["direction"], n), daemon=True).start()
            return {"say": f"{n} degrees {a['direction']}."}
        if name == "preset":
            p = next((p for p in u.ptz.presets if p["name"].casefold() == str(a.get("name")).casefold()), None)
            if p is None:
                return {"error": "no saved position with that name"}
            u.ptz.goto_preset(p["id"])
            return {"say": f"{p['name']}."}
        if name == "find_me":
            return {"say": self.d.find_me()}
        return {"say": "Done."}

    def handle(self, msg):
        m, p = msg["method"], msg.get("params") or {}
        if m == "tools/list":
            return {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": {}}}
                              for n, d in self._tools().items()]}
        if m == "tools/call":
            if p["name"] == "look":
                note = self.d.people_note()
                return {"content": [{"type": "text", "text": f"The live view. {note}"},
                                    {"type": "image", "mimeType": "image/jpeg",
                                     "data": base64.b64encode(self.d.snapshot()).decode()}]}
            return {"content": [{"type": "text", "text": json.dumps(self._call(p["name"], p.get("arguments") or {}))}]}
        if m == "resources/list":
            return {"resources": [{"uri": u, "name": u} for u in ("aurora://state", "aurora://features")]}
        if m == "resources/read":
            u = self.d.unit
            if p["uri"] == "aurora://state":
                text = json.dumps({"moves": True, "privacy": bool(u.privacy_on), "image": u.frames.latest() is not None,
                                   "voice": False, "tracking": bool(u.settings.get("tracking")), "armed": False})
            elif p["uri"] == "aurora://features":
                text = json.dumps([
                    {"id": "move", "title": "Camera movement", "tools": ["turn", "preset", "find_me"]},
                    {"id": "vision", "title": "Camera vision", "tools": ["look"]},
                    {"id": "settings", "title": "Camera settings", "tools": ["privacy", "setting"]}])
            else:
                raise LookupError(p["uri"])
            return {"contents": [{"uri": p["uri"], "mimeType": "application/json", "text": text}]}
        return {}


steps, gotos = [], []
unit = types.SimpleNamespace(privacy_on=False, privacy=None,
                             settings=types.SimpleNamespace(update=lambda d: None, get=lambda k, d=None: k == "tracking"),
                             frames=types.SimpleNamespace(latest=lambda: b"frame"))
unit.ptz = types.SimpleNamespace(presets=[{"id": "a1", "name": "Door"}, {"id": "c3", "name": "Balcony"}],
                                 goto_preset=gotos.append)
unit.tracker = types.SimpleNamespace(step=lambda d, n: steps.append((d, n)), hold=lambda: None,
                                     visible_person=lambda: True)
fake = types.SimpleNamespace(unit=unit, snapshot=lambda: bytes([255, 216]) + b"jpeg", people_note=lambda: "People in view: Alex.",
                             find_me=lambda: "Looking at you.")
mcphost.register("camera", FakeCamera(fake))
devs = {"Bedroom": "off"}
ctx_calls = []


class FakeHA:
    """Home Assistant's MCP server as it answers (2026.11): a live context tool and intent tools."""
    def handle(self, msg):
        if msg["method"] == "tools/list":
            return {"tools": [{"name": n, "description": n, "inputSchema": {"type": "object"}}
                              for n in ("HassTurnOn", "GetLiveContext")]}
        p = msg["params"]
        if p["name"] == "GetLiveContext":
            ctx_calls.append(1)
            text = "Live Context: " + "; ".join(f"{k}: {v}" for k, v in devs.items())
            return {"content": [{"type": "text", "text": json.dumps({"success": True, "result": text})}]}
        devs[p["arguments"]["name"]] = "on"
        out = {"speech": {}, "response_type": "action_done",
               "data": {"success": [{"name": p["arguments"]["name"], "type": "entity", "id": "light.bedroom"}],
                        "failed": []}}
        return {"content": [{"type": "text", "text": json.dumps(out)}]}


mcphost.register("home", FakeHA())
h2 = mcphost.Host({"camera": {"builtin": "camera", "expose": "always", "slow": ["look"]},
                   "home": {"builtin": "home", "expose": "skill", "context_tool": "GetLiveContext", "say": "ha_intent"},
                   "gone": {"builtin": "gone"}})
check("builtin tools", sorted(f["function"]["name"] for f in h2.openai_tools(["camera", "home"])),
      ["camera__find_me", "camera__look", "camera__preset", "camera__privacy", "camera__setting", "camera__turn",
       "home__GetLiveContext", "home__HassTurnOn"])
check("unregistered builtin unavailable", h2.available("gone"), False)
check("slow flag", (h2.is_slow("camera__look"), h2.is_slow("camera__turn")), (True, False))
r = h2.call_named("camera__turn", {"direction": "left", "degrees": 30})
check("turn says", json.loads(r["text"]), {"say": "30 degrees left."})
time.sleep(0.05)
check("turn moved the head", steps, [("left", 30)])
check("preset by spoken name", json.loads(h2.call_named("camera__preset", {"name": "door"})["text"]), {"say": "Door."})
check("unknown preset", "error" in json.loads(h2.call_named("camera__preset", {"name": "kitchen"})["text"]), True)
desc = lambda h: next(f["function"]["description"] for f in h.openai_tools(["camera"]) if f["function"]["name"] == "camera__preset")
check("preset names in the description", desc(h2).endswith("Saved now: Door, Balcony."), True)
unit.ptz.presets.append({"id": "d4", "name": "Desk"})
check("description is live", desc(h2).endswith("Door, Balcony, Desk."), True)
unit.privacy_on = True
check("no move in privacy mode", json.loads(h2.call_named("camera__turn", {"direction": "up"})["text"]),
      {"say": "The camera cannot move right now."})
unit.privacy_on = False
check("camera state for the hub's screens", json.loads(h2.resource("camera", "aurora://state")),
      {"moves": True, "privacy": False, "image": True, "voice": False, "tracking": True, "armed": False})
r = h2.call_named("camera__look", {})
check("look gives image and note", (len(r["images"]), r["text"].endswith("People in view: Alex.")), (1, True))
check("home live context", h2.context("home"), "Live Context: Bedroom: off")
h2.context("home")
check("live context asked once in a quick exchange", len(ctx_calls), 1)
import brain  # noqa: E402
orig_host, mcphost.host = mcphost.host, lambda: h2
r = h2.call_named("home__HassTurnOn", {"name": "Bedroom"})
check("Home Assistant's answer spoken", brain._say(r, "home__HassTurnOn"), "Bedroom turned on.")
check("an action makes the context fresh", h2.context("home"), "Live Context: Bedroom: on")
# the same answer in the user's language (the language pack's message, the case from a fixture)
import config  # noqa: E402
FX = json.loads((WORKER.parent.parent / "packages" / "lang" / "tests" / "fixtures" / "tr_hub.json").read_text(encoding="utf-8"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
config.VALUES["language"] = FX["language"]
r = h2.call_named("home__HassTurnOn", {"name": FX["brain"]["ha_turned_on"][0]})
check(f"{FX['language']}: Home Assistant's answer spoken", brain._say(r, "home__HassTurnOn"), FX["brain"]["ha_turned_on"][1])
config.VALUES["language"] = "en"
mcphost.host = orig_host

# core memory servers and a PC (Aurora PC app stand-in over HTTP) with a stand-in hub
import hub  # noqa: E402
import arms as pcs  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402
from builtin import core as core_mcp  # noqa: E402

calls = []
PC_TOOLS = [{"name": "windows_action", "description": "Quick action", "inputSchema": {"type": "object"},
             "_meta": {"aurora/plugin": "windows", "aurora/expose": "always", "aurora/slow": False}},
            {"name": "windows_screen", "description": "Screen", "inputSchema": {"type": "object"},
             "_meta": {"aurora/plugin": "windows", "aurora/expose": "always", "aurora/slow": True}},
            {"name": "hello_greet", "description": "Greet", "inputSchema": {"type": "object"},
             "_meta": {"aurora/plugin": "hello", "aurora/expose": "skill", "aurora/slow": False}}]


class FakePc(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in msg:
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        m = msg["method"]
        if m == "initialize":
            res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}, "resources": {}}}
        elif m == "tools/list":
            res = {"tools": PC_TOOLS}
        elif m == "tools/call":
            calls.append(msg["params"])
            res = {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}
        else:
            res = {"contents": [{"uri": msg["params"]["uri"], "text": "Project folders: 08-print-tracker."
                                 if msg["params"]["uri"] == "aurora://context" else json.dumps(
                                     [{"plugin": "hello", "text": "---\nname: greeting\ndescription: greet\n---\nUse it."}])}]}
        body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


srv = ThreadingHTTPServer(("127.0.0.1", 0), FakePc)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
up = {"pc": True}


class FakeHub:
    presence = types.SimpleNamespace(note=lambda: "at home (phone on the Wi-Fi)")
    scheduler = None
    sats = {"pc": types.SimpleNamespace(idle_s=0)}
    tasks = []
    _ctx = threading.local()
    live = types.SimpleNamespace(enabled=lambda f: True)

    def online(self, sid, s=60):
        return up.get(sid, False)

    def same_task(self, server, goal):
        return None


hub.HUB = FakeHub()
core_mcp.register_all(mcphost.register)
h3 = mcphost.Host({n: {"builtin": n, "expose": "always"} for n in ("location", "vault")})
mcphost.HOST = h3
check("location context", "at home" in h3.context("location"), True)
check("no context for vault", h3.context("vault"), "")

state = tempfile.mkdtemp() + "/pcs.json"
reg = pcs.Registry(hub.HUB, state, "tok", "http://127.0.0.1:8090")
# an HTTP arm without a key of its own is never called (with the hub's key it once was)
reg.seen("old", "127.0.0.1", {"kind": "camera", "port": port})
check("an arm without its own key is not a server", "old" in h3.names(), False)
reg.info.pop("old"); reg._save()
reg.seen("pc", "127.0.0.1", {"kind": "pc", "port": port, "mcp": "/mcp", "name": "Desktop", "primary": True,
                             "mac": None, "caps": {"plugins": [{"id": "windows"}, {"id": "hello"}]}}, token="armkey")
check("pc registered as a server", ("pc" in h3.names(), h3.config["pc"].get("context")), (True, True))
check("pc tools listed", [t["name"] for t in h3.list_tools("pc")], ["windows_action", "windows_screen", "hello_greet"])
check("slow from the tool's _meta", (h3.is_slow("pc__windows_screen"), h3.is_slow("pc__windows_action")), (True, False))
check("pc context", h3.context("pc"), "Project folders: 08-print-tracker.")
check("pc skills resource", json.loads(h3.resource("pc", "aurora://skills"))[0]["plugin"], "hello")
r = h3.call_named("pc__windows_action", {"action": "tabs"})
check("call reaches the PC", (json.loads(r["text"]), calls[-1]["name"]), ({"ok": True}, "windows_action"))
check("primary", reg.primary(), "pc")
check("note", reg.note(), "PC 'Desktop' (tools pc__...) (main): on, the user is at it")
up["pc"] = False
h3.tools.pop("pc", None)
check("an off PC keeps its last tools", [t["name"] for t in h3.list_tools("pc")][:1], ["windows_action"])
r = h3.call_named("pc__windows_action", {"action": "tabs"})
check("an off PC without MAC or HA cannot be woken", (r["error"], "MAC address is unknown" in r["text"]), (True, True))

# Wake-on-LAN: the devices server's wake tool and the PC's own switch (Aurora PC > Connection > Remote wake)
hub.HUB.arms = reg
devices = mcphost.Host({"devices": {"builtin": "devices", "expose": "always"}})
wake = lambda: json.loads(devices.call_named("devices__wake", {})["text"])  # noqa: E731
check("wake: MAC unknown", "cannot be turned on remotely" in wake()["say"], True)
reg.info["pc"]["mac"] = "00-11-22-33-44-55"
up["pc"] = True
reg.seen("pc", "127.0.0.1", {"kind": "pc", "port": port, "mcp": "/mcp", "name": "Desktop", "primary": True,
                             "mac": "00-11-22-33-44-55", "caps": {"wake": {"on": False, "ready": True},
                                                                  "plugins": [{"id": "windows"}, {"id": "hello"}]}}, token="armkey")
check("the PC's switch reaches the hub", reg.info["pc"].get("wake"), {"on": False, "ready": True})
check("wake: already on", wake()["say"], "Desktop is already on.")
up["pc"] = False
check("wake: switched off on the PC", "cannot be turned on remotely" in wake()["say"], True)
r = h3.call_named("pc__windows_action", {"action": "tabs"})
check("a tool call does not wake a PC with the switch off", "switched off" in r["text"], True)
check("the prompt says it cannot be turned on", "cannot be turned on" in reg.note(), True)
reg.info["pc"]["wake"]["on"] = True
sent = []
reg.wake_later = sent.append
check("wake: sends the packet", (wake()["say"], sent), ("Desktop is turning on.", ["pc"]))
config.VALUES["language"] = FX["language"]
check(f"{FX['language']}: wake: the reply in the user's language", (wake()["say"], sent[-1]), (FX["brain"]["wake_starting"].format(name="Desktop"), "pc"))
config.VALUES["language"] = "en"
check("the prompt names the wake tool", "devices__wake" in reg.note(), True)
check("the card shows it", reg.status()["arms"][0]["wake"], {"on": True, "ready": True, "allowed": True})
# One magic packet however many requests ask; Windows answering at the sign-in screen is told (2026-11-15)
packets = []


class CountingSocket:
    def __init__(self, *a):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def setsockopt(self, *a):
        pass

    def sendto(self, data, target):
        packets.append(len(data))


real_socket, pcs.socket.socket = pcs.socket.socket, CountingSocket
reg.windows_up = lambda sid, max_age_s=10: False
errs = [reg.wake("pc", 0), reg.wake("pc", 0)]
check("two requests, one packet (to both broadcast addresses)", ([p for p in packets if p == 102],
                                                                 "is starting" in errs[1]), ([102, 102], True))
r = h3.call_named("pc__windows_action", {"action": "tabs"})
check("a tool call on a PC still starting answers at once", (r["error"], "is starting" in r["text"]), (True, True))
reg.windows_up = lambda sid, max_age_s=10: True
check("Windows up, Aurora PC not: the sign-in screen", "sign-in or lock screen" in (reg.wake("pc", 0) or ""), True)
check("the prompt says so", "at the Windows sign-in or lock screen" in reg.note(), True)
check("the wake tool says so", "sign-in screen" in wake()["say"], True)
pcs.socket.socket = real_socket
reg.windows_up = lambda sid, max_age_s=10: False
# The same desktop task started twice is refused (two started the same EA login)
up["pc"] = True
hub.HUB.same_task = lambda server, goal: {"prompt": goal} if goal == "sign in to EA" else None
r = brain._call_tool("pc", "pc__agents_task", {"kind": "do", "goal": "sign in to EA"}, True)
check("the same desktop task twice is refused", (r["error"], "already running" in r["text"], calls[-1]["name"]),
      (True, True, "windows_action"))
del hub.HUB.same_task
up["pc"] = False
# Capabilities cards (features.py): the camera's own groups, a PC without descriptions, the switches
import features  # noqa: E402
cam = features._server_cards(h2, "camera", lambda k: True)
check("camera groups from the camera itself", [(f["key"], f["title"]) for f in cam[0]["features"]],
      [("camera:move", "Camera movement"), ("camera:vision", "Camera vision"), ("camera:settings", "Camera settings")])
check("every camera tool in a group", sorted(n for f in cam[0]["features"] for n in f["tools"]),
      ["find_me", "look", "preset", "privacy", "setting", "turn"])
cards = [c for c in features.catalog(hub.HUB) if c["server"] == "pc"]
check("a PC's plugins without descriptions: a card each", sorted((c["title"], c["state"]) for c in cards),
      [("Desktop · hello", "off"), ("Desktop · windows", "off")])
check("a tool's switch", features.key_for("pc__hello_greet"), "pc:hello")
hub.HUB.live = types.SimpleNamespace(enabled=lambda k: k != "pc:hello")
check("a group switched off: its tools are not offered", (brain._tool_on("pc__hello_greet"), brain._tool_on("pc__windows_action")),
      (False, True))
hub.HUB.live = types.SimpleNamespace(enabled=lambda f: True)
reg2 = pcs.Registry(hub.HUB, state, "tok", "http://127.0.0.1:8090")
check("registry survives a hub restart", (reg2.ids(), len(reg2.info["pc"]["tools"])), (["pc"], 3))
print("all passed" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
