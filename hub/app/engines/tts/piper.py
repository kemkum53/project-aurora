"""Piper on the hub (rhasspy/wyoming-piper, docker compose): always there, fast on a Raspberry Pi, a little
robotic. It is the fallback of every other engine, so a reply is never silent.

A voice is a Piper model name ("tr_TR-dfki-medium"); the server downloads one the first time it is asked for. A
model of your own (<name>.onnx + <name>.onnx.json) put into the piper container's /data is offered too.
"""

import logging
import os
import socket
import time

import speech

ID = "piper"
NAME = "Piper"
KIND = "local"
NOTE = "On the hub, always there"
LICENSE = "MIT (each voice has its own licence)"
KEYS = ()
ORDER = 0
FALLBACK = True
SERVER = os.environ.get("TTS") or os.environ.get("PIPER", "127.0.0.1:10200")
log = logging.getLogger("tts")


def fits(name, code):
    """A Piper voice name ("tr_TR-dfki-medium") is for a language code ("tr")."""
    return bool(name) and name.lower().split("-")[0].split("_")[0] == (code or "").lower()


def default(code=None):
    """The voice for spoken replies in a language: the one chosen in the settings for it, else the language
    pack's (a language change brings its own voice with it)."""
    import config
    import lang
    lg = lang.L()
    code = code or lg.code
    chosen = config.get("tts_voice") or ""
    if fits(chosen, code):
        return chosen
    return lg.voice if code == lg.code else ""


_listed = (0.0, [])


def listed():
    """Every voice the server offers: [{"name", "label", "installed"}] (cached for 10 minutes)."""
    global _listed
    at, all_ = _listed
    if not all_ or time.monotonic() - at > 600:
        all_ = []
        try:
            host, port = SERVER.rsplit(":", 1)
            with socket.create_connection((host, int(port)), timeout=5) as s:
                s.settimeout(10)
                speech.wyoming_send(s, "describe", {})
                for etype, data, _ in speech.wyoming_events(s):
                    if etype == "info":
                        for prog in data.get("tts") or []:
                            all_ += [{"name": v.get("name"), "label": v.get("description") or v.get("name"),
                                      "installed": bool(v.get("installed"))} for v in prog.get("voices") or []]
                        break
        except (OSError, ValueError) as e:
            log.info("piper voices: %s", e)
        _listed = (time.monotonic(), all_)
    return all_


def voices(code, key=None):
    vs = sorted((v for v in listed() if fits(v["name"], code)), key=lambda v: (not v["installed"], v["name"]))
    return [{"id": v["name"], "name": v["name"], "gender": "", "installed": v["installed"],
             "note": "" if v["installed"] else "downloaded on first use"} for v in vs]


def say(text, voice, code, key=None):
    host, port = SERVER.rsplit(":", 1)
    name = voice or default(code)
    # A voice the server has not got yet is downloaded on the first use (a few seconds on a Pi).
    with socket.create_connection((host, int(port)), timeout=60) as s:
        speech.wyoming_send(s, "synthesize", {"text": text, **({"voice": {"name": name}} if name else {})})
        pcm, rate, channels = bytearray(), 22050, 1
        for etype, data, payload in speech.wyoming_events(s):
            if etype == "audio-start":
                rate, channels = data.get("rate", rate), data.get("channels", channels)
            elif etype == "audio-chunk":
                pcm += payload
            elif etype in ("audio-stop", "error"):
                if etype == "error":
                    raise speech.SpeechError(f"tts: {data.get('text')}")
                break
    return bytes(pcm), rate, channels
