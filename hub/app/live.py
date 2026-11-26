"""Live state of the voice hub for the HUD page, plus the hub settings.

Satellites report what they are doing (idle, listening, thinking, speaking); tool
calls land in an activity feed; replies carry a loudness envelope so the HUD can
move with the voice. The page polls GET /api/hub/live a few times a second.
"""

import collections
import json
import re
import logging
import math
import os
import struct
import threading
import time

log = logging.getLogger("live")

PHASES = ("idle", "listening", "thinking", "speaking")
ENVELOPE_STEP_S = 0.05
DEFAULTS = {
    # Each device's own voice settings (wake threshold, follow-up, ...) live on the device (ADP settings,
    # docs/adp-v1.md §7.5), not here.
    "desk_priority": True,       # the device the user is working at wins a wake word heard on several
    "desk_idle_s": 120,          # input this recent on a device means the user is at it
    "room_speaker": "",          # the device that speaks to the room ("" = any that is not a desk)
    "history_min": 30,           # how long the shared conversation is remembered
    "confirm_s": 40,             # how long an "are you sure?" waits for the yes
    "nightly_at": "03:30",       # when yesterday's conversations become memory notes ("" = never)
    "stt_where": "auto",         # speech recognition: auto (a device's GPU first), hub, or a device id
    "stt_engine": "auto",        # the hub's own recognizer: auto | an engines/stt id (faster_whisper, wyoming)
    "stt_device": "auto",        # the hub's own: auto | cuda | cpu
    "stt_model": "auto",         # the hub's own: auto | a size | a model's repository or folder
    # Names (Aurora, the user, devices, people) as Whisper hotwords. Off: on 30 real camera clips they made silence
    # and noise come out as one of the words ("Satellite Satellite") instead of the usual empty result (2026-11-18).
    "stt_hotwords": False,
    "stt_keep": True,            # keep recognised commands for the SPEECH page (speechlog.py)
    # Aurora's voice (tts.py): auto (a device's graphics card first), piper, a device id, azure, elevenlabs, google
    "tts_where": "auto",
    "tts_voices": {},            # {engine or device id: {language: voice id}} (the Voice page)
    "tts_voice_device": "",      # a device's voice id ("" = its default); older than tts_voices
    "tts_voice_azure": "",
    "tts_voice_elevenlabs": "",
    "tts_voice_google": "",
    "tts_cloud_limit": 0,        # characters a month for the cloud voices (0 = no limit); then Piper speaks
}
# Feature switches (features.py): "server" or "server:feature" -> on. Unknown keys are on.
FEATURE_KEY = re.compile(r"^[A-Za-z0-9_.-]+(:[A-Za-z0-9_./-]+)?$")
LIMITS = {"tts_cloud_limit": (0, 100_000_000), "history_min": (5, 240), "desk_idle_s": (30, 1800), "confirm_s": (10, 180)}


def envelope(pcm, rate, channels=1, step_s=ENVELOPE_STEP_S):
    """Loudness per step (0..1, peak-normalised) of s16le PCM."""
    n = max(1, int(rate * step_s)) * channels
    count = len(pcm) // 2
    samples = struct.unpack(f"<{count}h", pcm[:count * 2])
    out = []
    for i in range(0, count, n):
        chunk = samples[i:i + n]
        out.append(math.sqrt(sum(s * s for s in chunk) / len(chunk)) if chunk else 0.0)
    peak = max(out) if out else 0.0
    return [round(v / peak, 2) for v in out] if peak > 0 else out


class Live:
    def __init__(self, settings_file=None):
        self.settings_file = settings_file
        self.lock = threading.Lock()
        self.phases = {}                         # sat -> {"phase", "at", "until"}
        self.activity = collections.deque(maxlen=40)
        self.speech = None                       # {"sat", "at", "step", "env", "text"}
        self.heard = {}                          # sat -> last thing the user said there
        self.settings = dict(DEFAULTS)
        self.features = {}
        if settings_file:
            try:
                with open(settings_file, encoding="utf-8") as f:
                    saved = json.load(f)
                self.settings.update({k: v for k, v in saved.items() if k in DEFAULTS})
                # Only the new keys: the old fixed list (camera_move, pc_apps, ...) is gone.
                self.features.update({k: bool(v) for k, v in (saved.get("features") or {}).items()
                                      if FEATURE_KEY.match(k) and "_" not in k.split(":")[0]})
            except (OSError, ValueError):
                pass

    def enabled(self, feature):
        return self.features.get(feature, True)

    # reports --------------------------------------------------------------------

    def phase(self, sat, phase, duration=None):
        if phase not in PHASES:
            return
        now = time.time()
        with self.lock:
            self.phases[sat] = {"phase": phase, "at": now, "until": now + duration if duration else None}

    def busy(self):
        """Some device is in a talk now: listening to the user, thinking or speaking (a phase left without its
        end counts for 30 s at most)."""
        now = time.time()
        with self.lock:
            return any(p["phase"] in ("listening", "thinking", "speaking")
                       and (p["until"] > now if p.get("until") else now - p["at"] < 30)
                       for p in self.phases.values())

    def said(self, sat, text):
        with self.lock:
            self.heard[sat] = {"text": text, "at": time.time()}

    def tool(self, sat, name, args):
        brief = {k: (str(v)[:80] if isinstance(v, str) else v) for k, v in (args or {}).items() if k != "jpeg"}
        with self.lock:
            self.activity.append({"at": time.time(), "sat": sat, "tool": name, "args": brief})

    def tool_end(self, sat, ok, detail=""):
        """The step the assistant began last on this device ended: the screen marks it done or failed, with a word
        on what came of it (a page's title). The screen showed only the step running now, one line (2026-11-26)."""
        with self.lock:
            for a in reversed(self.activity):
                if a.get("sat") == sat and a.get("tool") != "_say":
                    if "ok" not in a:
                        a.update(ok=bool(ok), s=round(time.time() - a["at"], 1),
                                 **({"detail": str(detail)[:80]} if detail else {}))
                    return

    def note(self, sat, text):
        """The assistant's own words between its steps ("I open a new chat in Gemini"): the step list's headings."""
        text = " ".join(str(text or "").split())[:160]
        if text:
            with self.lock:
                self.activity.append({"at": time.time(), "sat": sat, "tool": "_say", "text": text})

    def hush(self):
        """Speech stopped: the HUD stops showing (and playing) it."""
        with self.lock:
            self.speech = None
            self.hushed_at = time.time()

    def speaking(self, sat, text, pcm, rate, channels=1):
        env = envelope(pcm, rate, channels)
        with self.lock:
            self.speech = {"sat": sat, "at": time.time(), "step": ENVELOPE_STEP_S, "env": env, "text": text}
            self.phases[sat] = {"phase": "speaking", "at": time.time(),
                                "until": time.time() + len(env) * ENVELOPE_STEP_S + 0.3}

    # settings -------------------------------------------------------------------

    def update_settings(self, patch):
        changed = {}
        feats = {k: bool(v) for k, v in (patch.pop("features", None) or {}).items() if FEATURE_KEY.match(k)}
        for k, v in patch.items():
            if k not in DEFAULTS:
                continue
            if isinstance(DEFAULTS[k], bool):
                v = bool(v)
            elif isinstance(DEFAULTS[k], dict):
                # two levels of short strings: {engine: {language: voice}}; an empty voice drops the choice
                if not isinstance(v, dict):
                    continue
                v = {str(a)[:80]: {str(c)[:12]: str(x)[:200] for c, x in (b or {}).items() if x}
                     for a, b in v.items() if isinstance(b, dict)}
                v = {a: b for a, b in v.items() if b}
            elif isinstance(DEFAULTS[k], str):
                v = str(v or "")[:200]
            else:
                lo, hi = LIMITS.get(k, (None, None))
                v = type(DEFAULTS[k])(float(v))
                v = max(lo, min(hi, v)) if lo is not None else v
            changed[k] = v
        with self.lock:
            self.settings.update(changed)
            self.features.update(feats)
            current = dict(self.settings)
            current["features"] = dict(self.features)
        changed.update({f"feature {k}": v for k, v in feats.items()})
        if changed and self.settings_file:
            try:
                tmp = self.settings_file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(current, f)
                os.replace(tmp, self.settings_file)
            except OSError as e:
                log.warning("could not save hub settings: %s", e)
        if changed:
            log.info("hub settings changed: %s", changed)
        return current

    # snapshot -------------------------------------------------------------------

    def snapshot(self):
        now = time.time()
        with self.lock:
            phases = {}
            for sat, p in self.phases.items():
                expired = p["until"] and now > p["until"]
                stale = p["phase"] in ("listening", "thinking") and now - p["at"] > 60
                phases[sat] = {"phase": "idle" if expired or stale else p["phase"], "at": p["at"]}
            speech = self.speech if self.speech and now - self.speech["at"] < 120 else None
            return {"now": now, "phases": phases, "activity": list(self.activity)[-15:],
                    "speech": speech, "heard": dict(self.heard), "settings": dict(self.settings),
                    "features": dict(self.features)}
