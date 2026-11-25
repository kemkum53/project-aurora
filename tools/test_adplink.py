"""Aurora PC's ADP link (pc/adplink.py) against a real adp.Hub on localhost, with a stand-in agent: tools with
risk and confirm, resources, settings both ways, the state event, voice over the channel, plugin news, the
local broker and sealed secrets.

    python tools/test_adplink.py
"""

import asyncio
import json
import pathlib
import sys
import tempfile
import threading
import time
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "pc"), str(ROOT / "packages" / "adp")]

import adp  # noqa: E402
import adplink  # noqa: E402
import broker  # noqa: E402
import lang  # noqa: E402

lang._file = lambda: None           # the language is this test's, never the one this PC's Aurora keeps
lang.set_code("en", save=False)
FIXTURE = json.loads((ROOT / "packages" / "lang" / "tests" / "fixtures" / "tr_pc.json").read_text(encoding="utf-8"))


def until(cond, timeout=10):
    end = time.time() + timeout
    while not cond():
        if time.time() > end:
            raise AssertionError("timed out")
        time.sleep(0.05)


class Plugins:
    def __init__(self):
        self.calls = []
        self.found = {}      # id -> (manifest, folder, builtin), as agent.Plugins

    def tools(self):
        return [{"name": "windows_screen", "description": "Look", "inputSchema": {"type": "object"},
                 "_meta": {"aurora/plugin": "windows", "aurora/expose": "always", "aurora/caps": ["screen"]}},
                {"name": "windows_type", "description": "Type", "inputSchema": {"type": "object"},
                 "_meta": {"aurora/plugin": "windows", "aurora/caps": ["input"]}},
                {"name": "windows_power", "description": "Shut down", "inputSchema": {"type": "object"},
                 "_meta": {"aurora/plugin": "windows", "aurora/caps": ["power"]}}]

    def call(self, name, args):
        self.calls.append((name, args))
        return {"content": [{"type": "text", "text": f"{name} done"}]}

    def skills(self):
        return [{"plugin": "windows", "file": "x", "text": "skill"}]

    def features(self):
        return []

    def custom_capabilities(self):
        return {}

    def running(self):
        power = {"name": "power", "inputSchema": {"type": "object", "properties": {"confirmed": {"type": "boolean"}}}}
        return [types.SimpleNamespace(id="windows", tools=[{"name": "type", "inputSchema": {"type": "object"}}, power])]

    def context(self):
        return "context"

    def start_waiting(self):
        pass


class Voice:
    def __init__(self):
        self.cfg = {"wake_threshold": 0.5, "followup_s": 6.0, "max_command_s": 12.0, "end_silence_s": 1.0}
        self.name = "?"


def agent(home):
    caps = {"mic": True, "speaker": True, "screen": True, "input": True, "power": True, "wake": True}
    a = types.SimpleNamespace(
        HOME=home, VERSION="9.9.9", CFG={"name": "Test PC", "port": 8790, "voice": True}, PLUGINS=Plugins(),
        VOICE=Voice(), CAPABILITIES={k: (k.title(), "", "g") for k in caps}, toasts=[],
        pathlib=pathlib, sys=sys, APP=home)
    a.capabilities_state = lambda: [{"id": k, "on": v} for k, v in caps.items()]
    a.all_waits = lambda: [{"id": "w1", "kind": "question", "text": "Which?", "plugin": "devchat", "reply": "wait_answer",
                            "thread": "t1", "requestId": "r1"}]

    def set_capability(b):
        caps[b["id"]] = bool(b["on"])
        return {"ok": True}
    a.set_capability = set_capability
    a.save_config = lambda: None
    a.context_text = lambda: "PC context"
    a.idle_seconds = lambda: 5.0
    a.mac_address = lambda: "AA-BB-CC-DD-EE-FF"
    a.can = lambda c: caps.get(c, True)
    a.wol_state = lambda: {"ready": True}
    a.toast = lambda t, b: a.toasts.append(b)
    a.caps = caps
    return a


def main():
    tmp = pathlib.Path(tempfile.mkdtemp())
    hub = adp.Hub(adp.store.FileStore(tmp / "hub", seal=False), host="127.0.0.1", port=0, name="Aurora")
    seen = {"events": [], "tasks": [], "notes": [], "asks": [], "secrets": []}
    hub.on_pending = lambda req: hub.approve(req["pair_id"], device_id="pc")
    hub.on_event = lambda d, n, data: seen["events"].append((n, data))
    hub.on_task = lambda d, msg: seen["tasks"].append((msg["task"], msg["state"]))
    hub.on_notify = lambda d, t, text: seen["notes"].append(text)
    hub.on_wake = lambda d, s, lv, act: {"go": True, "session": "sess"}

    async def ask(d, text, via, opts):
        seen["asks"].append((text, via, opts))
        return {"text": "OK", "audio": "UklGRg=="}
    hub.on_ask = ask

    def request(d, op, args):
        if op == "redact":
            return {"text": args["text"].replace("1234", "«secret:pin»"), "private": [], "zone_seen": False}
        if op == "secret":
            seen["secrets"].append(args)
            return {"value": "s3cret"}
        if op == "vault_names":
            return {"names": ["pin", "wifi"]}
        raise adp.AdpError("unsupported", op)
    hub.on_request = request
    loop = asyncio.new_event_loop()
    started = threading.Event()

    def run():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(hub.start())
        started.set()
        loop.run_forever()
    threading.Thread(target=run, daemon=True).start()
    started.wait(10)

    def on_hub(coro, t=15):
        return asyncio.run_coroutine_threadsafe(coro, loop).result(t)

    a = agent(tmp / "pc")
    a.HOME.mkdir()
    link = adplink.Link(a)
    link.start()
    link.dev.pair(f"127.0.0.1:{hub.port}")
    until(lambda: link.dev.connected and (hub.devices.get("pc") or {}).get("manifest"))
    print("paired and connected:", link.status()["state"], link.status()["device_id"])

    # tools: risk from capabilities, power asks first on the PC's side
    tools = {t["name"]: t for t in hub.tools("pc")}
    assert tools["windows_screen"]["risk"] == "low" and tools["windows_type"]["risk"] == "medium"
    assert tools["windows_power"]["risk"] == "high" and tools["windows_power"]["confirm"]
    assert tools["windows_screen"]["_meta"]["aurora/expose"] == "always"
    assert hub.permission("pc", "windows_power") == "ask"
    out = on_hub(hub.call("pc", "windows_type", {"text": "«secret:wifi»"}, secrets={"wifi": "pass123"}))
    assert out[0]["text"] == "windows_type done" and a.PLUGINS.calls[-1] == ("windows_type", {"text": "pass123"})
    # a tool's own "confirmed" is the hub's (the user's yes), never one written in the arguments
    on_hub(hub.call("pc", "windows_type", {"text": "hi", "confirmed": True}))
    assert a.PLUGINS.calls[-1] == ("windows_type", {"text": "hi"}), a.PLUGINS.calls[-1]
    on_hub(hub.call("pc", "windows_power", {"confirmed": True}, confirmed=True))
    assert a.PLUGINS.calls[-1] == ("windows_power", {"confirmed": True}), a.PLUGINS.calls[-1]
    on_hub(hub.call("pc", "windows_type", {"text": "hi"}, confirmed=True))
    assert a.PLUGINS.calls[-1] == ("windows_type", {"text": "hi"}), "a tool without the field does not get it"
    print("tools: risk, confirm, sealed secret unmasked on the PC only: ok")

    # resources
    assert on_hub(hub.read("pc", "aurora://context")) == "PC context"
    print("resources: ok")

    # the state event
    until(lambda: any(n == "state" for n, _ in seen["events"]))
    st = next(d for n, d in seen["events"] if n == "state")
    assert st["mac"] == "AA-BB-CC-DD-EE-FF" and st["plugins"] == ["windows"]
    # a plugin's waits: what the phone needs to show and answer them, not the plugin's own ids (thread, requestId)
    assert st["waits"] == [{"id": "w1", "kind": "question", "text": "Which?", "plugin": "devchat", "reply": "wait_answer"}]
    print("state event:", st)

    # settings both ways
    assert hub.devices["pc"]["settings"]["screen"] is True
    on_hub(hub.configure("pc", {"screen": False, "wake_threshold": 0.7}))
    until(lambda: hub.devices["pc"]["settings"].get("screen") is False)
    assert a.caps["screen"] is False and a.VOICE.cfg["wake_threshold"] == 0.7
    print("settings from Aurora's card applied on the PC and shown back: ok")

    on_hub(hub.set_wake_word("alexa"))               # Aurora's one wake word: the voice loop and the PC's config
    until(lambda: a.VOICE.cfg.get("wake_word") == "alexa")
    assert a.CFG["voice_cfg"]["wake_word"] == "alexa"
    print("wake word from Aurora's settings: ok")

    # voice over the channel
    assert link.voice_call("wake", {"score": 0.9, "level": 30, "active": True}, 5) == {"go": True, "session": "sess"}
    r = link.voice_call("ask", {"text": "what time is it", "followup": True}, 30)
    assert r == {"reply": "OK", "audio": "UklGRg=="} and seen["asks"][-1][1] == "voice"
    on_hub(hub.say("pc", "Task done", audio="UklGRg=="))
    ev = link.voice_call("events", None, 5)["events"]
    assert ev and ev[0]["say"] == "Task done"
    on_hub(hub.hush())
    assert link.voice_call("events", None, 5)["events"][0] == {"hush": True}
    print("voice: wake, ask with audio, say, hush: ok")

    # plugin news
    link.notification("aurora/task", {"task": "t1", "kind": "do", "goal": "x"})
    link.notification("aurora/progress", {"task": "t1", "state": "running", "events": []})
    link.notification("aurora/announce", {"task": "t1", "text": "done", "result": "r"})
    link.notification("aurora/announce", {"text": "hello"})
    until(lambda: len(seen["tasks"]) == 3 and seen["notes"])
    assert seen["tasks"] == [("t1", "started"), ("t1", "progress"), ("t1", "done")]
    print("task updates and notify: ok")

    # the local broker: in this process and over HTTP
    assert broker.call("redact", {"text": "pin 1234", "window": "w"})["text"] == "pin «secret:pin»"
    assert broker.call("vault_names")["names"] == ["pin", "wifi"]
    assert broker.secret("wifi", window="Settings") == "s3cret" and seen["secrets"][-1]["window"] == "Settings"
    assert link.local_ok(f"Bearer {link.local_key}") and not link.local_ok("Bearer nope")
    print("broker: redact, vault names, secret: ok")

    # Aurora's language comes with the speech hints; voice.py ends a conversation on its closing words
    real_request = link.dev.request
    link.dev.request = lambda op, args=None, timeout=30: (
        {"language": "tr", "hotwords": ""} if op == "stt_hints" else real_request(op, args, timeout))
    link._hints = (0.0, {})
    link.stt_hints()
    link.dev.request = real_request
    assert lang.code() == "tr", lang.code()
    import voice
    bad = [(t, want) for t, want in FIXTURE["voice_ends"] if voice.ends_conversation(t) != want]
    assert not bad, bad
    lang.set_code("en", save=False)
    for t, want in [("ok", True), ("thanks", True), ("that's all", True), ("ok, I'll wait", True),
                    ("ok, turn on the light", False), ("what time is it", False)]:
        assert voice.ends_conversation(t) == want, t
    print("language from the hints, voice closing words (tr and en): ok")

    # unpair from the PC: both sides forget
    link.dev.unpair()
    until(lambda: hub.devices["pc"]["revoked"])
    assert link.status()["state"] == "unpaired"
    print("unpair from the PC: ok")
    # plugin.json "read_only": a server that sets no readOnlyHint would ask before every read
    read = adplink.mcp_risk({"name": "devchat_read_chat", "_meta": {"aurora/read_only": True}})
    assert read == {"risk": "low", "confirm": False}, read
    send = adplink.mcp_risk({"name": "devchat_send", "_meta": {"aurora/read_only": False}})
    assert send == {"risk": "medium", "confirm": True}, send
    assert adplink.mcp_risk({"name": "x", "annotations": {"readOnlyHint": True}})["confirm"] is False
    print("read_only tools of a plugin run without asking: ok")
    print("ALL OK")


if __name__ == "__main__":
    main()
