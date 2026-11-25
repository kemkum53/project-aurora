"""Aurora's voice: which engine speaks a reply, in which voice, and how much the paid ones were used.

Engines
    engines/tts/<id>.py   the hub's own (piper) and the cloud ones (azure, elevenlabs, google), one file each; a
                          file of your own in /state/engines/tts is offered the same way (docs/VOICE-ENGINES.md)
    <device id>           a device that offers its own voice, a PC with a graphics card (an ADP tool with
                          _meta "aurora/service": "tts"; pc/tts_engine.py and pc/engines/tts/)

Where to speak is the live setting tts_where: "auto" (a device's graphics card when one is on, else Piper),
"piper", a device id or a cloud engine. Whatever is chosen, an engine with FALLBACK (Piper) speaks when it fails,
so a reply is never silent. A device's voice has a time budget per chunk (budget()): when it runs out, Piper
speaks, and a device slower than real time on its last two calls is skipped for two minutes.

The voice is chosen per engine and language: tts_voices = {engine or device id: {language: voice id}}. The
older single choices (tts_voice_<engine>, tts_voice_device, config tts_voice for Piper) are used when a language
has none of its own.

Usage is counted per month and engine in /state/tts_usage.json: requests, characters sent (what the cloud
engines bill), seconds of speech returned and failures. A monthly character limit (tts_cloud_limit, 0 = none)
moves the cloud engines to Piper when it is reached.
"""

import collections
import json
import logging
import os
import pathlib
import threading
import time

import engines
from engines import EngineError as TTSError, from_wav, locale, to_wav  # noqa: F401 - used by other modules
import paths

log = logging.getLogger("tts")

USAGE_FILE = pathlib.Path(os.environ.get("AURORA_TTS_USAGE") or paths.STATE / "tts_usage.json")
FALLBACK = "piper"


def all_engines():
    """{id: module} of engines/tts."""
    return engines.load("tts")


def cloud():
    """{id: module} of the cloud engines."""
    return {k: m for k, m in all_engines().items() if getattr(m, "KIND", "") == "cloud"}


def local():
    return {k: m for k, m in all_engines().items() if getattr(m, "KIND", "local") != "cloud"}


def _lang():
    import lang
    return lang.L().code


_typed = threading.local()          # keys typed on the settings page but not saved yet (check(), a sample)


def _cfg(key):
    import config
    return (getattr(_typed, "keys", None) or {}).get(key) or config.get(key, "") or ""


def _keys():
    return {k for m in all_engines().values() for k in getattr(m, "KEYS", ())}


class typed_keys:
    """with typed_keys({"azure_tts_key": ...}): the engine calls in this thread use these, the saved ones otherwise."""

    def __init__(self, keys):
        known = _keys()
        self.keys = {k: str(v).strip() for k, v in (keys or {}).items() if k in known and str(v or "").strip()}

    def __enter__(self):
        self.old, _typed.keys = getattr(_typed, "keys", None), self.keys
        return self

    def __exit__(self, *exc):
        _typed.keys = self.old


def configured(engine):
    m = all_engines().get(engine)
    return m is not None and all(_cfg(k) for k in getattr(m, "KEYS", ()))


# usage ------------------------------------------------------------------------------------------------------

_ulock = threading.Lock()


def _month(t=None):
    return time.strftime("%Y-%m", time.localtime(t))


def _load_usage():
    try:
        return json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def count(engine, chars, audio_s=0.0, ok=True):
    with _ulock:
        u = _load_usage()
        e = u.setdefault(_month(), {}).setdefault(engine, {"requests": 0, "chars": 0, "audio_s": 0.0, "errors": 0})
        e["requests"] += 1
        if ok:
            e["chars"] += chars
            e["audio_s"] = round(e["audio_s"] + audio_s, 1)
        else:
            e["errors"] += 1
        for m in sorted(u)[:-13]:            # a year is kept
            u.pop(m)
        try:
            tmp = USAGE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(u, indent=1), encoding="utf-8")
            os.replace(tmp, USAGE_FILE)
        except OSError as ex:
            log.info("tts usage not saved: %s", ex)


def usage():
    """{"month", "this": {engine: {...}}, "last": {...}, "months": [...]} for the settings page."""
    u = _load_usage()
    now = _month()
    first = time.localtime()
    prev = _month(time.mktime((first.tm_year, first.tm_mon, 1, 0, 0, 0, 0, 0, -1)) - 86400)
    return {"month": now, "this": u.get(now, {}), "last": u.get(prev, {}), "last_month": prev,
            "months": [{"month": m, **{"chars": sum(e["chars"] for e in u[m].values() if isinstance(e, dict))}}
                       for m in sorted(u)]}


def cloud_chars_this_month():
    c = cloud()
    return sum(e.get("chars", 0) for k, e in _load_usage().get(_month(), {}).items() if k in c)


# devices ----------------------------------------------------------------------------------------------------

def _bridge():
    import hub
    return hub._adp()


def devices():
    """[{"id", "name", "label", "device", "online", "voices", "engines", "tool"}] devices that offer a voice."""
    b = _bridge()
    return b.tts_devices() if b is not None else []


def chunks(text, limit=500):
    """Sentences grouped up to `limit` characters: an ADP message holds 4 MB, about a minute of speech."""
    import re
    out, cur = [], ""
    for s in re.split(r"(?<=[.!?…])\s+", text.strip()):
        if cur and len(cur) + len(s) + 1 > limit:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    return out + [cur] if cur else out


def groups(text, first=160, limit=500):
    """Sentence groups for a reply that is sent while it is being spoken: a short first group (it is heard
    sooner), then groups of up to `limit` characters."""
    parts = chunks(text, first)
    if len(parts) <= 1:
        return parts
    return [parts[0]] + chunks(" ".join(parts[1:]), limit)


# A device's voice (a PC's graphics card) is used only while it is fast enough. On 2026-11-23 a training run held
# the card: 88 characters took 19.6 s, 203 took 37.6 s, and the reply waited for it while Piper would have
# spoken it in under a second. Each chunk gets a time budget; a device slower than real time twice in a row
# is skipped for a while.
BUDGET_BASE_S, BUDGET_PER_CHAR_S, BUDGET_MAX_S = 2.0, 0.06, 15.0
SLOW_RTF, SLOW_CALLS, SLOW_SKIP_S = 1.0, 2, 120.0

_dlock = threading.Lock()
_rtf = {}            # device id -> [the real-time factors of its last calls] (time taken / speech length)
_skip_until = {}     # device id -> monotonic time until which Piper speaks instead
_skip_told = set()   # devices whose skip was logged (once per switch)


def budget(chars):
    """Seconds a device may take for one chunk of `chars` characters."""
    return min(BUDGET_MAX_S, BUDGET_BASE_S + BUDGET_PER_CHAR_S * chars)


def device_skipped(did):
    """The reason a device's voice is not tried now, or None."""
    with _dlock:
        until = _skip_until.get(did, 0)
        if until and time.monotonic() < until:
            return f"slower than real time on its last {SLOW_CALLS} calls"
        if until:
            _skip_until.pop(did, None)
            _rtf.pop(did, None)
            if did in _skip_told:
                _skip_told.discard(did)
                log.info("tts: trying the voice of %s again", did)
    return None


def _device_result(did, rtf):
    """Keep a device call's real-time factor (inf: it ran out of time or failed); skip a slow device."""
    with _dlock:
        last = (_rtf.get(did, []) + [rtf])[-SLOW_CALLS:]
        _rtf[did] = last
        if len(last) >= SLOW_CALLS and all(r > SLOW_RTF for r in last):
            _skip_until[did] = time.monotonic() + SLOW_SKIP_S
            if did not in _skip_told:
                _skip_told.add(did)
                log.warning("tts: %s was slower than real time on its last %d calls (%s): Piper speaks for the "
                            "next %d s", did, SLOW_CALLS, ", ".join(f"{r:.1f}" for r in last), SLOW_SKIP_S)


def device_say(did, text, voice, code):
    b = _bridge()
    if b is None:
        raise TTSError("no ADP")
    pcm, rate, ch = bytearray(), 24000, 1
    for part in chunks(text):
        limit = budget(len(part))
        t0 = time.monotonic()
        try:
            p, rate, ch = b.synthesize(did, part, code, voice, timeout=limit)
        except Exception as e:        # noqa: BLE001 - a timeout or a failure: Piper speaks it (say())
            _device_result(did, float("inf"))
            took = time.monotonic() - t0
            if took >= limit - 0.2:
                raise TTSError(f"{did} took longer than its budget of {limit:.1f} s for {len(part)} chars") from e
            raise
        took = time.monotonic() - t0
        secs = len(p) / 2 / max(1, ch) / max(1, rate)
        _device_result(did, took / secs if secs > 0 else float("inf"))
        pcm += p
    return bytes(pcm), rate, ch


# Short phrases already spoken (the interim "On it."): said again from here, never by a fresh synthesis on a
# PC's card while the real reply is being made there (it took 5.6 s for 10 characters, 2026-11-23).
SHORT_CHARS, SHORT_KEEP = 60, 64
_phrases = collections.OrderedDict()     # (engine, voice, language, text) -> (pcm, rate, channels)


def _keep_short(e, voice, code, text, pcm, rate, ch):
    if len(text) > SHORT_CHARS:
        return
    with _dlock:
        _phrases[(e, voice or "", code, text)] = (pcm, rate, ch)
        _phrases.move_to_end((e, voice or "", code, text))
        while len(_phrases) > SHORT_KEEP:
            _phrases.popitem(last=False)


def say_short(text, code=None):
    """A short phrase spoken while a request is still being worked on: from the cache of phrases this voice
    already said, else on the first engine that is not a device (a cloud engine or Piper). (pcm, rate, ch, e)."""
    code = code or _lang()
    tries = order()
    for e in tries:
        hit = _phrases.get((e, voice_of(e, code) or "", code, text))
        if hit is not None:
            return (*hit, e)
    engine = next(e for e in tries if e in all_engines())          # Piper is always last
    if tries[0] != engine and tries[0] not in all_engines():
        _warm_later(tries[0], text, code)
    return say(text, engine=engine, voice=voice_of(engine, code), code=code)


_busy = [0]           # say() calls running now
_warming = set()


def _warm_later(did, text, code):
    """Make a phrase in a device's voice once nothing else is spoken (so the next time it comes from the cache)."""
    key = (did, text, code)
    with _dlock:
        if key in _warming:
            return
        _warming.add(key)

    def run():
        try:
            quiet_since = None
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                time.sleep(0.5)
                if _busy[0]:
                    quiet_since = None
                elif quiet_since is None:
                    quiet_since = time.monotonic()
                elif time.monotonic() - quiet_since > 5:
                    break
            else:
                return
            if did not in order() or device_skipped(did):
                return
            voice = voice_of(did, code)
            pcm, rate, ch = device_say(did, text, voice, code)
            _keep_short(did, voice, code, text, pcm, rate, ch)
            log.info("tts: %r kept in the voice of %s", text, did)
        except Exception as e:        # noqa: BLE001 - only a cache
            log.info("tts: could not keep %r in the voice of %s: %s", text, did, e)
        finally:
            with _dlock:
                _warming.discard(key)

    threading.Thread(target=run, daemon=True).start()


# the choice -------------------------------------------------------------------------------------------------

def _settings():
    import hub
    h = hub.HUB
    return h.live.settings if h else {}


def voice_of(engine, code=None):
    """The chosen voice of an engine in a language ("" = the engine's own choice)."""
    s = _settings()
    code = code or _lang()
    per = (s.get("tts_voices") or {}).get(engine) or {}
    if per.get(code):
        return per[code]
    if engine == "piper":
        return ""                            # engines/tts/piper.default(): config.tts_voice or the language's
    if engine in all_engines():
        return s.get(f"tts_voice_{engine}") or "" if code == _lang() else ""
    return s.get("tts_voice_device") or "" if code == _lang() else ""


def order():
    """Where to try, in order; the fallback engine (Piper) is always last."""
    s = _settings()
    where = s.get("tts_where") or "auto"
    online = [d for d in devices() if d["online"]]
    out = []
    if where == "auto":
        out = [d["id"] for d in online if d.get("device") == "cuda"]
    elif where in cloud():
        limit = int(s.get("tts_cloud_limit") or 0)
        if configured(where) and not (limit and cloud_chars_this_month() >= limit):
            out = [where]
    elif where in all_engines():
        out = [where] if configured(where) else []
    else:
        out = [where] if any(d["id"] == where for d in online) else []
    return [e for e in out if e != FALLBACK] + [FALLBACK]


def label():
    """Where Aurora speaks now, for the settings and the HUD."""
    first = order()[0]
    m = all_engines().get(first)
    if m is not None:
        return m.NAME
    d = next((x for x in devices() if x["id"] == first), {})
    return f"{d.get('name') or first}: {d.get('label') or ''}".strip(": ")


def _speak(e, text, voice, code):
    m = all_engines().get(e)
    if m is not None:
        if not configured(e):
            raise TTSError(f"{m.NAME} has no key")
        return m.say(text, voice or "", code, _cfg)
    return device_say(e, text, voice, code)


def sample(text, engine, voice, code=None):
    """A sample on one engine, not counted and with no fallback (the settings page's listen)."""
    return _speak(engine, text, voice, code or _lang())


def say(text, engine=None, voice=None, code=None):
    """Text -> (pcm, rate, channels, engine) on the first engine of the order that answers (or the one given)."""
    code = code or _lang()
    tries = [engine] if engine else order()
    if not engine:
        tries = [e for e in tries if e in all_engines() or not device_skipped(e)] or [FALLBACK]
    last = None
    with _dlock:
        _busy[0] += 1
    try:
        for e in tries:
            t0 = time.monotonic()
            kind = e if e in all_engines() else "device"
            v = voice if engine else voice_of(e, code)
            try:
                pcm, rate, ch = _speak(e, text, v, code)
                secs = len(pcm) / 2 / max(1, ch) / max(1, rate)
                count(kind, len(text), secs)
                log.info("tts on %s: %d chars, %.1f s of speech in %d ms", e, len(text), secs,
                         (time.monotonic() - t0) * 1000)
                _keep_short(e, v, code, text, pcm, rate, ch)
                return pcm, rate, ch, e
            except Exception as ex:          # noqa: BLE001 - the next engine (Piper last)
                count(kind, len(text), ok=False)
                log.warning("tts on %s failed: %s", e, ex)
                last = ex
    finally:
        with _dlock:
            _busy[0] -= 1
    raise TTSError(str(last))


def check(engine, keys=None, code=None):
    """Whether a cloud engine's key works (the typed one, else the saved one), without speaking: listing the
    voices is free on every provider. {"ok", "voices": [...], "quota"?} or {"ok": False, "error"}."""
    m = cloud().get(engine)
    if m is None:
        return {"ok": False, "error": "not a cloud engine"}
    code = code or _lang()
    with typed_keys(keys):
        missing = [k for k in m.KEYS if not _cfg(k)]
        if missing:
            return {"ok": False, "error": "missing: " + ", ".join(missing), "missing": missing}
        try:
            out = {"ok": True, "voices": m.voices(code, _cfg)}
            if hasattr(m, "quota"):
                try:
                    out["quota"] = m.quota(_cfg)
                except TTSError:
                    pass                      # a key limited to speaking still works
            return out
        except (TTSError, ValueError, KeyError) as e:
            return {"ok": False, "error": _short(e)}


def _short(e):
    """A provider's error, the part a person can read."""
    msg = str(e)
    if msg[:3] in ("401", "403") or "API key not valid" in msg or "API_KEY_INVALID" in msg:
        return "The key was refused."
    if msg[:3] == "404":
        return "Not found: the region may be wrong."
    return msg[:200]


def voices(engine, code=None):
    """The voices one engine offers in the language: [{"id", "name", "gender", "note", ...}]."""
    code = code or _lang()
    m = all_engines().get(engine)
    if m is not None:
        return m.voices(code, _cfg) if configured(engine) else []
    d = next((x for x in devices() if x["id"] == engine), None)
    return [v for v in (d or {}).get("voices", []) if not v.get("lang") or v["lang"] == code]


def default_voice(engine, code=None):
    """The voice an engine speaks with when none is chosen for the language."""
    code = code or _lang()
    m = all_engines().get(engine)
    if m is not None:
        return m.default(code) if hasattr(m, "default") else ""
    d = next((x for x in devices() if x["id"] == engine), None)
    return ((d or {}).get("defaults") or {}).get(code) or ""


def status():
    """The settings page's Voice block."""
    s = _settings()
    engs = [{"id": "auto", "kind": "auto", "name": "Automatic", "ready": True,
             "note": "A PC's graphics card while it is on, Piper otherwise"}]
    for k, m in local().items():
        engs.append({**engines.info(m), "ready": configured(k)})
    offering = devices()
    for d in offering:
        engs.append({"id": d["id"], "kind": "device", "name": d["name"], "ready": d["online"], "online": d["online"],
                     "note": d.get("label") or "", "engine": d.get("engine") or ""})
    # a PC whose voice is managed here but that offers none yet (no engine installed, or switched off)
    b = _bridge()
    for p in (b.voice_pcs() if b is not None and hasattr(b, "voice_pcs") else []):
        if not any(d["id"] == p["id"] for d in offering):
            engs.append({"id": p["id"], "kind": "device", "name": p["name"], "ready": False, "online": p["online"],
                         "note": "No voice engine yet"})
    for k, m in cloud().items():
        engs.append({**engines.info(m), "ready": configured(k)})
    piper = all_engines().get("piper")
    out = {"engines": engs, "order": order(), "label": label(), "usage": usage(),
           "settings": {k: s.get(k) for k in ("tts_where", "tts_voices", "tts_voice_device", "tts_voice_azure",
                                              "tts_voice_elevenlabs", "tts_voice_google", "tts_cloud_limit")},
           "piper_voice": piper.default() if piper else "", "cloud_chars": cloud_chars_this_month()}
    for k, m in cloud().items():
        if hasattr(m, "quota") and configured(k):
            try:
                out[f"{k}_quota"] = m.quota(_cfg)
            except TTSError as e:
                log.info("%s quota: %s", k, e)
    return out
