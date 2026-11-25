"""A Wyoming speech-to-text server (rhasspy/wyoming-faster-whisper, the optional "whisper" compose profile, or
any other Wyoming ASR: Vosk, a Home Assistant add-on...). The model is the server's own choice (WHISPER_MODEL in
.env); the address is STT (default 127.0.0.1:10300)."""

import os
import socket

import speech

ID = "wyoming"
NAME = "Wyoming server"
NOTE = "A separate speech server"
LICENSE = "MIT"
ORDER = 10
MODELS = []
SERVER = os.environ.get("STT", "127.0.0.1:10300")
RATE, CHUNK = 16000, 1280


def available():
    host, port = SERVER.rsplit(":", 1)
    try:
        with socket.create_connection((host, int(port)), timeout=1.5):
            return True
    except OSError:
        return False


def describe(status):
    return f"Wyoming ({SERVER})"


class Engine:
    def __init__(self, device="auto", model="auto", cache=None):
        self.state = {"state": "ready", "model": "", "device": "", "error": None, "last_ms": None}

    def start(self):
        pass

    def configure(self, device=None, model=None):
        pass

    def status(self):
        return dict(self.state)

    def transcribe(self, pcm, language="en", hotwords=""):
        host, port = SERVER.rsplit(":", 1)
        with socket.create_connection((host, int(port)), timeout=10) as s:
            s.settimeout(60)
            speech.wyoming_send(s, "transcribe", {"language": language})
            fmt = {"rate": RATE, "width": 2, "channels": 1}
            speech.wyoming_send(s, "audio-start", fmt)
            for i in range(0, len(pcm), CHUNK * 2):
                speech.wyoming_send(s, "audio-chunk", fmt, pcm[i:i + CHUNK * 2])
            speech.wyoming_send(s, "audio-stop", {})
            for etype, data, _ in speech.wyoming_events(s):
                if etype == "transcript":
                    return (data.get("text") or "").strip()
        return ""
