"""Voice hub: one brain for several satellites (cameras, PCs, voice satellites, the phone app).

Satellites detect the wake word themselves and report it here. When two hear the
same wake word, the hub picks one inside a short window and tells the others to
stay quiet. All satellites share one conversation, so a follow-up works from any
of them. Devices reach it over ADP (adpbridge.py: wake, utterance, ask, events); the
user's pages over HTTP with the user's own key (web.py: /api/hub/*).
"""

import base64
import collections
import io
import json
import logging
import os
import queue
import re
import subprocess
import threading
import time
import uuid
import wave

import lang
import paths
import vault
from live import Live

log = logging.getLogger("hub")

HUB_TOKEN = os.environ.get("HUB_TOKEN", "")
WINDOW_S = 0.4          # wake reports this close together are the same wake word
SESSION_S = 30.0        # a granted session must send its utterance within this time
HISTORY_TURNS = 10
APP_HISTORY = 60          # turns of the journal the phone app shows
HISTORY_S = 1800        # older turns are forgotten
# The wake word heard on several devices: one answers, chosen in this order (docs/adp-v1.md §7.4):
# 1. the device the user is using now ("active": input on a PC lately), unless another heard them much clearer;
# 2. the one that heard them clearest: "level", the wake word's dB above that device's own room noise;
# 3. the wake word model's score.
# The device in use wins unless another heard the user this many dB clearer. 15 dB was too much: at the desk, with
# the voice satellite right beside them, the PC answered (and misheard) most of the time (2026-11-29).
DESK_BONUS_DB = 6.0
MAX_LEVEL_DB = 60.0
EVENT_WAIT_S = 25.0
# The camera's audio comes over RTSP and reports the same wake word 0.4-0.5 s after the
# PC (0.43 s seen on 2026-11-11): a wake from another satellite this soon after a
# granted one is the same wake word, not a new one.
SAME_WAKE_S = 2.5
CONFIRM_S = 40.0        # a pending "are you sure?" action expires after this
PC_WAKE_S = 120.0       # how long to wait for the PC after Wake-on-LAN
YES_TOKEN = "yes"       # the phone app's Yes button sends this, whatever the language
DESK_IDLE_S = 120       # the user counts as at a device that saw input this recently (setting desk_idle_s)
NOTIFY = "notify"       # a notification on the user's phone: a channel, not a device
# Where a request comes from without being a device: the Aurora screen, the phone app (Siri, the PWA), a
# schedule. They have no speaker of their own.
SOURCES = ("ui", "phone", "web", "schedule", "unknown", "test")
HUB = None              # the running Hub, set by main


def _adp():
    import adpbridge
    return adpbridge.BRIDGE


def _adp_wants_listen(b, sid):
    """The device asked to be one of Aurora's microphones (so it has a "Listen" switch in the settings)."""
    rec = b.hub.devices.get(sid) or {}
    return "listen" in ((rec.get("manifest") or {}).get("wants") or [])


def _own_volume(sid):
    """The device has a volume of its own (the satellite: it brings every reply to full loudness itself, so a
    quieter voice from here would be undone there): the home screen's slider sets that setting instead."""
    b = _adp()
    rec = (b.hub.devices.get(sid) or {}) if b and sid else {}
    return "volume" in ((((rec.get("manifest") or {}).get("settings") or {}).get("properties")) or {})


def voice_volume():
    """Aurora's voice volume, 0..100 (config voice_volume, the home screen's slider)."""
    import config
    try:
        return max(0, min(100, int(float(config.get("voice_volume", 100)))))
    except (TypeError, ValueError):
        return 100


def _quieter(pcm, sid):
    """The voice for `sid` at Aurora's volume (16-bit PCM); unchanged at 100 % or on a device with its own volume."""
    v = voice_volume()
    if v >= 100 or _own_volume(sid):
        return pcm
    import array
    import sys
    a = array.array("h")
    a.frombytes(pcm[:len(pcm) // 2 * 2])
    if sys.byteorder != "little":
        a.byteswap()
    k = (v / 100) ** 2            # the ear hears loudness about logarithmically: half on the slider sounds half
    a = array.array("h", (int(x * k) for x in a))
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


class Satellite:
    def __init__(self, sid):
        self.id = sid
        self.last_seen = 0.0
        self.addr = None         # IP the satellite last called from
        self.port = None         # PC agent port (only the PC has one)
        self.idle_s = None       # seconds since the last keyboard/mouse input on the PC
        self.screen_busy = None  # a PC: a task has its mouse and keyboard now (None: the PC does not say)
        self.waits = []          # a PC: what its plugins wait for from the user (question, approval, secret)
        self.screen_at = 0.0
        self.caps = {}           # what the PC agent has (its plugins, gpu_stt)
        self.events = queue.Queue(maxsize=50)
        self.sink = None         # an ADP device: its events go over its channel (adpbridge), not a queue

    def push(self, event):
        if self.sink is not None:
            self.sink(event)
            return
        try:
            self.events.put_nowait(event)
        except queue.Full:
            pass


class Hub:
    def __init__(self, brain_fn, history_file=None, settings_file=None, journal_file=None):
        """brain_fn: () -> brain.Brain (the assistant; it has no device of its own).
        history_file: the conversation survives worker restarts there."""
        self.brain_fn = brain_fn
        self.live = Live(settings_file)
        self.journal_file = journal_file      # every turn with its tool calls, one JSON per line
        self.history_file = history_file
        self.lock = threading.Lock()
        self.sats = {}
        self.sessions = {}            # session id -> (sat id, expires)
        self._round = None            # open arbitration window
        self.history = []             # [{"at", "sat", "user", "assistant"}]
        self.last_sat = None          # where the user spoke last (for announcements)
        self.announce_to = None       # "tell me in the living room when it is done": where the next announcement goes (device or NOTIFY)
        self.tasks = []               # PC agent tasks: [{"prompt", "started", "state", "summary", "result", "done"}]
        self.agents = {}              # task id -> live steps reported by the PC agent (HUD "AGENT" panel)
        self.pending = None           # {"action", "say", "until"} waiting for a spoken "yes"
        self.granted = (None, 0.0)    # (satellite, monotonic time) of the last granted wake
        self.scheduler = None         # schedule.Scheduler, set by main
        self.arms = None         # arms.Registry: PCs, cameras and other devices with Aurora software
        self.presence = None          # presence.Presence (phone location, notifications), set by main
        self.push = None              # webpush.Push: notifications from the Aurora app, set by main
        self.last_user_at = 0.0       # the user's last request (any satellite)
        self._job_shown = {}          # task -> when its card was last shown (-1: its end is shown)
        self.untold = None            # a task result that finished while the user was talking
        # announcements for the phone app while it is not connected and the user is away: an iPhone without push
        # connects only when it moves or is opened (phone/lib/app.dart _keepAliveIos); sent then (2026-11-20)
        self.phone_held = []
        self._ctx = threading.local()  # per request: no_wake for scheduled runs, the request being answered
        self.kept = {}                # PC id -> a request that found the PC off; it runs when the PC is up
        import panels
        # what Aurora, plugins and devices show on the home screen (panels.py); a timer's end is said
        self.board = panels.BOARD = panels.Board(
            announce=lambda title: self.announce(lang.t("{title}: time is up.", title=title) if title else
                                                 lang.t("The timer is done.")))
        self.board.route = self._panel_action
        import home
        import paths
        home.LAYOUTS = home.Layouts(os.path.join(str(paths.STATE), "home_layouts.json"))
        threading.Thread(target=self._tick_panels, name="panels", daemon=True).start()
        if history_file:
            try:
                with open(history_file, encoding="utf-8") as f:
                    self.history = json.load(f)[-20:]
            except (OSError, ValueError):
                pass

    @staticmethod
    def _panel_action(source, pid, button, label):
        """A button on a plugin's or a device's panel: back to that sender (docs/SCREEN.md)."""
        def go():
            try:
                if source.startswith("plugin:"):
                    import mcphost
                    srv = mcphost.host().servers.get(source[7:])
                    if srv is not None:
                        srv.request("aurora/action", {"panel": pid, "button": button, "label": label}, 10)
                else:
                    import adpbridge
                    if adpbridge.BRIDGE:
                        adpbridge.BRIDGE.run(adpbridge.BRIDGE.hub.send(source, {"t": "action", "panel": pid,
                                                                                 "button": button, "label": label}), 10)
            except Exception as e:      # noqa: BLE001 - a sender that is gone
                log.info("panel action to %s: %s", source, e)
        threading.Thread(target=go, name="panel-action", daemon=True).start()

    def _tick_panels(self):
        while True:
            time.sleep(1)
            try:
                self.board.tick()
            except Exception as e:      # noqa: BLE001 - the board keeps going
                log.warning("panels: %s", e)

    # satellites -----------------------------------------------------------------

    def sat(self, sid):
        sid = str(sid or "unknown")[:40]
        with self.lock:
            s = self.sats.get(sid)
            if s is None:
                s = self.sats[sid] = Satellite(sid)
            s.last_seen = time.time()
            return s

    def seen(self, sid, addr, body, token=None):
        s = self.sat(sid)
        s.addr = addr
        if body.get("kind") and self.arms:
            threading.Thread(target=self.arms.seen, args=(sid, addr, body, token), daemon=True).start()
        if body.get("port"):
            s.port = int(body["port"])
        if body.get("idle_s") is not None:
            s.idle_s = float(body["idle_s"])
        if isinstance(body.get("caps"), dict):
            s.caps = body["caps"]
        return s

    def online(self, sid, within=90):
        b = _adp()
        if b is not None and b.has(sid):
            return b.hub.online(sid)          # an ADP device is on while its channel is open
        s = self.sats.get(sid)
        return bool(s and time.time() - s.last_seen < within)

    # wake arbitration -----------------------------------------------------------

    def wake(self, sid, score=1.0, level=0.0, active=False, barge=False):
        """Blocks for the arbitration window; returns a session id for the winner, else None. A wake that wins
        while Aurora speaks (barge: the device says it stopped its own speech for it) hushes every device: the user
        interrupts, as with a person (2026-11-26)."""
        self.sat(sid)
        try:
            level, score = min(MAX_LEVEL_DB, max(0.0, float(level or 0))), max(0.0, float(score or 0))
        except (TypeError, ValueError):
            level, score = 0.0, 0.0
        bonus = DESK_BONUS_DB if active and self.live.settings["desk_priority"] else 0.0
        value = (level + bonus, score)
        with self.lock:
            last_sat, last_at = self.granted
            if last_sat not in (None, sid) and time.monotonic() - last_at < SAME_WAKE_S:
                log.info("wake on %s %.2f s after %s won: same wake word, ignored", sid,
                         time.monotonic() - last_at, last_sat)
                return None
            r = self._round
            if r is None or time.monotonic() > r["ends"]:
                r = self._round = {"ends": time.monotonic() + WINDOW_S, "bids": {}, "done": threading.Event(),
                                   "winner": None}
                threading.Timer(WINDOW_S, self._close, args=(r,)).start()
            r["bids"][sid] = value
        r["done"].wait(WINDOW_S + 1)
        if r["winner"] != sid:
            log.info("wake on %s lost to %s (%.1f dB)", sid, r["winner"], value[0])
            return None
        session = uuid.uuid4().hex[:12]
        with self.lock:
            now = time.monotonic()
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            self.sessions[session] = (sid, now + SESSION_S)
        log.info("wake on %s won (%s)", sid, ", ".join(f"{k}={v[0]:.1f}dB/{v[1]:.2f}" for k, v in r["bids"].items()))
        if barge or self.speaking():
            self.hush(by=f"wake on {sid}", keep_untold=True)
        return session

    def speaking(self):
        """Aurora is speaking on some device now."""
        now = time.time()
        with self.live.lock:
            return any(p.get("phase") == "speaking" and (p.get("until") or 0) > now for p in self.live.phases.values())

    def _close(self, r):
        with self.lock:
            r["winner"] = max(r["bids"], key=r["bids"].get)
            self.granted = (r["winner"], time.monotonic())
            if self._round is r:
                self._round = None
        r["done"].set()

    def session_ok(self, session, sid):
        with self.lock:
            v = self.sessions.pop(session, None)
        return bool(v and v[0] == sid and v[1] > time.monotonic())

    # conversation ---------------------------------------------------------------

    def recent(self):
        now = time.time()
        keep_s = 60 * self.live.settings.get("history_min", HISTORY_S // 60)
        return [t for t in self.history if now - t["at"] < keep_s][-HISTORY_TURNS:]

    def ask(self, text, sid, followup=False, image=None):
        """Text in, reply out, through the shared conversation. followup: heard without the wake word
        in the window after a reply. image: a picture the user sent with it (JPEG bytes, the phone app or the
        web page)."""
        self.sat(sid)
        if text:
            self.last_user_at = time.time()
            text, _ = vault.redact(text)
        brain = self.brain_fn()
        if brain is None:
            return lang.t("The assistant is not running right now."), None
        if text and _hallucination().search(_fold(text)):
            log.info("dropping whisper hallucination %r from %s", text, sid)
            self.live.phase(sid, "idle")
            return None, None
        if text and _hush().match(_fold(text)):
            self.hush(sid)
            return None, None
        if text:
            self.live.said(sid, text)
        if text and _forget().match(_fold(text)):
            self.forget(sid)
            self.live.phase(sid, "idle")
            return lang.t("OK, a new topic."), None
        self.live.phase(sid, "thinking")
        pending, self.pending = self.pending, None
        if pending and time.monotonic() < pending["until"]:
            if is_yes(text):
                log.info("confirmed by %s: %s", sid, pending["action"])
                reply, actions = brain.run_confirmed(pending["action"]), [pending["action"]]
                self._remember(sid, text, reply)
                return reply, actions
            log.info("pending action dropped: %r is not a yes", text)
        t0 = time.monotonic()
        self._ctx.request = {"text": text, "sid": sid}
        self._ctx.speak = self._ctx.speak_here = None
        try:
            reply, actions = brain.handle(text, source=sid, history=self.recent(), **({"image": image} if image else {}))
        finally:
            self._ctx.request = None
        self._speak_reply(sid, reply)
        used = brain.tools_used() if hasattr(brain, "tools_used") else []
        calls = brain.calls_used() if hasattr(brain, "calls_used") else []
        self._ctx.route = brain.route_used() if hasattr(brain, "route_used") else None
        said = lang.t("[image] {said}", said=text or "").strip() if image else text
        self._remember(sid, said, reply, used)
        self._journal(sid, said, reply, calls, actions, time.monotonic() - t0)
        self.board.talk_over()          # the reply's panel stays a minute after the talk
        if followup and not actions and _is_reply(reply, NO_CATCH):
            # Room talk after a reply, not meant for the assistant: answering "I didn't catch that" kept the window
            # open, so a chat with friends went on for minutes (2026-11-13). Stay quiet; the
            # satellite ends the conversation on an empty reply.
            log.info("follow-up from %s was not for the assistant; ending quietly", sid)
            self.live.phase(sid, "idle")
            return None, None
        return reply, actions

    def _speak_reply(self, sid, reply):
        """The speak_reply tool: a typed request whose answer the user wants to hear (2026-11-17: asked
        for a spoken summary in writing, the answer came as text, and once an agent read it with the PC's
        English voice). here: the page that asked plays it (web.py returns the audio); pc / camera: said
        there now; a device id: said on that device now."""
        where, self._ctx.speak = getattr(self._ctx, "speak", None), None
        if not where or not reply:
            return
        if where == "here" and sid in SOURCES:
            self._ctx.speak_here = reply
        elif where != "here":
            self.announce(reply, where)
        # here on a voice device: it speaks every reply anyway

    def take_speak_here(self):
        """The reply this request should play on the page that sent it, once."""
        text, self._ctx.speak_here = getattr(self._ctx, "speak_here", None), None
        return text

    def _journal(self, sid, text, reply, calls, actions, seconds):
        if not (self.journal_file and text):
            return
        fast = [a.get("type") for a in (actions or []) if isinstance(a, dict)] if not calls else []
        tools, detail = [], []
        for c in calls:
            n, a = c[0], c[1]
            res = c[2] if len(c) > 2 else ""
            if n != "_say":
                tools.append({"tool": n, "args": {k: (str(v)[:120] if isinstance(v, str) else v)
                                                  for k, v in (a or {}).items()}})
            # What the assistant did, in full, for the history page: the whole note it wrote, what each
            # tool gave back, its own words between calls (nothing of it was visible, 2026-11-16).
            detail.append({"tool": n, "args": {k: (str(v)[:6000] if isinstance(v, str) else v)
                                               for k, v in (a or {}).items() if k != "jpeg"},
                           "result": str(res or "")[:6000]})
        entry = {"at": time.time(), "sat": sid, "user": text, "reply": reply or "", "ms": int(seconds * 1000),
                 "tools": tools, "fast": fast, "detail": detail}
        route = getattr(self._ctx, "route", None)
        if route:
            entry["route"] = route              # which model answered (router.py)
        self._ctx.route = None
        try:
            with open(self.journal_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if os.path.getsize(self.journal_file) > 12_000_000:   # keep the last ~half
                with open(self.journal_file, encoding="utf-8") as f:
                    lines = f.readlines()
                with open(self.journal_file, "w", encoding="utf-8") as f:
                    f.writelines(lines[len(lines) // 2:])
        except OSError as e:
            log.warning("could not write the journal: %s", e)

    def journal_day(self, day):
        """All journal entries of one local day (YYYY-MM-DD), oldest first."""
        out = []
        try:
            with open(self.journal_file, encoding="utf-8") as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if time.strftime("%Y-%m-%d", time.localtime(e.get("at", 0))) == day:
                        out.append(e)
        except (OSError, TypeError):
            pass
        return out

    def consolidate(self, day=None):
        """Turn a day's conversations into memory notes (default: yesterday)."""
        day = day or time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
        entries = self.journal_day(day)
        brain = self.brain_fn()
        if not entries or brain is None:
            return f"nothing for {day}"
        import brain
        log.info("memory consolidation for %s (%d turns)", day, len(entries))
        result = brain.consolidate(day, entries)
        log.info("memory consolidation for %s: %s", day, result[:300])
        return result

    def _nightly(self, state_file):
        """Every night at the set time (setting nightly_at): yesterday's conversations into the memory."""
        while True:
            time.sleep(600)
            day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
            try:
                with open(state_file, encoding="utf-8") as f:
                    done = json.load(f).get("day")
            except (OSError, ValueError):
                done = None
            at = str(self.live.settings.get("nightly_at") or "")
            try:
                h, m = (int(x) for x in at.split(":")[:2])
            except ValueError:
                continue                          # switched off
            now = time.localtime()
            if (now.tm_hour, now.tm_min) < (h, m) or done == day:
                continue
            try:
                self.consolidate(day)
            except Exception as e:
                log.warning("memory consolidation failed: %s", e)
            with open(state_file, "w", encoding="utf-8") as f:
                json.dump({"day": day, "at": time.time()}, f)

    def conversation(self, limit=None):
        """The last turns from the journal (kept, unlike the assistant's 30-minute memory), oldest first, for the
        conversation panels of the web page and the phone app. Read again only when the journal changed: the web
        page asks four times a second."""
        limit = limit or APP_HISTORY
        try:
            st = os.stat(self.journal_file)
            key = (st.st_mtime_ns, st.st_size, limit)
        except (OSError, TypeError):
            return []
        cached = getattr(self, "_conv", None)
        if cached and cached[0] == key:
            return cached[1]
        out = [{"at": e.get("at"), "sat": e.get("sat"), "user": e.get("user") or "", "assistant": e.get("reply") or ""}
               for e in reversed(self.journal(limit)) if e.get("user") or e.get("reply")]
        self._conv = (key, out)
        return out

    def journal(self, limit=300, sat=None):
        if not self.journal_file:
            return []
        try:
            with open(self.journal_file, encoding="utf-8") as f:
                lines = f.readlines()[-3000:]
        except OSError:
            return []
        out = []
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if sat and e.get("sat") != sat:
                continue
            # The list stays light (the page polls it every 5 s); the full steps come from journal_entry.
            detail = e.pop("detail", None)
            e["steps"] = len(detail or [])
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def journal_entry(self, at):
        """One turn with everything the assistant did: each tool call with its full arguments and result."""
        try:
            at = float(at)
            with open(self.journal_file, encoding="utf-8") as f:
                lines = f.readlines()[-3000:]
        except (OSError, TypeError, ValueError):
            return None
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if abs(float(e.get("at", 0)) - at) < 0.001:
                return e
        return None

    def forget(self, sid="ui"):
        """Clear the shared conversation (the journal keeps every turn)."""
        with self.lock:
            n = len(self.history)
            self.history = []
            self.pending = None
        if self.history_file:
            try:
                with open(self.history_file, "w", encoding="utf-8") as f:
                    json.dump([], f)
            except OSError as e:
                log.warning("could not clear the conversation file: %s", e)
        log.info("conversation cleared by %s (%d turns)", sid, n)
        return n

    def confirm_later(self, action, say):
        """Park an action until the user says "yes" (next turn, any satellite)."""
        self.pending = {"action": action, "say": say,
                        "until": time.monotonic() + float(self.live.settings.get("confirm_s") or CONFIRM_S)}
        log.info("waiting for confirmation: %s", action)
        return say

    def _remember(self, sid, text, reply, used=(), keep_sat=False):
        """used: tools called for this turn; without them a later turn took a real screen
        description for an invented one ("I did not see the screen, I made it up")."""
        if used:
            reply = f"[tools used: {', '.join(used)}] {reply or ''}"
        with self.lock:
            if not keep_sat:
                self.last_sat = sid
            if text:
                self.history.append({"at": time.time(), "sat": sid, "user": text, "assistant": reply or ""})
                self.history = self.history[-20:]
                history = list(self.history)
            else:
                return
        if self.history_file:
            try:
                tmp = self.history_file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(history, f, ensure_ascii=False)
                os.replace(tmp, self.history_file)
            except OSError as e:
                log.warning("could not save the conversation: %s", e)

    def utterance(self, pcm, sid):
        brain = self.brain_fn()
        if brain is None:
            return {"heard": "", "reply": lang.t("The assistant is not running right now."), "audio": None}
        t0 = time.monotonic()
        heard = brain.transcribe(pcm, sid)
        t_stt = time.monotonic()
        reply, actions = self.ask(heard, sid)
        t_brain = time.monotonic()
        self._ctx.tts_last = None
        audio = self.tts_wav(reply, sid) if reply else None
        engine, tts_ms = self.tts_last()
        log.info("hub %s: heard %r -> %s, reply %r", sid, heard, actions, reply)
        self.voice_turn_log("utterance", sid, (t_stt - t0) * 1000, (t_brain - t_stt) * 1000, tts_ms,
                            (time.monotonic() - t0) * 1000, engine)
        return {"heard": heard, "reply": reply, "audio": audio}

    def tts_wav(self, text, sid=None, short=False):
        """Reply as base64 WAV for satellites that play audio themselves; sid: the
        satellite that plays it (the HUD shows it speaking, in step with the voice). short: a few words said while
        a request is worked on (tts.say_short: never a fresh synthesis on a PC's card). The engine and the time
        it took are kept for this thread in self._ctx.tts_last (the voice turn's log line)."""
        import config
        self._ctx.tts_last = ("-", 0)
        if config.get("use_tts") is False:
            return None                       # speech switched off (Services)
        t0 = time.monotonic()
        try:
            import tts
            pcm, rate, channels, engine = tts.say_short(text) if short else tts.say(text)
            self._ctx.tts_last = (engine, int((time.monotonic() - t0) * 1000))
            if sid:
                self.live.speaking(sid, text, pcm, rate, channels)
            return _wav_b64(_quieter(pcm, sid), rate, channels)
        except Exception as e:
            log.warning("tts for satellite failed: %s", e)
            self._ctx.tts_last = ("failed", int((time.monotonic() - t0) * 1000))
            return None

    def tts_parts(self, text, sid=None):
        """A reply spoken in sentence groups, for a device that plays audio sent after the text one part after
        another (ADP audio.out.queue): yields (base64 WAV, engine), the first group (short) as soon as it is made.
        Once Piper had to take over, the rest is Piper too (one voice per reply)."""
        import config
        import tts
        if config.get("use_tts") is False:
            return
        engine = None
        for part in tts.groups(text):
            try:
                pcm, rate, channels, e = tts.say(part, engine=engine, voice=tts.voice_of(engine) if engine else None)
            except Exception as ex:      # noqa: BLE001
                log.warning("tts for satellite failed: %s", ex)
                return
            if e == tts.FALLBACK:
                engine = e
            if sid:
                self.live.speaking(sid, part, pcm, rate, channels)
            yield _wav_b64(_quieter(pcm, sid), rate, channels), e

    def set_voice_volume(self, value):
        """The home screen's slider: Aurora's voice volume everywhere. Kept in the settings (no restart); a device
        with its own volume setting (the satellite) gets it as that setting, the rest get a quieter voice."""
        import config
        v = max(0, min(100, int(float(value))))
        config.update({"voice_volume": v})
        b = _adp()
        if b:
            for did in list(b.hub.devices):
                if _own_volume(did) and b.hub.online(did):
                    try:
                        b.configure(did, {"volume": v})
                    except Exception as e:      # noqa: BLE001
                        log.warning("voice volume for %s: %s", did, e)
        log.info("voice volume %d", v)
        return {"ok": True, "volume": v}

    def voice_turn_log(self, path, sid, stt_ms, brain_ms, tts_ms, total_ms, engine, first_ms=None):
        """One line per voice turn on every path (ADP ask, voice_request, utterance), to see where the time goes."""
        def ms(v):
            return "-" if v is None else f"{int(v)} ms"
        first = f" (first audio after {ms(first_ms)})" if first_ms is not None else ""
        log.info("voice turn %s on %s: stt %s, brain %s, tts %s%s, total %s, voice %s", path, sid, ms(stt_ms),
                 ms(brain_ms), ms(tts_ms), first, ms(total_ms), engine or "-")

    def tts_last(self):
        """(engine, ms) of this thread's last tts_wav."""
        return getattr(self._ctx, "tts_last", None) or ("-", None)

    # PC agent ----------------------------------------------------------------------

    def name(self):
        import config
        return config.get("assistant_name", "Aurora")

    def authorized(self, token):
        """The HTTP API is the user's: the hub's key or an added screen's. Devices talk ADP (port 8097, mTLS), where
        each one has its own identity and permissions; a device key never opens this API (it did for the old HTTP
        arms, and with one the whole settings API, plugin installs included, was open)."""
        return self.is_user(token)

    @staticmethod
    def is_user(token):
        """The user's own keys: the hub's key or an added screen's (screens.py). Never a device's."""
        import secrets as _s
        import screens
        if not token:
            return False
        if HUB_TOKEN and _s.compare_digest(token, HUB_TOKEN):
            return True
        return bool(screens.STORE and screens.STORE.check(token))

    def pc_tool(self, tool, sid=None, **args):
        """A tool of a PC's plugins ("windows_action", "agents_stop"), on the main PC by default: the
        result as a dict. A PC that is off is woken unless this runs in a routine (no_wake)."""
        import mcphost
        sid = sid or self.main_pc()
        if not sid:
            return {"error": "no PC is paired"}
        r = mcphost.host().call(sid, tool, args, timeout=120)
        try:
            out = json.loads(r["text"]) if r["text"].startswith(("{", "[")) else {"text": r["text"]}
        except ValueError:
            out = {"text": r["text"]}
        if r["error"] and isinstance(out, dict):
            out.setdefault("error", r["text"][:300])
        return out

    def user_around(self, within_s=180):
        """At a desk, or spoke to the assistant a moment ago (a schedule can wait for this)."""
        if self.at_desk():
            return True
        with self.lock:
            last = next((t["at"] for t in reversed(self.history) if t["sat"] != "schedule"), 0)
        return time.time() - last < within_s

    @staticmethod
    def worth_saying(reply):
        """A schedule's reply to say aloud: not empty and not "Nothing." (nothing worth saying)."""
        return bool(reply and reply.strip(" .") and not _is_reply(reply, NO_CATCH, "Nothing."))

    def scheduled(self, title, request, watch=False):
        """Run a schedule's request like a spoken one and announce the reply where the user is."""
        brain = self.brain_fn()
        if brain is None:
            return None
        if watch:
            text = (f"(Watch: {title}. The user did not ask anything just now; this runs every few minutes. Check "
                    f"what the request says. If it has not happened yet, write only 'Nothing.'. If it has, write "
                    f"what to tell the user. Do not wake a PC that is off.) {request}")
        else:
            text = (f"(Scheduled job: {title}. The user did not ask anything just now; carry out this request and "
                    f"write the result as it will be said to them. Do not wake a PC that is off.) {request}")
        self._ctx.no_wake = True
        try:
            t0 = time.monotonic()
            reply, actions = brain.handle(text, source="schedule", history=self.recent())
            calls = brain.calls_used() if hasattr(brain, "calls_used") else []
            self._ctx.route = brain.route_used() if hasattr(brain, "route_used") else None
        finally:
            self._ctx.no_wake = False
        self._remember("schedule", f"({title})", reply, keep_sat=True)
        self._journal("schedule", f"({title}) {request}", reply, calls, actions, time.monotonic() - t0)
        # "Nothing." = nothing worth saying (leaving home with every light off): stay quiet.
        if self.worth_saying(reply):
            self.announce(reply)
        return reply

    KEPT_SETTLE_S = 8
    KEPT_POLL_S = 3

    def keep_for(self, pc):
        """A tool call found the PC off: the request being answered runs again by itself once the PC is up, and
        its answer is announced. Before, the call waited up to two minutes (the phone showed nothing for 134 s)
        and two such requests started the same task twice (2026-11-15). One per PC: a newer one replaces it."""
        req = getattr(self._ctx, "request", None)
        if not req or not req.get("text") or getattr(self._ctx, "no_wake", False) or req.get("rerun"):
            return False
        with self.lock:
            waiting = pc in self.kept
            self.kept[pc] = {**req, "at": time.time()}
        if not waiting:
            threading.Thread(target=self._run_kept, args=(pc,), name=f"kept-{pc}", daemon=True).start()
        log.info("request kept until %s is up: %s", pc, req["text"][:120])
        return True

    def _run_kept(self, pc):
        import arms
        until = time.time() + arms.KEEP_S
        while time.time() < until and not self.online(pc, 30):
            time.sleep(self.KEPT_POLL_S)
        with self.lock:
            item = self.kept.pop(pc, None)
        if not item:
            return
        if not self.online(pc, 30):
            log.info("kept request dropped, %s did not come up: %s", pc, item["text"][:120])
            at_signin = self.arms is not None and self.arms.windows_up(pc)
            why = ("The PC stayed at the sign-in screen, I could not do what you asked: {request}" if at_signin else
                   "The PC did not come on, I could not do what you asked: {request}")
            self.announce(lang.t(why, request=item["text"][:100]), item["sid"])
            return
        time.sleep(self.KEPT_SETTLE_S)        # its plugins attach and list their tools
        brain = self.brain_fn()
        if brain is None:
            return
        log.info("running the kept request on %s: %s", pc, item["text"][:120])
        self._ctx.request = {**item, "rerun": True}
        try:
            reply, _ = brain.handle("(The PC is on now. The user asked for this a moment ago; carry it out now and "
                                    "write the result briefly, as it will be said to them.) " + item["text"], source=item["sid"],
                                    history=self.recent())
        finally:
            self._ctx.request = None
        self._remember(item["sid"], f"({item['text'][:200]})", reply, keep_sat=True)
        if reply and reply.strip(" .") and not _is_reply(reply, NO_CATCH):
            self.announce(reply, item["sid"], task=True)

    # devices, by what they can do ------------------------------------------------------------------
    # No device is named in the code (2026-11-18): where an announcement goes, "the user is at the desk" and the
    # brain's choices come from what each device reports: a speaker, a microphone, the user's idle time.

    def device_ids(self):
        ids = set(self.sats) | (set(self.arms.info) if self.arms else set())
        b = _adp()
        if b is not None:
            ids |= {d for d in b.hub.devices if b.has(d)}
        return sorted(i for i in ids if i not in SOURCES)

    def device_info(self, sid):
        """{id, name, place, kind} as the device calls itself."""
        b = _adp()
        if b is not None and b.has(sid):
            rec = b.hub.devices[sid]
            place = (rec.get("manifest") or {}).get("place") or ""
            return {"id": sid, "name": rec.get("name") or sid, "place": place, "kind": rec.get("kind") or ""}
        i = (self.arms.info.get(sid) if self.arms else None) or {}
        return {"id": sid, "name": i.get("name") or sid, "place": i.get("place") or "", "kind": i.get("kind") or ""}

    def label(self, sid):
        i = self.device_info(sid)
        return i["name"] + (f" ({i['place']})" if i["place"] else "")

    def main_pc(self):
        """The PC chosen as the main one (Aurora PC's own setting), else the only one; None without a PC."""
        return self.arms.primary("pc") if self.arms else None

    def can_say(self, sid, online=True):
        """The device plays what the hub says now: online, with a speaker its user left on. online=False: an ADP
        device that would, once it is connected."""
        if not sid or sid in SOURCES:
            return False
        b = _adp()
        if b is not None and b.has(sid):
            return b.hub.can_speak(sid, online=online)
        return self.polling(sid) and (not self.arms or self.arms.can_speak(sid))

    def own_voice(self, sid):
        """An old-style camera arm speaks the text with its own voice: no hub speech for it (until it moves
        to ADP, where every device plays the hub's audio)."""
        b = _adp()
        return not (b is not None and b.has(sid)) and bool(self.arms) and self.arms.kind(sid) == "camera"

    def speakers(self, online=True):
        return [sid for sid in self.device_ids() if self.can_say(sid, online)]

    def desk(self):
        """The device the user is working at now (it reports their idle time and saw input lately), or None."""
        limit = float(self.live.settings.get("desk_idle_s") or DESK_IDLE_S)
        at = [(s.idle_s, s.id) for s in list(self.sats.values())
              if s.idle_s is not None and s.idle_s < limit and s.id not in SOURCES and self.online(s.id, 60)]
        return min(at)[1] if at else None

    def at_desk(self):
        return self.desk() is not None

    def room_speaker(self):
        """The speaker for the room: the one chosen in the settings, else one that is not somebody's desk."""
        chosen = self.live.settings.get("room_speaker") or ""
        if chosen and self.can_say(chosen):
            return chosen
        speakers = self.speakers()
        desks = {s.id for s in self.sats.values() if s.idle_s is not None}
        return next((s for s in speakers if s not in desks), speakers[0] if speakers else None)

    def mic(self, sid):
        """None: the device has no microphone; else whether it listens now."""
        b = _adp()
        if b is not None and b.has(sid):
            # Aurora hears it only when both are on: the settings' "Listen" (listen scope) and the device's mic.
            a = b.hub.audio(sid)
            if not a["in"]:
                return None
            return b.hub.can_listen(sid) if _adp_wants_listen(b, sid) else a["mic"]
        i = (self.arms.info.get(sid) if self.arms else None) or {}
        if i.get("kind") == "camera":
            st = self.camera_state()
            return (bool(st.get("voice")) and not st.get("privacy")) if st else None
        a = i.get("audio") or {}
        return bool(a["mic"]) if "mic" in a else None

    def set_mic(self, sid, on):
        """The listening switch of one device, from the HUD."""
        b = _adp()
        if b is not None and b.has(sid):
            # The same switch as "Listen" in the settings; turning it on also opens the device's own mic.
            if not _adp_wants_listen(b, sid):
                return b.configure(sid, {"mic": bool(on)})
            r = b.set_prefs(sid, listen=bool(on))
            # The device's own mic follows: muted here, its wake word loop stops too (a device keeps its own
            # mic switch across restarts and reconnects; the hub's grant alone left it hearing and chiming).
            if r.get("ok") and b.hub.audio(sid)["mic"] != bool(on):
                b.configure(sid, {"mic": bool(on)})
            return r
        if self.arms and self.arms.kind(sid) == "camera":
            import brain
            import mcphost
            server = brain.camera_server()
            if server:
                mcphost.host().call(server, "setting", {"key": "voice", "on": bool(on)}, timeout=10)
                mcphost.host().resources.pop((server, "aurora://state"), None)
            return {"ok": bool(server)}
        if self.arms and sid in self.arms.info:
            return self.arms.set_capability(sid, "mic", bool(on))
        return {"error": f"no device {sid}"}

    def device_list(self):
        """Every device for the HUD: what it is, whether it is on, speaks, listens, has the user at it."""
        desk = self.desk()
        out = []
        for sid in self.device_ids():
            s = self.sats.get(sid)
            if s is None and not (self.arms and sid in self.arms.info) and not (_adp() and _adp().has(sid)):
                continue
            out.append({**self.device_info(sid), "online": self.online(sid, 90), "speaks": self.can_say(sid),
                        "mic": self.mic(sid), "idle_s": s.idle_s if s else None, "desk": sid == desk})
        return out

    # later messages ---------------------------------------------------------------

    # PC tasks ------------------------------------------------------------------------

    def task_started(self, prompt, kind, tid=None, pc=None):
        with self.lock:
            if tid and any(t.get("id") == tid for t in self.tasks):
                return
            self.tasks = (self.tasks + [{"id": tid, "prompt": prompt, "kind": kind, "started": time.time(), "pc": pc,
                                         "state": "running", "summary": "", "result": "", "done": None}])[-8:]

    def _task_fresh(self, tid, started, grace=90):
        """A running task still counts as live only while we keep hearing its steps (the PC streams one at
        least every 15 s). A task whose process died without reporting (a crash, or an app restart mid-task)
        goes stale and stops blocking the screen, instead of hanging "running" for the whole hour."""
        a = self.agents.get(tid) if tid else None
        last = (a.get("updated") if a else None) or started
        return time.time() - last < grace

    def running_tasks(self, server):
        """The desktop tasks ("do", saved scripts) running on this PC now, newest first."""
        primary = self.main_pc()
        with self.lock:
            return [t for t in reversed(self.tasks) if t["state"] == "running" and t.get("kind") in ("do", "script")
                    and (t.get("pc") or primary) == server and time.time() - t["started"] < 3600
                    and self._task_fresh(t.get("id"), t["started"])]

    def screen_task(self, server):
        """A running desktop task that has this PC's mouse and keyboard now, or None: the assistant must not click
        there meanwhile (it clicked in Valorant's agent select while a task was locking the agent in, 2026-11-15).
        Several tasks run at once; a PC that reports it (screen_busy) tells whether one is at the input now."""
        running = self.running_tasks(server)
        if not running:
            return None
        s = self.sats.get(server)
        if s is not None and s.screen_busy is not None and time.time() - s.screen_at < 60:
            return running[0] if s.screen_busy else None
        return running[0]

    def same_task(self, server, goal):
        """A running desktop task with this very goal (the same request started twice), or None."""
        key = " ".join(str(goal or "").lower().split())[:300]
        return next((t for t in self.running_tasks(server)
                     if " ".join(str(t.get("prompt") or "").lower().split())[:300] == key), None)

    def task_stopped(self, tid):
        """Mark a task stopped on the hub's own record (the user pressed STOP). Clears it even when the PC's
        process is already gone and cannot report back, so the stop button always works."""
        if not tid:
            return
        with self.lock:
            for t in self.tasks:
                if t.get("id") == tid and t["state"] == "running":
                    t.update(state="stopped", done=time.time())
            a = self.agents.get(tid)
            if a:
                a["state"] = "stopped"

    def task_finished(self, summary, result="", tid=None):
        """The agent reports a finished task: kept for the prompt and added to the conversation, so
        "how is the project going?" is answered from the result, not from a screenshot (2026-11-12)."""
        summary, result = vault.redact(summary)[0], vault.redact(result or "")[0]
        with self.lock:
            # By id: with three tasks running, "the newest running one" gave each result to the wrong
            # task (2026-11-13: the microphone summary was filed under the Acme deploy).
            # With an id that is not a task here (a notice, an old task), nothing is closed: the fallback closed
            # whatever task was running (2026-11-19).
            task = next((t for t in self.tasks if t.get("id") == tid), None) if tid else \
                next((t for t in reversed(self.tasks) if t["state"] == "running"), None)
            if task:
                task.update(state="done", summary=summary, result=result[-1500:], done=time.time())
            prompt = task["prompt"] if task else ""
        note = f"(Background task finished{': ' + prompt[:120] if prompt else ''})"
        self._remember(self.last_sat or "task", note, f"[pc task result] {summary}\n{result[-1500:]}".strip(),
                       keep_sat=True)
        report = result.strip()
        self._journal(self.last_sat or "task", note, report if len(report) > len(summary) else summary, [], [], 0.0)

    def agent_update(self, body):
        """Steps of a running agent task, streamed by the PC agent from its session file."""
        tid = str(body.get("task") or "")
        if not tid:
            return
        with self.lock:
            a = self.agents.get(tid)
            if a is None:
                a = self.agents[tid] = {"task": tid, "events": collections.deque(maxlen=200)}
            # The PC delivers these in parallel, so a step's "running" can arrive after the final "done": an
            # ended task never goes back to running (2026-11-16: finished scripts stayed "RUNNING").
            ended = a.get("state") in ("done", "error", "stopped", "timeout")
            for k in ("kind", "goal", "state", "started", "folder", "summary", "label"):
                if body.get(k) is not None and not (k == "state" and ended and body[k] == "running"):
                    a[k] = body[k]
            a["events"].extend(body.get("events") or [])
            a["updated"] = time.time()
            for old in sorted(self.agents, key=lambda k: self.agents[k].get("started") or 0)[:-6]:
                del self.agents[old]
        self._job_card(tid)

    def saved_tasks(self):
        """The user's saved tasks (memory folder Tasks) and, from the main PC, their fast ways, matched by the fast
        way's note ("Tasks/<title>") or its title; a fast way with no note is listed on its own. One list for the
        JOBS page: a saved task and its fast way were two lists with two names (2026-11-26)."""
        import memory
        tasks = [{"title": n["title"], "path": n["path"], "modified": n["modified"], "fast": None}
                 for n in memory.notes() if n["folder"].split("/")[0] == "Tasks"]
        pc = self.main_pc()
        online = bool(pc and self.online(pc))
        fast, error = [], None
        if online:
            r = self.pc_tool("agents_fast_list", pc)
            fast, error = r.get("scripts") or [], r.get("error")

        def fold(x):
            return re.sub(r"[^a-z0-9]+", " ", str(x or "").casefold().translate(str.maketrans("çğıöşü", "cgiosu"))).strip()
        by = {fold(t["title"]): t for t in tasks}
        for f in fast:
            t = by.get(fold(str(f.get("note") or "").split("/", 1)[-1])) or by.get(fold(f.get("title")))
            if t is None:
                t = {"title": f.get("title") or f["name"], "path": None, "modified": 0, "fast": None}
                tasks.append(t)
                by[fold(t["title"])] = t
            t["fast"] = f
        tasks.sort(key=lambda t: (t["fast"] is None, -(t["modified"] or 0)))
        return {"tasks": tasks, "online": online, "pc": pc, "error": error}

    JOB_STEPS = 3                  # a running job's card shows its last steps
    JOB_STAY_S = 15                # and stays this long after it ended

    def _job_card(self, tid):
        """A job an agent does in the background, on the home screen while it runs: its last steps, the newest
        running, its own words above them; then how it ended, for JOB_STAY_S. Its steps were only on the Jobs page
        (2026-11-26). A fast task has its own panel (taskscripts.py), so not those."""
        board = getattr(self, "board", None)
        with self.lock:
            a = self.agents.get(tid)
            if board is None or a is None or a.get("kind") in (None, "script"):
                return
            a = {**a, "events": list(a["events"])}
            last = self._job_shown.get(tid, 0.0)
        now, state = time.time(), a.get("state") or "running"
        ended = state != "running"
        if (not ended and now - last < 1.0) or (ended and last < 0):
            return                      # at most once a second (docs/SCREEN.md); an ended one once
        with self.lock:
            self._job_shown[tid] = -1.0 if ended else now
        title = (a.get("label") or " ".join(str(a.get("goal") or "").split()[:6]) or lang.t("Background job"))[:40]
        steps = [e for e in a["events"] if e.get("label") != "Note"][-self.JOB_STEPS:]
        note = next((e.get("detail") for e in reversed(a["events"]) if e.get("label") == "Note"), "")
        items = [lang.t(str(e.get("label") or "")) + (f": {e['detail']}" if e.get("detail") else "") for e in steps]
        blocks = []
        if ended:
            blocks.append({"text": (a.get("summary") or lang.t("Done.") if state == "done" else
                                    a.get("summary") or lang.t("It stopped."))[:280]})
        elif note:
            blocks.append({"text": " ".join(note.split())[:200]})
        if items:
            blocks.append({"list": {"items": items, "done": list(range(len(items) - (0 if ended else 1))),
                                    "current": None if ended else len(items) - 1}})
        if not blocks:
            blocks.append({"text": lang.t("Starting…")})
        panel = {"id": f"job-{tid}", "title": title, "icon": "pc", "keep": True, "blocks": blocks}
        if ended:
            panel["tone"] = "ok" if state == "done" else "bad"
        board.show(panel)
        if ended:
            threading.Timer(self.JOB_STAY_S, lambda: board.hide(board.key("aurora", f"job-{tid}"))).start()

    def tasks_note(self, within_s=6 * 3600):
        now = time.time()
        with self.lock:
            tasks = [t for t in self.tasks if now - t["started"] < within_s]
        out = []
        for t in tasks:
            mins = int((now - t["started"]) // 60)
            line = f"- task {t.get('id') or '?'}, {t['state']}, started {mins} min ago: {t['prompt'][:200]}"
            if t["state"] == "done":
                line += f"\n  result: {(t['result'] or t['summary'])[-1200:]}"
            out.append(line)
        return "\n".join(out)

    def _speaker_for(self, sid):
        """Where an announcement goes: a device id, NOTIFY or None (nothing can say it). A notification when the
        user asked from the phone or is away from home (and not at a desk); else the device they asked on if it
        can speak, else the desk they are at, else the room's speaker (typed requests have no speaker, and an
        announcement queued for them was lost, 2026-11-12)."""
        away = bool(self.presence and self.presence.away())
        desk = self.desk()
        # away: the phone, unless the user works at a desk right now (remote); "no device" (nobody spoke since a
        # restart) is not the desk: it went to the empty room (2026-11-20)
        if sid in ("phone", NOTIFY) or (away and not (desk and sid == desk)):
            # The Aurora phone app, connected and its speaker on, says it (and shows it when in the background);
            # without it, a notification. Its device id is "phone" too: it was sent to the web push instead.
            apps = self.phone_apps()
            return apps[0] if apps else NOTIFY
        if self.can_say(sid):
            return sid                   # a voice satellite speaks for itself (2026-11-16)
        if desk and self.can_say(desk):
            return desk
        return self.room_speaker()

    TALKING_S = 12

    def talking(self):
        """The user is in a talk: asked something in the last TALKING_S, or a device is listening, thinking or
        speaking now. The time alone let a script's result be spoken while the user was saying the next thing
        (2026-11-26)."""
        if time.time() - self.last_user_at < self.TALKING_S:
            return True
        try:
            return self.live.busy()
        except AttributeError:
            return False

    def take_untold(self):
        """A task result the user has not heard; the next LLM turn says it (once)."""
        u, self.untold = self.untold, None
        return u["text"] if u else None

    def _deliver_untold(self, item):
        deadline = time.time() + 120
        while time.time() < deadline:
            time.sleep(1.5)
            if self.untold is not item:
                return                                    # told in a reply
            if not self.talking():
                break
        if self.untold is item:
            self.untold = None
            self.announce(item["text"], item["sid"], item["show"])

    PHONE_HELD_MAX, PHONE_HELD_S = 20, 12 * 3600

    def phone_known(self):
        """A phone app is paired (connected or not)."""
        b = _adp()
        return b is not None and any(r.get("kind") == "phone" and not r.get("revoked")
                                     for r in list(b.hub.devices.values()))

    held_file = None              # kept on disk too: a restart lost what waited for the phone (2026-11-20)

    def load_phone_held(self, path):
        self.held_file = path
        try:
            with open(path, encoding="utf-8") as f:
                self.phone_held = [h for h in json.load(f) if time.time() - h["at"] < self.PHONE_HELD_S]
        except (OSError, ValueError, TypeError, KeyError):
            self.phone_held = []

    def _save_phone_held(self):
        if not self.held_file:
            return
        try:
            with open(self.held_file + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.phone_held, f, ensure_ascii=False)
            os.replace(self.held_file + ".tmp", self.held_file)
        except OSError as e:
            log.debug("phone held: %s", e)

    def hold_for_phone(self, text):
        with self.lock:
            self.phone_held = [h for h in self.phone_held if time.time() - h["at"] < self.PHONE_HELD_S]
            self.phone_held = (self.phone_held + [{"text": text, "at": time.time()}])[-self.PHONE_HELD_MAX:]
            self._save_phone_held()
        log.info("kept for the phone app (%d): %s", len(self.phone_held), text[:100])

    def take_phone_held(self):
        """What was kept for the phone app, newest last, each with how long ago; emptied."""
        with self.lock:
            held, self.phone_held = self.phone_held, []
            if held:
                self._save_phone_held()
        now = time.time()
        return [h["text"] if now - h["at"] < 120 else lang.t("({mins} min ago) {said}", mins=int((now - h["at"]) // 60),
                                                              said=h["text"])
                for h in held if now - h["at"] < self.PHONE_HELD_S]

    def phone_apps(self):
        """The Aurora phone apps (ADP kind "phone") connected now with their speaker on."""
        b = _adp()
        if b is None:
            return []
        return [d for d, r in list(b.hub.devices.items()) if r.get("kind") == "phone" and b.hub.can_speak(d)]

    def notify_phone(self, text):
        """A notification on the phone from the Aurora web app (Web Push, Settings > Notifications). Never through
        Home Assistant: it controls the home's devices, it is not a notification channel (user, 2026-11-19)."""
        return bool(self.push and self.push.subs() and self.push.send(text, self.name()))

    def announce(self, text, sid=None, show=None, task=False):
        """Speak (and optionally show a URL) on a satellite later: the requested one, the one the
        user asked for ("tell me on the camera when it is done"), or where the user spoke last. A task result
        that comes while the user is talking is not spoken over the talk: the next reply carries
        it, or it is spoken after TALKING_S of quiet (2026-11-13: a project result played in the
        middle of sending a WhatsApp message, minutes after the user had seen it on screen)."""
        if task and self.talking():
            item = {"text": text, "sid": sid, "show": show, "at": time.time()}
            self.untold = item
            log.info("task result held while the user talks: %s", text[:100])
            threading.Thread(target=self._deliver_untold, args=(item,), daemon=True).start()
            return
        # where the user asked to hear a result: kept for a result, not used up by a timer or a device's message
        # in between (2026-11-26: "notify my phone when it is done" was spent before the job ended)
        if not sid and self.announce_to and task:
            sid, self.announce_to = self.announce_to, None
        sid = self._speaker_for(sid or self.last_sat)
        text = vault.spoken(vault.redact(text)[0])
        log.info("announcement on %s: %s", sid, text[:120])
        if sid == NOTIFY:
            if self.notify_phone(text):
                return
            if self.presence and self.presence.away() and self.phone_known():
                self.hold_for_phone(text)        # nobody is home to hear it in the room
                return
            sid = self.room_speaker()            # no phone to notify: say it in the room
        if sid is None:
            desk = self.desk()
            if desk and self._show(desk, text):
                return
            if not self.notify_phone(text):
                log.warning("nothing can say it now: %s", text[:120])
            return
        if self.own_voice(sid):
            self.sat(sid).push({"say": text, "audio": None, "show": show})
            return
        b = _adp()
        if b is not None and b.audio_after(sid):
            # The text (and the phone's notification) goes out now, the voice follows in parts (ADP audio.out.queue)
            b.say_then_audio(sid, text, show, lambda: self.tts_parts(text, sid))
            return
        self.sat(sid).push({"say": text, "audio": self.tts_wav(text, sid), "show": show})

    def _show(self, sid, text):
        """A device without a voice (its speaker off, no voice client) shows the text as a notification."""
        b = _adp()
        if b is not None and b.has(sid) and b.hub.online(sid):
            b.soon(b.hub.say(sid, text))
            return True
        return False

    def voice_request(self, audio, sid):
        """Recorded audio from the Aurora page (webm/opus or mp4/aac) -> text -> reply + speech."""
        brain = self.brain_fn()
        if brain is None:
            return {"error": "assistant not running"}
        import config
        if config.get("use_stt") is False:
            return {"error": "speech recognition is switched off in the settings"}
        t0 = time.monotonic()
        try:
            pcm = subprocess.run([paths.ffmpeg(), "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000",
                                  "-f", "s16le", "pipe:1"], input=audio, capture_output=True, timeout=30).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            return {"error": f"decode: {e}"}
        if len(pcm) < 16000 * 2 * 0.3:
            return {"heard": "", "reply": None}
        self.live.phase(sid, "thinking")
        heard = (brain.transcribe(pcm, sid) or "").strip()
        t_stt = time.monotonic()
        if not heard:
            self.live.phase(sid, "idle")
            return {"heard": "", "reply": None}
        reply, _ = self.ask(heard, sid)
        t_brain = time.monotonic()
        self._ctx.tts_last = None
        out = {"heard": heard, "reply": reply, "audio": self.tts_wav(reply, sid) if reply else None}
        engine, tts_ms = self.tts_last()
        log.info("voice from %s: %r -> %r (audio %.1f s)", sid, heard, reply, len(pcm) / 32000)
        self.voice_turn_log("voice_request", sid, (t_stt - t0) * 1000, (t_brain - t_stt) * 1000, tts_ms,
                            (time.monotonic() - t0) * 1000, engine)
        return out

    def hush(self, by=None, keep_untold=False):
        """Stop speaking on every device now (the QUIET button, "quiet"): what each device still had to
        say is dropped and the one speaking stops mid-sentence. A held task result is dropped too."""
        with self.lock:
            sats = list(self.sats.values())
        for s in sats:
            kept = []
            while True:
                try:
                    ev = s.events.get_nowait()
                except queue.Empty:
                    break
                if "say" not in ev and "audio" not in ev:
                    kept.append(ev)            # settings and the like stay
            for ev in kept:
                s.push(ev)
            if self.polling(s.id):
                s.push({"hush": True})
            self.live.phase(s.id, "idle")
        if not keep_untold:
            self.untold = None          # an interruption keeps a held result: it is still to be said
        self.live.hush()
        log.info("hushed by %s", by or "?")

    def interim(self, sid, text):
        """A few words spoken while a request is still being worked on ("On it.")."""
        if self.can_say(sid) and not self.own_voice(sid):
            log.info("interim on %s: %s", sid, text)
            threading.Thread(target=lambda: self.sat(sid).push(
                {"say": text, "audio": self.tts_wav(text, sid, short=True), "interim": True}), daemon=True).start()

    def polling(self, sid, within=60):
        """True when a client is reading this satellite's events (a voice client)."""
        b = _adp()
        if b is not None and b.has(sid):
            return b.voice_device(sid) and b.hub.online(sid)
        s = self.sats.get(sid)
        return bool(s and time.time() - getattr(s, "polled_at", 0) < within)

    def events(self, sid):
        s = self.sat(sid)
        s.polled_at = time.time()
        try:
            return [s.events.get(timeout=EVENT_WAIT_S)]
        except queue.Empty:
            return []

    def live_state(self):
        """Everything the HUD shows."""
        snap = self.live.snapshot()
        now = time.time()
        snap["satellites"] = [{"id": s.id, "seen_s": round(now - s.last_seen), "idle_s": s.idle_s,
                               "online": self.online(s.id, 90)}
                              for s in self.sats.values() if s.id not in ("unknown", "test")]
        snap["devices"] = self.device_list()
        snap["history"] = [{k: t[k] for k in ("at", "sat", "user", "assistant")} for t in self.recent()]
        snap["conversation"] = self.conversation()
        snap["pending"] = bool(self.pending and time.monotonic() < self.pending["until"])
        p = self.pending
        snap["confirm"] = p.get("say") if p and time.monotonic() < p["until"] and p.get("say") else None
        snap["panels"] = self.board.snapshot()
        import screens
        snap["screen_requests"] = screens.STORE.requests() if screens.STORE else []    # browsers asking in
        import adpbridge
        # devices asking to pair (a PC, the phone, a camera): approved on any screen, not only Settings > Devices
        snap["device_requests"] = [{k: r.get(k) for k in ("pair_id", "code", "kind", "name", "source")}
                                   for r in (adpbridge.BRIDGE.hub.pending() if adpbridge.BRIDGE else [])
                                   if r.get("state", "pending") == "pending"]
        import config
        snap["voice_volume"] = voice_volume()
        snap["wake_word"] = config.wake_words().get(config.get("wake_word", ""), config.get("wake_word", ""))
        snap["capabilities"] = self.capabilities()
        with self.lock:
            agents = sorted(self.agents.values(), key=lambda a: a.get("started") or 0, reverse=True)[:6]
            snap["schedules"] = self.scheduler.list() if self.scheduler else []
            snap["agents"] = [{**{k: v for k, v in a.items() if k != "events"}, "events": list(a["events"])[-60:]}
                              for a in agents]
            snap["waits"] = [{**w, "pc": s.id} for s in self.sats.values() if self.online(s.id, 90)
                             for w in (getattr(s, "waits", None) or [])]
        cam = self.camera_state()
        if cam:
            snap["camera"] = {k: cam.get(k) for k in ("voice", "tracking", "privacy", "moves", "image")}
        return snap

    def live_for_app(self):
        """The HUD's live state for Aurora's phone app (ADP op "live"): what it shows, without the settings."""
        s = self.live_state()
        keep = ("now", "phases", "activity", "speech", "heard", "devices", "history", "pending", "wake_word",
                "schedules", "agents", "waits")
        out = {k: s.get(k) for k in keep}
        # The conversation from the journal (every turn, kept), not the assistant's own short memory: that one is
        # empty after 30 minutes of quiet, and the phone showed "no conversation" (2026-11-20).
        out["history"] = s["conversation"]
        out["stt"] = (s.get("capabilities") or {}).get("stt")
        # a question waiting for "yes" (Yes / No buttons on the phone)
        p = self.pending
        out["confirm"] = p.get("say") if p and time.monotonic() < p["until"] and p.get("say") else None
        out["name"] = self.name()
        out["presence"] = self._where_text()
        out["panels"] = self.panels_for_app()
        return out

    def panel_op(self, body, sat="ui"):
        """A tap on a panel, from the HUD (web.py) or the phone app (ADP op "panel"): a button or toggle, close, pin,
        a tapped popup, a timer."""
        op, key = str(body.get("op") or ""), str(body.get("key") or "")
        if op == "press":
            r = self.board.press(key, str(body.get("button") or ""))
            if r.get("say"):
                # Aurora's own panel: the button is the user's words
                reply, _ = self.ask(r["say"], sat, False)
                r = {"ok": True, "reply": reply}
            return r
        if op == "hide":
            return {"ok": self.board.hide(key, by_user=True)}
        if op == "pin":
            return {"ok": self.board.pin(key, body.get("on") is not False)}
        if op == "touch":
            return {"ok": self.board.touch(key)}
        if op == "timer":
            return self.board.timer(key, str(body.get("action") or ""), int(body.get("seconds") or 0))
        return {"error": "unknown op"}

    def panels_for_app(self):
        """The panels the phone app shows: what Aurora put on the screen (kept, pinned, the reply's own, notices),
        not the home screen's widgets nor a camera's live picture; a big picture by key (ADP op "panel_image")."""
        out = []
        for p in self.board.snapshot():
            if p.get("kind") == "widget":
                continue
            blocks = [[k, b] for k, b in p["blocks"] if k != "video"]
            for k, b in blocks:
                if k == "image" and str(b.get("src") or "").startswith("/api/"):
                    b["src"] = ""
                    b["by_key"] = True
            if blocks:
                out.append({**p, "blocks": blocks})
        return out

    def _where_text(self):
        """Home or away for the phone app's screen."""
        p = self.presence
        if p is None:
            return "-"
        st = p.state
        mins = int((time.time() - st["since"]) // 60)
        dur = lang.t("{mins} min", mins=mins) if mins < 60 else lang.t("{hours} h {mins} min", hours=mins // 60,
                                                                        mins=mins % 60)
        if st["home"] == "home":
            where = lang.t("Home ({time})", time=dur)
        elif st["home"] in ("unknown", "unavailable"):
            where = lang.t("Not known yet")
        else:
            where = lang.t("Away ({time})", time=dur)
        if st.get("place") and st["home"] != "home":
            where += f" · {st['place']}"
        return where

    def stop_task(self, tid):
        """Stop one task (the HUD's and the phone app's STOP): on the PC that runs it, and the hub's own record."""
        owner = next((t.get("pc") for t in self.tasks if t.get("id") == tid), None)
        res = self.pc_tool("agents_stop", owner, task=tid)
        self.task_stopped(tid)        # even if the PC had nothing to stop
        return res

    def camera_state(self):
        """The camera's switches and what it can do (its aurora://state), or None: no camera or unreachable."""
        import brain
        import mcphost
        server = brain.camera_server()
        if not server:
            return None
        try:
            return json.loads(mcphost.host().resource(server, "aurora://state", ttl=5) or "null")
        except ValueError:
            return None

    # speech recognition ------------------------------------------------------------------------------
    # One engine (aurora_stt) here and in every Aurora PC. A device that offers its own (a PC with a GPU) is used
    # when chosen, or in "auto" when it runs on a GPU; the hub's own is the fallback (2026-11-18).

    def stt_devices(self):
        """[{"id", "name", "label", "device", "online"}] devices that offer speech recognition."""
        b = _adp()
        return b.stt_devices() if b is not None else []

    _names = {"at": 0.0, "list": [], "busy": False}
    NAMES_S = 600

    def spoken_names(self):
        """The names the user says that speech recognition mishears ("Arc Vault" came out as "Arquival", 2026-11-29):
        their saved tasks. Kept for NAMES_S and refreshed in the background, so a turn never waits on the PC."""
        n = self._names
        if time.time() - n["at"] > self.NAMES_S and not n["busy"]:
            n["busy"] = True

            def fill():
                try:
                    titles = [t["title"] for t in self.saved_tasks()["tasks"]]
                    n["list"] = list(dict.fromkeys(t.strip() for t in titles if t and t.strip()))[:40]
                    n["at"] = time.time()
                except Exception as e:      # noqa: BLE001 - no PC, no memory: the last list stays
                    log.debug("spoken names: %s", e)
                    n["at"] = time.time() - self.NAMES_S + 60          # try again in a minute
                finally:
                    n["busy"] = False
            threading.Thread(target=fill, name="spoken-names", daemon=True).start()
        return n["list"]

    def stt_hints(self):
        """The language and the words recognition should know: the assistant's and the user's names, the devices,
        the people in the memory, the saved tasks."""
        import config
        import memory
        words = [config.get("assistant_name", "Aurora"), config.get("user_name", "")]
        for sid in self.device_ids():
            i = self.device_info(sid)
            words += [i["name"], i["place"]]
        words += self.spoken_names()
        try:
            words += [n["title"] for n in memory.notes() if n["folder"].split("/")[0] in ("People",)][:30]
        except Exception:       # noqa: BLE001 - no memory: the names above are enough
            pass
        seen, out = set(), []
        for w in words:
            w = (w or "").strip()
            if w and w.lower() not in seen:
                seen.add(w.lower())
                out.append(w)
        on = self.live.settings.get("stt_hotwords")
        return {"language": config.get("language", "en"), "hotwords": " ".join(out)[:400] if on else ""}

    def stt_order(self):
        """Where to try, in order: device ids, then "hub"."""
        where = self.live.settings.get("stt_where") or "auto"
        offered = [d for d in self.stt_devices() if d["online"]]
        if where == "hub":
            return ["hub"]
        if where != "auto":
            return ([where] if any(d["id"] == where for d in offered) else []) + ["hub"]
        return [d["id"] for d in offered if d["device"] == "cuda"] + ["hub"]

    def transcribe(self, pcm, source=None):
        """16 kHz mono s16le -> text, on the best recognizer that answers. source: the device the audio came from
        (kept with the clip for the SPEECH page, speechlog.py)."""
        import speech
        import speechlog
        hints = self.stt_hints()
        for where in self.stt_order():
            t0 = time.monotonic()
            try:
                if where == "hub":
                    text = speech.transcribe(pcm, hints["language"], hints["hotwords"])
                    engine = "Aurora · " + (speech.status().get("label") or "")
                else:
                    text = _adp().transcribe(where, pcm, hints["language"], hints["hotwords"])
                    d = next((x for x in self.stt_devices() if x["id"] == where), {})
                    engine = f"{d.get('name') or where} · {d.get('label') or ''}"
                ms = int((time.monotonic() - t0) * 1000)
                log.info("stt on %s: %d ms", where, ms)
                speechlog.keep(pcm, text, source or "?", engine, ms)
                return text
            except Exception as e:      # noqa: BLE001 - the next one
                log.warning("speech recognition on %s failed (%s)", where, e)
        return ""

    def stt_label(self):
        """For the HUD's capability card: where speech is recognised now."""
        import speech
        order = self.stt_order()
        if order[0] != "hub":
            d = next((x for x in self.stt_devices() if x["id"] == order[0]), None)
            if d:
                return f"{d['name']}: {d['label']}"
        st = speech.status()
        return st.get("label") or "Aurora"

    def features(self):
        """The Capabilities cards (features.py), cached a few seconds: the page asks every few seconds."""
        at, cards = getattr(self, "_features_cache", (0.0, None))
        if cards is None or time.monotonic() - at > 3:
            import features
            cards = features.catalog(self)
            self._features_cache = (time.monotonic(), cards)
        return cards

    def capabilities(self):
        """Feature cards for the HUD: state of what each feature needs."""
        import brain
        server = brain.camera_server()
        st = self.camera_state() if server else None
        if not server:
            cam = "no camera"
        elif st is None:
            cam = "unreachable"
        else:
            cam = "privacy mode" if st.get("privacy") else "connected" if st.get("image", True) else "no picture"
        move = cam if not st or st.get("moves", True) else "the camera does not move"
        pc = self.main_pc()
        pc_on = bool(pc) and self.online(pc, 60)
        plugins = set((self.arms.info.get(pc) or {}).get("plugins") or []) if self.arms else set()
        home = getattr(self, "_home_cache", None)
        if home is None or time.monotonic() - home[0] > 60:
            import mcphost
            h = mcphost.host()
            home = (time.monotonic(), "Home Assistant" if "home" in h.names() and h.available("home") else "not connected")
            self._home_cache = home
        def on_pc(plugin, missing):
            return ("connected" if plugin in plugins else missing) if pc_on else "off"
        return {
            "camera_move": move, "camera_vision": cam, "camera_settings": cam, "home": home[1],
            "web": "ready", "weather": "ready" if os.environ.get("HOME_LAT") else "location not set",
            "pc_apps": on_pc("windows", "Windows plugin off"),
            "pc_screen": on_pc("windows", "Windows plugin off"),
            "pc_control": on_pc("windows", "Windows plugin off"),
            "pc_task": on_pc("agents", "Agents plugin off"),
            "stt": self.stt_label(),
        }

    def status(self):
        now = time.time()
        return {"satellites": [{"id": s.id, "seen_s": round(now - s.last_seen), "idle_s": s.idle_s}
                               for s in self.sats.values()],
                "pending": self.pending["action"] if self.pending else None,
                "history": [{k: t[k] for k in ("sat", "user", "assistant")} for t in self.recent()]}


NO_CATCH = "I didn't catch that."   # the brain's answer to speech that is not a request (brain.SYSTEM)


def _wav_b64(pcm, rate, channels):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return base64.b64encode(buf.getvalue()).decode()


def _fold(text):
    return lang.L().fold(text)


def _hallucination():
    """Whisper's well-known inventions on noise or far speech (learned from video subtitles), on folded text."""
    return lang.built("stt_hallucination", lambda lg: re.compile(lg.pattern("stt_hallucination")))


def _forget():
    """"New topic": a wrong answer in the shared conversation kept steering the next ones."""
    return lang.built("forget", lambda lg: re.compile(rf"^\W*(?:{lg.pattern('forget')})\W*$"))


def _hush():
    """"Quiet": stop speaking everywhere, no reply (a reply would be more speech)."""
    return lang.built("hush", lambda lg: re.compile(
        r"^\W*(aurora\W+)?" + lang.aurora_lang.words_regex(lg.fold(w) for w in lg.words("hush")) + r"(\W+aurora)?\W*$"))


def _yes():
    # whole words only: a no such as "don't" or a longer word that starts like a yes word is not a yes
    return lang.built("yes", lambda lg: re.compile(
        r"^\W*" + lang.aurora_lang.words_regex([YES_TOKEN] + [lg.fold(w) for w in lg.words("yes")])))


def is_yes(text):
    """A spoken or typed yes to a pending question: the phone's Yes token or a yes word of the language."""
    return bool(text) and bool(_yes().search(_fold(text)))


def _is_reply(reply, *messages):
    """The reply is one of these fixed answers, in English or in the user's language ("I didn't catch that.")."""
    r = _fold(reply or "").strip(" .")
    return bool(r) and any(r in (_fold(m).strip(" ."), _fold(lang.t(m)).strip(" .")) for m in messages)
