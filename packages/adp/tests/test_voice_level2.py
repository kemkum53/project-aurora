"""Voice (§7.4), settings (§7.5), the device's own confirmation, tools from elsewhere, and Level 2 requests and
sealed secrets (adp-v1-level2.md), over a real hub and device on localhost."""

import asyncio

import pytest

import adp
from adp import crypto, store

from test_channel import finish, paired, until


class Rig:
    def __init__(self, tmp_path, scopes=None):
        self.hub = adp.Hub(store.FileStore(tmp_path / "hub"), host="127.0.0.1", port=0, name="Test hub")
        self.scopes, self.phases, self.tasks, self.wakes = scopes, [], [], []
        self.hub.on_pending = lambda req: self.hub.approve(req["pair_id"], scopes=self.scopes)
        self.hub.on_ask = self._ask
        self.hub.on_wake = self._wake
        self.hub.on_phase = lambda d, ph: self.phases.append((d, ph))
        self.hub.on_task = lambda d, msg: self.tasks.append((d, msg["task"], msg["state"]))
        self.hub.on_request = self._request

    async def _ask(self, device_id, text, via, opts):
        return {"text": f"{via}:{text}:{opts['followup']}", "audio": "UklGRg=="}

    async def _wake(self, device_id, score, level, active):
        self.wakes.append((device_id, score, level, active))
        return {"go": score > 0.5, "session": "s1"}

    async def _request(self, device_id, op, args):
        if op == "redact":
            return {"text": args["text"].replace("1234", "«secret:pin»")}
        if op == "mcp":
            return {"server": args["server"], "ok": True}
        raise adp.AdpError("failed", "no")

    @property
    def addr(self):
        return f"127.0.0.1:{self.hub.port}"


def speaker(st=None, **kw):
    dev = adp.Device(kind="camera", name="Living room camera", sw="t 1", store=st or store.MemoryStore(),
                     wants=kw.pop("wants", ["listen", "notify"]), place="Living room",
                     audio={"in": {"wake": "local", "stt": "local"}, "out": {"plays": ["wav"]}}, **kw)
    values = {"mic": True, "speaker": True, "volume": 50}

    def apply(changed):
        values.update({k: v for k, v in changed.items() if k in values})
        return values

    dev.settings({"type": "object", "properties": {"mic": {"type": "boolean"}, "speaker": {"type": "boolean"},
                                                   "volume": {"type": "integer"}}}, lambda: dict(values), apply)
    dev.values = values
    return dev


def test_seal_roundtrip():
    key = crypto.new_key()
    sealed = crypto.seal(crypto.public_der(key), "password", "pc", "m1")
    assert crypto.unseal(key, sealed, "pc", "m1") == "password".encode()
    with pytest.raises(crypto.CryptoError):
        crypto.unseal(key, sealed, "pc", "m2")              # bound to the call
    with pytest.raises(crypto.CryptoError):
        crypto.unseal(crypto.new_key(), sealed, "pc", "m1")


def test_voice_device(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = speaker()
        said, hushed, prefs = [], [], []
        dev.on_say = lambda msg: said.append(msg["text"])
        dev.on_hush = lambda: hushed.append(True)
        dev.on_aurora = lambda p: prefs.append(p)
        task = await paired(rig, dev)
        assert dev.aurora == {"listen": True, "speak": True}
        h = rig.hub
        assert h.can_listen("camera") and h.can_speak("camera")
        assert h.speakers() == ["camera"] and h.microphones() == ["camera"]

        assert await dev.wake_async(0.9, 40, active=True) == {"go": True, "session": "s1"}
        assert (await dev.wake_async(0.2))["go"] is False
        assert rig.wakes[0] == ("camera", 0.9, 40.0, True)
        await dev.phase_async("listening")
        r = await dev.ask_async("turn on the light", via="voice", followup=True, session="s1", speak=True, full=True)
        assert r["text"] == "voice:turn on the light:True" and r["audio"] == "UklGRg=="
        r = await dev.ask_async("what time is it", via="voice", full=True)       # no speak: no audio
        assert "audio" not in r
        with pytest.raises(PermissionError):
            await dev.ask_async("typed it")                                   # typed needs the ask scope
        await until(lambda: rig.phases)
        assert rig.phases == [("camera", "listening")]

        assert await h.say("camera", "Task done", audio="UklGRg==")
        await h.hush()
        await until(lambda: said and hushed)
        assert said == ["Task done"]

        # the device's own page switches its speaker off: Aurora stops using it
        dev.values["speaker"] = False
        dev.settings_changed()
        await until(lambda: not h.can_speak("camera"))
        assert await h.say("camera", "x") is False
        # Aurora's card switches it back on through config
        await h.configure("camera", {"speaker": True})
        await until(lambda: h.can_speak("camera"))
        assert dev.values["speaker"] is True

        # Aurora's own switches: no longer one of its ears, no longer speaks there
        await h.set_prefs("camera", listen=False, speak=False)
        await until(lambda: dev.aurora == {"listen": False, "speak": False})
        assert not h.can_speak("camera") and not h.can_listen("camera")
        with pytest.raises(PermissionError):
            await dev.wake_async(0.9)
        listed = h.device_list()[0]
        assert listed["place"] == "Living room" and listed["audio"] == {
            "mic": True, "speaker": True, "mic_on": True, "speaker_on": True, "listen": False, "speak": False}
        assert listed["settings"]["values"]["volume"] == 50
        await finish(dev, task)
        await h.stop()
    asyncio.run(main())


def test_device_confirm_and_external_tools(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = adp.Device(kind="pc", name="PC", store=store.MemoryStore(), wants=[], level=2)
        seen = []

        @dev.tool("Shut the PC down", confirm=True)
        def shutdown():
            return "bye"

        def handler(name, args, info):
            seen.append((name, args, info.confirmed, info.secrets))
            return f"{name} ok"

        dev.set_tools([{"name": "windows_Click", "description": "Click", "inputSchema": {"type": "object"}}], handler)
        task = await paired(rig, dev)
        h = rig.hub
        assert h.hub_permission("pc", "shutdown") == "allow" and h.permission("pc", "shutdown") == "ask"
        with pytest.raises(adp.AdpError) as e:
            await h.call("pc", "shutdown")
        assert e.value.code == "needs_confirmation"
        # even if the hub forgot, the device itself refuses without the user's yes
        h.devices["pc"]["manifest"]["tools"][1].pop("confirm")
        with pytest.raises(adp.AdpError) as e:
            await h.call("pc", "shutdown")
        assert e.value.code == "needs_confirmation"
        assert (await h.call("pc", "shutdown", confirmed=True))[0]["text"] == "bye"

        assert (await h.call("pc", "windows_Click", {"x": 1}))[0]["text"] == "windows_Click ok"
        assert seen[-1] == ("windows_Click", {"x": 1}, False, {})

        # the tool set changes on the device: the hub gets the new manifest
        dev.set_tools([{"name": "files_read", "description": "Read", "inputSchema": {"type": "object"}}], handler)
        await until(lambda: [t["name"] for t in h.tools("pc")] == ["files_read", "shutdown"])
        await finish(dev, task)
        await h.stop()
    asyncio.run(main())


def test_level2_requests_and_secrets(tmp_path):
    async def main():
        rig = Rig(tmp_path, scopes=["task", "redact", "mcp:memory"])
        await rig.hub.start()
        dev = adp.Device(kind="pc", name="PC", store=store.MemoryStore(), level=2,
                         wants=["task", "redact", "mcp:memory", "secret:use"])
        got = []
        dev.set_tools([{"name": "type_text", "description": "Type", "inputSchema": {"type": "object"}}],
                      lambda name, args, info: got.append(info.secrets) or "typed")
        task = await paired(rig, dev)
        h = rig.hub
        assert await dev.request_async("redact", {"text": "pin 1234"}) == {"text": "pin «secret:pin»"}
        assert (await dev.request_async("mcp", {"server": "memory"}))["ok"]
        for op, args in (("secret", {"name": "wifi"}), ("mcp", {"server": "mail"}), ("vault_names", {})):
            with pytest.raises(adp.AdpError) as e:             # not granted
                await dev.request_async(op, args)
            assert e.value.code == "denied"
        with pytest.raises(adp.AdpError) as e:
            await dev.request_async("shell", {})
        assert e.value.code == "unsupported"

        await dev.task_update_async("t1", "done", result="ok", announce=True)
        await until(lambda: rig.tasks)
        assert rig.tasks == [("pc", "t1", "done")]

        await h.call("pc", "type_text", {"text": "«secret:wifi»"}, secrets={"wifi": "s3cr3t"})
        assert got == [{"wifi": "s3cr3t"}]
        await finish(dev, task)
        await h.stop()
    asyncio.run(main())


def test_level1_device_gets_no_secrets_and_no_requests(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = speaker()
        dev.set_tools([{"name": "show", "description": "Show", "inputSchema": {"type": "object"}}],
                      lambda name, args, info: "ok")
        task = await paired(rig, dev)
        with pytest.raises(adp.AdpError) as e:
            await rig.hub.call("camera", "show", secrets={"wifi": "x"})
        assert e.value.code == "denied"
        with pytest.raises(adp.AdpError) as e:
            await dev.request_async("redact", {"text": "x"})
        assert e.value.code == "denied"
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_resources(tmp_path):
    async def main():
        rig = Rig(tmp_path)
        await rig.hub.start()
        dev = speaker()
        dev.resource("aurora://state", "The camera's switches", lambda: '{"privacy": false}')
        task = await paired(rig, dev)
        assert await rig.hub.read("camera", "aurora://state") == '{"privacy": false}'
        with pytest.raises(adp.AdpError) as e:
            await rig.hub.read("camera", "aurora://secrets")
        assert e.value.code == "denied"
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_spoken_audio_ask_and_tls12(tmp_path):
    """A device that cannot recognise speech (the ESP32 satellite) sends the recording in `ask`; and the hub
    takes TLS 1.2 with an ECDHE + AEAD cipher, the most the ESP32 Arduino core's mbedTLS speaks."""
    import base64
    import json
    import ssl

    from websockets.asyncio.client import connect

    from adp import tls

    async def main():
        rig = Rig(tmp_path)

        async def ask(device_id, text, via, opts):
            pcm = opts.get("audio")
            return {"text": f"got {len(pcm or b'')} bytes", "heard": "what time is it", "audio": "UklGRg=="}
        rig.hub.on_ask = ask
        await rig.hub.start()
        dev = speaker()
        task = await paired(rig, dev)
        pcm = bytes(range(256)) * 10
        r = await dev._round_trip({"t": "ask", "text": "", "via": "voice", "session": "s1", "speak": True,
                                   "audio": base64.b64encode(pcm).decode()}, 10)
        assert r["t"] == "answer" and r["text"] == "got 2560 bytes" and r["heard"] == "what time is it"
        assert r["audio"] == "UklGRg=="
        bad = await dev._round_trip({"t": "ask", "via": "voice", "audio": "%%%"}, 10)
        assert bad["t"] == "error" and bad["code"] == "bad_request"

        ident = dev.identity
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_verify_locations(cadata=crypto.cert_to_pem(ident.hub_ca).decode())
        tls._load_chain(ctx, ident.cert, ident.key)
        await finish(dev, task)
        async with connect(f"wss://{rig.addr}/adp/v1/channel", ssl=ctx, subprotocols=["adp.v1"]) as ws:
            assert ws.transport.get_extra_info("ssl_object").version() == "TLSv1.2"
            await ws.send(json.dumps({"t": "hello", "versions": [1], "sw": "esp 1", "manifest_hash": "x"}))
            welcome = json.loads(await ws.recv())
            assert welcome["t"] == "welcome" and welcome["device_id"] == ident.device_id
        weak = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        weak.check_hostname, weak.verify_mode = False, ssl.CERT_NONE
        weak.maximum_version = ssl.TLSVersion.TLSv1_2
        weak.set_ciphers("AES128-GCM-SHA256")                      # no forward secrecy: refused
        with pytest.raises((ssl.SSLError, OSError)):
            async with connect(f"wss://{rig.addr}/adp/v1/channel", ssl=weak, subprotocols=["adp.v1"]):
                pass
        await rig.hub.stop()
    asyncio.run(main())


def test_open_ui_request_for_level1(tmp_path):
    """`ui` (an interface's texts) is open to every paired device, Level 1 included; other ops stay closed."""
    async def main():
        rig = Rig(tmp_path)

        async def request(device_id, op, args):
            return {"language": args.get("language") or "en", "strings": {"Save": "Kaydet"}}
        rig.hub.on_request = request
        await rig.hub.start()
        dev = speaker()
        task = await paired(rig, dev)
        r = await dev.request_async("ui", {"language": "tr"})
        assert r == {"language": "tr", "strings": {"Save": "Kaydet"}}
        with pytest.raises(adp.AdpError):
            await dev.request_async("redact", {"text": "x"})
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_voice_after_text(tmp_path):
    """audio.out.queue: the answer's text comes at once, its voice after it in parts; say the same. A device
    without queue gets the whole audio in the answer, as before."""
    async def main():
        rig = Rig(tmp_path)
        made = asyncio.Event()

        async def parts():
            yield "UA=="
            await made.wait()                 # the second part is made after the text was received
            yield "UB=="

        async def ask(device_id, text, via, opts):
            return {"text": "first. second.", "audio": None, "audio_parts": parts()}
        rig.hub.on_ask = ask
        await rig.hub.start()
        dev = adp.Device(kind="phone", name="Phone", sw="t 1", store=store.MemoryStore(), wants=["ask", "listen"],
                         audio={"in": {"wake": "none", "stt": "local"}, "out": {"plays": ["wav"], "queue": True}})
        got = []
        dev.on_audio = lambda msg: got.append((msg["re"], msg.get("seq"), msg.get("audio"), bool(msg.get("end"))))
        said = []
        dev.on_say = lambda msg: said.append(msg)
        task = await paired(rig, dev)
        assert rig.hub.audio_after("phone")
        r = await dev.ask_async("hello", speak=True, full=True)
        assert r["text"] == "first. second." and r.get("audio_follows") is True and "audio" not in r
        made.set()
        await until(lambda: got and got[-1][3])
        assert [g[1:] for g in got] == [(0, "UA==", False), (1, "UB==", False), (2, None, True)]
        assert len({g[0] for g in got}) == 1

        async def one():
            yield "UC=="
        assert await rig.hub.say_parts("phone", "Task done", one())
        await until(lambda: said and len(got) == 5)
        assert said[0]["text"] == "Task done" and said[0]["audio_follows"] is True and "audio" not in said[0]
        assert got[3] == (said[0]["id"], 0, "UC==", False) and got[4][3] is True
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_barge_in(tmp_path):
    """§6.3: a wake heard while the device spoke says so (barge), the hub learns it; a hush stops the parts of a
    speech still being sent, the rest of it never arrives."""
    async def main():
        rig = Rig(tmp_path)
        barged = []

        async def wake(device_id, score, level, active, barge=False):
            barged.append(barge)
            return {"go": True, "session": "s1"}
        rig.hub.on_wake = wake
        await rig.hub.start()
        dev = adp.Device(kind="phone", name="Phone", sw="t 1", store=store.MemoryStore(), wants=["ask", "listen"],
                         audio={"in": {"wake": "local", "stt": "local", "barge_in": True},
                                "out": {"plays": ["wav"], "queue": True}})
        got = []
        dev.on_audio = lambda msg: got.append((msg.get("seq"), msg.get("audio"), bool(msg.get("end"))))
        dev.on_hush = lambda: None
        task = await paired(rig, dev)
        assert (await dev.wake_async(0.9, barge=True))["go"] and (await dev.wake_async(0.9))["go"]
        assert barged == [True, False]

        second = asyncio.Event()

        async def parts():
            yield "UA=="
            await second.wait()
            yield "UB=="               # made after the hush: never sent
            yield "UC=="
        sending = asyncio.ensure_future(rig.hub.say_parts("phone", "A long answer", parts()))
        await until(lambda: got)
        await rig.hub.hush("phone")
        second.set()
        await sending
        await until(lambda: got and got[-1][2])
        assert [g[1] for g in got] == ["UA==", None] and got[-1][2] is True
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_no_queue_keeps_whole_audio(tmp_path):
    async def main():
        rig = Rig(tmp_path)

        async def parts():
            yield "UA=="

        async def ask(device_id, text, via, opts):
            return {"text": "x", "audio": None, "audio_parts": parts()}
        rig.hub.on_ask = ask
        await rig.hub.start()
        dev = speaker()
        got = []
        dev.on_audio = lambda msg: got.append(msg)
        task = await paired(rig, dev)
        assert not rig.hub.audio_after("camera")
        r = await dev.ask_async("hi", via="voice", speak=True, full=True)
        assert r["text"] == "x" and "audio_follows" not in r
        await asyncio.sleep(0.2)
        assert got == []
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())


def test_wake_word_models_by_format(tmp_path):
    """§7.4.1: the device says which wake word formats it runs; the hub offers its model in the first of them
    (welcome and config), hands the files over a `wake_model` request, and says which devices lack the word."""
    async def main():
        rig = Rig(tmp_path)
        models = {"hey_aurora": {"openwakeword": [("hey_aurora.onnx", b"onnx-bytes")],
                                 "micro": [("hey_aurora_micro.tflite", b"tfl"), ("hey_aurora_micro.json", b"{}")]}}
        rig.hub.wake_models = lambda name: models.get(name, {})
        rig.hub.wake_word = "hey_aurora"
        await rig.hub.start()
        dev = adp.Device(kind="satellite", name="Kitchen", sw="t 1", store=store.MemoryStore(), wants=["listen"],
                         audio={"in": {"wake": "local", "stt": "hub", "wake_formats": ["micro"],
                                       "wake_words": ["hey_jarvis"]}})
        task = await paired(rig, dev)
        await until(lambda: (dev.aurora.get("wake_model") or {}).get("format") == "micro")
        assert [f["name"] for f in dev.aurora["wake_model"]["files"]] == ["hey_aurora_micro.tflite",
                                                                         "hey_aurora_micro.json"]
        did = next(iter(rig.hub.devices))
        assert rig.hub.wake_support(did) == "model"
        assert rig.hub.wake_support(did, "hey_jarvis") == "builtin"
        assert rig.hub.wake_support(did, "alexa") == "missing"
        paths = await dev.wake_model_async(tmp_path / "ww")
        assert sorted(p.name for p in paths) == ["hey_aurora_micro.json", "hey_aurora_micro.tflite"]
        assert (tmp_path / "ww" / "hey_aurora_micro.tflite").read_bytes() == b"tfl"
        with pytest.raises(adp.AdpError):
            await dev.wake_model_async(tmp_path / "ww", fmt="openwakeword_tflite")
        # a word the hub has no file of in the device's format: the device is told null and keeps its own
        await rig.hub.set_wake_word("hey_jarvis")
        await until(lambda: dev.aurora.get("wake_word") == "hey_jarvis")
        assert dev.aurora.get("wake_model") is None
        await finish(dev, task)
        await rig.hub.stop()
    asyncio.run(main())
