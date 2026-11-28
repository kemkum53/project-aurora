"""The hub's side of ADP v1: pairing requests, the device registry and every device's channel.

    hub = adp.Hub(adp.store.FileStore("/state/adp"), port=8097)
    hub.on_pending = lambda req: ...            # show req["code"] on the admin page
    hub.on_ask = async def (device_id, text, via): return "answer"
    await hub.start()
    hub.approve(pair_id, scopes=[...])          # from the admin page only
    await hub.call("camera", "turn", {"direction": "left"})

Callbacks may be plain functions or coroutines. Everything runs on the hub's asyncio loop; the *_threadsafe
helpers are for code on other threads (the current Aurora hub is thread based).
"""

import asyncio
import base64
import hashlib
import inspect
import json
import logging
import threading
import time

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from . import crypto, tls
from .pairing import PairingDesk, PairingError, suggest_id

log = logging.getLogger("adp.hub")
PAIR_PATH, CHANNEL_PATH = "/adp/v1/pair", "/adp/v1/channel"
SUBPROTOCOL = "adp.v1"
HELLO_S = 10
MAX_MESSAGE = 4 * 1024 * 1024
MAX_MANIFEST = 256 * 1024
MAX_SETTINGS = 16 * 1024
PHASES = ("listening", "thinking", "speaking", "idle")
# Level 2 request ops and the scope each needs (adp-v1-level2.md §3); mcp needs mcp:<server>
REQUEST_SCOPES = {"redact": "redact", "vault_names": "vault_names", "secret": "secret:use",
                  "secret_put": "secret:use", "secret_delete": "secret:use", "stt_hints": "listen",
                  "stt_sample": "listen"}
# Aurora's own app (the phone app): sees and steers Aurora like the HUD. Level 1 may ask these with "manage".
# Requests any paired device may make (Level 1 too, no scope): nothing private in their answers.
OPEN_OPS = {"ui"}
# Requests a Level 1 device may make with their scope: panels on Aurora's home screen (docs/SCREEN.md)
LEVEL1_OPS = {"show": "show", "hide": "show"}
# Wake word model formats (§7.4.1), what a device runs: openWakeWord's .onnx (Python, Aurora PC), its .tflite
# (wyoming-openwakeword) and microWakeWord's int8 .tflite + its JSON manifest (ESP32 and other microcontrollers).
WAKE_FORMATS = ("openwakeword", "openwakeword_tflite", "micro")
MAX_WAKE_MODEL = 2 * 1024 * 1024     # all files of one format, before base64
MANAGE_OPS = {"live", "agent_stop", "mic", "hush", "forget", "schedule_update", "schedule_remove", "wait_answer",
              "panel", "panel_image"}


class AdpError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def manifest_hash(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def _maybe(fn, *args, **kw):
    if fn is None:
        return None
    r = fn(*args, **kw)
    return await r if inspect.isawaitable(r) else r


def _msg_id():
    return f"{int(time.time() * 1000):x}-{crypto.nonce().hex()[:12]}"


class Hub:
    def __init__(self, store, host="0.0.0.0", port=8097, name="Aurora", server_names=("aurora.local",)):
        self.store, self.host, self.port, self.name = store, host, port, name
        self.ca_key, self.ca_cert = self._authority()
        self.server_key, self.server_cert = self._server_cert(server_names)
        self.desk = PairingDesk(self.ca_key, self.ca_cert, hub_name=name)
        self.devices = self._load("devices.json", {})        # device_id -> record
        self.revoked = set(self._load("revoked.json", []))    # certificate serials (hex)
        self._conns = {}                                      # device_id -> websocket
        self._calls = {}                                      # msg id -> future
        self._lock = threading.Lock()
        self._server = self.loop = None
        self.wake_word = ""                                  # one wake word for every device (§7.4)
        self.language = ""                                   # Aurora's language, for the devices' own speech (§7.4)
        # wake_models(name) -> {format: [(file name, bytes), ...]}: the hub's model files of a wake word (§7.4.1)
        self.wake_models = None
        self.on_pending = self.on_event = self.on_ask = self.on_notify = self.on_change = None
        # voice and Level 2: on_wake(device_id, score, level, active) -> {"go", "session"};
        # on_phase(device_id, phase); on_settings(device_id, values); on_request(device_id, op, args) -> data;
        # on_task(device_id, msg)
        self.on_wake = self.on_phase = self.on_settings = self.on_request = self.on_task = None
        self._hushes = {}           # id(connection) -> hushes so far: a speech being sent in parts stops at one

    # storage ----------------------------------------------------------------------------------

    def _authority(self):
        key, cert = self.store.get("ca.key"), self.store.get("ca.crt")
        if key and cert:
            return crypto.key_from_pem(key), crypto.cert_from_pem(cert)
        key, cert = crypto.new_ca(f"{self.name} ADP")
        self.store.put("ca.key", crypto.key_to_pem(key))
        self.store.put("ca.crt", crypto.cert_to_pem(cert))
        return key, cert

    def _server_cert(self, names):
        key, cert = self.store.get("server.key"), self.store.get("server.crt")
        if key and cert:
            cert = crypto.cert_from_pem(cert)
            if not crypto.needs_renewal(cert):
                return crypto.key_from_pem(key), cert
        key = crypto.new_key()
        cert = crypto.issue_server(self.ca_key, self.ca_cert, key, names)
        self.store.put("server.key", crypto.key_to_pem(key))
        self.store.put("server.crt", crypto.cert_to_pem(cert))
        return key, cert

    def _load(self, name, default):
        raw = self.store.get(name)
        return json.loads(raw) if raw else default

    def _save(self):
        with self._lock:
            self.store.put("devices.json", json.dumps(self.devices, ensure_ascii=False).encode())
            self.store.put("revoked.json", json.dumps(sorted(self.revoked)).encode())

    def _changed(self, device_id):
        if self.on_change:
            asyncio.ensure_future(_maybe(self.on_change, device_id))

    # server -----------------------------------------------------------------------------------

    async def start(self):
        self.loop = asyncio.get_running_loop()
        ctx = tls.server_context(self.ca_cert, self.server_key, self.server_cert)
        self._server = await serve(self._handle, self.host, self.port, ssl=ctx, subprotocols=[SUBPROTOCOL],
                                   process_request=self._route, max_size=MAX_MESSAGE, ping_interval=20,
                                   ping_timeout=40)
        self.port = self._server.sockets[0].getsockname()[1]
        log.info("ADP hub on %s:%s", self.host, self.port)

    async def stop(self):
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    def _route(self, connection, request):
        if request.path not in (PAIR_PATH, CHANNEL_PATH):
            return Response(404, "Not Found", Headers(), b"not an ADP path\n")
        return None

    async def _handle(self, ws):
        try:
            if ws.request.path == PAIR_PATH:
                await self._pairing(ws)
            else:
                await self._channel(ws)
        except Exception as e:      # noqa: BLE001 - one connection's error must not stop the hub
            log.warning("ADP connection error: %s", e)

    # pairing ----------------------------------------------------------------------------------

    async def _send(self, ws, msg):
        await ws.send(json.dumps(msg, ensure_ascii=False))

    async def _pairing(self, ws):
        """One device's pairing: request -> answer with the hub's nonce; then signed polls until approved."""
        source = ws.remote_address[0] if ws.remote_address else "?"
        first = json.loads(await asyncio.wait_for(ws.recv(), HELLO_S))
        try:
            if first.get("t") != "pair_request":
                raise PairingError("bad_request", "pair_request expected")
            answer = self.desk.submit(first.get("body") or {}, source)
        except PairingError as e:
            await self._send(ws, {"t": "error", "code": e.code, "message": str(e)})
            return
        await self._send(ws, {"t": "pair_answer", "body": answer})
        req = self.desk.get(answer["pair_id"])
        log.info("pairing request from %s: %s (%s), code %s", source, req.name, req.kind, req.code)
        await _maybe(self.on_pending, req.summary())
        async for raw in ws:
            msg = json.loads(raw)
            if msg.get("t") != "pair_poll":
                continue
            try:
                result = self.desk.collect(answer["pair_id"], msg.get("sig") or "")
            except PairingError as e:
                await self._send(ws, {"t": "error", "code": e.code, "message": str(e)})
                return
            await self._send(ws, {"t": "pair_status", "body": result})
            if result.get("status") != "pending":
                return

    def pending(self):
        return self.desk.pending()

    def approve(self, pair_id, device_id=None, scopes=None, tools=None):
        """The user approved on the admin page. scopes=None grants everything it asked for (still only Level 1
        scopes for a Level 1 device); tools: {name: allow|ask|deny}."""
        req = self.desk.get(pair_id)
        if req is None:
            raise PairingError("expired", "no such pairing request (expired?)")
        device_id = device_id or suggest_id(req.kind, set(self.devices))
        if device_id in self.devices and not self.devices[device_id].get("revoked"):
            raise PairingError("bad_request", f"device id {device_id} is taken")
        req = self.desk.approve(pair_id, device_id, req.wants if scopes is None else scopes, tools)
        self.devices[device_id] = {
            "kind": req.kind, "name": req.name, "ui": req.ui, "sw": req.sw, "level": req.level,
            "scopes": req.scopes, "tools": req.tools, "serial": format(req.cert.serial_number, "x"),
            "public": crypto.public_der(req.cert).hex(), "paired_at": time.time(), "last_seen": None,
            "manifest": None, "manifest_hash": None, "revoked": False}
        self._save()
        return device_id

    def reject(self, pair_id):
        self.desk.reject(pair_id)

    # channel ----------------------------------------------------------------------------------

    def _record_for(self, der):
        """The registry record a presented certificate belongs to, or (None, reason)."""
        if not der:
            return None, None, "no client certificate"
        cert = crypto.cert_from_der(der)
        try:
            crypto.check_issued(cert, self.ca_cert)
        except crypto.CryptoError as e:
            return None, None, str(e)
        device_id, serial = crypto.device_id_of(cert), format(cert.serial_number, "x")
        rec = self.devices.get(device_id)
        if serial in self.revoked or rec is None or rec.get("revoked"):
            return device_id, None, "revoked"
        if rec["serial"] != serial:
            return device_id, None, "replaced certificate"
        return device_id, rec, ""

    async def _channel(self, ws):
        device_id, rec, why = self._record_for(tls.peer_cert(ws))
        if rec is None:
            log.info("channel refused (%s): %s", device_id or "?", why)
            if why in ("revoked", "replaced certificate"):
                await self._send(ws, {"t": "revoked", "message": why})
            await ws.close(4403, why[:100])
            return
        hello = json.loads(await asyncio.wait_for(ws.recv(), HELLO_S))
        if hello.get("t") != "hello" or 1 not in (hello.get("versions") or []):
            await self._send(ws, {"t": "error", "code": "version", "message": "ADP v1 expected"})
            await ws.close(4400, "version")
            return
        old = self._conns.get(device_id)
        self._conns[device_id] = ws
        if old is not None:
            await old.close(4409, "replaced by a newer connection")
        rec["last_seen"], rec["sw"] = time.time(), str(hello.get("sw") or rec.get("sw") or "")[:64]
        # the device renamed itself (the user, in the device's own settings)
        name = " ".join(str(hello.get("name") or "").split())[:40]
        if name and name != rec.get("name"):
            log.info("%s renamed: %s -> %s", device_id, rec.get("name"), name)
            rec["name"] = name
        if isinstance(hello.get("settings"), dict) and len(json.dumps(hello["settings"])) <= MAX_SETTINGS:
            rec["settings"] = hello["settings"]
        need = hello.get("manifest_hash") != rec.get("manifest_hash") or not rec.get("manifest")
        await self._send(ws, {"t": "welcome", "version": 1, "device_id": device_id, "scopes": rec["scopes"],
                              "time": int(time.time()), "need_manifest": need, "aurora": self._prefs(rec)})
        log.info("%s connected", device_id)
        self._changed(device_id)
        try:
            async for raw in ws:
                if isinstance(raw, bytes):
                    continue                     # streams come in a later step
                rec["last_seen"] = time.time()
                await self._on_message(device_id, rec, ws, json.loads(raw))
        finally:
            if self._conns.get(device_id) is ws:
                del self._conns[device_id]
            for fut in [f for f in self._calls.values() if getattr(f, "device_id", None) == device_id]:
                if not fut.done():
                    fut.set_exception(AdpError("offline", f"{device_id} went offline"))
            self._save()
            log.info("%s disconnected", device_id)
            self._changed(device_id)

    async def _on_message(self, device_id, rec, ws, msg):
        t = msg.get("t")
        if t == "result":
            fut = self._calls.get(msg.get("re"))
            if fut is not None and not fut.done():
                fut.set_result(msg)
        elif t == "progress":
            pass
        elif t == "manifest":
            m = msg.get("manifest")
            if not isinstance(m, dict) or len(json.dumps(m)) > MAX_MANIFEST:
                await self._send(ws, {"t": "error", "re": msg.get("id"), "code": "bad_request",
                                      "message": "manifest too big or not an object"})
                return
            rec["manifest"], rec["manifest_hash"] = m, manifest_hash(m)
            rec["ui"] = str(m.get("ui") or rec.get("ui") or "")[:256]
            self._save()
            self._changed(device_id)
            if self.wake_word and self.audio(device_id)["in"]:
                # the welcome came before the manifest: the wake word model for the formats it declares now
                await self._send(ws, {"t": "config", "values": {"aurora_wake_model": self._model_for(rec)}})
        elif t == "event":
            name = str(msg.get("name") or "")
            declared = {e.get("name") for e in (rec.get("manifest") or {}).get("events", [])}
            if f"event:{name}" not in rec["scopes"] or name not in declared:
                await self._deny(ws, msg, f"event {name} not allowed")
                return
            await _maybe(self.on_event, device_id, name, msg.get("data"))
        elif t == "ask":
            via = msg.get("via") if msg.get("via") in ("voice", "typed") else "typed"
            if not ("ask" in rec["scopes"] or (via == "voice" and self.can_listen(device_id))):
                await self._deny(ws, msg, "ask not allowed")
                return
            text = str(msg.get("text") or "")[:4000]
            opts = {"followup": bool(msg.get("followup")), "session": str(msg.get("session") or "")[:64],
                    "speak": bool(msg.get("speak")) and self.can_speak(device_id)}
            if via == "voice" and isinstance(msg.get("audio"), str) and msg["audio"]:
                # the spoken request itself (audio.in.stt "hub": 16 kHz mono pcm16, base64); the hub recognises it
                try:
                    opts["audio"] = base64.b64decode(msg["audio"], validate=True)
                except ValueError:
                    await self._send(ws, {"t": "error", "re": msg.get("id"), "code": "bad_request",
                                          "message": "audio is not base64"})
                    return
            if isinstance(msg.get("image"), str) and msg["image"]:
                # a picture with the question (the phone app): base64, the message's size limit bounds it
                try:
                    opts["image"] = base64.b64decode(msg["image"])
                except ValueError:
                    pass
            asyncio.ensure_future(self._answer(device_id, ws, msg.get("id"), text, via, opts))
        elif t == "wake":
            if not self.can_listen(device_id):
                await self._deny(ws, msg, "this device is not one of Aurora's microphones")
                return
            asyncio.ensure_future(self._granted(device_id, ws, msg))
        elif t == "phase":
            if "listen" in rec["scopes"] and msg.get("phase") in PHASES:
                await _maybe(self.on_phase, device_id, msg["phase"])
        elif t == "settings":
            values = msg.get("values")
            if isinstance(values, dict) and len(json.dumps(values)) <= MAX_SETTINGS:
                rec["settings"] = values
                self._save()
                await _maybe(self.on_settings, device_id, values)
                self._changed(device_id)
        elif t == "request":
            asyncio.ensure_future(self._request(device_id, rec, ws, msg))
        elif t == "task_update":
            if rec.get("level") != 2 or "task" not in rec["scopes"]:
                await self._deny(ws, msg, "task updates not allowed")
                return
            await _maybe(self.on_task, device_id, msg)
        elif t == "notify":
            if "notify" not in rec["scopes"]:
                await self._deny(ws, msg, "notify not allowed")
                return
            await _maybe(self.on_notify, device_id, str(msg.get("title") or "")[:120], str(msg.get("text") or "")[:2000])
        elif t == "unpair":
            if crypto.verify(bytes.fromhex(rec["public"]), _unb64(msg.get("sig")), "adp-v1-unpair", device_id,
                             str(msg.get("id") or ""), int(msg.get("exp") or 0)) and int(msg.get("exp") or 0) > time.time():
                log.info("%s unpaired itself", device_id)
                self._revoke_record(device_id)
                await ws.close(1000, "unpaired")
            else:
                await self._deny(ws, msg, "bad unpair signature")
        elif t == "renew":
            cert = crypto.issue_device(self.ca_key, self.ca_cert, bytes.fromhex(rec["public"]), device_id, rec["kind"])
            self.revoked.add(rec["serial"])
            rec["serial"] = format(cert.serial_number, "x")
            self._save()
            await self._send(ws, {"t": "renewed", "re": msg.get("id"), "cert": _b64(crypto.cert_der(cert))})
        else:
            await self._send(ws, {"t": "error", "re": msg.get("id"), "code": "unsupported", "message": f"{t}?"})

    async def _deny(self, ws, msg, why):
        await self._send(ws, {"t": "error", "re": msg.get("id"), "code": "denied", "message": why})

    async def _answer(self, device_id, ws, re_id, text, via, opts):
        try:
            reply = await _maybe(self.on_ask, device_id, text, via, opts)
        except Exception as e:      # noqa: BLE001
            log.warning("ask from %s failed: %s", device_id, e)
            await self._send(ws, {"t": "error", "re": re_id, "code": "failed", "message": "the brain failed"})
            return
        out = {"t": "answer", "re": re_id}
        parts = None
        if isinstance(reply, dict):
            out["text"] = str(reply.get("text") or "")
            if reply.get("heard") is not None:
                out["heard"] = str(reply["heard"])[:4000]       # what the hub recognised in a spoken ask
            if reply.get("audio") and opts.get("speak"):
                out["audio"] = reply["audio"]
            elif reply.get("audio_parts") is not None and opts.get("speak") and self.audio_after(device_id):
                parts = reply["audio_parts"]
                out["audio_follows"] = True
        else:
            out["text"] = str(reply or "")
        await self._send(ws, out)
        if parts is not None:
            await self._audio_parts(ws, re_id, parts)

    def audio_after(self, device_id):
        """The device takes a spoken answer or announcement in parts after its text (manifest audio.out.queue:
        `answer` / `say` with audio_follows, then `audio` messages it plays one after another)."""
        out = self.audio(device_id).get("out") or {}
        return isinstance(out, dict) and out.get("queue") is True

    async def _audio_parts(self, ws, re_id, parts):
        """`audio` messages for the answer or say `re_id`, one per part as each is ready, then one with end."""
        seq, gen = 0, self._hushes.get(id(ws), 0)
        try:
            async for audio in parts:
                if self._hushes.get(id(ws), 0) != gen:
                    break                   # hushed: the rest of this speech is not sent (it played on before)
                if audio:
                    await self._send(ws, {"t": "audio", "re": re_id, "seq": seq, "audio": audio})
                    seq += 1
        except Exception as e:      # noqa: BLE001 - the text is there; the voice stops here
            log.warning("audio parts for %s failed: %s", re_id, e)
        await self._send(ws, {"t": "audio", "re": re_id, "seq": seq, "end": True})

    async def _granted(self, device_id, ws, msg):
        try:
            extra = {"barge": True} if msg.get("barge") else {}
            r = await _maybe(self.on_wake, device_id, float(msg.get("score") or 0), float(msg.get("level") or 0),
                             bool(msg.get("active")), **extra) if self.on_wake else {"go": True, "session": None}
        except Exception as e:      # noqa: BLE001
            log.warning("wake from %s failed: %s", device_id, e)
            r = {"go": False}
        r = r or {}
        await self._send(ws, {"t": "granted", "re": msg.get("id"), "go": bool(r.get("go")), "session": r.get("session")})

    async def _request(self, device_id, rec, ws, msg):
        """A Level 2 request: the scope is checked here, the work is on_request's."""
        op, args = str(msg.get("op") or ""), msg.get("args") if isinstance(msg.get("args"), dict) else {}
        if op == "wake_model":     # §7.4.1: any device that listens (Level 1 too), answered here
            try:
                if not self.can_listen(device_id):
                    raise AdpError("denied", "this device is not one of Aurora's microphones")
                reply = {"t": "reply", "re": msg.get("id"), "ok": True,
                         "data": self.wake_model(str(args.get("name") or self.wake_word), str(args.get("format") or ""))}
            except AdpError as e:
                reply = {"t": "reply", "re": msg.get("id"), "ok": False, "error": {"code": e.code, "message": str(e)}}
            await self._send(ws, reply)
            return
        if op == "mcp":
            need = f"mcp:{args.get('server')}"
        elif op == "ticket":       # adp-v1-level2.md §4: unlock has its own scope, elevate and type share one
            need = "ticket:unlock" if args.get("action") == "unlock" else "ticket:elevate"
        elif op == "elevate_policy":   # the PC's own page shows and changes how its elevate tickets are decided
            need = "ticket:elevate"
        elif op == "ticket_key":   # the hub's public ticket key, for the helper to pin: any Level 2 device
            need = ""
        elif op in MANAGE_OPS:
            need = "manage"
        elif op in OPEN_OPS:
            need = ""
        elif op in LEVEL1_OPS:
            need = "" if rec.get("level") == 2 else LEVEL1_OPS[op]     # Aurora PC is trusted with far more
        else:
            need = REQUEST_SCOPES.get(op)
        try:
            if need is None:
                raise AdpError("unsupported", f"no op {op!r}")
            if (rec.get("level") != 2 and need != "manage" and op not in OPEN_OPS and op not in LEVEL1_OPS) or \
                    (need and need not in rec["scopes"]):
                raise AdpError("denied", f"{op} is not allowed for {device_id}")
            if self.on_request is None:
                raise AdpError("unsupported", "this hub answers no requests")
            data = await _maybe(self.on_request, device_id, op, args)
            reply = {"t": "reply", "re": msg.get("id"), "ok": True, "data": data}
        except AdpError as e:
            reply = {"t": "reply", "re": msg.get("id"), "ok": False, "error": {"code": e.code, "message": str(e)}}
        except Exception as e:      # noqa: BLE001
            log.warning("%s from %s failed: %s", op, device_id, e)
            reply = {"t": "reply", "re": msg.get("id"), "ok": False, "error": {"code": "failed", "message": str(e)[:300]}}
        try:
            await self._send(ws, reply)
        except Exception:       # noqa: BLE001
            pass

    # voice: Aurora's ears and mouths (§7.4) ---------------------------------------------------

    def _prefs(self, rec):
        p = {"listen": "listen" in rec["scopes"], "speak": rec.get("speak", True)}
        if self.wake_word:
            p["wake_word"] = self.wake_word
            p["wake_model"] = self._model_for(rec)
        if self.language:
            p["language"] = self.language
        return p

    # wake word models (§7.4.1) -----------------------------------------------------------------

    def _wake_files(self, name):
        """{format: [(file name, bytes)]} the hub has for a wake word (only known formats)."""
        if not self.wake_models or not name:
            return {}
        try:
            found = self.wake_models(name) or {}
        except Exception as e:      # noqa: BLE001
            log.warning("wake models of %s: %s", name, e)
            return {}
        return {f: files for f, files in found.items() if f in WAKE_FORMATS and files}

    @staticmethod
    def _wake_in(rec):
        """What a device declares about its wake word engine (manifest audio.in): formats, built-in words."""
        a = ((rec.get("manifest") or {}).get("audio") or {}).get("in") or {}
        a = a if isinstance(a, dict) else {}
        fmts = [f for f in a.get("wake_formats") or [] if f in WAKE_FORMATS]
        return fmts, [str(w) for w in a.get("wake_words") or []]

    def _model_for(self, rec, name=None):
        """The hub's model of the wake word in the first format the device runs: {"name", "format", "files":
        [{"name", "sha256", "size"}]}, or None (no such file: a word the device has built in, or none)."""
        name = name or self.wake_word
        fmts, _ = self._wake_in(rec)
        files = self._wake_files(name)
        for f in fmts:
            if f in files:
                return {"name": name, "format": f,
                        "files": [{"name": n, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)} for n, b in files[f]]}
        return None

    def wake_model(self, name, fmt):
        """The files of one wake word in one format, for a device to keep: {"name", "format", "files": [{"name",
        "sha256", "data" (standard base64, padded, as an ask's audio)}]}."""
        files = self._wake_files(name).get(fmt)
        if not files:
            raise AdpError("not_found", f"no {fmt or '?'} model of the wake word {name!r} on this hub")
        if sum(len(b) for _, b in files) > MAX_WAKE_MODEL:
            raise AdpError("too_big", f"the {fmt} model of {name!r} is over {MAX_WAKE_MODEL // 1024} KB")
        return {"name": name, "format": fmt,
                "files": [{"name": n, "sha256": hashlib.sha256(b).hexdigest(), "data": base64.b64encode(b).decode()}
                          for n, b in files]}

    def wake_support(self, device_id, name=None):
        """Whether a device can listen for a wake word: "builtin" (it has the word itself), "model" (the hub has
        it in a format the device runs), "missing" (neither: it keeps its old word) or "unknown" (the device does
        not say which formats it runs)."""
        rec = self.devices.get(device_id) or {}
        name = name or self.wake_word
        fmts, words = self._wake_in(rec)
        if name in words:
            return "builtin"
        if not fmts:
            return "unknown"
        return "model" if self._model_for(rec, name) else "missing"

    def audio(self, device_id):
        """What the device declares and what both sides switched: {"mic", "speaker"} bools plus the manifest's
        audio block."""
        rec = self.devices.get(device_id) or {}
        a = (rec.get("manifest") or {}).get("audio") or {}
        st = rec.get("settings") or {}
        return {"in": a.get("in"), "out": a.get("out"),
                "mic": bool(a.get("in")) and st.get("mic", True) is not False,
                "speaker": bool(a.get("out")) and st.get("speaker", True) is not False}

    def can_listen(self, device_id):
        rec = self.devices.get(device_id) or {}
        return (not rec.get("revoked") and "listen" in rec.get("scopes", []) and self.audio(device_id)["mic"])

    def can_speak(self, device_id, online=True):
        rec = self.devices.get(device_id) or {}
        return (not rec.get("revoked") and rec.get("speak", True) is not False and self.audio(device_id)["speaker"]
                and (self.online(device_id) or not online))

    def speakers(self):
        return [d for d in self.devices if self.can_speak(d)]

    def microphones(self):
        return [d for d in self.devices if self.can_listen(d) and self.online(d)]

    async def send(self, device_id, msg):
        """A hub -> device message (say, hush, phase, config, update). False when the device is offline."""
        ws = self._conns.get(device_id)
        if ws is None:
            return False
        try:
            await self._send(ws, {"id": _msg_id(), **msg})
            return True
        except Exception:       # noqa: BLE001
            return False

    async def say(self, device_id, text, audio=None, interim=False, show=None):
        if not self.can_speak(device_id):
            return False
        msg = {"t": "say", "text": text}
        if audio:
            msg["audio"] = audio
        if interim:
            msg["interim"] = True
        if show:
            msg["show"] = show
        return await self.send(device_id, msg)

    async def say_parts(self, device_id, text, parts, show=None):
        """say with the text at once and the voice after it in parts (parts: an async iterator of base64
        audio), for a device with audio.out.queue."""
        ws = self._conns.get(device_id)
        if ws is None or not self.can_speak(device_id):
            return False
        mid = _msg_id()
        msg = {"id": mid, "t": "say", "text": text, "audio_follows": True}
        if show:
            msg["show"] = show
        try:
            await self._send(ws, msg)
            await self._audio_parts(ws, mid, parts)
            return True
        except Exception:       # noqa: BLE001
            return False

    async def hush(self, device_id=None):
        """Stop speaking: the device drops what it plays and what it queued, and the parts of a speech still
        being made for it are not sent."""
        for d in ([device_id] if device_id else list(self._conns)):
            ws = self._conns.get(d)
            if ws is not None:
                self._hushes[id(ws)] = self._hushes.get(id(ws), 0) + 1
            if self.audio(d)["out"]:
                await self.send(d, {"t": "hush"})

    async def configure(self, device_id, values):
        """Pass the user's changes from Aurora's card to the device (§7.5)."""
        return await self.send(device_id, {"t": "config", "values": values})

    async def set_prefs(self, device_id, listen=None, speak=None):
        """Aurora's own switches for a device: whether it is one of Aurora's microphones (the listen scope, only
        if it asked for it) and whether Aurora speaks there. The device's page shows them read-only."""
        rec = self.devices.get(device_id)
        if rec is None:
            raise AdpError("bad_request", "no such device")
        if listen is not None:
            wants = set((rec.get("manifest") or {}).get("wants") or [])
            if listen and "listen" not in wants:
                raise AdpError("denied", f"{device_id} did not ask to listen")
            rec["scopes"] = sorted((set(rec["scopes"]) | {"listen"}) if listen else (set(rec["scopes"]) - {"listen"}))
        if speak is not None:
            rec["speak"] = bool(speak)
        self._save()
        self._changed(device_id)
        p = self._prefs(rec)
        await self.configure(device_id, {f"aurora_{k}": v for k, v in p.items()})

    async def set_wake_word(self, name):
        """The one wake word, chosen in Aurora's settings: every connected device that listens is told now,
        the others in their next welcome. Each gets the hub's model of it in a format it runs (aurora_wake_model),
        or null. Call it again with the same word when the hub's model files of it change."""
        self.wake_word = str(name or "")[:64]
        for device_id in list(self._conns):
            if self.audio(device_id)["in"]:
                rec = self.devices.get(device_id) or {}
                await self.send(device_id, {"t": "config", "values": {"aurora_wake_word": self.wake_word,
                                                                      "aurora_wake_model": self._model_for(rec)}})

    async def grant(self, device_id, scopes, on=True):
        """Give (or take back) scopes a paired device asked for after it was approved (its manifest "wants" grew,
        e.g. Aurora PC's ticket:elevate once its elevated helper is installed). Only scopes it asked for."""
        rec = self.devices.get(device_id)
        if rec is None:
            raise AdpError("bad_request", "no such device")
        wants = set((rec.get("manifest") or {}).get("wants") or [])
        scopes = set(scopes)
        if on and not scopes <= wants:
            raise AdpError("denied", f"{device_id} did not ask for {sorted(scopes - wants)}")
        rec["scopes"] = sorted((set(rec["scopes"]) | scopes) if on else (set(rec["scopes"]) - scopes))
        self._save()
        self._changed(device_id)
        await self.send(device_id, {"t": "scopes", "scopes": rec["scopes"]})
        return rec["scopes"]

    # using devices ----------------------------------------------------------------------------

    def online(self, device_id):
        return device_id in self._conns

    def address(self, device_id):
        """The IP address a connected device talks from, or None."""
        ws = self._conns.get(device_id)
        addr = getattr(ws, "remote_address", None) if ws is not None else None
        return addr[0] if addr else None

    def _spec(self, device_id, tool):
        rec = self.devices.get(device_id) or {}
        return next((t for t in (rec.get("manifest") or {}).get("tools", []) if t.get("name") == tool), None)

    def hub_permission(self, device_id, tool):
        """Aurora's side for one tool: the user's choice on the card, else by its risk (high -> ask)."""
        rec = self.devices.get(device_id) or {}
        chosen = (rec.get("tools") or {}).get(tool)
        if chosen in ("allow", "ask", "deny"):
            return chosen
        spec = self._spec(device_id, tool)
        if spec is None:
            return "deny"
        return "ask" if spec.get("risk") == "high" else "allow"

    def permission(self, device_id, tool):
        """The effective allow | ask | deny: the stricter of Aurora's choice and the device's own confirm."""
        perm = self.hub_permission(device_id, tool)
        spec = self._spec(device_id, tool)
        if spec is None:
            return "deny"
        if perm == "allow" and spec.get("confirm"):
            return "ask"
        return perm

    def tools(self, device_id):
        """The tools the brain may be offered: in the manifest and not denied."""
        rec = self.devices.get(device_id) or {}
        return [t for t in (rec.get("manifest") or {}).get("tools", [])
                if self.permission(device_id, t.get("name")) != "deny"]

    async def call(self, device_id, tool, args=None, timeout=30, confirmed=False, secrets=None):
        """Run a device's tool. Returns the MCP content list; AdpError on refusal, failure or timeout.
        secrets ({label: value}, Level 2 only) travel sealed to the device's key, bound to this call."""
        perm = self.permission(device_id, tool)
        if perm == "deny":
            raise AdpError("denied", f"{tool} on {device_id} is not allowed")
        if perm == "ask" and not confirmed:
            raise AdpError("needs_confirmation", f"{tool} on {device_id} needs the user's yes first")
        ws = self._conns.get(device_id)
        if ws is None:
            raise AdpError("offline", f"{device_id} is not connected")
        mid = _msg_id()
        msg = {"t": "call", "id": mid, "tool": tool, "args": args or {}, "exp": int(time.time() + timeout)}
        if confirmed:
            msg["confirmed"] = True
        if secrets:
            rec = self.devices[device_id]
            if rec.get("level") != 2:
                raise AdpError("denied", "secrets go to Level 2 devices only")
            public = bytes.fromhex(rec["public"])
            msg["secrets"] = {k: _b64(crypto.seal(public, v, device_id, mid)) for k, v in secrets.items()}
        fut = asyncio.get_running_loop().create_future()
        fut.device_id = device_id
        self._calls[mid] = fut
        try:
            await self._send(ws, msg)
            msg = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            await self._send(ws, {"t": "cancel", "re": mid})
            raise AdpError("expired", f"{tool} on {device_id} took longer than {timeout} s") from None
        finally:
            self._calls.pop(mid, None)
        if not msg.get("ok"):
            err = msg.get("error") or {}
            raise AdpError(err.get("code") or "failed", err.get("message") or "the tool failed")
        return msg.get("content") or []

    async def read(self, device_id, uri, timeout=10):
        """A resource the device declares in its manifest (aurora://context, aurora://state): its text."""
        rec = self.devices.get(device_id) or {}
        if uri not in {r.get("uri") for r in (rec.get("manifest") or {}).get("resources", [])}:
            raise AdpError("denied", f"{device_id} has no resource {uri}")
        ws = self._conns.get(device_id)
        if ws is None:
            raise AdpError("offline", f"{device_id} is not connected")
        mid = _msg_id()
        fut = asyncio.get_running_loop().create_future()
        fut.device_id = device_id
        self._calls[mid] = fut
        try:
            await self._send(ws, {"t": "read", "id": mid, "uri": uri, "exp": int(time.time() + timeout)})
            msg = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise AdpError("expired", f"{uri} on {device_id} took longer than {timeout} s") from None
        finally:
            self._calls.pop(mid, None)
        if not msg.get("ok"):
            err = msg.get("error") or {}
            raise AdpError(err.get("code") or "failed", err.get("message") or "")
        return "".join(c.get("text", "") for c in msg.get("content") or [] if c.get("type") == "text")

    def _revoke_record(self, device_id):
        rec = self.devices.get(device_id)
        if rec is None:
            return
        self.revoked.add(rec["serial"])
        rec["revoked"] = True
        self._save()
        self._changed(device_id)

    async def revoke(self, device_id):
        """Unpair a device from the admin page: it is told now if connected, or at its next connection."""
        self._revoke_record(device_id)
        ws = self._conns.get(device_id)
        if ws is not None:
            mid, exp = _msg_id(), int(time.time() + 300)
            sig = crypto.sign(self.ca_key, "adp-v1-unpair", device_id, mid, exp)
            try:
                await self._send(ws, {"t": "unpair", "id": mid, "exp": exp, "sig": _b64(sig), "reason": "revoked"})
                await ws.close(1000, "revoked")
            except Exception:       # noqa: BLE001
                pass

    def forget(self, device_id):
        """Remove a revoked device from the list (its certificate stays refused)."""
        rec = self.devices.get(device_id)
        if rec and rec.get("revoked"):
            del self.devices[device_id]
            self._save()

    def device_list(self):
        now = time.time()
        out = []
        for d, r in self.devices.items():
            m = r.get("manifest") or {}
            a = self.audio(d)
            out.append({
                "device_id": d, "name": r["name"], "kind": r["kind"], "ui": r.get("ui"), "level": r.get("level", 1),
                "sw": r.get("sw"), "place": m.get("place") or "", "online": self.online(d),
                "revoked": r.get("revoked", False), "scopes": r["scopes"], "wants": m.get("wants") or [],
                "last_seen_s": int(now - r["last_seen"]) if r.get("last_seen") else None,
                "audio": {"mic": bool(a["in"]), "speaker": bool(a["out"]), "mic_on": a["mic"], "speaker_on": a["speaker"],
                          "listen": "listen" in r["scopes"], "speak": r.get("speak", True) is not False},
                "settings": {"schema": m.get("settings"), "values": r.get("settings")} if m.get("settings") else None,
                "tools": [{"name": t.get("name"), "risk": t.get("risk", "low"), "confirm": bool(t.get("confirm")),
                           "description": str(t.get("description") or "").strip().splitlines()[0][:160]
                           if str(t.get("description") or "").strip() else "",
                           "permission": self.hub_permission(d, t.get("name")),
                           "effective": self.permission(d, t.get("name"))}
                          for t in m.get("tools", [])]})
        return out

    # for thread-based callers ----------------------------------------------------------------

    def call_threadsafe(self, device_id, tool, args=None, timeout=30, confirmed=False):
        return asyncio.run_coroutine_threadsafe(self.call(device_id, tool, args, timeout, confirmed),
                                                self.loop).result(timeout + 5)

    def revoke_threadsafe(self, device_id):
        return asyncio.run_coroutine_threadsafe(self.revoke(device_id), self.loop).result(10)


def _b64(data):
    from .pairing import b64
    return b64(data)


def _unb64(text):
    from .pairing import unb64
    try:
        return unb64(text or "")
    except PairingError:
        return b""
