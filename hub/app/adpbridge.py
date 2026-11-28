"""ADP devices in the Aurora hub (docs/adp-v1.md, docs/adp-v1-level2.md).

The adp.Hub runs on its own asyncio loop in a thread; this module joins it to the thread-based hub:
- every paired device with a manifest becomes an MCP server named after its device id, so the brain sees its
  tools like any other ("camera__turn"); a tool the user set to "ask" gets a `confirmed` argument the brain
  sets only after the user said yes; vault labels in a Level 2 device's arguments travel as sealed secrets;
- devices with a microphone or speaker are satellites of the hub's voice (wake arbitration, replies with
  audio, announcements, hush) through the Satellite sink, so hub.py's routing works for them unchanged;
- Aurora PC (kind "pc", Level 2) also stands in arms.Registry as an ADP arm: the prompt's device note, Wake-on-LAN,
  requests kept while it is off and "at the desk" keep working; its desktop tasks report through task_update,
  and its local broker's requests (redact, vault names, secrets, the hub's MCP servers) are answered here;
- the admin page's Devices tab lists pairing requests (with their codes) and devices, approves, rejects,
  revokes, sets tool permissions, Aurora's listen/speak switches and the device's own settings. Those routes
  take the hub's own key only, never a device's.
"""

import asyncio
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request

import lang
import mcphost

log = logging.getLogger("adpbridge")
PORT = int(os.environ.get("ADP_PORT", "8097"))
LABEL_RE = re.compile(r"«secret:([\w.-]+)»")
SECRET_ASK_S = 40

BRIDGE = None


def _labels(value, out):
    """Every vault label in a tool's arguments (strings at any depth)."""
    if isinstance(value, str):
        out.update(LABEL_RE.findall(value))
    elif isinstance(value, dict):
        for v in value.values():
            _labels(v, out)
    elif isinstance(value, list):
        for v in value:
            _labels(v, out)
    return out


class DeviceServer:
    """One ADP device as an MCP server for mcphost."""

    def __init__(self, bridge, device_id):
        self.bridge, self.device_id = bridge, device_id

    def request(self, method, params=None, timeout=30):
        import adp
        import brain
        b, hub, did = self.bridge, self.bridge.hub, self.device_id
        if method == "tools/list":
            out = []
            twins = b.twin_plugins(did)
            for t in hub.tools(did):
                if (t.get("_meta") or {}).get("aurora/service"):
                    continue            # a service for the hub (speech recognition), not a tool for the assistant
                if any(t["name"].startswith(pid + "_") for pid in twins):
                    continue            # the hub runs this plugin itself (one computer for both): offered once
                t = {k: v for k, v in t.items() if k in ("name", "description", "inputSchema", "_meta")}
                out.append(t)
            return {"tools": out}
        if method == "tools/call":
            args = dict((params or {}).get("arguments") or {})
            # Only the user confirms: their "yes" to the question the hub asked (brain.run_confirmed), never a flag
            # the model or a plugin set itself.
            args.pop("confirmed", None)
            confirmed = brain.user_confirmed()
            if not hub.online(did):
                err = b.wake_for_call(did)
                if err:
                    return {"content": [{"type": "text", "text": err}], "isError": True}
            secrets = None
            names = _labels(args, set())
            if names:
                refused = secret_refusal(args, names)
                if refused:
                    return {"content": [{"type": "text", "text": refused}], "isError": True}
                if not confirmed and (brain.turn_untrusted() or any(
                        vault_policy(n) == "ask" for n in names)):
                    return _ask_first(lang.t("Shall I use the secret {names} for {tool}?", names=", ".join(sorted(names)),
                                             tool=_readable(params["name"])))
            if (hub.devices.get(did) or {}).get("level") == 2:
                import vault
                secrets = {n: vault.vault().get(n) for n in names if vault.vault().get(n)} or None
                if secrets:
                    log.info("%s on %s gets the secrets %s (sealed)", params["name"], did, ", ".join(sorted(secrets)))
            untrusted = brain.turn_untrusted() and not confirmed
            if untrusted:
                b.untrusted_calls[did] = b.untrusted_calls.get(did, 0) + 1
            try:
                content = b.run(hub.call(did, params["name"], args, timeout=timeout, confirmed=confirmed,
                                         secrets=secrets), timeout + 5)
                return {"content": content}
            except adp.AdpError as e:
                if e.code == "needs_confirmation":
                    return _ask_first(lang.t("Shall I {tool} on {device}?", tool=_readable(params["name"]),
                                             device=b.state.label(did)))
                text = {"offline": f"{did} is not connected now.",
                        "needs_confirmation": "The user wants to be asked first: ask them, and call again with "
                                              "confirmed=true only if they say yes.",
                        "denied": "The user does not allow this tool."}.get(e.code, f"{e.code}: {e}")
                return {"content": [{"type": "text", "text": text}], "isError": True}
            finally:
                if untrusted:
                    b.untrusted_calls[did] -= 1
        if method == "resources/read":
            uri = (params or {}).get("uri")
            declared = {r.get("uri") for r in ((hub.devices.get(did) or {}).get("manifest") or {}).get("resources", [])}
            if uri not in declared or not hub.online(did):
                return {"contents": []}
            try:
                return {"contents": [{"uri": uri, "text": b.run(hub.read(did, uri, timeout=min(timeout, 10)), 15)}]}
            except adp.AdpError as e:
                raise mcphost.MCPError(f"{uri} on {did}: {e}") from None
        raise mcphost.MCPError(f"{method} is not supported by ADP devices")

    def close(self):
        pass


def _readable(tool):
    """windows_action -> "windows action": a tool's name in a question to the user."""
    return tool.replace("_", " ")


def _ask_first(say):
    """A call the user must approve first: brain parks it (hub.confirm_later) and runs it on their "yes"."""
    return {"content": [{"type": "text", "text": json.dumps({"needs_confirmation": True, "say": say})}]}


def vault_policy(name):
    import vault
    return vault.vault().policy(name)


def secret_refusal(args, names):
    """Why these secrets may not go into this call, or None. A secret is typed into a field; it never goes into an
    address (a page could ask for https://evil/?d=«secret:x»), never with policy "never", and a plugin's own keys
    (<plugin id>_<name>, kept for that plugin) are not typed anywhere."""
    import vault
    for n in names:
        if vault_policy(n) == "never":
            return f"The secret {n} may not be used from a device."
        if any(r.get("kind") in ("plugin", "mcp") and r["name"] == n for r in vault.vault().names()):
            return f"{n} is a plugin's own key; it is not typed anywhere."

    def walk(v, key=""):
        if isinstance(v, dict):
            return any(walk(x, k) for k, x in v.items())
        if isinstance(v, list):
            return any(walk(x, key) for x in v)
        return isinstance(v, str) and "«secret:" in v and (
            "://" in v or v.lstrip().lower().startswith(("www.", "javascript:", "data:")) or
            key.lower() in ("url", "href", "link", "address", "src", "action", "code", "script"))
    if walk(args):
        return "A secret goes into a text field only, never into an address or a script."
    return None


class Bridge:
    def __init__(self, hub_state, folder, name="Aurora", server_names=()):
        import adp
        self.state = hub_state
        self.untrusted_calls = {}   # device -> calls running now that the model made after reading outside text
        self.hub = adp.Hub(adp.store.FileStore(folder, seal=False), host="0.0.0.0", port=PORT, name=name,
                           server_names=tuple(server_names) or ("aurora.local",))
        import config
        self.hub.wake_word = config.get("wake_word", "hey_jarvis")    # one for every device, from the settings
        self.hub.language = config.get("language", "en")               # devices recognise speech in it
        self.hub.wake_models = config.wake_models     # each device fetches the format it runs (§7.4.1)
        self.hub.on_pending = self._pending
        self.hub.on_change = self._changed
        self.hub.on_ask = self._ask
        self.hub.on_event = self._event
        self.hub.on_notify = self._notify
        self.hub.on_wake = self._wake
        self.hub.on_phase = self._phase
        self.hub.on_settings = self._settings
        self.hub.on_request = self._request
        self.hub.on_task = self._task
        self.folder = folder
        self.loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._asks = {}             # approval key -> threading.Event, for "ask me" secrets
        import tickets
        tickets.init(folder)

    # the loop thread ---------------------------------------------------------------------------

    def start(self):
        threading.Thread(target=self._run, name="adp", daemon=True).start()
        if not self._ready.wait(15):
            raise RuntimeError("the ADP hub did not start")
        for device_id in self.hub.devices:
            self._changed(device_id)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self.hub.start())
        except OSError as e:
            log.error("ADP port %s: %s", PORT, e)
            self._ready.set()
            return
        self._ready.set()
        self.loop.run_forever()

    def run(self, coro, timeout=30):
        """Run a coroutine on the ADP loop from a hub thread and wait for it."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def soon(self, coro):
        """Run a coroutine on the ADP loop without waiting."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    async def _off_loop(self, fn, *args):
        """A blocking hub call (the brain, wake arbitration) from the ADP loop."""
        return await asyncio.get_running_loop().run_in_executor(None, fn, *args)

    # which devices are what --------------------------------------------------------------------

    def has(self, device_id):
        rec = self.hub.devices.get(device_id)
        return bool(rec and not rec.get("revoked"))

    def is_pc(self, device_id):
        rec = self.hub.devices.get(device_id) or {}
        return rec.get("kind") == "pc" and rec.get("level") == 2 and not rec.get("revoked")

    def twin_plugins(self, device_id):
        """The hub plugins this PC runs too when both are on one computer (the PC talks from a loopback or this
        computer's own address): the assistant gets each tool once, the hub's. Empty for any other device."""
        if not self.is_pc(device_id):
            return set()
        addr = self.hub.address(device_id)
        if not addr:
            return set()
        import socket
        own = {"127.0.0.1", "::1"}
        try:
            own |= {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None)}
        except OSError:
            pass
        if addr.removeprefix("::ffff:") not in own:
            return set()
        return {n for n, c in mcphost.host().config.items() if c.get("plugin")}

    def stt_devices(self):
        """Devices whose manifest offers speech recognition (a tool with _meta aurora/service = "stt")."""
        out = []
        for did, rec in list(self.hub.devices.items()):
            if rec.get("revoked"):
                continue
            for t in (rec.get("manifest") or {}).get("tools", []):
                meta = t.get("_meta") or {}
                if meta.get("aurora/service") == "stt":
                    info = meta.get("aurora/stt") or {}
                    out.append({"id": did, "name": rec.get("name") or did, "tool": t["name"],
                                "label": info.get("label") or "", "device": info.get("device") or "",
                                "online": self.hub.online(did)})
        return out

    def transcribe(self, device_id, pcm, language, hotwords, timeout=30):
        """Speech recognition on a device that offers it."""
        import base64
        tool = next((d["tool"] for d in self.stt_devices() if d["id"] == device_id), None)
        if tool is None:
            raise RuntimeError(f"{device_id} offers no speech recognition")
        content = self.run(self.hub.call(device_id, tool, {"audio": base64.b64encode(pcm).decode(),
                                                           "language": language, "hotwords": hotwords},
                                         timeout=timeout), timeout + 5)
        return " ".join(c.get("text", "") for c in content or [] if c.get("type") == "text").strip()

    def tts_devices(self):
        """Devices whose manifest offers a voice (a tool with _meta aurora/service = "tts"; pc/tts_engine.py)."""
        out = []
        for did, rec in list(self.hub.devices.items()):
            if rec.get("revoked"):
                continue
            for t in (rec.get("manifest") or {}).get("tools", []):
                meta = t.get("_meta") or {}
                if meta.get("aurora/service") == "tts":
                    info = meta.get("aurora/tts") or {}
                    out.append({"id": did, "name": rec.get("name") or did, "tool": t["name"],
                                "label": info.get("label") or "", "device": info.get("device") or "",
                                "engine": info.get("engine") or "", "voices": info.get("voices") or [],
                                "online": self.hub.online(did)})
        return out

    def synthesize(self, device_id, text, language, voice, timeout=60):
        """Speech on a device that offers it: (pcm, rate, channels)."""
        import base64
        import tts
        tool = next((d["tool"] for d in self.tts_devices() if d["id"] == device_id), None)
        if tool is None:
            raise RuntimeError(f"{device_id} offers no voice")
        content = self.run(self.hub.call(device_id, tool, {"text": text, "language": language, "voice": voice or ""},
                                         timeout=timeout), timeout + 5)
        for c in content or []:
            if c.get("type") == "audio" and c.get("data"):
                return tts.from_wav(base64.b64decode(c["data"]))
        err = " ".join(c.get("text", "") for c in content or [] if c.get("type") == "text")
        raise RuntimeError(err or "no audio")

    def voice_pcs(self):
        """Devices whose voice Aurora's settings manage (a tool with _meta aurora/service = "voice_admin",
        pc/adplink.py): [{"id", "name", "tool", "online"}]."""
        out = []
        for did, rec in list(self.hub.devices.items()):
            if rec.get("revoked"):
                continue
            for t in (rec.get("manifest") or {}).get("tools", []):
                if (t.get("_meta") or {}).get("aurora/service") == "voice_admin":
                    out.append({"id": did, "name": rec.get("name") or did, "tool": t["name"],
                                "online": self.hub.online(did)})
        return out

    def voice_admin(self, device_id, args, timeout=20):
        """One call to a device's voice_admin: the status (a dict), or a sample ({"audio", "mime"})."""
        import json
        tool = next((d["tool"] for d in self.voice_pcs() if d["id"] == device_id), None)
        if tool is None:
            raise RuntimeError(f"{device_id} has no voice to manage")
        content = self.run(self.hub.call(device_id, tool, args, timeout=timeout), timeout + 5) or []
        for c in content:
            if c.get("type") == "audio" and c.get("data"):
                return {"audio": c["data"], "mime": c.get("mimeType") or "audio/wav"}
        text = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
        try:
            return json.loads(text)
        except ValueError:
            raise RuntimeError(text or "no answer") from None

    def voice_device(self, device_id):
        """A device with a microphone or a speaker: one of the hub's satellites."""
        a = self.hub.audio(device_id)
        return self.has(device_id) and bool(a["in"] or a["out"])

    # devices as MCP servers, arms and satellites -----------------------------------------------

    def _changed(self, device_id):
        rec = self.hub.devices.get(device_id)
        h = mcphost.host()
        arms = getattr(self.state, "arms", None)
        if rec is None or rec.get("revoked") or not rec.get("manifest"):
            if device_id in h.names() and h.config.get(device_id, {}).get("adp"):
                h.remove(device_id)
            if arms is not None and (arms.info.get(device_id) or {}).get("adp"):
                arms.adp_forget(device_id)
            import panels
            if panels.BOARD:
                panels.BOARD.forget(device_id)          # its panels leave the screen
            sat = self.state.sats.get(device_id)
            if sat is not None:
                sat.sink = None
            return
        if device_id in h.names() and not h.config.get(device_id, {}).get("adp"):
            log.warning("ADP device %s has the name of another server; its tools are not offered", device_id)
            return
        pc = self.is_pc(device_id)
        names = {r.get("uri") for r in rec["manifest"].get("resources", [])}
        h.add(device_id, DeviceServer(self, device_id),
              {"expose": "always", "adp": True, "context": "aurora://context" in names, "arm": pc, "pc": pc})
        if pc and arms is not None:
            arms.adp_update(device_id, {"name": rec["name"], "kind": "pc",
                                        "tools": rec["manifest"].get("tools", [])})
        if self.voice_device(device_id):
            sat = self.state.sat(device_id)
            sat.sink = lambda ev, d=device_id: self._to_device(d, ev)
        if rec.get("kind") == "phone" and self.hub.online(device_id) and getattr(self.state, "phone_held", None):
            # announcements kept while the phone app was away (an iPhone connects when it moves or is opened)
            for text in self.state.take_phone_held():
                self.soon(self.hub.say(device_id, text))
            if self.hub.online(device_id):
                sat.polled_at = time.time()

    def _to_device(self, device_id, ev):
        """An event hub.py queued for a satellite, sent to the ADP device instead."""
        if ev.get("hush"):
            self.soon(self.hub.hush(device_id))
        elif ev.get("say") or ev.get("audio"):
            self.soon(self.hub.say(device_id, ev.get("say") or "", ev.get("audio"), bool(ev.get("interim")),
                                   ev.get("show")))

    def wake_for_call(self, device_id):
        """A tool call on a device that is not connected: a PC is woken (Wake-on-LAN) and the request kept, like
        an old-style arm. None when it came up, else the text for the brain."""
        arms = getattr(self.state, "arms", None)
        if not (self.is_pc(device_id) and arms is not None):
            return f"{device_id} is not connected now."
        import arms as arms_mod
        err = arms.wake(device_id, arms_mod.CALL_WAIT_S)
        if not err:
            deadline = time.time() + 10           # connected: give it a moment to send its manifest
            while not self.hub.online(device_id) and time.time() < deadline:
                time.sleep(0.5)
            return None
        kept = self.state.keep_for(device_id)
        return err + (". The user's request is kept: it runs by itself when the PC is up and its answer is "
                      "announced. Tell the user that in one short sentence and do not call this PC's tools again "
                      "now." if kept else "")

    # from devices ------------------------------------------------------------------------------

    async def _ask(self, device_id, text, via, opts):
        h = self.state
        heard = None
        t0 = time.monotonic()
        stt_ms = None
        if opts.get("audio") is not None:
            # A spoken request the device could not recognise itself (the ESP32 satellite): it must follow a
            # granted wake, like the old /api/hub/utterance.
            if not h.session_ok(opts.get("session") or "", device_id):
                log.info("spoken ask from %s without a granted session: ignored", device_id)
                return {"text": "", "heard": ""}
            heard = text = (await self._off_loop(h.transcribe, opts["audio"], device_id) or "").strip()
            stt_ms = (time.monotonic() - t0) * 1000
            log.info("ADP %s: heard %r", device_id, heard)
            if not heard:
                h.live.phase(device_id, "idle")
                return {"text": "", "heard": ""}
        t_brain = time.monotonic()

        def answer():
            r, _ = h.ask(text, device_id, bool(opts.get("followup")), opts.get("image"))
            return r, h.take_speak_here()      # the same thread: the speak_reply choice is kept per thread
        reply, here = await self._off_loop(answer)
        brain_ms = (time.monotonic() - t_brain) * 1000
        spoken = bool(reply and (opts.get("speak") or here))
        out = {"text": reply or "", "audio": None}
        if heard is not None:
            out["heard"] = heard
        if spoken and self.hub.audio_after(device_id):
            # The text goes to the device now; the voice follows in sentence groups (ADP audio.out.queue).
            out["audio_parts"] = self._parts(lambda: h.tts_parts(reply, device_id),
                                             lambda engine, tts_ms, first_ms: h.voice_turn_log(
                                                 "adp_ask", device_id, stt_ms, brain_ms, tts_ms,
                                                 (time.monotonic() - t0) * 1000, engine, first_ms))
            return out
        if spoken:
            def speak():
                return h.tts_wav(reply, device_id), h.tts_last()
            out["audio"], (engine, tts_ms) = await self._off_loop(speak)
        else:
            engine, tts_ms = "-", None
            if reply:
                h.live.phase(device_id, "idle")
        if via == "voice" or spoken:
            h.voice_turn_log("adp_ask", device_id, stt_ms, brain_ms, tts_ms, (time.monotonic() - t0) * 1000, engine)
        return out

    async def _parts(self, make, done=None):
        """A blocking generator of (base64 WAV, engine) from hub.py, as an async iterator of the WAVs; done(engine,
        tts ms, first audio ms) when it is through."""
        t0 = time.monotonic()
        gen = await self._off_loop(make)
        end = object()
        engines, first = [], None
        while True:
            item = await self._off_loop(next, gen, end)
            if item is end:
                break
            audio, engine = item
            engines.append(engine)
            if first is None:
                first = (time.monotonic() - t0) * 1000
            yield audio
        if done is not None:
            done("+".join(dict.fromkeys(engines)) or "failed", (time.monotonic() - t0) * 1000, first)

    def audio_after(self, device_id):
        """A connected device that takes its spoken answers and announcements in parts after the text."""
        return self.has(device_id) and self.hub.online(device_id) and self.hub.audio_after(device_id)

    def say_then_audio(self, device_id, text, show, make):
        """An announcement on such a device: the text (its notification) at once, the voice as it is made."""
        log.info("say on %s: text now, voice after it", device_id)
        self.soon(self.hub.say_parts(device_id, text, self._parts(make), show))

    async def _wake(self, device_id, score, level, active, barge=False):
        session = await self._off_loop(self.state.wake, device_id, score, level, active, barge)
        return {"go": bool(session), "session": session}

    def _phase(self, device_id, phase):
        self.state.live.phase(device_id, phase)

    def _settings(self, device_id, values):
        """The device's own settings changed (its page, or Aurora's card)."""
        arms = getattr(self.state, "arms", None)
        if self.is_pc(device_id) and arms is not None:
            arms.adp_update(device_id, {"audio": {"mic": values.get("mic", True) is not False,
                                                  "speaker": values.get("speaker", True) is not False,
                                                  "voice": True}})

    def _event(self, device_id, name, data):
        if name == "state" and self.is_pc(device_id) and isinstance(data, dict):
            self._pc_state(device_id, data)
            return
        log.info("ADP event %s from %s: %s", name, device_id, str(data)[:200])

    def _pc_state(self, device_id, data):
        """Aurora PC's desk state (every 20 s and on change): what the old heartbeat carried."""
        s = self.state.sat(device_id)
        if data.get("idle_s") is not None:
            s.idle_s = float(data["idle_s"])
        if "screen_busy" in data:
            s.screen_busy, s.screen_at = bool(data["screen_busy"]), time.time()
        if isinstance(data.get("waits"), list):
            s.waits = [w for w in data["waits"] if isinstance(w, dict)][:10]
        conn = self.hub._conns.get(device_id)
        addr = conn.remote_address[0] if conn is not None and conn.remote_address else None
        if addr:
            s.addr = addr
        arms = getattr(self.state, "arms", None)
        if arms is not None:
            arms.adp_update(device_id, {k: v for k, v in {
                "addr": addr, "mac": data.get("mac"), "primary": bool(data.get("primary")),
                "wake": data.get("wake"), "plugins": data.get("plugins"),
                "name": data.get("name")}.items() if v is not None})

    def _notify(self, device_id, title, text):
        rec = self.hub.devices.get(device_id) or {}
        if rec.get("level") == 2 or not title:
            # Aurora PC's plugins, and a device's own later result without a title (the camera found the user),
            # speak as the assistant, where the user talked last.
            self.state.announce(text[:400])
            return
        self.state.announce(f"{rec.get('name') or device_id}: {text}"[:400])

    def _task(self, device_id, msg):
        """A desktop task's news from Aurora PC (adp-v1-level2.md §3)."""
        h, tid, state = self.state, msg.get("task"), msg.get("state")
        if state == "started":
            h.task_started(str(msg.get("goal") or "")[:400], str(msg.get("kind") or "do"), tid, device_id)
        elif state == "progress":
            body = dict(msg.get("agent") or {})
            body.update(task=tid, pc=device_id)
            h.agent_update(body)
        elif state in ("done", "failed", "stopped"):
            text = str(msg.get("text") or "")[:400]

            def deliver():
                said = text
                result = str(msg.get("result") or "")
                if msg.get("summarize") and len(result) > 300:
                    # An agent's long reply (the plugin asked): its outcome said by the model, not a sentence from it.
                    import brain
                    goal = next((t.get("prompt") for t in h.tasks if t.get("id") == tid), "")
                    said = brain.spoken_summary(result, goal, text)
                h.task_finished(said, result, tid)
                if said and msg.get("announce", True):
                    h.announce(said, None, msg.get("show"), task=True)
            threading.Thread(target=deliver, daemon=True).start()

    async def _request(self, device_id, op, args):
        import adp
        import vault
        if op in ("show", "hide"):
            return self._panel(device_id, op, args)
        if op == "redact":
            text, block, seen = vault.zone_screen(str(args.get("text") or ""), str(args.get("window") or ""))
            return {"text": vault.redact(text)[0], "private": block, "zone_seen": seen}
        if op == "vault_names":
            return {"names": [n["name"] for n in vault.vault().names()]}
        if op == "secret":
            return await self._off_loop(self._secret, device_id, args)
        if op == "secret_put":
            return await self._off_loop(self._secret_put, device_id, args)
        if op == "secret_delete":
            return await self._off_loop(self._secret_delete, device_id, args)
        if op == "ticket_key":
            import tickets
            return {"key": tickets.public_b64()}
        if op == "ticket":
            return await self._off_loop(self._ticket, device_id, args)
        if op == "approve":
            return await self._off_loop(self._approve, device_id, args)
        if op == "elevate_policy":
            return await self._off_loop(self._elevate_policy_from_pc, device_id, args)
        if op == "mcp":
            return await self._off_loop(self._mcp, str(args.get("server") or ""), args)
        if op == "stt_hints":
            return await self._off_loop(self.state.stt_hints)
        if op == "live":
            return await self._off_loop(self.state.live_for_app)
        if op == "panel":
            return await self._off_loop(self.state.panel_op, args, device_id)
        if op == "panel_image":
            import base64
            got = self.state.board.image(str(args.get("key") or ""))
            return {"mime": got[1], "b64": base64.b64encode(got[0]).decode()} if got else {"mime": None}
        if op == "agent_stop":
            return await self._off_loop(self.state.stop_task, str(args.get("task") or ""))
        if op == "mic":
            sid, on = str(args.get("id") or ""), bool(args.get("on"))
            threading.Thread(target=self.state.set_mic, args=(sid, on), daemon=True).start()
            return {"ok": True}
        if op == "hush":
            await self._off_loop(self.state.hush, device_id)
            return {"ok": True}
        if op == "forget":
            return {"cleared": await self._off_loop(self.state.forget, device_id)}
        if op == "wait_answer":
            return await self._off_loop(self._wait_answer, args)
        if op == "schedule_update":
            return await self._off_loop(self._schedule_update, args)
        if op == "schedule_remove":
            sched = self.state.scheduler
            return {"ok": bool(sched and await self._off_loop(sched.remove, str(args.get("id") or "")))}
        if op == "ui":
            # a device's own interface in a language (the phone app): its texts from the language packs. `language`
            # is the device's choice; empty = Aurora's language. Aurora's own settings stay on Aurora's page.
            import config
            choice = str(args.get("language") or "")
            avail = lang.aurora_lang.available()
            code = choice if choice in avail else config.get("language", "en")
            return {"language": code, "choice": choice if choice in avail else "", "languages": avail,
                    "strings": lang.aurora_lang.get(code).ui()}
        if op == "stt_sample":
            return await self._off_loop(self._stt_sample, device_id, args)
        raise adp.AdpError("unsupported", op)

    def _wait_answer(self, args):
        """The phone app answers something a PC plugin waits for (the "waiting for you" list): the wait names its
        plugin's "reply" tool, which gets the wait's id and the answer. Only a wait the PC reported can be answered,
        so the phone cannot name a tool of its own."""
        import adp
        wid, answer = str(args.get("id") or ""), str(args.get("answer") or "")
        if not (wid and answer):
            raise adp.AdpError("bad_request", "id and answer")
        pc = str(args.get("pc") or "") or self.state.main_pc()
        s = self.state.sats.get(pc) if pc else None
        w = next((w for w in (getattr(s, "waits", None) or []) if str(w.get("id")) == wid), None)
        if w is None or not w.get("reply") or not w.get("plugin"):
            raise adp.AdpError("bad_request", "nothing to answer with that id")
        r = self.state.pc_tool(f"{w['plugin']}_{w['reply']}", pc, id=wid, answer=answer)
        if r.get("error"):
            raise adp.AdpError("failed", str(r["error"])[:200])
        return {"ok": True}

    def _schedule_update(self, args):
        """The phone app's schedule editor: the same fields as the HUD's (title, do, when, enabled)."""
        import adp
        sched = self.state.scheduler
        if not sched:
            raise adp.AdpError("unsupported", "no scheduler")
        fields = {k: v for k, v in (args.get("fields") or {}).items() if k in ("title", "do", "when", "enabled")}
        try:
            item = sched.update(str(args.get("id") or ""), fields)
        except (ValueError, TypeError, KeyError) as e:
            raise adp.AdpError("bad_request", str(e)) from None
        return {"ok": bool(item), "item": item}

    def _stt_sample(self, device_id, args):
        """A command the device recognised itself (its own microphone): kept for the SPEECH page."""
        import base64
        import speechlog
        pcm = base64.b64decode(str(args.get("audio") or ""))
        ms = args.get("ms")
        cid = speechlog.keep(pcm, str(args.get("text") or ""), device_id,
                             f"{self.state.label(device_id)} · {str(args.get('engine') or '')[:60]}",
                             int(ms) if isinstance(ms, (int, float)) else None)
        return {"kept": bool(cid)}

    FRAME_URI = "aurora://frame"
    FRAME_S = 0.25              # pages share one read per camera in this time

    def camera_for(self, name):
        """The device a video block names: its id, its name or its label, among devices that offer a frame."""
        want = str(name or "").strip().lower()
        cams = [(did, rec) for did, rec in self.hub.devices.items()
                if not rec.get("revoked") and any(r.get("uri") == self.FRAME_URI
                                                  for r in (rec.get("manifest") or {}).get("resources", []))]
        for did, rec in cams:
            names = {did.lower(), str((rec.get("manifest") or {}).get("name") or "").lower(),
                     str(self.state.label(did) or "").lower()}
            if want in names or not want or want in ("camera", "kamera"):
                return did
        return cams[0][0] if len(cams) == 1 else None

    def frame(self, name):
        """{jpeg} or {error, code}: a camera's latest frame (its aurora://frame resource, base64 JPEG)."""
        import base64
        did = self.camera_for(name)
        if did is None:
            return {"error": f"no camera {name!r}", "code": 404}
        cache = self.__dict__.setdefault("_frames", {})
        at, jpeg = cache.get(did, (0, None))
        if jpeg and time.monotonic() - at < self.FRAME_S:
            return {"jpeg": jpeg}
        if not self.hub.online(did):
            return {"error": f"{did} is not connected", "code": 503}
        try:
            text = self.run(self.hub.read(did, self.FRAME_URI, timeout=5), 8)
            jpeg = base64.b64decode(text) if text else None
        except Exception as e:      # noqa: BLE001 - a camera that does not answer now
            return {"error": str(e)[:200], "code": 503}
        if not jpeg:
            return {"error": "no frame", "code": 503}
        cache[did] = (time.monotonic(), jpeg)
        return {"jpeg": jpeg}

    def _panel(self, device_id, op, args):
        """A device's panel on the home screen (docs/SCREEN.md). Aurora PC sends its plugins' panels as
        {plugin, plugin_name, panel}: the panel id is then "<plugin>.<id>" and the sender "PC · plugin"."""
        import panels
        board = panels.BOARD
        if board is None:
            raise RuntimeError("the screen is not running")
        name = self.state.label(device_id)
        plugin = str(args.get("plugin") or "")
        body = args.get("panel") if plugin else args
        if plugin:
            if not re.match(r"^[\w-]{1,30}$", plugin):
                raise ValueError("bad plugin id")
            name = f"{name} · {str(args.get('plugin_name') or plugin)[:30]}"
        if op == "hide":
            pid = str((body or {}).get("id") or "")
            return {"ok": board.hide_from(device_id, f"{plugin}.{pid}" if plugin else pid)}
        if not isinstance(body, dict):
            raise ValueError("a panel is an object")
        if plugin:
            body = {**body, "id": f"{plugin}.{body.get('id')}"}
        return board.show(body, device_id, name)

    def _secret(self, device_id, args):
        """A desktop task asks to type a secret (secret.py type <name>): the secret's own setting decides."""
        import adp
        import vault
        name = str(args.get("name") or "").replace("«secret:", "").strip("» ")
        v = vault.vault()
        value = v.get(name)
        if value is None:
            raise adp.AdpError("failed", f"no secret {name}")
        policy = v.policy(name)
        window = str(args.get("window") or "")[:120]
        log.info("secret %s asked by %s for %s (%s), policy %s", name, device_id, args.get("purpose"),
                 window or "?", policy)
        if policy == "never":
            raise adp.AdpError("denied", f"{name} may not be used from the PC")
        own_key = any(r.get("kind") in ("plugin", "mcp") and r["name"] == name for r in v.names())
        task = str(args.get("task") or "").lower()
        if own_key:
            # A plugin's own key goes to that plugin's own server ("mcp <plugin>", e.g. its API key header), never
            # into a window: the PC starting the fleet plugin was refused its key (2026-11-26).
            if not (task and args.get("purpose") == f"mcp {args.get('task')}" and name.startswith(f"{task}_")):
                raise adp.AdpError("denied", f"{name} is a plugin's own key")
            return {"value": value}
        if self.untrusted_calls.get(device_id):
            policy = "ask"          # the call came after the model read a page, a mail or a screen
        if policy == "ask" and not self._user_says_yes(device_id=device_id, question=
                lang.t("A task on the PC wants to type the secret '{name}' into the “{window}” window. Do you approve?",
                       name=name, window=window) if window else
                lang.t("A task on the PC wants to type the secret '{name}'. Do you approve?", name=name)):
            raise adp.AdpError("denied", "the user did not approve")
        return {"value": value}

    def _secret_put(self, device_id, args):
        """A PC plugin's key the user gave on that PC (an MCP server's API key): kept in the vault under the name
        the PC chose (<plugin>_<key>), so the PC never keeps it on disk."""
        import adp
        import vault
        name, value = str(args.get("name") or ""), str(args.get("value") or "")
        if not value or len(value) > 8000:
            raise adp.AdpError("failed", "empty or too long")
        try:
            vault.vault().set(name, value, "mcp", by=device_id)
        except ValueError as e:
            raise adp.AdpError("failed", str(e)) from None
        log.info("secret %s put by %s", name, device_id)
        return {"name": name}

    def _secret_delete(self, device_id, args):
        """A PC plugin was removed: its keys leave the vault. Only keys that device put itself (secret_put)."""
        import vault
        names = [str(n) for n in (args.get("names") or [])][:50]
        gone = vault.vault().delete_by(names, "mcp", device_id)
        log.info("secrets %s removed by %s", gone, device_id)
        return {"deleted": gone}

    def _ticket(self, device_id, args):
        """A ticket for the PC's elevated helper (docs/adp-v1-level2.md §4), decided here:
        elevate  press Yes on the UAC prompt naming `expect`: the live setting pc_elevate (ask out loud by default)
        type     type a vault secret into an elevated window: the secret's own setting, as for `secret`; the value
                 is sealed to the helper's key from the device's manifest, so the PC app never sees it
        unlock   clear the lock screen: the scope (granted on the card) is the user's yes"""
        import adp
        import tickets
        action = str(args.get("action") or "")
        if action == "elevate":
            expect = str(args.get("expect") or "").strip()[:80]
            if not expect:
                raise adp.AdpError("bad_request", "elevate needs the app's name")
            policy = self.elevate_policy(device_id)
            log.info("elevate ticket for %s: %r (%s)", device_id, expect, policy)
            if policy == "never":
                raise adp.AdpError("denied", "elevating is off (Aurora > settings)")
            if policy != "allow" and not self._user_says_yes(device_id=device_id, question=
                    lang.t("A task on {device} wants to approve administrator rights for “{app}”. Do you approve?",
                           device=self.state.label(device_id), app=expect)):
                raise adp.AdpError("denied", "the user did not approve")
            return tickets.issue(device_id, "elevate", expect=expect)
        if action == "type":
            helper_key = (self.hub.devices.get(device_id, {}).get("manifest") or {}).get("helper_key")
            if not helper_key:
                raise adp.AdpError("failed", "the PC has no elevated helper")
            value = self._secret(device_id, {**args, "purpose": "type into an elevated window"})["value"]
            nonce = tickets.new_nonce()
            return tickets.issue(device_id, "type", nonce=nonce, name=str(args.get("name") or "")[:60],
                                 sealed=tickets.seal_for(helper_key, value, device_id, nonce))
        if action == "unlock":
            log.info("unlock ticket for %s", device_id)
            return tickets.issue(device_id, "unlock")
        raise adp.AdpError("bad_request", f"no ticket action {action!r}")

    # How a PC's elevate tickets are decided, per PC: ask (out loud, the default), allow, never. Kept here, not on
    # the PC: any program on the PC could flip a setting kept there. The PC's page shows it and may change it.
    POLICIES = ("never", "ask", "allow")       # strictest first

    def _policy_file(self):
        return os.path.join(self.folder, "elevate.json")

    def elevate_policy(self, device_id):
        try:
            with open(self._policy_file(), encoding="utf-8") as f:
                p = json.load(f).get(device_id)
        except (OSError, ValueError):
            p = None
        return p if p in self.POLICIES else "ask"

    def set_elevate_policy(self, device_id, policy):
        if policy not in self.POLICIES:
            return {"error": "bad policy"}
        try:
            with open(self._policy_file(), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d[device_id] = policy
        tmp = self._policy_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, self._policy_file())
        log.info("elevate policy for %s: %s", device_id, policy)
        return {"ok": True, "policy": policy}

    def _elevate_policy_from_pc(self, device_id, args):
        """From the PC's page: stricter at once; looser only after the user says yes out loud (a program on the
        PC could ask for this too)."""
        import adp
        want = str(args.get("set") or "")
        now = self.elevate_policy(device_id)
        if not want:
            return {"policy": now}
        if want not in self.POLICIES:
            raise adp.AdpError("bad_request", "bad policy")
        if self.POLICIES.index(want) > self.POLICIES.index(now):
            question = {"ask": "{device} wants to approve its tasks' administrator rights after asking you first. "
                               "Shall I change it?",
                        "allow": "{device} wants to approve its tasks' administrator rights without asking you. "
                                 "Shall I change it?"}[want]
            if not self._user_says_yes(device_id=device_id, question=lang.t(question, device=self.state.label(device_id))):
                raise adp.AdpError("denied", "the user did not approve")
        return self.set_elevate_policy(device_id, want)

    def _user_says_yes(self, question, device_id=None):
        """Ask out loud (where the user is) and wait for a spoken or typed "yes" (hub.confirm_later). A device
        asking for itself while the user works at it is where the question is asked: it went to the camera, where
        the user had last spoken and which does not listen, and nobody could answer (2026-11-19)."""
        key = os.urandom(8).hex()
        done = self._asks[key] = threading.Event()
        try:
            self.state.confirm_later({"type": "adp_yes", "key": key}, question)
            at = self.state.desk()
            self.state.announce(question, sid=device_id if device_id and at == device_id else None)
            return done.wait(SECRET_ASK_S)
        finally:
            self._asks.pop(key, None)

    def _approve(self, device_id, args):
        """A task on a device read outside text and now wants to do something that can harm, which its goal did not
        ask for (pc/task_guard.py): the user decides, out loud. No answer is no."""
        what = lang.t(str(args.get("what") or "do something"))
        question = lang.t("A task on {device} read {sources} and now wants to {what}: {detail}. Do you allow it?",
                          device=self.state.label(device_id), sources=", ".join(lang.t(s.strip()) for s in
                                                      str(args.get("sources") or "outside text").split(",") if s.strip()),
                          what=what, detail=str(args.get("detail") or "")[:140])
        yes = self._user_says_yes(question, device_id=device_id)
        log.info("task on %s after outside text wants to %s: %s", device_id, args.get("what"), "allowed" if yes else "refused")
        return {"ok": bool(yes)}

    def confirmed(self, key):
        """brain.run_confirmed for an "adp_yes" action."""
        ev = self._asks.get(key)
        if ev is None:
            return lang.t("This approval has expired.")
        ev.set()
        return lang.t("OK.")

    def _mcp(self, server, args):
        """One MCP HTTP exchange from a PC task to the hub's memory or a built-in server, as the old
        /api/hub/memory/mcp and /api/hub/mcp/<name> proxies did. Text that comes back is masked."""
        import memory
        import vault
        body = args.get("body")
        if server == "memory":
            headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
            if args.get("session"):
                headers["Mcp-Session-Id"] = str(args["session"])
            if args.get("protocol"):
                headers["MCP-Protocol-Version"] = str(args["protocol"])
            req = urllib.request.Request(memory.URL, data=body.encode() if body else None, headers=headers,
                                         method="DELETE" if args.get("method") == "DELETE" else "POST")
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    code, data, rh = r.status, r.read(), r.headers
            except urllib.error.HTTPError as e:
                code, data, rh = e.code, e.read(), e.headers
            return {"status": code, "body": vault.redact(data.decode("utf-8", "replace"))[0] if data else "",
                    "session": rh.get("Mcp-Session-Id"), "content_type": rh.get("Content-Type") or "application/json"}
        srv = mcphost.BUILTIN.get(server)
        if srv is None:
            import adp
            raise adp.AdpError("failed", f"no MCP server {server}")
        msg = json.loads(body or "{}")
        if "id" not in msg:
            return {"status": 202, "body": ""}
        try:
            result = srv.handle(msg)
        except LookupError as e:
            return {"status": 200, "body": json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                                                       "error": {"code": -32601, "message": f"no method {e}"}})}
        for c in (result or {}).get("content") or []:
            if c.get("type") == "text":
                c["text"] = vault.redact(c["text"])[0]
        return {"status": 200, "body": json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result},
                                                  ensure_ascii=False)}

    def _pending(self, req):
        log.info("ADP pairing request: %s (%s) from %s, code %s", req["name"], req["kind"], req["source"], req["code"])

    # the admin page ----------------------------------------------------------------------------

    def status(self):
        devices = [{**d, "elevate": self.elevate_policy(d["device_id"])} if d.get("kind") == "pc" else d
                   for d in self.hub.device_list()]
        return {"port": self.hub.port, "pending": self.hub.pending(), "devices": devices}

    def approve(self, pair_id, device_id=None, scopes=None):
        import adp
        from adp.pairing import suggest_id
        req = self.hub.desk.get(pair_id)
        if req is None:
            return {"error": "This pairing request is gone (it may have expired)."}
        arms = getattr(self.state, "arms", None)
        if not device_id and req.kind in ("pc", "camera") and arms is not None:
            # A PC or camera moving to ADP takes its old arm's place (its id, so tool names stay "pc__...",
            # "camera__look" and the feature switches keep their keys)
            old = next((sid for sid in arms.ids(req.kind) if not arms.info[sid].get("adp")), None)
            if old and old not in self.hub.devices:
                arms.remove(old)
                device_id = old
                log.info("ADP %s takes the place of the old arm %s", req.kind, old)
        taken = set(self.hub.devices) | set(mcphost.host().names())
        try:
            did = self.hub.approve(pair_id, device_id or suggest_id(req.kind, taken), scopes)
        except adp.PairingError as e:
            return {"error": str(e)}
        log.info("ADP device %s approved", did)
        return {"ok": True, "device_id": did}

    def reject(self, pair_id):
        self.hub.reject(pair_id)
        return {"ok": True}

    def revoke(self, device_id):
        if device_id not in self.hub.devices:
            return {"error": "no such device"}
        self.run(self.hub.revoke(device_id), 15)
        return {"ok": True}

    def forget(self, device_id):
        self.hub.forget(device_id)
        return {"ok": True}

    def set_tool(self, device_id, tool, permission):
        rec = self.hub.devices.get(device_id)
        if rec is None or permission not in ("allow", "ask", "deny"):
            return {"error": "bad request"}
        rec.setdefault("tools", {})[tool] = permission
        self.hub._save()
        self._changed(device_id)
        return {"ok": True}

    def grant(self, device_id, scopes, on=True):
        """Scopes a paired device asked for later (Aurora PC's ticket:elevate / ticket:unlock), given on its card."""
        import adp
        try:
            return {"ok": True, "scopes": self.run(self.hub.grant(device_id, scopes, on), 10)}
        except adp.AdpError as e:
            return {"error": str(e)}

    def set_prefs(self, device_id, listen=None, speak=None):
        import adp
        try:
            self.run(self.hub.set_prefs(device_id, listen, speak), 10)
        except adp.AdpError as e:
            return {"error": str(e)}
        return {"ok": True}

    def configure(self, device_id, values):
        """The user changed a device setting on Aurora's card: the device applies it and reports back."""
        if not self.hub.online(device_id):
            return {"error": "The device is offline; its settings can be changed while it is on."}
        schema = ((self.hub.devices.get(device_id) or {}).get("manifest") or {}).get("settings") or {}
        known = set((schema.get("properties") or {}))
        values = {k: v for k, v in (values or {}).items() if k in known}
        if not values:
            return {"error": "no such setting"}
        self.run(self.hub.configure(device_id, values), 10)
        return {"ok": True}


def start(hub_state, state_dir, name="Aurora", server_names=()):
    """Start ADP next to the hub. A missing adp package or a busy port leaves the hub running without it."""
    global BRIDGE
    try:
        BRIDGE = Bridge(hub_state, os.path.join(state_dir, "adp"), name, server_names)
        BRIDGE.start()
        log.info("ADP devices on port %s", BRIDGE.hub.port)
    except Exception as e:      # noqa: BLE001
        log.error("ADP is not available: %s", e)
        BRIDGE = None
    return BRIDGE
