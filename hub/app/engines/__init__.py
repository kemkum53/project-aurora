"""Aurora's speech engines, one file each: easy to read, easy to swap.

    engines/tts/<id>.py     text to speech on the hub or in a cloud (piper, azure, elevenlabs, google)
    engines/stt/<id>.py     speech to text on the hub (faster_whisper, wyoming)

A file dropped into /state/engines/tts or /state/engines/stt (AURORA_ENGINES) is loaded the same way and wins
over a built-in one with the same id: an engine of your own survives an update of the hub. docs/VOICE-ENGINES.md
shows what a file has to have; engines/tts/piper.py and engines/stt/wyoming.py are short examples.

Shared helpers for the engine files: http(), json_call(), from_wav(), to_wav(), locale(), EngineError.
"""

import importlib
import importlib.util
import io
import json
import logging
import os
import pathlib
import pkgutil
import sys
import urllib.error
import urllib.request
import wave
import paths

log = logging.getLogger("engines")

USER_DIR = pathlib.Path(os.environ.get("AURORA_ENGINES") or paths.STATE / "engines")
KINDS = ("tts", "stt")
TIMEOUT = 30
LOCALES = {"en": "en-US", "tr": "tr-TR", "de": "de-DE", "fr": "fr-FR", "es": "es-ES", "it": "it-IT",
           "pt": "pt-BR", "nl": "nl-NL", "ru": "ru-RU", "ar": "ar-SA", "ja": "ja-JP", "zh": "zh-CN"}


class EngineError(Exception):
    pass


_cache = {}


def load(kind, fresh=False):
    """{engine id: module} of one kind, the built-in ones and the user's own, ordered by ORDER then id."""
    if kind in _cache and not fresh:
        return _cache[kind]
    found = {}
    pkg = importlib.import_module(f"engines.{kind}")
    for m in pkgutil.iter_modules(pkg.__path__):
        if m.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"engines.{kind}.{m.name}")
        except Exception as e:          # noqa: BLE001 - one broken engine does not stop the others
            log.warning("%s engine %s not loaded: %s", kind, m.name, e)
            continue
        found[getattr(mod, "ID", m.name)] = mod
    own = USER_DIR / kind
    for f in sorted(own.glob("*.py")) if own.is_dir() else []:
        if f.name.startswith("_"):
            continue
        name = f"engines_user_{kind}_{f.stem}"
        try:
            spec = importlib.util.spec_from_file_location(name, f)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
        except Exception as e:          # noqa: BLE001
            log.warning("%s engine %s not loaded: %s", kind, f, e)
            continue
        mod.USER = True
        found[getattr(mod, "ID", f.stem)] = mod
        log.info("%s engine %s from %s", kind, getattr(mod, "ID", f.stem), f)
    _cache[kind] = dict(sorted(found.items(), key=lambda kv: (getattr(kv[1], "ORDER", 50), kv[0])))
    return _cache[kind]


def get(kind, eid):
    return load(kind).get(eid)


def info(mod):
    """What the settings page shows of an engine."""
    return {"id": getattr(mod, "ID", mod.__name__.rsplit(".", 1)[-1]), "name": getattr(mod, "NAME", ""),
            "kind": getattr(mod, "KIND", "local"), "note": getattr(mod, "NOTE", ""),
            "license": getattr(mod, "LICENSE", ""), "keys": list(getattr(mod, "KEYS", ())),
            "own": bool(getattr(mod, "USER", False))}


# helpers for the engine files -------------------------------------------------------------------------------

def locale(code):
    code = (code or "en").lower()
    return LOCALES.get(code, f"{code}-{code.upper()}")


def http(url, data=None, headers=None, method=None, timeout=TIMEOUT):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace")
        raise EngineError(f"{e.code} {body}") from e
    except (urllib.error.URLError, OSError) as e:
        raise EngineError(str(e)) from e


def json_call(url, body=None, headers=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    raw, _ = http(url, data, {"Content-Type": "application/json", **(headers or {})}, method)
    return json.loads(raw or b"null")


def from_wav(raw):
    """WAV bytes -> (pcm_s16le, rate, channels)."""
    with wave.open(io.BytesIO(raw)) as w:
        return w.readframes(w.getnframes()), w.getframerate(), w.getnchannels()


def to_wav(pcm, rate, channels):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()
