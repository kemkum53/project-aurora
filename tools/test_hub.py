"""Wake arbitration and shared conversation tests for worker/hub.py (no network).

    python tools/test_hub.py
"""

import pathlib
import sys
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
import hub  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")     # the language cases print the user's language


HUB_REF = [None]


class FakeBrain:
    _said = []

    def __init__(self):
        self.calls = []

    def handle(self, text, source="camera", history=()):
        self.calls.append((text, source, [t["user"] for t in history]))
        return f"ok {text}", None

    @property
    def said(self):
        """What the camera arm was given to say (its event queue), drained as the arm would."""
        q = HUB_REF[0].sat("camera").events
        while not q.empty():
            ev = q.get_nowait()
            if ev.get("say"):
                self._said.append(ev["say"])
        HUB_REF[0].sat("camera").polled_at = time.time()
        return self._said


def race(h, bids, gaps=None, fresh=True):
    """Run wake() for each (sat, score, level, active) at the same time; return {sat: won}.
    fresh: the previous wake word was long ago (independent cases)."""
    if fresh:
        h.granted = (None, 0.0)
    out = {}

    def one(sat, score, level, active):
        out[sat] = h.wake(sat, score, level, active) is not None

    threads = []
    for i, b in enumerate(bids):
        t = threading.Thread(target=one, args=b)
        t.start()
        threads.append(t)
        time.sleep((gaps or [0] * len(bids))[i])
    for t in threads:
        t.join()
    return out


def main():
    failed = 0

    def check(name, got, want):
        nonlocal failed
        ok = got == want
        failed += not ok
        print(("ok  " if ok else "FAIL") + f" {name}: {got}" + ("" if ok else f" (want {want})"))

    brain = FakeBrain()
    h = hub.Hub(lambda: brain)
    h.tts_wav = lambda text, sid=None: None      # no speech server here (the refused connection took 2 s)
    HUB_REF[0] = h
    h.sat("camera").polled_at = time.time()      # the camera arm reads its events
    check("single satellite wins", race(h, [("camera", 1.0, 12, False)]), {"camera": True})
    check("louder one wins", race(h, [("camera", 1.0, 6, False), ("pc", 1.0, 20, False)]),
          {"camera": False, "pc": True})
    check("user at the desk wins", race(h, [("camera", 1.0, 20, False), ("pc", 0.9, 8, True)]),
          {"camera": False, "pc": True})
    check("the device in use wins over a somewhat clearer one",
          race(h, [("speaker", 0.99, 18, False), ("pc", 0.7, 6, True)]), {"speaker": False, "pc": True})
    check("unless another heard the user much clearer",
          race(h, [("camera2", 0.99, 30, False), ("pc", 0.9, 6, True)]), {"camera2": True, "pc": False})
    check("same level: the surer model wins",
          race(h, [("camera2", 0.99, 10, False), ("camera", 0.6, 10, False)]), {"camera2": True, "camera": False})
    check("a nonsense level counts as none",
          race(h, [("camera2", 0.9, "x", False), ("camera", 0.6, 3, False)]), {"camera2": False, "camera": True})
    check("late report within window joins",
          race(h, [("pc", 0.6, 5, False), ("camera", 1.0, 25, False)], gaps=[0.15, 0]),
          {"pc": False, "camera": True})
    time.sleep(0.1)
    check("camera 0.43 s late is the same wake word",
          race(h, [("pc", 0.8, 10, True), ("camera", 1.0, 25, False)], gaps=[0.43, 0]),
          {"pc": True, "camera": False})
    time.sleep(hub.SAME_WAKE_S)
    check("next wake word on the other satellite wins",
          race(h, [("camera", 0.8, 10, False)], fresh=False), {"camera": True})
    check("other satellite right after a win is ignored",
          race(h, [("pc", 1.0, 30, True)], fresh=False), {"pc": False})
    h.granted = (None, 0.0)

    s = h.wake("pc", 1.0, 10, False)
    check("session is single use", (h.session_ok(s, "pc"), h.session_ok(s, "pc")), (True, False))
    s = h.wake("pc", 1.0, 10, False)
    check("session bound to its satellite", h.session_ok(s, "camera"), False)

    check("whisper hallucination dropped", h.ask("Thanks for watching.", "camera"), (None, None))
    h.ask("open youtube on the pc", "pc")
    h.ask("turn it down", "camera")
    check("history shared across satellites", brain.calls[-1], ("turn it down", "camera", ["open youtube on the pc"]))
    check("last satellite remembered", h.last_sat, "camera")
    check("status lists satellites", sorted(x["id"] for x in h.status()["satellites"]), ["camera", "camera2", "pc", "speaker"])

    h.ask("look at the screen", "pc")
    check("new topic clears the conversation", (h.ask("New topic.", "pc")[0], h.recent()), ("OK, a new topic.", []))
    check("other sentences do not clear it", (h.ask("Don't forget the topic but turn it down", "pc"), len(h.recent()) > 0),
          (("ok Don't forget the topic but turn it down", None), True))

    # 2026-11-12: a task asked from the HUD finished, the announcement went to "ui" and was lost.
    h.ask("start the print shop project", "ui")
    h.task_started("print shop project", "general")
    check("running task is in the prompt note", "running" in h.tasks_note(), True)
    h.announce("The project is ready.")
    check("typed request: announcement spoken by the camera", brain.said[-1:], ["The project is ready."])
    h.task_finished("The project is ready.", "D:/Projects/08-print-tracker created")
    check("task result kept for the prompt", "08-print-tracker" in h.tasks_note(), True)
    check("task result in the conversation", "08-print-tracker" in h.recent()[-1]["assistant"], True)
    h.announce_to = "camera"
    h.last_sat, h.last_user_at = "pc", 0.0
    h.live.phases.clear()               # no talk going on: a result is said at once
    h.announce("Timer: pasta.")             # 2026-11-26: something else said in between does not use it up
    check("a timer in between keeps it", h.announce_to, "camera")
    h.announce("The second task is done.", task=True)
    check("'tell me on the camera when it is done' is honoured once", (brain.said[-1], h.announce_to), ("The second task is done.", None))

    # 2026-11-13: three tasks ran at once and each result was filed under another one.
    h.task_started("acme deploy", "project", "t-acme")
    h.task_started("microphone youtube", "do", "t-mic")
    h.task_started("close the tabs", "do", "t-tabs")
    h.task_finished("A8 is the best.", "mic result", "t-mic")
    h.task_finished("The tabs are closed.", "tabs result", "t-tabs")
    by_id = {t["id"]: t["summary"] for t in h.tasks}
    check("results go to their own task", (by_id["t-mic"], by_id["t-tabs"], h.tasks[-3]["state"]),
          ("A8 is the best.", "The tabs are closed.", "running"))
    check("task ids are in the prompt note", "task t-acme, running" in h.tasks_note(), True)

    # 2026-11-13: results go to the phone when the user is away or asked from the phone.
    class FakePresence:
        is_away, sent = False, []

        def away(self):
            return self.is_away

        def notify(self, text):                 # Home Assistant's notification: must never be used (2026-11-19)
            self.sent.append(text)
            return True

    class FakePush:
        sent = []

        def subs(self):
            return [1]

        def send(self, text, title):
            self.sent.append(text)
            return True
    h.presence, push_before, h.push = FakePresence(), h.push, FakePush()
    check("asked from the phone: answer on the phone", h._speaker_for("phone"), hub.NOTIFY)
    check("at home, typed: not the phone", h._speaker_for("ui") != hub.NOTIFY, True)
    # 2026-11-16: results asked on the ESP32 satellite were spoken by the PC or the camera.
    h.sat("sate648").polled_at = time.time()
    check("a voice satellite that reads its events speaks its own results", h._speaker_for("sate648"), "sate648")
    check("a satellite that stopped polling: not chosen", h._speaker_for("sate0000") != "sate0000", True)
    h.presence.is_away = True
    check("away: typed request answered on the phone", h._speaker_for("ui"), hub.NOTIFY)
    h.announce_to, h.last_sat = None, "camera"
    h.announce("The PC job is done.")
    check("away: announcement is a phone notification", h.push.sent, ["The PC job is done."])
    check("never through Home Assistant", h.presence.sent, [])
    h.push.subs = lambda: []
    h.announce("The second job is done.")
    check("no web push subscriber: still not Home Assistant", h.presence.sent, [])
    h.presence, h.push = None, push_before

    # 2026-11-13: a task result played in the middle of the next request, minutes late.
    said_before = len(brain.said)
    h.last_user_at = time.time()
    h.announce("Acme could not be uploaded.", task=True)
    check("result held while the user talks", (len(brain.said) - said_before, h.untold["text"]), (0, "Acme could not be uploaded."))
    check("the next reply takes it once", (h.take_untold(), h.take_untold()), ("Acme could not be uploaded.", None))
    h.TALKING_S = 0.5
    h.live.phases.clear()               # the turns above left their devices thinking
    h.last_user_at = time.time()
    h.announce("Message sent.", task=True)
    time.sleep(2.5)
    check("spoken after a quiet moment", brain.said[-1:], ["Message sent."])
    # 2026-11-26: a script's result was spoken while the user was saying the next thing, 20 s after the request
    h.last_user_at = 0.0
    h.live.phase("satellite", "listening")
    h.announce("Tokens renewed.", task=True)
    time.sleep(2)
    check("held while a device listens", (brain.said[-1:], (h.untold or {}).get("text")),
          (["Message sent."], "Tokens renewed."))
    h.live.phase("satellite", "idle")
    time.sleep(2)
    check("spoken once it stops", brain.said[-1:], ["Tokens renewed."])

    # 2026-11-26: barge-in: a wake that wins while Aurora speaks hushes every device, and keeps a held result
    hb = hub.Hub(lambda: brain)
    hushes = []
    real_hush = hb.hush
    hb.hush = lambda by=None, keep_untold=False: (hushes.append((by, keep_untold)), real_hush(by, keep_untold))
    hb.untold = {"text": "Job done.", "sid": None, "show": None, "at": time.time()}
    hb.sat("camera")                    # a device that speaks is one the hub knows
    hb.live.phases["camera"] = {"phase": "speaking", "at": time.time(), "until": time.time() + 5}
    check("a wake while speaking wins", bool(hb.wake("satellite", 0.9, 30)), True)
    check("and hushes, keeping the held result", (hushes, (hb.untold or {}).get("text")),
          ([("wake on satellite", True)], "Job done."))
    time.sleep(hub.SAME_WAKE_S + 0.1)
    hushes.clear()
    check("a wake in quiet does not hush", (bool(hb.wake("satellite", 0.9, 30)), hushes), (True, []))
    time.sleep(hub.SAME_WAKE_S + 0.1)
    hb.wake("satellite", 0.9, 30, barge=True)
    check("a device that says it interrupted: hushed", len(hushes), 1)

    # 2026-11-26: one list of saved tasks, each with its fast way (⚡) when the PC has one
    import memory
    real_notes = memory.notes
    memory.notes = lambda *a, **k: [{"title": "Arc Vault token", "path": "Tasks/Arc Vault token.md", "folder": "Tasks", "modified": 5},
                                    {"title": "Weekly report", "path": "Tasks/Weekly report.md", "folder": "Tasks", "modified": 9},
                                    {"title": "Shopping", "path": "HowTo/Shopping.md", "folder": "HowTo", "modified": 7}]
    h2 = hub.Hub(lambda: brain)
    h2.main_pc, h2.online = lambda: "pc", lambda d: True
    h2.pc_tool = lambda tool, pc, **k: {"scripts": [{"name": "arc-vault-token", "title": "Arc Vault hesap token",
                                                     "note": "Tasks/Arc Vault token"},
                                                    {"name": "lone", "title": "Lone fast way"}]}
    st = h2.saved_tasks()["tasks"]
    check("tasks: fast ones first, matched by their note", [(t["title"], (t["fast"] or {}).get("name")) for t in st],
          [("Arc Vault token", "arc-vault-token"), ("Lone fast way", "lone"), ("Weekly report", None)])
    h2.online = lambda d: False
    check("PC off: the tasks without fast ways", [(t["title"], t["fast"]) for t in h2.saved_tasks()["tasks"]],
          [("Weekly report", None), ("Arc Vault token", None)])
    memory.notes = real_notes

    # 2026-11-26: a background job's last steps on the home screen while it runs, then how it ended
    h.board.panels.clear()
    h.agent_update({"task": "j1", "kind": "do", "state": "running", "label": "Modem araştırması", "started": time.time(),
                    "events": [{"label": "Note", "detail": "I search the shops."},
                               {"label": "Searching the web", "detail": "4g modem"},
                               {"label": "Reading a page", "detail": "hepsiburada.com"}]})
    card = h.board.panels.get("aurora:job-j1")
    check("a running job has a card", (card or {}).get("title"), "Modem araştırması")
    lst = next((b for k, b in (card or {}).get("blocks", []) if k == "list"), {})
    check("its steps, the newest running", (len(lst.get("items", [])), lst.get("done"), lst.get("current")), (2, [0], 1))
    check("its own words above them", next((b["value"] for k, b in card["blocks"] if k == "text"), ""), "I search the shops.")
    h.agent_update({"task": "s1", "kind": "script", "state": "running", "started": time.time(), "events": []})
    check("a fast task has its own panel", "aurora:job-s1" in h.board.panels, False)
    h.JOB_STAY_S = 0.3
    h.agent_update({"task": "j1", "state": "done", "summary": "Three modems found."})
    card = h.board.panels.get("aurora:job-j1")
    check("ended: how it ended", (card or {}).get("tone"), "ok")
    time.sleep(0.6)
    check("then it goes", "aurora:job-j1" in h.board.panels, False)

    # 2026-11-26: the screen lists a turn's steps, each marked when it ends, under the assistant's own words
    h.live.note("pc", "  I open a new chat " + chr(10) + " in Gemini.  ")
    h.live.tool("pc", "pc__browser_web", {"op": "open", "url": "https://gemini.google.com/app"})
    h.live.tool("satellite", "weather", {})
    h.live.tool_end("pc", True, "Google Gemini")
    h.live.tool_end("pc", False, "late")             # already ended: kept as it was
    acts = [a for a in h.live.activity if a.get("sat") == "pc"][-2:]
    check("a note is a step-list heading", (acts[0]["tool"], acts[0]["text"]), ("_say", "I open a new chat in Gemini."))
    check("a step ends with its detail", (acts[1]["ok"], acts[1]["detail"]), (True, "Google Gemini"))
    check("another device's step is not ended", "ok" in [a for a in h.live.activity if a.get("sat") == "satellite"][-1],
          False)

    # A request that found the PC off runs again once the PC is up; a newer one replaces it (2026-11-15).
    hk = hub.Hub(lambda: brain)
    hk.KEPT_SETTLE_S, hk.KEPT_POLL_S = 0, 0.05
    told = []
    hk.announce = lambda text, sid=None, show=None, task=False: told.append((text, sid))
    check("no request being answered: nothing kept", hk.keep_for("pc"), False)
    hk._ctx.request = {"text": "sign in to EA", "sid": "phone"}
    first = hk.keep_for("pc")
    hk._ctx.request = {"text": "sign in to EA FC, Chrome is open", "sid": "phone"}
    second = hk.keep_for("pc")
    hk._ctx.request = None
    check("kept, the newer request replaces the older", (first, second, hk.kept["pc"]["text"]),
          (True, True, "sign in to EA FC, Chrome is open"))
    hk.sat("pc").last_seen = time.time()          # the PC comes up
    time.sleep(0.5)
    brain_runs = [c[0] for c in brain.calls if "The PC is on now" in c[0]]
    check("it runs once, the newest, and the answer is announced",
          (len(brain_runs), brain_runs[-1].endswith("Chrome is open"), told[-1][1]), (1, True, "phone"))
    hk._ctx.request = {"text": "x", "sid": "phone", "rerun": True}
    check("a rerun is not kept again", hk.keep_for("pc"), False)
    hk._ctx.request = None

    import tempfile
    path =str(pathlib.Path(tempfile.mkdtemp()) / "hub_history.json")
    h1 = hub.Hub(lambda: brain, history_file=path)
    h1.ask("open Chrome", "pc")
    h2 = hub.Hub(lambda: brain, history_file=path)
    check("conversation survives a restart", [t["user"] for t in h2.recent()], ["open Chrome"])

    failed += language_cases(check)
    print(f"{'all passed' if not failed else f'{failed} failed'}")
    return 1 if failed else 0


FIXTURE = pathlib.Path(__file__).resolve().parent.parent / "packages" / "lang" / "tests" / "fixtures" / "tr_hub.json"


def language_cases(check):
    """The same behaviour in the user's language: the words, replies and patterns come from the language pack
    (packages/lang), the inputs and expected outputs from a fixture. check() counts the failures itself."""
    import json
    import config
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    before = config.VALUES.get("language")
    config.VALUES["language"] = fx["language"]
    try:
        f = fx["hub"]
        brain = FakeBrain()
        h = hub.Hub(lambda: brain)
        h.tts_wav = lambda text, sid=None: None
        for text in f["hallucination"]:
            check(f"{fx['language']}: whisper hallucination dropped: {text}", h.ask(text, "camera"), (None, None))
        h.ask(f["history"][0], "pc")
        h.ask(f["history"][1], "camera")
        check(f"{fx['language']}: history shared", brain.calls[-1], (f["history"][1], "camera", [f["history"][0]]))
        check(f"{fx['language']}: new topic clears the conversation", (h.ask(f["forget"], "pc")[0], h.recent()),
              (f["forget_reply"], []))
        h.ask(f["history"][0], "pc")
        check(f"{fx['language']}: other sentences do not clear it",
              (h.ask(f["not_forget"], "pc")[0], len(h.recent()) > 0), ("ok " + f["not_forget"], True))
        hushed = []
        h.hush = hushed.append
        for text in f["hush"]:
            check(f"{fx['language']}: hush: {text}", h.ask(text, "pc"), (None, None))
        check(f"{fx['language']}: every hush word stops speech", len(hushed), len(f["hush"]))
        for text in f["not_hush"]:
            check(f"{fx['language']}: not a hush: {text}", h.ask(text, "pc")[0], "ok " + text)
        for text in f["yes"]:
            check(f"{fx['language']}: a yes: {text}", hub.is_yes(text), True)
        for text in f["not_yes"]:
            check(f"{fx['language']}: not a yes: {text}", hub.is_yes(text), False)

        class Confirming(FakeBrain):
            def run_confirmed(self, action):
                return "done " + action["type"]
        cb = Confirming()
        hc = hub.Hub(lambda: cb)
        hc.tts_wav = lambda text, sid=None: None
        hc.confirm_later({"type": "x"}, "?")
        check(f"{fx['language']}: a spoken yes runs the waiting action", hc.ask(f["yes"][1], "pc")[0], "done x")
        hc.confirm_later({"type": "x"}, "?")
        check(f"{fx['language']}: a no drops it", (hc.ask(f["not_yes"][0], "pc")[0], hc.pending), ("ok " + f["not_yes"][0], None))

        class Puzzled(FakeBrain):
            def handle(self, text, source="camera", history=()):
                return f["no_catch"], None
        hp = hub.Hub(lambda: Puzzled())
        hp.tts_wav = lambda text, sid=None: None
        check(f"{fx['language']}: room talk after a reply ends quietly", hp.ask("x", "pc", followup=True), (None, None))
        check(f"{fx['language']}: not a follow-up: the reply is said", hp.ask("x", "pc")[0], f["no_catch"])
        check(f"{fx['language']}: no brain", hub.Hub(lambda: None).ask("x", "pc")[0], f["not_running"])
        class Seeing(FakeBrain):
            def handle(self, text, source="camera", history=(), image=None):
                return "ok", None
        ht = hub.Hub(lambda: Seeing())
        ht.tts_wav = lambda text, sid=None: None
        ht.ask(f["image_turn"].split("] ", 1)[1], "pc", image=b"jpeg")
        check(f"{fx['language']}: a picture's turn", ht.recent()[-1]["user"], f["image_turn"])

        import types
        h.presence = types.SimpleNamespace(state={"home": "home", "since": time.time() - 300})
        where = h._where_text()
        check(f"{fx['language']}: home or away for the phone", where.startswith(f["home"][0]) and where.endswith(f["home"][1]),
              True)
        h.phone_held = [{"text": f["held"].split(") ", 1)[1], "at": time.time() - 300}]
        h._save_phone_held = lambda: None
        check(f"{fx['language']}: a held message says how old it is", h.take_phone_held(), [f["held"]])
        told = []
        hk = hub.Hub(lambda: brain)
        hk.announce = lambda text, sid=None, **kw: told.append(text)
        hk.KEPT_POLL_S = 0.05
        hk._ctx.request = {"text": f["kept_signin"].rsplit(": ", 1)[1], "sid": "phone"}
        import arms
        keep, arms.KEEP_S = arms.KEEP_S, 0.2
        try:
            hk.keep_for("pc")
            hk._ctx.request = None
            time.sleep(0.6)
        finally:
            arms.KEEP_S = keep
        check(f"{fx['language']}: a kept request that could not run is told", told[-1:], [f["kept_signin"]])

        check(f"{fx['language']}: the language in the settings list", config.language_labels().get(fx["language"]),
              fx["config"]["label"])
    finally:
        config.VALUES["language"] = before
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
