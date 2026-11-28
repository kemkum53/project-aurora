"""Aurora voice satellite on the PC: wake word, command capture, reply playback.

Wake word (openWakeWord, the model chosen on the hub) runs locally on the CPU. On a detection the
hub decides which satellite answers (POST /api/hub/wake); if this PC wins, the
command is recorded until a pause, transcribed in the app (aurora_stt: the GPU when there is one, with the
hub's language and, if turned on, hotwords) and sent to the hub as text. The reply is played as WAV. AURORA_STT (a Wyoming
server) is only the fallback when faster-whisper is not installed.
Announcements from the hub (finished tasks) arrive through /api/hub/events.
"""

import base64
import collections
import io
import json
import logging
import math
import os
import pathlib
import re
import socket
import struct
import tempfile
import threading
import time
import urllib.request
import wave
import system  # the chime and replies: winsound on Windows, sounddevice elsewhere

import numpy as np

import lang

log = logging.getLogger("voice")

RATE = 16000
FRAME = 1280                  # 80 ms, what openWakeWord expects
THRESHOLD = float(os.environ.get("AURORA_WAKE_THRESHOLD", "0.5"))
# Barge-in: the wake word heard while Aurora speaks here stops it and listens (adp-v1.md §6.3). The mic hears the
# speakers too, so the bar is this much higher then (Aurora's own voice must not wake it).
BARGE_EXTRA = 0.15
WAKE_MODEL = os.environ.get("AURORA_WAKE_MODEL", "hey_jarvis")


WAKE_ENGINE = "openwakeword"
_wake_mods = {}


def wake_engine(eid=None):
    """The wake word engine's file: engines/wake/<id>.py of the app, or the user's own in <home>/engines/wake."""
    import importlib.util
    from common import aurora_home
    eid = eid if re.fullmatch(r"[a-z0-9_]{1,40}", eid or "") else WAKE_ENGINE
    if eid not in _wake_mods:
        here = pathlib.Path(__file__).resolve().parent
        for f in (aurora_home() / "engines" / "wake" / f"{eid}.py", here / "engines" / "wake" / f"{eid}.py"):
            if f.is_file():
                spec = importlib.util.spec_from_file_location(f"aurora_wake_{eid}", f)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _wake_mods[eid] = mod
                break
        else:
            if eid != WAKE_ENGINE:
                log.warning("no wake word engine %s: %s is used", eid, WAKE_ENGINE)
                return wake_engine(WAKE_ENGINE)
            raise RuntimeError(f"no wake word engine {eid}")
    return _wake_mods[eid]


def _known(name, eid=None):
    return wake_engine(eid).known(name)
MIC = os.environ.get("AURORA_MIC")          # device name part; default input device if unset
STT = os.environ.get("AURORA_STT", "127.0.0.1:10300")
WAIT_SPEECH_S = 5.0
# Long requests were cut at 10 s and by 0.9 s thinking pauses (2026-11-12); both are HUD settings.
MAX_COMMAND_S = 30.0
END_SILENCE_S = 1.3
MIN_SPEECH_S = 0.3
# After a reply that asks ("Shall I do it?") the answer is often one short word: "evet" was heard as 0.2 s of speech
# and dropped, and the task waited for a yes that never came (2026-11-28). Then a longer wait and a lower bar.
ANSWER_WAIT_S = 8.0
ANSWER_MIN_S = 0.12
SPEECH_ABOVE_FLOOR_DB = 9.0
# A floor measured while a reply played set the bar at -36.8 dB and the answer to an
# announcement was "no speech" (2026-11-13). Quiet rooms sit at -96..-70 dB.
MAX_THRESHOLD_DB = -55.0
AFTER_PLAY_S = 0.8
# The end of a command by speech, not loudness (Silero VAD from faster-whisper): with music playing the level never
# fell below the bar and "Set the music volume to 50%" recorded 8.4 s; the VAD heard it end at 3.4 s. On five real PC
# commands it ended 3-7 s sooner (2026-11-18). Loudness is the fallback without faster-whisper.
VAD_SPEECH = 0.5
VAD_CHUNK = 512
# Fed 80 ms at a time the model heard no speech at all in the same clips; it needs a few seconds per call. So every
# VAD_EVERY frames it reads the last VAD_WINDOW_S again (about 5 ms each time).
VAD_EVERY = 3
VAD_WINDOW_S = 3.0
_VAD = []


def _vad():
    """The Silero model (loaded once), or None."""
    if not _VAD:
        try:
            from faster_whisper.vad import get_vad_model
            _VAD.append(get_vad_model())
        except Exception as e:      # noqa: BLE001 - not installed: loudness decides
            log.info("no speech detector (%s): the end of a command is found by loudness", e)
            _VAD.append(None)
    return _VAD[0]
# Follow-up: after a reply the mic stays open this long without the wake word.
FOLLOWUP_WAIT_S = float(os.environ.get("AURORA_FOLLOWUP_S", "4"))
MAX_FOLLOWUPS = 8
# The words come from the language pack (voice_done, voice_closing, voice_request, voice_question), matched on
# the folded text. "OK, I'll wait" did not match a done word and the PC kept listening: a short sentence with a
# closing word ends the conversation unless it also asks for something ("ok, turn on the light").
_ENDS = {}


def _end_words():
    L = lang.L()
    if L.code not in _ENDS:
        _ENDS[L.code] = (re.compile(rf"^\W*(?:{L.pattern('voice_done')})\W*$"),
                         re.compile(rf"\b(?:{L.pattern('voice_closing')})\b"),
                         re.compile(rf"\b(?:{L.pattern('voice_request')})\w*|\?|\b(?:{L.pattern('voice_question')})\b"))
    return _ENDS[L.code]


def asks(reply):
    """The reply ends in a question to the user (any language's question mark)."""
    return bool(reply) and reply.rstrip(" \"'”»)").endswith(("?", "؟", "？"))


def ends_conversation(text):
    done, closing, request = _end_words()
    t = fold(text)
    if done.match(t):
        return True
    return len(t.split()) <= 5 and bool(closing.search(t)) and not request.search(t)


def fold(text):
    """The loose matching form in Aurora's language (case and accents folded)."""
    return lang.L().fold(text)


def db(frame):
    rms = math.sqrt(float(np.mean(frame.astype(np.float64) ** 2)) + 1e-9)
    return 20 * math.log10(rms / 32768 + 1e-12)


def tone(freq=990, ms=160, volume=0.25):
    n = int(RATE * ms / 1000)
    t = np.arange(n) / RATE
    env = np.minimum(1, np.minimum(np.arange(n) / (RATE * 0.01), (n - np.arange(n)) / (RATE * 0.04)))
    pcm = (np.sin(2 * np.pi * freq * t) * env * volume * 32767).astype(np.int16).tobytes()
    return wav_bytes(pcm, RATE)


def wav_bytes(pcm, rate, channels=1):
    head = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, channels, rate, rate * 2 * channels, 2 * channels, 16) + b"data" + struct.pack("<I", len(pcm))
    return head + pcm


def wyoming_stt(pcm, addr=STT):
    host, port = addr.rsplit(":", 1)

    def send(sock, etype, data, payload=b""):
        d = json.dumps(data).encode()
        h = {"type": etype, "data_length": len(d)}
        if payload:
            h["payload_length"] = len(payload)
        sock.sendall(json.dumps(h).encode() + b"\n" + d + payload)

    with socket.create_connection((host, int(port)), timeout=30) as s:
        send(s, "transcribe", {"language": lang.L().code})
        send(s, "audio-start", {"rate": RATE, "width": 2, "channels": 1})
        for i in range(0, len(pcm), FRAME * 2):
            send(s, "audio-chunk", {"rate": RATE, "width": 2, "channels": 1}, pcm[i:i + FRAME * 2])
        send(s, "audio-stop", {})
        f = s.makefile("rb")
        while True:
            line = f.readline()
            if not line:
                return ""
            h = json.loads(line)
            data = json.loads(f.read(h["data_length"])) if h.get("data_length") else h.get("data", {})
            if h.get("payload_length"):
                f.read(h["payload_length"])
            if h["type"] == "transcript":
                return (data.get("text") or "").strip()


class Voice:
    def __init__(self, hub_call, idle_seconds, notify, sat="pc", can=lambda c: True, stt=None):
        self.hub_call = hub_call          # (path, body or None, timeout) -> dict
        self.stt = stt or wyoming_stt     # pcm -> text: the app's own engine (aurora_stt), else a Wyoming server
        self.sat = sat                    # this PC's id at the hub
        self.can = can                    # capabilities: "mic" listens, "speaker" makes sounds (Aurora PC > Capabilities)
        self.name = "Aurora"               # the assistant's name, from the hub's heartbeat answer
        self.idle_seconds = idle_seconds
        self.notify = notify
        self.frames = collections.deque(maxlen=400)   # 32 s of mic audio
        self.levels = collections.deque(maxlen=40)    # ~3 s, for the noise floor
        self.new_frame = threading.Condition()
        self.muted_until = 0.0
        self.busy = False
        self.playing = False
        self.detector = None              # the wake word model of the listening loop, for barge-in during a reply
        self.barged = False               # the reply that just played was cut by the wake word
        self.hushed_at = 0.0              # "sus" from the hub: sounds started before it are not played
        self._turns = threading.Lock()
        self.chime = tone()
        # Hub settings (HUD), refreshed by the agent's heartbeat.
        self.cfg = {"wake_word": WAKE_MODEL, "wake_threshold": THRESHOLD, "followup_s": FOLLOWUP_WAIT_S,
                    "max_command_s": MAX_COMMAND_S, "end_silence_s": END_SILENCE_S}
        self.cue = tone(660, 90, 0.15)     # softer, lower: "still listening"
        self.last = None

    # audio in ---------------------------------------------------------------------

    def _callback(self, indata, frames, t, status):
        frame = indata[:, 0].copy()
        self.level_db = db(frame)                   # the setup page's meter
        with self.new_frame:
            self.frames.append(frame)
            self.new_frame.notify_all()

    def _next(self, timeout=2.0):
        with self.new_frame:
            if not self.frames and not self.new_frame.wait(timeout):
                raise TimeoutError("no audio from the microphone")
            return self.frames.popleft()

    def _device(self):
        """The microphone chosen on the PC page (voice_cfg "mic", a device name), else AURORA_MIC, else Windows'
        default."""
        import sounddevice as sd
        want = self.cfg.get("mic") or MIC
        if not want:
            return None
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and want.lower() in d["name"].lower():
                return i
        log.warning("microphone %r not found, using the default", want)
        return None

    def run(self):
        threading.Thread(target=self._events, name="voice-events", daemon=True).start()
        while True:
            try:
                self._listen()
            except Exception as e:
                log.warning("voice loop stopped: %s; retry in 5 s", e)
                time.sleep(5)

    def _listen(self):
        import sounddevice as sd
        eid = self.cfg.get("wake_engine") or WAKE_ENGINE
        engine = wake_engine(eid)
        wanted = self.cfg["wake_word"] if _known(self.cfg["wake_word"], eid) else WAKE_MODEL
        model = self.detector = engine.Detector(wanted)
        name = model.name
        with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=getattr(engine, "FRAME", FRAME),
                            device=self._device(),
                            callback=self._callback):
            log.info("listening for %s (threshold %.2f)", name, THRESHOLD)
            # A new wake word or microphone ends this loop: run() opens them again.
            mic = self.cfg.get("mic") or ""
            while (self.cfg["wake_word"] == wanted or not _known(self.cfg["wake_word"], eid)) \
                    and (self.cfg.get("mic") or "") == mic and (self.cfg.get("wake_engine") or WAKE_ENGINE) == eid:
                frame = self._next()
                if not self.playing and time.monotonic() >= self.muted_until:
                    self.levels.append(db(frame))    # our own voice is not the room's noise
                score = model.predict(frame)
                # an announcement playing: the wake word interrupts it, at a higher bar (the speakers are heard)
                bar = self.cfg["wake_threshold"] + (BARGE_EXTRA if self.playing else 0.0)
                if not self.can("mic") or score < bar or self.busy \
                        or (time.monotonic() < self.muted_until and not self.playing):
                    continue
                model.reset()
                floor = sorted(self.levels)[len(self.levels) // 2]
                level = max(list(self.levels)[-15:]) - floor
                self._wake(score, level, floor)

    # one command ------------------------------------------------------------------

    def _wake(self, score, level, floor):
        active = self.idle_seconds() < 60
        t0 = time.monotonic()
        barge = self.playing and self._barge_on()
        if barge:
            self.hush()                   # stop at once; the hub hushes the other devices
            log.info("announcement interrupted by the wake word (%.2f)", score)
        try:
            body = {"sat": self.sat, "score": round(float(score), 3), "level": round(level, 1), "active": active}
            if barge:
                body["barge"] = True
            r = self.hub_call("wake", body, 5)
        except Exception as e:
            log.warning("hub unreachable for wake: %s", e)
            return
        if not r.get("go"):
            log.info("wake (%.2f, %.1f dB) answered by another satellite", score, level)
            return
        self.busy = True
        try:
            self._command(floor, t0)
        finally:
            self.busy = False
            self._drop_audio()

    def _drop_audio(self):
        """Forget what the mic heard while we spoke, so the reply cannot wake us."""
        with self.new_frame:
            self.frames.clear()
        self.muted_until = time.monotonic() + AFTER_PLAY_S

    def _command(self, floor, t0):
        """One command after the wake word, then follow-ups without it until silence or "ok"."""
        sound, wait, least = self.chime, WAIT_SPEECH_S, MIN_SPEECH_S
        try:
            for turn in range(MAX_FOLLOWUPS + 1):
                self._phase("listening")
                if self.can("speaker"):
                    system.play_wav(sound)
                with self.new_frame:
                    self.frames.clear()        # the wake word's tail, the reply and the cue
                pcm = self._capture(floor, wait, least)
                if pcm is None:
                    if turn:
                        log.info("conversation ended after %d follow-up(s)", turn - 1)
                    return
                self._phase("thinking")
                heard, reply = self._ask(pcm, t0, turn)
                if self.barged:
                    # the wake word cut the reply: listen again now, like after the wake word
                    self.barged = False
                    sound, wait, least, t0 = self.chime, WAIT_SPEECH_S, MIN_SPEECH_S, time.monotonic()
                    continue
                followup = float(self.cfg["followup_s"])
                # No reply: the hub dropped a Whisper hallucination ("Subtitles by ..." from a video);
                # those kept the follow-up window open again and again.
                if not heard or not reply or ends_conversation(heard) or followup <= 0:
                    if heard and (not reply or ends_conversation(heard)):
                        log.info("conversation ended (%s)", "closing words" if reply else "nothing to answer")
                    return
                sound, wait, least, t0 = self.cue, followup, MIN_SPEECH_S, time.monotonic()
                if asks(reply):
                    wait, least = max(followup, ANSWER_WAIT_S), ANSWER_MIN_S
        finally:
            self._phase("idle")

    def _phase(self, phase):
        """Tell the hub (HUD) what this satellite is doing; never blocks the voice loop."""
        threading.Thread(target=lambda: self._try(lambda: self.hub_call("phase", {"sat": self.sat, "phase": phase}, 3)),
                         daemon=True).start()

    @staticmethod
    def _try(fn):
        try:
            fn()
        except Exception:
            pass

    def _capture(self, floor, wait_s, least=MIN_SPEECH_S):
        """Record until a pause in speech (the VAD, else loudness); None if nobody spoke within wait_s (least: the
        speech it takes, seconds)."""
        audio, pos, voiced, first, last = [], 0.0, 0.0, None, None
        step = FRAME / RATE
        threshold = min(floor + SPEECH_ABOVE_FLOOR_DB, MAX_THRESHOLD_DB)
        vad, probs = _vad(), {}          # chunk index -> speech probability (the newest reading)
        while True:
            if not self.can("mic"):
                log.info("muted from the HUD; conversation dropped")    # it went on recording before
                return None
            frame = self._next()
            audio.append(frame)
            pos += step
            if vad is not None:
                if len(audio) % VAD_EVERY == 0:
                    total = len(audio) * FRAME
                    c0 = max(0, total - int(VAD_WINDOW_S * RATE)) // VAD_CHUNK
                    c1 = total // VAD_CHUNK
                    tail = np.concatenate(audio[c0 * VAD_CHUNK // FRAME:]).astype(np.float32) / 32768.0
                    skip = c0 * VAD_CHUNK - (c0 * VAD_CHUNK // FRAME) * FRAME
                    tail = tail[skip:skip + (c1 - c0) * VAD_CHUNK]
                    for i, prob in enumerate(vad(tail).reshape(-1)):
                        probs[c0 + i] = float(prob)
                    speech = sorted(i for i, pr in probs.items() if pr >= VAD_SPEECH)
                    voiced = len(speech) * VAD_CHUNK / RATE
                    if speech:
                        first, last = speech[0] * VAD_CHUNK / RATE, (speech[-1] + 1) * VAD_CHUNK / RATE
            elif db(frame) > threshold:
                voiced += step
                first = pos if first is None else first
                last = pos
            if pos >= float(self.cfg["max_command_s"]) or (voiced < least and pos >= wait_s):
                if pos >= float(self.cfg["max_command_s"]):
                    log.info("command cut at the %.0f s limit", pos)
                break
            if voiced >= least and pos - last >= float(self.cfg["end_silence_s"]) and pos >= first + 0.8:
                break
        if voiced < least:
            log.info("no speech (%.1f s %s)", voiced, "of speech" if vad is not None else f"above {threshold:.1f} dB")
            return None
        return np.concatenate(audio).tobytes()

    def _ask(self, pcm, t0, turn):
        t_rec = time.monotonic()
        heard = self.stt(pcm)
        t_stt = time.monotonic()
        r = self.hub_call("ask", {"sat": self.sat, "text": heard, "audio": True, "followup": bool(turn)}, 90)
        t_hub = time.monotonic()
        self.last = {"heard": heard, "reply": r.get("reply")}
        log.info("%s %r -> %r (record %.1f s, stt %d ms, hub %d ms)", "follow-up" if turn else "heard", heard,
                 r.get("reply"), t_rec - t0, (t_stt - t_rec) * 1000, (t_hub - t_stt) * 1000)
        if not self.can("speaker") and r.get("reply"):
            self.notify(self.name, r["reply"])        # no sound from this PC: the reply as a notification
        self._play(r.get("audio"), listen=True)
        return heard, r.get("reply")

    def _barge_on(self):
        return self.cfg.get("barge_in", True) is not False and self.can("mic")

    def _play(self, audio_b64, since=None, listen=False):
        """listen: this loop's own reply; the mic is read meanwhile and the wake word stops it (barge-in)."""
        if since is not None and since < self.hushed_at:
            return
        if not (audio_b64 and self.can("speaker")):
            return
        # From a file, asynchronously: a sound played synchronously from memory could not be stopped from
        # another thread, the stop waited for its end and "sus" came 7-10 s late (2026-11-16).
        data = base64.b64decode(audio_b64)
        try:
            with wave.open(io.BytesIO(data)) as w:
                seconds = w.getnframes() / float(w.getframerate())
        except (wave.Error, EOFError):
            seconds = 30.0
        path = pathlib.Path(tempfile.gettempdir()) / f"aurora-say-{os.getpid()}-{threading.get_ident()}.wav"
        path.write_bytes(data)
        start = time.monotonic()
        self.playing = True
        det = self.detector if listen and self._barge_on() else None
        cut = False                       # stopped by the wake word (not a hush: that time is the hub's)
        if det is not None:
            det.reset()
            with self.new_frame:
                self.frames.clear()
        try:
            system.play_wav(path, wait=False)
            end = start + seconds + 0.15
            while time.monotonic() < end and self.hushed_at < start:
                if det is None:
                    time.sleep(0.05)
                    continue
                try:
                    score = det.predict(self._next())
                except TimeoutError:
                    det = None              # no microphone now: wait for the end as before
                    continue
                if score >= self.cfg["wake_threshold"] + BARGE_EXTRA:
                    log.info("reply interrupted by the wake word (%.2f)", score)
                    det.reset()
                    self.barged = cut = True
                    break
        finally:
            self.playing = False
            if cut or self.hushed_at >= start:
                system.stop_sound()
            try:
                path.unlink()
            except OSError:
                pass

    def hush(self):
        """Stop speaking now (the HUD's SUSTUR button, "sus"): the sound that plays stops at once, and
        announcements that came before it are dropped."""
        self.hushed_at = time.monotonic()
        system.stop_sound()
        log.info("hushed")

    def _announce(self, ev, since):
        with self._turns:               # one announcement after another, as before
            while self.busy and since >= self.hushed_at:
                time.sleep(0.2)
            self._play(ev.get("audio"), since)
            self._drop_audio()

    # announcements ------------------------------------------------------------------

    def _events(self):
        while True:
            try:
                for ev in self.hub_call(f"events?sat={self.sat}", None, 40).get("events", []):
                    if "cfg" in ev:
                        self.cfg.update({k: v for k, v in ev["cfg"].items() if k in self.cfg})
                        log.info("settings from the hub: %s", ev["cfg"])
                        continue
                    if ev.get("hush"):
                        self.hush()
                        continue
                    # Played on their own threads, so a "sus" that comes while one plays is read at once.
                    since = time.monotonic()
                    if ev.get("interim"):
                        # Spoken while the hub still works on the request we are waiting for.
                        log.info("interim: %s", ev.get("say"))
                        threading.Thread(target=self._play, args=(ev.get("audio"), since), daemon=True).start()
                        continue
                    log.info("announcement: %s", ev.get("say"))
                    if ev.get("say"):
                        # The toast starts PowerShell (about 10 s): it held the loop, so the voice came late
                        # and a "sus" was read only after the speech had ended (2026-11-16).
                        threading.Thread(target=self.notify, args=(self.name, ev["say"]), daemon=True).start()
                    threading.Thread(target=self._announce, args=(ev, since), daemon=True).start()
            except Exception as e:
                log.debug("events: %s", e)
                time.sleep(5)
