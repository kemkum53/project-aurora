"""The device's side of ADP v1.

    dev = adp.Device(kind="camera", name="Living room camera", ui="http://192.168.1.50:8091/",
                     store=adp.store.default("aurora-camera"))

    @dev.tool("Turn the camera", risk="medium")
    def turn(direction: adp.Enum("left", "right"), degrees: int = 30): ...

    dev.event("motion", "Motion in view")
    dev.pair("aurora.local")      # from the device's own page; dev.status()["code"] is shown there
    dev.run()                     # or: await dev.serve() inside an asyncio app

The device always dials the hub and reconnects by itself. Tools run on the device's loop (coroutines) or in
a worker thread (plain functions).
"""

import asyncio
import hashlib
import inspect
import json
import logging
import random
import ssl
import time

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from . import crypto, tls
from .pairing import DevicePairing, Identity, PairingError, b64, unb64
from .tools import ExternalTool, Tool, content

log = logging.getLogger("adp.device")
DEFAULT_PORT = 8097
SUBPROTOCOL = "adp.v1"
POLL_S = 2


def _url(addr, path):
    addr = addr.strip().removeprefix("wss://").removeprefix("https://").rstrip("/")
    if ":" not in addr.rsplit("]", 1)[-1]:
        addr = f"{addr}:{DEFAULT_PORT}"
    return f"wss://{addr}{path}"


async def _maybe(fn, *args):
    if fn is None:
        return None
    r = fn(*args)
    return await r if inspect.isawaitable(r) else r


def _msg_id():
    return f"{int(time.time() * 1000):x}-{crypto.nonce().hex()[:12]}"


def _hash(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class CallInfo:
    """What a handler of external tools learns about one call: the user's yes, and the vault secrets the hub
    resolved for it ({label: value}, Level 2)."""

    def __init__(self, call_id, confirmed=False, secrets=None):
        self.id, self.confirmed, self.secrets = call_id, confirmed, secrets or {}


class Device:
    """audio: {"in": {"wake": "local", "stt": "local"|"hub"}, "out": {"plays": ["wav"]}} (§7.4); place: the room.
    Callbacks: on_say(msg), on_hush(), on_phase(phase), on_aurora(prefs), on_update(msg), on_unpaired(),
    on_status(status)."""

    def __init__(self, kind, name, ui="", sw="", store=None, wants=(), level=1, plays=(), audio=None, place=""):
        from . import store as stores
        self.kind, self.name, self.ui, self.sw, self.level, self.place = kind, name, ui, sw, level, place
        self.store = store or stores.default(f"adp-{kind}")
        self.extra_wants = list(wants)
        self.audio = audio or ({"out": {"plays": list(plays)}} if plays else None)
        self._tools, self._events, self._external = {}, {}, {}
        self._resources = {}               # uri -> (description, get() -> text)
        self._settings = None              # (schema, get() -> values, apply(values) -> values)
        self.aurora = {}                   # Aurora's own choices: listen, speak, wake_word, language (read-only)
        self._sent_hash = None
        self.identity = Identity.load(self.store)
        self._state = "connecting" if self.identity else "unpaired"
        self._code = self._error = None
        self._pair_addr = None
        self._ws = None
        self._answers = {}
        self._loop = None
        self._wake = None
        self._stopping = False
        self._was_up = False         # this round reached "connected" (then a drop starts the wait from 1 s)
        self.on_unpaired = self.on_status = None
        self.on_say = self.on_hush = self.on_phase = self.on_aurora = self.on_update = None
        # on_audio(msg): one part of a voice sent after its text (audio.out.queue: re, seq, audio or end)
        self.on_audio = None
        self.on_action = None       # on_action(panel id, button id, label): a button on one of its panels was pressed

    # what the device offers -------------------------------------------------------------------

    def tool(self, description, name=None, risk="low", schema=None, confirm=False):
        def wrap(fn):
            t = Tool(fn, description, name=name, risk=risk, schema=schema, confirm=confirm)
            self._tools[t.name] = t
            return fn
        return wrap

    def set_tools(self, specs, handler):
        """Tools that come with MCP descriptions from elsewhere (plugins), replacing the previous set. Each spec
        is an MCP tool plus optional "risk" and "confirm"; handler(name, args, info: CallInfo) runs them (plain
        or async). Thread-safe: the hub gets the new manifest when connected."""
        self._external = {t.name: t for t in (ExternalTool(spec, handler) for spec in specs)}
        self.refresh()

    def settings(self, schema, get, apply):
        """Settings Aurora may show and change on its card (§7.5). schema: a JSON Schema object; get() -> the
        current values; apply(changed) -> the values after applying what was accepted."""
        self._settings = (schema, get, apply)

    def resource(self, uri, description, get):
        """Text Aurora reads when it needs it (aurora://context for every prompt, aurora://state for its screen).
        get() -> str, plain or async. Changing the set: call refresh()."""
        self._resources[uri] = (description, get)

    def _all_tools(self):
        return {**self._external, **self._tools}

    def event(self, name, description="", schema=None):
        self._events[name] = {"name": name, "description": description, "schema": schema or {"type": "object"}}

    def wants(self):
        return sorted(set(self.extra_wants) | {f"event:{n}" for n in self._events})

    def manifest(self):
        m = {"level": self.level, "kind": self.kind, "name": self.name, "sw": self.sw, "ui": self.ui,
             "tools": [t.manifest() for t in self._all_tools().values()], "events": list(self._events.values()),
             "wants": self.wants()}
        if self.place:
            m["place"] = self.place
        if self.audio:
            m["audio"] = self.audio
        if self._settings:
            m["settings"] = self._settings[0]
        if getattr(self, "helper_key", None):
            m["helper_key"] = self.helper_key     # Level 2: tickets for `type` seal secrets to it (level2 §4)
        if self._resources:
            m["resources"] = [{"uri": u, "description": d} for u, (d, _) in self._resources.items()]
        return m

    def _settings_values(self):
        if not self._settings:
            return None
        try:
            return self._settings[1]()
        except Exception:       # noqa: BLE001
            log.exception("settings: get failed")
            return None

    def refresh(self):
        """Send the manifest again if it changed (tools, name, audio). Thread-safe."""
        if self._loop is not None and self._ws is not None:
            asyncio.run_coroutine_threadsafe(self._send_manifest(), self._loop)

    async def _send_manifest(self, force=False):
        m = self.manifest()
        h = _hash(m)
        if force or h != self._sent_hash:
            await self._send({"t": "manifest", "id": _msg_id(), "manifest": m})
            self._sent_hash = h

    def settings_changed(self):
        """The device's settings changed on its own page: tell Aurora's card. Thread-safe."""
        if self._loop is not None and self._ws is not None and self._settings:
            asyncio.run_coroutine_threadsafe(self._send({"t": "settings", "values": self._settings_values()}),
                                             self._loop)

    # state ------------------------------------------------------------------------------------

    def status(self):
        """unpaired | pairing (code shown) | connecting | connected | offline | hub_changed (the hub at the
        address shows another home CA: set up again; pair again with repair()), with details."""
        out = {"state": self._state, "code": self._code, "error": self._error}
        if self.identity:
            out.update(device_id=self.identity.device_id, hub=self.identity.hub_name, scopes=self.identity.scopes)
        return out

    def _set(self, state, code=None, error=None):
        changed = (state, code, error) != (self._state, self._code, self._error)
        self._state, self._code, self._error = state, code, error
        if changed and self.on_status:
            try:
                self.on_status(self.status())
            except Exception:       # noqa: BLE001
                log.exception("on_status failed")

    def pair(self, hub_addr):
        """Start pairing with the hub at this address (host or host:port). Thread-safe."""
        self._pair_addr = hub_addr
        self._kick()

    def _kick(self):
        if self._loop and self._wake:
            self._loop.call_soon_threadsafe(self._wake.set)

    # main loop --------------------------------------------------------------------------------

    def run(self):
        asyncio.run(self.serve())

    async def serve(self):
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        backoff = 1.0
        while not self._stopping:
            self._wake.clear()
            self._was_up = False
            try:
                if self.identity:
                    await self._channel()
                    backoff = 1.0
                elif self._pair_addr:
                    await self._pairing(self._pair_addr)
                    continue
                else:
                    self._set("unpaired")
                    await self._wake.wait()
                    continue
            except ssl.SSLCertVerificationError as e:
                # the hub at this address is not signed by the home CA this device paired with: it was set up
                # again (a new CA), or it is not this home's hub. Nothing is forgotten here (an outsider could
                # otherwise unpair devices by showing a wrong certificate): the user pairs again (repair()).
                if self.identity:
                    self._set("hub_changed", error=f"the hub's certificate is from another home CA: {e}"[:200])
            except (OSError, ConnectionClosed, asyncio.TimeoutError) as e:
                if self.identity:
                    self._set("offline", error=str(e)[:200])
            except PairingError as e:
                self._pair_addr = None
                self._set("unpaired", error=str(e))
                continue
            if self._stopping:
                break
            # a channel that was up and then dropped (the hub restarted) starts the wait again from the shortest:
            # before, only a clean close reset it, so after a few hub restarts every reconnect waited 30-90 s
            if self._was_up:
                backoff = 1.0
            delay = min(60.0, backoff) * (0.5 + random.random())
            backoff = min(60.0, backoff * 2)
            try:
                await asyncio.wait_for(self._wake.wait(), delay)
            except asyncio.TimeoutError:
                pass

    async def stop(self):
        self._stopping = True
        if self._ws is not None:
            await self._ws.close()
        self._kick()

    # pairing ----------------------------------------------------------------------------------

    async def _pairing(self, addr):
        key_pem = self.store.get("device.key")
        key = crypto.key_from_pem(key_pem) if key_pem else crypto.new_key()
        if not key_pem:
            self.store.put("device.key", crypto.key_to_pem(key))
        p = DevicePairing(key, self.kind, self.name, ui=self.ui, sw=self.sw, wants=self.wants(), level=self.level)
        self._set("pairing")
        async with connect(_url(addr, "/adp/v1/pair"), ssl=tls.pairing_context(), subprotocols=[SUBPROTOCOL],
                           open_timeout=10) as ws:
            await ws.send(json.dumps({"t": "pair_request", "body": p.request()}))
            msg = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if msg.get("t") != "pair_answer":
                raise PairingError(msg.get("code") or "bad_request", msg.get("message") or "no answer")
            code = p.accept(msg["body"], server_cert_der=tls.peer_cert(ws))
            self._set("pairing", code=code)
            while self._pair_addr == addr:
                await ws.send(json.dumps({"t": "pair_poll", **{"sig": p.poll_headers()["ADP-Sig"]}}))
                msg = json.loads(await asyncio.wait_for(ws.recv(), 10))
                if msg.get("t") == "error":
                    raise PairingError(msg.get("code") or "denied", msg.get("message") or "refused")
                ident = p.finish(msg.get("body") or {})
                if ident is not None:
                    ident.hub_addr = addr
                    ident.save(self.store)
                    self.identity, self._pair_addr = ident, None
                    self._set("connecting")
                    log.info("paired with %s as %s", ident.hub_name, ident.device_id)
                    return
                try:
                    await asyncio.wait_for(self._wake.wait(), POLL_S)
                except asyncio.TimeoutError:
                    pass
            self._set("unpaired")                 # pair() was called again or cancelled

    # channel ----------------------------------------------------------------------------------

    async def _channel(self):
        try:
            await self._channel_once()
        except ConnectionClosed as e:
            # The hub refuses a revoked certificate with close 4403 "revoked", often before the hello is even
            # read. The channel's TLS was checked against the pinned authority, so this comes from our hub.
            rcvd = e.rcvd
            if rcvd is not None and rcvd.code == 4403 and rcvd.reason in ("revoked", "replaced certificate"):
                await self._unpaired(f"{rcvd.reason} by the hub")
                return
            raise

    async def _channel_once(self):
        ident = self.identity
        self._set("connecting")
        async with connect(_url(ident.hub_addr, "/adp/v1/channel"), ssl=tls.channel_context(ident),
                           subprotocols=[SUBPROTOCOL], open_timeout=10, ping_interval=20, ping_timeout=40,
                           max_size=4 * 1024 * 1024) as ws:
            m = self.manifest()
            mhash = _hash(m)
            hello = {"t": "hello", "versions": [1], "sw": self.sw, "manifest_hash": mhash}
            if self._settings:
                hello["settings"] = self._settings_values()
            await ws.send(json.dumps(hello, ensure_ascii=False))
            first = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if first.get("t") == "revoked":
                await self._unpaired("revoked by the hub")
                return
            if first.get("t") != "welcome":
                raise ConnectionError(first.get("message") or "no welcome")
            ident.scopes = list(first.get("scopes") or [])
            if first.get("need_manifest"):
                await ws.send(json.dumps({"t": "manifest", "id": _msg_id(), "manifest": m}, ensure_ascii=False))
            self._sent_hash = mhash
            self._ws = ws
            await self._aurora_prefs(first.get("aurora"))
            self._set("connected")
            self._was_up = True
            if crypto.needs_renewal(ident.cert):
                await ws.send(json.dumps({"t": "renew", "id": _msg_id()}))
            try:
                async for raw in ws:
                    if isinstance(raw, bytes):
                        continue
                    await self._on_message(ws, json.loads(raw))
            finally:
                self._ws = None
                for fut in self._answers.values():
                    if not fut.done():
                        fut.set_exception(ConnectionError("disconnected"))
        if self.identity:
            self._set("offline")

    async def _send(self, msg):
        if self._ws is None:
            raise ConnectionError("not connected to the hub")
        await self._ws.send(json.dumps(msg, ensure_ascii=False))

    async def _on_message(self, ws, msg):
        t = msg.get("t")
        if t == "call":
            asyncio.ensure_future(self._run_tool(msg))
        elif t == "read":
            asyncio.ensure_future(self._read(msg))
        elif t in ("answer", "granted", "reply") or (t == "error" and msg.get("re") in self._answers):
            fut = self._answers.get(msg.get("re"))
            if fut is not None and not fut.done():
                fut.set_result(msg)
        elif t == "say":
            asyncio.ensure_future(_maybe(self.on_say, msg))
        elif t == "audio":
            await _maybe(self.on_audio, msg)          # in order: the parts are played one after another
        elif t == "hush":
            await _maybe(self.on_hush)
        elif t == "phase":
            await _maybe(self.on_phase, str(msg.get("phase") or ""))
        elif t == "config":
            values = dict(msg.get("values") or {})
            await self._aurora_prefs({k[7:]: values.pop(k) for k in list(values) if k.startswith("aurora_")})
            if values and self._settings:
                try:
                    await asyncio.to_thread(self._settings[2], values)
                except Exception:       # noqa: BLE001
                    log.exception("settings: apply failed")
                await self._send({"t": "settings", "values": self._settings_values()})
        elif t == "scopes":
            # The user gave (or took back) permissions on Aurora's card while connected.
            if self.identity is not None and isinstance(msg.get("scopes"), list):
                self.identity.scopes = [str(x) for x in msg["scopes"]]
                self.identity.save(self.store)
        elif t == "update":
            await _maybe(self.on_update, msg)
        elif t == "action":
            asyncio.ensure_future(_maybe(self.on_action, str(msg.get("panel") or ""), str(msg.get("button") or ""),
                                         str(msg.get("label") or "")))
        elif t == "unpair":
            exp = int(msg.get("exp") or 0)
            if exp > time.time() and crypto.verify(self.identity.hub_ca, unb64(msg.get("sig") or ""), "adp-v1-unpair",
                                                   self.identity.device_id, str(msg.get("id") or ""), exp):
                await self._unpaired("unpaired from the hub")
                await ws.close()
        elif t == "renewed":
            cert = crypto.cert_from_der(unb64(msg.get("cert") or ""))
            try:
                crypto.check_issued(cert, self.identity.hub_ca)
                if crypto.public_der(cert) == crypto.public_der(self.identity.key):
                    self.identity.cert = cert
                    self.identity.save(self.store)
            except crypto.CryptoError as e:
                log.warning("renewed certificate refused: %s", e)
        elif t == "error":
            log.info("hub error: %s %s", msg.get("code"), msg.get("message"))

    async def _aurora_prefs(self, prefs):
        if prefs:
            self.aurora.update({k: v for k, v in prefs.items()
                                if k in ("listen", "speak", "wake_word", "wake_model", "language")})
            await _maybe(self.on_aurora, dict(self.aurora))

    def _secrets(self, msg):
        out = {}
        for label, sealed in (msg.get("secrets") or {}).items():
            try:
                out[label] = crypto.unseal(self.identity.key, unb64(sealed), self.identity.device_id,
                                           str(msg.get("id") or "")).decode()
            except (crypto.CryptoError, PairingError, UnicodeDecodeError):
                log.warning("a secret for call %s could not be opened", msg.get("id"))
        return out

    async def _run_tool(self, msg):
        mid, name = msg.get("id"), msg.get("tool")
        tool = self._all_tools().get(name)
        try:
            if msg.get("exp") and int(msg["exp"]) < time.time():
                raise _Refuse("expired", "the call expired before it arrived")
            if tool is None:
                raise _Refuse("unknown_tool", f"no tool {name!r}")
            if tool.confirm and msg.get("confirmed") is not True:
                raise _Refuse("needs_confirmation", f"{name} asks the user first on this device")
            args = msg.get("args") or {}
            try:
                tool.check_args(args)
            except ValueError as e:
                raise _Refuse("bad_request", str(e)) from None
            if isinstance(tool, ExternalTool):
                info = CallInfo(mid, msg.get("confirmed") is True, self._secrets(msg))
                if inspect.iscoroutinefunction(tool.fn):
                    result = await tool.fn(name, args, info)
                else:
                    result = await asyncio.to_thread(tool.fn, name, args, info)
            elif inspect.iscoroutinefunction(tool.fn):
                result = await tool.fn(**args)
            else:
                result = await asyncio.to_thread(tool.fn, **args)
            reply = {"t": "result", "re": mid, "ok": True, "content": content(result)}
        except _Refuse as e:
            reply = {"t": "result", "re": mid, "ok": False, "error": {"code": e.code, "message": str(e)}}
        except Exception as e:      # noqa: BLE001 - the tool's own failure goes back to the hub
            log.exception("tool %s failed", name)
            reply = {"t": "result", "re": mid, "ok": False, "error": {"code": "failed", "message": str(e)[:500]}}
        try:
            await self._send(reply)
        except (ConnectionError, ConnectionClosed):
            pass

    async def _read(self, msg):
        entry = self._resources.get(msg.get("uri"))
        try:
            if entry is None:
                raise _Refuse("unknown_tool", f"no resource {msg.get('uri')!r}")
            fn = entry[1]
            text = await fn() if inspect.iscoroutinefunction(fn) else await asyncio.to_thread(fn)
            reply = {"t": "result", "re": msg.get("id"), "ok": True, "content": [{"type": "text", "text": str(text)}]}
        except _Refuse as e:
            reply = {"t": "result", "re": msg.get("id"), "ok": False, "error": {"code": e.code, "message": str(e)}}
        except Exception as e:      # noqa: BLE001
            log.exception("resource %s failed", msg.get("uri"))
            reply = {"t": "result", "re": msg.get("id"), "ok": False, "error": {"code": "failed", "message": str(e)[:300]}}
        try:
            await self._send(reply)
        except (ConnectionError, ConnectionClosed):
            pass

    async def _unpaired(self, why):
        log.info("unpaired: %s", why)
        Identity.forget(self.store)
        self.identity = None
        self._set("unpaired", error=why)
        await _maybe(self.on_unpaired)

    # talking to the hub -----------------------------------------------------------------------

    async def _round_trip(self, msg, timeout):
        """Send a message and wait for the hub's reply to it (answer, granted, reply or error)."""
        mid = msg.setdefault("id", _msg_id())
        fut = asyncio.get_running_loop().create_future()
        self._answers[mid] = fut
        try:
            await self._send(msg)
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._answers.pop(mid, None)

    async def ask_async(self, text, via="typed", timeout=120, followup=False, session=None, speak=False, full=False):
        """A user request for the brain (typed: the ask scope; spoken: listen). Returns the answer text, or with
        full=True the whole answer ({"text", "audio"}: audio is base64 when speak was asked and Aurora speaks
        here)."""
        msg = {"t": "ask", "text": text, "via": via}
        if followup:
            msg["followup"] = True
        if session:
            msg["session"] = session
        if speak:
            msg["speak"] = True
        reply = await self._round_trip(msg, timeout)
        if reply.get("t") == "error":
            raise PermissionError(reply.get("message") or reply.get("code"))
        return reply if full else (reply.get("text") or "")

    async def wake_async(self, score, level=0.0, active=False, timeout=5, barge=False):
        """The wake word was heard here (needs listen). Returns {"go": bool, "session"}: go only on the device
        that heard it best. barge: it was heard while this device was speaking, and the device stopped its own
        speech at once (audio.in.barge_in, adp-v1.md §6.3); the hub hushes the others."""
        msg = {"t": "wake", "score": round(float(score), 3), "level": round(float(level), 1), "active": bool(active)}
        if barge:
            msg["barge"] = True
        reply = await self._round_trip(msg, timeout)
        if reply.get("t") == "error":
            raise PermissionError(reply.get("message") or reply.get("code"))
        return {"go": bool(reply.get("go")), "session": reply.get("session")}

    async def phase_async(self, phase):
        await self._send({"t": "phase", "id": _msg_id(), "phase": phase})

    async def request_async(self, op, args=None, timeout=30):
        """A Level 2 request (adp-v1-level2.md §3): redact, vault_names, secret, mcp. Returns its data; AdpError
        when refused or failed."""
        from .hub import AdpError
        reply = await self._round_trip({"t": "request", "op": op, "args": args or {}}, timeout)
        if reply.get("t") == "error":
            raise AdpError(reply.get("code") or "failed", reply.get("message") or "")
        if not reply.get("ok"):
            err = reply.get("error") or {}
            raise AdpError(err.get("code") or "failed", err.get("message") or "")
        return reply.get("data")

    async def wake_model_async(self, folder, name=None, fmt=None, timeout=60):
        """Fetch the hub's model of a wake word (§7.4.1; default: the one in aurora["wake_model"]) into a folder,
        checked against its sha256. Returns the paths written; a file already there with the same hash is kept.
        AdpError when the hub has none in that format."""
        import base64
        import pathlib
        from .hub import AdpError
        want = self.aurora.get("wake_model") or {}
        name, fmt = name or want.get("name") or self.aurora.get("wake_word"), fmt or want.get("format")
        if not name or not fmt:
            raise AdpError("not_found", "no wake word model to fetch")
        folder = pathlib.Path(folder)
        if want.get("name") == name and want.get("format") == fmt and want.get("files") and all(
                (folder / f["name"]).is_file()
                and hashlib.sha256((folder / f["name"]).read_bytes()).hexdigest() == f["sha256"]
                for f in want["files"]):
            return [folder / f["name"] for f in want["files"]]
        data = await self.request_async("wake_model", {"name": name, "format": fmt}, timeout)
        folder.mkdir(parents=True, exist_ok=True)
        out = []
        for f in data.get("files") or []:
            fname, raw = pathlib.Path(str(f.get("name") or "")).name, base64.b64decode(f.get("data") or "")
            if not fname or hashlib.sha256(raw).hexdigest() != f.get("sha256"):
                raise AdpError("failed", f"{fname or '?'}: the file does not match its hash")
            tmp = folder / (fname + ".part")
            tmp.write_bytes(raw)
            tmp.replace(folder / fname)
            out.append(folder / fname)
        return out

    def wake_model(self, folder, name=None, fmt=None, timeout=60):
        return self._sync(self.wake_model_async(folder, name, fmt, timeout), timeout + 5)

    async def task_update_async(self, task, state, **fields):
        """A desktop task's news (Level 2, scope task): started, step, done, failed, stopped."""
        await self._send({"t": "task_update", "id": _msg_id(), "task": task, "state": state, **fields})

    async def emit_async(self, name, data=None):
        if name not in self._events:
            raise ValueError(f"event {name!r} is not declared")
        await self._send({"t": "event", "id": _msg_id(), "name": name, "data": data or {}})

    async def notify_async(self, title, text):
        await self._send({"t": "notify", "id": _msg_id(), "title": title, "text": text})

    async def unpair_async(self):
        """Unpair from this side: the hub is told (signed) when connected; the device forgets either way."""
        if self.identity and self._ws is not None:
            mid, exp = _msg_id(), int(time.time() + 300)
            sig = crypto.sign(self.identity.key, "adp-v1-unpair", self.identity.device_id, mid, exp)
            try:
                await self._send({"t": "unpair", "id": mid, "exp": exp, "sig": b64(sig)})
            except (ConnectionError, ConnectionClosed):
                pass
        ws = self._ws
        await self._unpaired("unpaired on the device")
        if ws is not None:
            await ws.close()
        self._kick()

    async def repair_async(self):
        """Pair again with the hub at the same address (it was set up again): this device forgets the old pairing
        (the old hub is gone, it is not told) and asks the new one, which shows a code to approve."""
        addr = self.identity.hub_addr if self.identity else self._pair_addr
        if not addr:
            raise RuntimeError("no hub address to pair with")
        if self.identity:
            await self._unpaired("pairing again: the hub was set up again")
        self._pair_addr = addr
        self._kick()

    # the same from other threads (a device's web page handler, a GPIO callback)
    def _sync(self, coro, timeout):
        if self._loop is None:
            raise RuntimeError("the device is not running")
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            raise RuntimeError("use the *_async methods inside the device's loop")
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def ask(self, text, via="typed", timeout=120, **kw):
        return self._sync(self.ask_async(text, via, timeout, **kw), timeout + 5)

    def wake(self, score, level=0.0, active=False, timeout=5, barge=False):
        return self._sync(self.wake_async(score, level, active, timeout, barge), timeout + 2)

    def phase(self, phase):
        return self._sync(self.phase_async(phase), 5)

    def request(self, op, args=None, timeout=30):
        return self._sync(self.request_async(op, args, timeout), timeout + 5)

    def show(self, panel, timeout=10):
        """A panel on Aurora's home screen (docs/SCREEN.md; needs the "show" scope): {ok, key, errors}. The same id
        again updates it. A button pressed on it comes back to on_action."""
        return self.request("show", panel, timeout)

    def hide(self, panel_id, timeout=10):
        return self.request("hide", {"id": panel_id}, timeout)

    def task_update(self, task, state, **fields):
        return self._sync(self.task_update_async(task, state, **fields), 10)

    @property
    def connected(self):
        return self._ws is not None

    def emit(self, name, data=None):
        return self._sync(self.emit_async(name, data), 10)

    def notify(self, title, text):
        return self._sync(self.notify_async(title, text), 10)

    def unpair(self):
        return self._sync(self.unpair_async(), 15)

    def repair(self):
        return self._sync(self.repair_async(), 15)


class _Refuse(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
