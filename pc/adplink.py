"""Aurora PC on ADP: Level 2 device (docs/adp-v1.md, docs/adp-v1-level2.md).

One channel to the hub carries everything. The old shared hub key, heartbeat, /mcp and /pair are gone:
- the plugins' tools become the device's tools, with their MCP schemas (set_tools); risk comes from the
  capabilities a tool needs; power tools ask first unless the user turned that off here;
- aurora://context, skills and features are resources the hub reads;
- the capabilities and the voice settings are device settings: shown and changed here and on Aurora's card;
- the desk state (idle, MAC, Wake-on-LAN, plugins) is the "state" event, every 20 s and on change;
- voice: the wake word, the spoken request and the replies go over the channel (voice.py keeps its hub_call
  shape through voice_call);
- the local broker (/local/v1/*) answers this PC's other processes (broker.py).
"""

import json
import logging
import os
import queue
import re
import secrets
import threading

import adp
import broker
import lang

# A wait's fields sent to the hub: what it is, where it is answered, its own id and the tool that answers it.
WAIT_KEYS = ("id", "kind", "text", "app", "plugin", "reply", "at")
log = logging.getLogger("adplink")
LABEL_RE = re.compile(r"«secret:([\w.-]+)»")
WANTS = ["listen", "notify", "task", "redact", "vault_names", "secret:use", "mcp:memory"]
# What a tool may do, by the capabilities it needs (plugin.json "tools"); the highest wins.
RISK = {"power": "high", "shell": "medium", "files": "medium", "system": "medium", "input": "medium",
        "messages": "medium", "apps": "medium"}
ORDER = {"low": 0, "medium": 1, "high": 2}
VOICE_KEYS = {"wake_threshold": "Wake threshold", "followup_s": "Follow-up listening (s)",
              "max_command_s": "Longest command (s)", "end_silence_s": "End silence (s)"}
STATE_S = 20
STT_TOOL = "stt_transcribe"     # a service for Aurora (docs/adp-v1-level2.md): hidden from the assistant
HINTS_S = 300


def _screen_busy(home):
    """A task has the mouse and keyboard now (ui_lock.py: its lock taken within the lease). Several tasks run at
    once; only their clicks and typing take turns, and the assistant's own desk tools wait for that."""
    import json as _json
    import time as _time
    try:
        lock = _json.loads((home / "ui.lock").read_text(encoding="utf-8"))
        return _time.time() - float(lock.get("at") or 0) < 120
    except (OSError, ValueError):
        return False


def mcp_risk(tool):
    """Risk of a tool from an MCP server someone else wrote, from its MCP annotations: only reading is allowed
    freely; one that changes things asks first, one that deletes or cannot be undone is high; none said: asks.
    A tool the plugin's plugin.json lists under "read_only" reads only, whatever its server says (an MCP server
    that sets no annotations would otherwise ask "shall I read it?" before every read)."""
    ann = tool.get("annotations") or {}
    if ann.get("readOnlyHint") is True or (tool.get("_meta") or {}).get("aurora/read_only") is True:
        return {"risk": "low", "confirm": False}
    if ann.get("destructiveHint") is False:
        return {"risk": "medium", "confirm": True}
    return {"risk": "high" if ann.get("destructiveHint") is True else "medium", "confirm": True}


def _unmask(value, found):
    if isinstance(value, str):
        return LABEL_RE.sub(lambda m: found.get(m.group(1), m.group(0)), value)
    if isinstance(value, dict):
        return {k: _unmask(v, found) for k, v in value.items()}
    if isinstance(value, list):
        return [_unmask(v, found) for v in value]
    return value


# Aurora's settings manage this PC's voice through this tool (a service for the hub, not one for the assistant):
# {"op": "status"} -> the engines, the voices, the choices; {"op": "apply", "change": {...}} the same changes as
# the PC's Voice page; {"op": "sample", "voice", "language"} -> audio.
VOICE_ADMIN = {"name": "voice_admin", "description": "Aurora's settings: this PC's voice engines and voices.",
               "inputSchema": {"type": "object", "properties": {
                   "op": {"type": "string", "enum": ["status", "apply", "sample"]},
                   "change": {"type": "object"}, "stt": {"type": "object"},
                   "voice": {"type": "string"}, "language": {"type": "string"}, "text": {"type": "string"}}},
               "risk": "low", "confirm": False,
               "_meta": {"aurora/service": "voice_admin"}}

class Link:
    def __init__(self, agent):
        self.a = agent
        cfg = agent.CFG
        self.inbox = queue.Queue(maxsize=50)      # say / hush for voice.py's event loop
        self.local_key = secrets.token_urlsafe(32)
        self._state_sent = None
        self._hints = (0.0, {})
        self._kick = threading.Event()
        self.listen = None                          # Aurora's "Listen" for this PC (None: not heard yet)
        voice = cfg.get("voice", True)
        self.dev = adp.Device(
            kind="pc", name=cfg["name"], ui=f"http://127.0.0.1:{cfg['port']}/", sw=f"aurora-pc {agent.VERSION}",
            store=adp.store.FileStore(agent.HOME / "adp"), wants=WANTS, level=2, place=cfg.get("place") or "",
            audio={"in": {"wake": "local", "stt": "local", "barge_in": True, **self._wake_in(cfg)},
                   "out": {"plays": ["wav"]}}
            if voice else None)
        d = self.dev
        d.event("state", "The desk: idle seconds, MAC, Wake-on-LAN, plugins")
        d.resource("aurora://context", "Always-known text about this PC and its plugins", agent.context_text)
        d.resource("aurora://skills", "Skills of the running plugins",
                   lambda: json.dumps(agent.PLUGINS.skills(), ensure_ascii=False))
        d.resource("aurora://features", "Feature cards of the running plugins",
                   lambda: json.dumps(agent.PLUGINS.features(), ensure_ascii=False))
        d.settings(self.schema(), self.values, self.apply)
        d.on_say = self._say
        d.on_action = self._panel_action
        d.on_hush = lambda: self._to_voice({"hush": True})
        d.on_aurora = self._aurora
        d.on_status = self._status
        d.on_unpaired = lambda: log.info("unpaired from the hub")
        broker.DIRECT = self.local

    def _panel_action(self, panel, button, label):
        """A button on a panel one of this PC's plugins showed ("<plugin>.<id>"): back to that plugin."""
        pid, _, own = panel.partition(".")
        p = next((x for x in self.a.PLUGINS.running() if x.id == pid), None)
        if p is None or not own:
            return
        try:
            p.request("aurora/action", {"panel": own, "button": button, "label": label}, 10)
        except RuntimeError as e:
            log.info("panel action for %s: %s", pid, e)

    @staticmethod
    def _wake_in(cfg):
        """The wake word engine's format and its own words, for the hub (docs/adp-v1.md §7.4.1): it hands over a
        word's model in that format, and tells the user when a word cannot work here."""
        try:
            import voice
            eng = voice.wake_engine((cfg.get("voice_cfg") or {}).get("wake_engine"))
            out = {"wake_formats": [eng.FORMAT]} if getattr(eng, "FORMAT", None) else {}
            if hasattr(eng, "words"):
                out["wake_words"] = list(eng.words())
            return out
        except Exception as e:      # noqa: BLE001 - the voice is optional
            log.info("wake word engine: %s", e)
            return {}

    def _fetch_wake(self, model):
        """The hub's model of the chosen wake word, into <AURORA_HOME>/wakewords (the voice loop picks it up)."""
        if model.get("name") in self._wake_in(self.a.CFG).get("wake_words", []):
            return                                  # built in here (Aurora's own "Hey Aurora")
        try:
            paths = self.dev.wake_model(self.a.HOME / "wakewords", model.get("name"), model.get("format"))
            log.info("wake word model %s: %s", model.get("name"), ", ".join(p.name for p in paths))
        except Exception as e:      # noqa: BLE001
            log.warning("wake word model %s not fetched: %s", model.get("name"), e)

    def _aurora(self, prefs):
        """Aurora's switches for this PC; the wake word is the one chosen in Aurora's settings for every device."""
        log.info("Aurora's switches for this PC: %s", prefs)
        a, word = self.a, str(prefs.get("wake_word") or "")
        if isinstance(prefs.get("listen"), bool):
            self.listen = prefs["listen"]           # muted on Aurora's screen: the voice loop stops hearing
        if prefs.get("language"):
            # Aurora's language, changed in its settings: speech recognition, messages and the plugins follow now
            # (the speech hints carry it too, but only when they are next asked for).
            lang.set_code(str(prefs["language"]))
            self._hints = (0.0, self._hints[1])
        if word and (a.CFG.get("voice_cfg") or {}).get("wake_word") != word:
            a.CFG.setdefault("voice_cfg", {})["wake_word"] = word      # right from the start next time too
            a.save_config()
        model = prefs.get("wake_model")
        if word and isinstance(model, dict) and model.get("name") == word:
            # a word added on Aurora's settings: its model comes from the hub (a thread: this runs in ADP's loop)
            threading.Thread(target=self._fetch_wake, args=(model,), name="wake-model", daemon=True).start()
        if word and a.VOICE is not None:
            a.VOICE.cfg["wake_word"] = word                            # the voice loop loads the new model

    def _status(self, st):
        log.info("ADP: %s %s", st["state"], st.get("error") or "")
        if st["state"] == "connected":
            self._kick.set()                        # the hub hears the desk state at once
            self.a.PLUGINS.start_waiting()          # keys from the vault can be had now
            # Aurora's language before the first voice command: the hints carry it (not on this thread, which
            # reads the channel the answer comes back on).
            self._hints = (0.0, self._hints[1])
            threading.Thread(target=self.stt_hints, name="adp-hints", daemon=True).start()
        if st.get("hub") and self.a.VOICE is not None:
            self.a.VOICE.name = st["hub"]           # the assistant's name, as the hub calls itself

    # starting ---------------------------------------------------------------------------------

    def start(self):
        (self.a.HOME / broker.KEY_FILE).write_text(self.local_key)
        self._task_mcp_config()
        self.refresh_tools()
        try:
            self.helper_changed()
        except Exception as e:      # noqa: BLE001
            log.warning("elevated helper: %s", e)
        threading.Thread(target=self.dev.run, name="adp", daemon=True).start()
        threading.Thread(target=self._states, name="adp-state", daemon=True).start()

    def _task_mcp_config(self):
        """Desktop tasks reach the hub's memory through the broker, with this start's key."""
        path = self.a.HOME / "mcp.json"
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cfg = {}
        # A server behind the privacy filter (windows-mcp) runs on this app's Python and code wherever it is now
        # (Program Files once installed).
        exe = self.a.pathlib.Path(self.a.sys.executable)
        py = str(exe.with_name("python.exe")) if os.name == "nt" else str(exe)
        for srv in cfg.setdefault("mcpServers", {}).values():
            args = srv.get("args") if isinstance(srv, dict) else None
            if args and str(args[0]).replace("\\", "/").endswith("/mcp_privacy.py"):
                srv["command"], args[0] = py, str(self.a.APP / "mcp_privacy.py")
        cfg.setdefault("mcpServers", {})["memory"] = {
            "type": "http", "url": broker.url("mcp/memory"), "headers": {"Authorization": f"Bearer {self.local_key}"}}
        path.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")

    # tools ------------------------------------------------------------------------------------

    def refresh_tools(self):
        """The plugins' tools as the device's tools (after a plugin or capability changed)."""
        self.dev.settings(self.schema(), self.values, self.apply)     # plugins added or removed: the card follows
        confirm_power = self.a.CFG.get("confirm_power", True)
        specs = []
        for t in self.a.PLUGINS.tools():
            meta = t.get("_meta") or {}
            caps = meta.get("aurora/caps") or []
            if meta.get("aurora/builtin", True) or caps:
                risks = {**getattr(self.a.PLUGINS, "custom_risks", dict)(), **RISK}
                risk = max((risks.get(c, "low") for c in caps), key=ORDER.get, default="low")
                specs.append({**t, "risk": risk, "confirm": bool(confirm_power and "power" in caps)})
            else:
                specs.append({**t, **mcp_risk(t)})
        stt = self.stt_service()
        if stt:
            specs.append(stt)
        voice = self.a.TTS.service() if getattr(self.a, "TTS", None) is not None else None
        if voice:
            specs.append(voice)
        if getattr(self.a, "TTS", None) is not None:
            specs.append(VOICE_ADMIN)
        try:
            self.dev.set_tools(specs, self._call)
        except ValueError as e:
            log.error("a plugin tool cannot be offered: %s", e)
        self._kick.set()

    def stt_service(self):
        """The speech recognition this PC offers Aurora, when its engine is ready and the user allows it."""
        eng = getattr(self.a, "STT", None)
        if eng is None or not eng.ready() or not (self.a.CFG.get("stt") or {}).get("offer", True):
            return None
        import aurora_stt
        st = eng.status()
        return {"name": STT_TOOL, "description": "Speech to text for Aurora: 16 kHz mono s16le audio, base64.",
                "inputSchema": {"type": "object", "properties": {
                    "audio": {"type": "string"}, "language": {"type": "string"}, "hotwords": {"type": "string"}},
                    "required": ["audio"]},
                "risk": "low", "confirm": False,
                "_meta": {"aurora/service": "stt",
                          "aurora/stt": {"device": st["device"], "model": st["model"], "gpu": st.get("gpu"),
                                         "label": aurora_stt.describe(st)}}}

    def _transcribe(self, args):
        import base64
        pcm = base64.b64decode(str(args.get("audio") or ""))
        text = self.a.STT.transcribe(pcm, str(args.get("language") or lang.L().code), str(args.get("hotwords") or ""))
        return [{"type": "text", "text": text}]

    def stt_hints(self):
        """Aurora's language and the words it wants recognised (its name, the user's, devices, people)."""
        import time
        at, hints = self._hints
        if time.monotonic() - at < HINTS_S and hints:
            return hints
        try:
            hints = self.dev.request("stt_hints", {}, 5) if self.dev.connected else hints
        except Exception as e:      # noqa: BLE001 - the hub is away: the last ones do
            log.debug("stt hints: %s", e)
        self._hints = (time.monotonic(), hints or {})
        if (hints or {}).get("language"):
            lang.set_code(hints["language"])
        return hints or {}

    def stt_sample(self, pcm, text, ms, engine):
        """A command recognised here, sent to the hub's speech log in the background (the hub decides to keep it)."""
        import base64
        import threading

        def send():
            try:
                if self.dev.connected:
                    self.dev.request("stt_sample", {"audio": base64.b64encode(pcm).decode(), "text": text,
                                                    "ms": ms, "engine": engine}, 15)
            except Exception as e:      # noqa: BLE001 - measuring only
                log.debug("stt sample: %s", e)
        threading.Thread(target=send, name="stt-sample", daemon=True).start()

    def _voice_admin(self, args):
        """Aurora's settings (the Voice page on the hub) see and change this PC's voice through here."""
        import base64
        import json
        op = str(args.get("op") or "status")
        if op == "apply":
            self.a.tts_apply(dict(args.get("change") or {}))
            if isinstance(args.get("stt"), dict) and self.a.STT is not None:
                self.apply({f"stt_{k}": v for k, v in args["stt"].items() if k in ("offer", "device", "model")})
                self.settings_changed()
        if op == "sample":
            wav = self.a.tts_sample(str(args.get("voice") or ""), str(args.get("language") or lang.L().code),
                                    str(args.get("text") or ""))
            mime = "audio/ogg" if wav[:4] == b"OggS" else "audio/wav"
            return [{"type": "audio", "data": base64.b64encode(wav).decode(), "mimeType": mime}]
        st = self.a.tts_state() or {}
        st = {k: v for k, v in st.items() if k != "voices"}
        engine = st.get("engine") or (st.get("cfg") or {}).get("engine") or ""
        st["voices"] = [{k: v.get(k) for k in ("id", "name", "gender", "lang", "kind")}
                        | {"preview": bool((v.get("previews") or {}).get(engine))}
                        for v in (self.a.TTS.voices(engine) if engine else [])]
        st["stt"] = self.a.stt_state()
        return [{"type": "text", "text": json.dumps(st, ensure_ascii=False, default=str)}]

    def _takes_confirmed(self, name):
        pid, _, tool = name.partition("_")
        for p in self.a.PLUGINS.running():
            if p.id == pid:
                t = next((t for t in p.tools if t.get("name") == tool), {})
                return "confirmed" in ((t.get("inputSchema") or {}).get("properties") or {})
        return False

    def _call(self, name, args, info):
        if name == STT_TOOL:
            return self._transcribe(args)
        if name == VOICE_ADMIN["name"]:
            return self._voice_admin(args)
        if name == "tts_synthesize":
            import base64
            wav = self.a.TTS.say(str(args.get("text") or ""), str(args.get("language") or lang.L().code),
                                 str(args.get("voice") or "") or None)
            return [{"type": "audio", "data": base64.b64encode(wav).decode(), "mimeType": "audio/wav"}]
        if info.secrets:
            args = _unmask(args, info.secrets)
        # A tool's own "confirmed" (shutdown) is the user's yes as the hub saw it, never a value in the arguments.
        args = {k: v for k, v in (args or {}).items() if k != "confirmed"}
        if info.confirmed and self._takes_confirmed(name):
            args["confirmed"] = True
        r = self.a.PLUGINS.call(name, args)
        if r.get("isError"):
            raise RuntimeError(" ".join(c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text")
                               or "the tool failed")
        return r.get("content") or []

    # settings (shown here and on Aurora's card) ------------------------------------------------

    def schema(self):
        every = {**self.a.CAPABILITIES, **self.a.PLUGINS.custom_capabilities()}
        props = {cid: {"type": "boolean", "title": title, "description": summary}
                 for cid, (title, summary, _) in every.items()}
        props["confirm_power"] = {"type": "boolean", "title": "Ask before shutting down or sleeping",
                                  "description": "Aurora asks you before it shuts down or sleeps this PC"}
        if self.a.CFG.get("voice", True):
            for k, title in VOICE_KEYS.items():
                props[k] = {"type": "number", "title": title}
        if getattr(self.a, "STT", None) is not None:
            props["stt_offer"] = {"type": "boolean", "title": "Do speech recognition for Aurora",
                                  "description": "Speech from the camera and other devices is turned into text on this PC"}
            props["stt_device"] = {"type": "string", "title": "Speech recognition hardware", "enum": ["auto", "cuda", "cpu"],
                                   "enumNames": ["Automatic", "Graphics card", "Processor"]}
            # the sizes as a list (typing "small" by hand was the only way); a model of one's own stays in it
            sizes = ["auto", "large-v3-turbo", "large-v3", "medium", "small", "base", "tiny"]
            mine = str((self.values() or {}).get("stt_model") or "auto")
            props["stt_model"] = {"type": "string", "title": "Speech recognition model",
                                  "description": "Bigger hears better and needs more: large-v3-turbo wants a graphics card",
                                  "enum": sizes + ([mine] if mine not in sizes else []),
                                  "enumNames": ["Automatic", "large-v3-turbo (best, graphics card)", "large-v3", "medium",
                                                "small (fast, processor)", "base", "tiny"] + ([mine] if mine not in sizes else [])}
        props.update(self._plugin_schema())
        return {"type": "object", "properties": props}

    # Plugins on Aurora's card: "plugin:<id>" switches one on or off, "plugin:<id>:<key>" is one of its settings.
    # Keys (API keys) are not here: they are typed on this PC's page or kept in the vault on the hub.
    SIMPLE = ("boolean", "string", "number", "integer")

    def _plugin_schema(self):
        props = {}
        P = self.a.PLUGINS
        for pid, (m, _, _) in sorted(P.found.items()):
            name = m.get("name") or pid
            props[f"plugin:{pid}"] = {"type": "boolean", "title": f"Plugin: {name}",
                                      "description": str(m.get("summary") or "")[:160]}
            for k, spec in ((m.get("settings") or {}).get("properties") or {}).items():
                if isinstance(spec, dict) and (spec.get("type") in self.SIMPLE or spec.get("enum")):
                    props[f"plugin:{pid}:{k}"] = {kk: spec[kk] for kk in ("type", "enum", "enumNames", "minimum",
                                                                          "maximum", "description") if kk in spec}
                    props[f"plugin:{pid}:{k}"]["title"] = f"{name} · {spec.get('title') or k}"
        return props

    def _plugin_values(self):
        out = {}
        P = self.a.PLUGINS
        for pid, (m, folder, _) in P.found.items():
            out[f"plugin:{pid}"] = bool(P.enabled(pid))
            proc = P.procs.get(pid) or self.a.PluginProc(pid, m, folder)
            for k, v in proc.settings().items():
                out[f"plugin:{pid}:{k}"] = v
        return out

    def _apply_plugin(self, key, v):
        """One plugin switch or setting from Aurora's card. Returns the plugin to start again, or None."""
        a, P = self.a, self.a.PLUGINS
        _, pid, *rest = key.split(":", 2)
        if pid not in P.found:
            return None
        entry = a.CFG["plugins"].setdefault(pid, {})
        if not rest:
            entry["enabled"] = bool(v)
        else:
            spec = ((P.found[pid][0].get("settings") or {}).get("properties") or {}).get(rest[0])
            if not isinstance(spec, dict) or (spec.get("enum") and v not in spec["enum"]):
                return None
            if spec.get("type") == "boolean":
                v = bool(v)
            elif spec.get("type") in ("number", "integer"):
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    try:
                        v = float(v)
                    except (TypeError, ValueError):
                        return None
                v = int(v) if spec["type"] == "integer" else v
            else:
                v = str(v)[:500]
            entry.setdefault("settings", {})[rest[0]] = v
        a.save_config()
        return pid

    def values(self):
        a = self.a
        out = {c["id"]: c["on"] for c in a.capabilities_state()}
        out.update(self._plugin_values())
        out["confirm_power"] = bool(a.CFG.get("confirm_power", True))
        if a.VOICE is not None:
            out.update({k: a.VOICE.cfg.get(k) for k in VOICE_KEYS})
        if getattr(a, "STT", None) is not None:
            stt = {**a.DEFAULTS["stt"], **(a.CFG.get("stt") or {})}
            out.update(stt_offer=bool(stt["offer"]), stt_device=stt["device"], stt_model=stt["model"])
        return out

    def apply(self, changed):
        a = self.a
        caps = {c["id"] for c in a.capabilities_state()}
        restart = set()
        for k, v in changed.items():
            if k.startswith("plugin:"):
                pid = self._apply_plugin(k, v)
                if pid:
                    restart.add(pid)
            elif k in caps:
                a.set_capability({"id": k, "on": bool(v)})        # refreshes the tools too
            elif k == "confirm_power":
                a.CFG["confirm_power"] = bool(v)
                a.save_config()
                self.refresh_tools()
            elif k in ("stt_offer", "stt_device", "stt_model") and getattr(a, "STT", None) is not None:
                stt = a.CFG.setdefault("stt", dict(a.DEFAULTS["stt"]))
                if k == "stt_offer":
                    stt["offer"] = bool(v)
                elif k == "stt_device" and v in ("auto", "cuda", "cpu"):
                    stt["device"] = v
                elif k == "stt_model" and isinstance(v, str) and v.strip():
                    stt["model"] = v.strip()[:200]
                a.save_config()
                a.STT.configure(stt.get("device"), stt.get("model"))
                self.refresh_tools()                 # off until the new model is in, then offered again

                def reloaded():
                    if a.STT._loading is not None:
                        a.STT._loading.join()
                    self.refresh_tools()
                    self.settings_changed()
                threading.Thread(target=reloaded, name="stt-reload", daemon=True).start()
            elif k in VOICE_KEYS and a.VOICE is not None and isinstance(v, (int, float)) and not isinstance(v, bool):
                a.VOICE.cfg[k] = float(v)
                a.CFG.setdefault("voice_cfg", {})[k] = float(v)
                a.save_config()
        log.info("settings from Aurora: %s", changed)
        if restart:
            def again():
                for pid in restart:
                    a.PLUGINS.start(pid)
                    a.PLUGINS.restart_dependents(pid)
                self.refresh_tools()
                self.settings_changed()
            threading.Thread(target=again, name="plugin-restart", daemon=True).start()
        return self.values()

    def settings_changed(self):
        """A setting changed on this PC's own page: Aurora's card shows it."""
        self.dev.settings_changed()

    # the desk state -----------------------------------------------------------------------------

    def _state(self):
        a = self.a
        return {"idle_s": round(a.idle_seconds()), "mac": a.mac_address(), "name": a.CFG["name"],
                "primary": bool(a.CFG.get("primary", True)),
                "wake": {"on": a.can("wake"), "ready": a.wol_state().get("ready")},
                "plugins": [p.id for p in a.PLUGINS.running()],
                "screen_busy": _screen_busy(a.HOME),
                # what plugins wait for from the user (aurora/waits): the hub's and the phone's "waiting for you"
                "waits": [{k: w[k] for k in WAIT_KEYS if w.get(k) is not None} for w in a.all_waits()]}

    def _states(self):
        """Every 20 s (the idle time moves), and at once when kicked (a plugin, Wake-on-LAN)."""
        while True:
            if self.dev.connected:
                try:
                    self.dev.emit("state", self._state())
                except Exception as e:      # noqa: BLE001
                    log.debug("state: %s", e)
            self._kick.wait(STATE_S)
            self._kick.clear()

    def kick(self):
        self._kick.set()

    # voice ---------------------------------------------------------------------------------------

    def _say(self, msg):
        self._to_voice({"say": msg.get("text") or "", "audio": msg.get("audio"), "interim": bool(msg.get("interim")),
                        "show": msg.get("show")})

    def _to_voice(self, ev):
        if self.a.VOICE is None:
            if ev.get("say"):
                name = self.dev.identity.hub_name if self.dev.identity else "Aurora"
                threading.Thread(target=self.a.toast, args=(name, ev["say"]), daemon=True).start()
            return
        try:
            self.inbox.put_nowait(ev)
        except queue.Full:
            pass

    def voice_call(self, path, body=None, timeout=10):
        """voice.py's hub_call over the channel."""
        body = body or {}
        if path == "wake":
            return self.dev.wake(body.get("score", 1.0), body.get("level", 0.0), bool(body.get("active")), timeout,
                                 bool(body.get("barge")))
        if path == "phase":
            self.dev.phase(str(body.get("phase") or "idle"))
            return {}
        if path == "ask":
            r = self.dev.ask(str(body.get("text") or ""), via="voice", timeout=timeout,
                             followup=bool(body.get("followup")), speak=True, full=True)
            return {"reply": r.get("text"), "audio": r.get("audio")}
        if path.startswith("events"):
            try:
                return {"events": [self.inbox.get(timeout=max(1.0, timeout - 2))]}
            except queue.Empty:
                return {"events": []}
        raise ValueError(f"no voice call {path}")

    # plugins' news --------------------------------------------------------------------------------

    def notification(self, method, params):
        tid = params.get("task")
        if method == "aurora/task":
            self.dev.task_update(tid, "started", kind=params.get("kind") or "do", goal=str(params.get("goal") or "")[:400])
        elif method == "aurora/progress":
            self.dev.task_update(tid, "progress", agent=params)
        elif method == "aurora/announce":
            text = str(params.get("text") or "")[:400]
            if tid or params.get("result"):
                self.dev.task_update(tid, "done", text=text, result=params.get("result") or "", show=params.get("show"),
                                     **({"summarize": True} if params.get("summarize") else {}))
            elif text:
                self.dev.notify("", text)

    # the local broker -----------------------------------------------------------------------------

    def local(self, op, body, timeout=30):
        """One broker request (from this process or from /local/v1): relayed over the channel."""
        if not self.dev.connected:
            raise broker.BrokerError("Aurora PC is not connected to the hub")
        try:
            if op == "redact":
                return self.dev.request("redact", {"text": str(body.get("text") or ""),
                                                   "window": str(body.get("window") or "")[:200]}, timeout)
            if op == "vault_names":
                return self.dev.request("vault_names", {}, timeout)
            if op == "secret":
                return self.dev.request("secret", {k: str(body.get(k) or "")[:200]
                                                   for k in ("name", "purpose", "window", "task")}, max(timeout, 60))
            if op == "mcp":
                return self.dev.request("mcp", body, max(timeout, 120))
            if op == "approve":
                # a task's action after it read outside text, put to the user (task_guard.py)
                return self.dev.request("approve", {k: str(body.get(k) or "")[:200] for k in ("what", "detail", "sources")},
                                        max(timeout, 90))
            if op == "ticket":
                # A ticket for the elevated helper (elevated.py), only for what is switched on on this PC's page.
                action = str(body.get("action") or "")
                switch = {"elevate": "approve", "type": "approve", "unlock": "unlock"}.get(action)
                if not switch or not (self.a.CFG.get("elevated") or {}).get(switch):
                    raise broker.BrokerError("off")
                args = {"action": action, **{k: str(body.get(k) or "")[:200] for k in ("expect", "name", "window")
                                             if body.get(k)}}
                return self.dev.request("ticket", args, max(timeout, 150))
        except adp.AdpError as e:
            raise broker.BrokerError(str(e)) from None
        raise broker.BrokerError(f"no op {op}")

    def helper_changed(self):
        """The elevated helper's key into the manifest (secrets for `type` tickets are sealed to it), and the
        ticket scopes asked for once it is there (Aurora's card shows "Asks for a new permission")."""
        import elevated
        h = elevated.helper_hello()
        self.dev.helper_key = h.get("helper_key") if h else None
        wants = set(self.dev.extra_wants) - {"ticket:elevate", "ticket:unlock"}
        if h:
            wants |= {"ticket:elevate", "ticket:unlock"}
        self.dev.extra_wants = sorted(wants)
        self.dev.refresh()

    def local_ok(self, header):
        given = (header or "").removeprefix("Bearer ").strip()
        return bool(given) and secrets.compare_digest(given, self.local_key)

    # this PC's own page -------------------------------------------------------------------------

    def status(self):
        st = self.dev.status()
        ident = self.dev.identity
        if ident:
            st.update(hub_addr=ident.hub_addr, scopes=ident.scopes)
        st["aurora"] = dict(self.dev.aurora)
        return st
