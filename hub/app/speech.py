"""Speech for the hub: the hub's own speech recognizer (one of engines/stt, the live setting stt_engine; the hub
decides in hub.transcribe whether a device's GPU does it instead), the Wyoming protocol the engines use, and the
loopback relay for the camera on this machine. Text to speech is in tts.py and engines/tts.

    STT_RELAY_PORT   the camera arm on this machine asks here (loopback only, Wyoming; default 10310)
"""

import json
import logging
import os
import paths

log = logging.getLogger("speech")

RELAY_PORT = int(os.environ.get("STT_RELAY_PORT", "10310"))
ENGINE = None            # the chosen engine's Engine, set up by start_engine
ENGINE_ID = ""


class SpeechError(Exception):
    pass


def wyoming_send(sock, etype, data, payload=b""):
    body = json.dumps(data).encode()
    head = {"type": etype, "version": "1.5.0", "data_length": len(body)}
    if payload:
        head["payload_length"] = len(payload)
    sock.sendall(json.dumps(head).encode() + b"\n" + body + payload)


def wyoming_events(sock):
    f = sock.makefile("rb")
    while True:
        line = f.readline()
        if not line:
            return
        head = json.loads(line)
        data = head.get("data") or {}
        if head.get("data_length"):
            data.update(json.loads(f.read(head["data_length"])))
        payload = f.read(head["payload_length"]) if head.get("payload_length") else b""
        yield head["type"], data, payload


def engines():
    """{id: module} of engines/stt."""
    import engines as e
    return e.load("stt")


def pick(want="auto"):
    """The engine id to use: the one wanted while it is there, else the first available."""
    all_ = engines()
    if want and want != "auto" and want in all_:
        return want
    for k, m in all_.items():
        try:
            if m.available():
                return k
        except Exception:       # noqa: BLE001
            continue
    return next(iter(all_), "")


def start_engine(device="auto", model="auto", cache=str(paths.STATE / "models"), engine="auto"):
    """The hub's own speech recognition, loaded in the background."""
    global ENGINE, ENGINE_ID
    eid = pick(engine)
    mod = engines().get(eid)
    if mod is None:
        log.warning("no speech recognition engine")
        ENGINE, ENGINE_ID = None, ""
        return None
    ENGINE, ENGINE_ID = mod.Engine(device, model, cache=cache), eid
    ENGINE.start()
    log.info("speech recognition on the hub: %s", mod.NAME)
    return ENGINE


def configure(device="auto", model="auto", engine="auto", cache=str(paths.STATE / "models")):
    """Settings changed: another engine is started, the same one gets the new wishes."""
    if ENGINE is None or pick(engine) != ENGINE_ID:
        return start_engine(device, model, cache, engine)
    ENGINE.configure(device, model)
    return ENGINE


def status():
    if ENGINE is None:
        return {"state": "off", "engine": "", "label": ""}
    mod = engines().get(ENGINE_ID)
    st = ENGINE.status()
    return {**st, "engine": ENGINE_ID, "label": mod.describe(st) if mod else ""}


def transcribe(pcm, language="en", hotwords=""):
    """16 kHz mono s16le -> text with the hub's own recognizer."""
    if ENGINE is None:
        raise SpeechError("no speech recognition on the hub")
    return ENGINE.transcribe(pcm, language, hotwords)


def relay(handler, port=RELAY_PORT):
    """A Wyoming speech-to-text server on the loopback for the camera arm on this machine (it spoke to a PC's open
    port before, 2026-11-18): every request goes through handler(pcm) -> text, i.e. hub.transcribe."""
    import socketserver
    import threading

    class Conn(socketserver.BaseRequestHandler):
        def handle(self):
            pcm = bytearray()
            try:
                for etype, data, payload in wyoming_events(self.request):
                    if etype == "describe":
                        wyoming_send(self.request, "info", {"asr": [{"name": "aurora", "installed": True,
                                                                    "attribution": {"name": "Aurora", "url": ""},
                                                                    "models": []}]})
                    elif etype == "audio-chunk":
                        pcm += payload
                    elif etype == "audio-stop":
                        text = handler(bytes(pcm))
                        wyoming_send(self.request, "transcript", {"text": text or ""})
                        return
            except (OSError, ValueError) as e:
                log.info("stt relay: %s", e)

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    try:
        srv = Server(("127.0.0.1", port), Conn)
    except OSError as e:
        log.warning("stt relay not started on %d: %s", port, e)
        return None
    threading.Thread(target=srv.serve_forever, name="stt-relay", daemon=True).start()
    log.info("stt relay for local devices on 127.0.0.1:%d", port)
    return srv
