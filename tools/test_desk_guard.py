"""desk.py: keys and typing go only to the task's window (2026-11-19: an address meant for Zen went into the user's
Dev Chat draft and was sent), and taskscripts.py's hover / duration check. No real input is sent: the Windows calls are
replaced. Run with Aurora PC's python: python tools/test_desk_guard.py"""

import json
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pc"))

import lang  # noqa: E402
import taskscripts  # noqa: E402
import desk  # noqa: E402

lang._file = lambda: None           # the language is this test's, never the one this PC's Aurora keeps
lang.set_code("en", save=False)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # Turkish cases on a cp1252 console

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


# a fake desktop: Zen (pid 10), its dialog (pid 10), Dev Chat (pid 20) ------------------------------------------
fg = {"h": 1}
PIDS = {1: 10, 2: 10, 3: 20}
sent = []
brought = []
desk.user32 = types.SimpleNamespace(
    GetForegroundWindow=lambda: fg["h"], IsWindow=lambda h: h in PIDS, SendInput=lambda *a: sent.append(a))
desk._pid = lambda h: PIDS.get(h, 0)
desk._bring = lambda h: brought.append(h)            # the user's window keeps the front: bringing ours back fails
desk.front = lambda: {"hwnd": fg["h"], "title": {1: "Zen", 2: "Zen dialog", 3: "Dev Chat"}[fg["h"]], "app": "x"}
desk.send_keys = lambda ev: sent.append(len(ev))
desk.TARGET_FILE = None             # this process only: the real file is the PC's

desk._aim(1, "zen")
desk.type_text("https://example.com")
check("typed into the task's window", len(sent), 1)

fg["h"] = 2
desk.key("enter")
check("its dialog (same app) is fine", len(sent), 2)

fg["h"] = 3
try:
    desk.type_text("https://prices.example/#board", enter=True)
    check("another app in front: refused", "typed", "refused")
except desk.DeskError as e:
    check("another app in front: refused", "nothing typed" in str(e), True)
check("nothing reached Dev Chat", len(sent), 2)
check("ours was asked back first", brought[-1], 1)

try:
    desk.key("ctrl+l")
    check("keys refused too", "pressed", "refused")
except desk.DeskError:
    check("keys refused too", True, True)

desk._TARGET["at"] -= desk.TARGET_S + 1
desk.key("esc")
check("long after the last aim: the front window, as before", len(sent), 3)

# taskscripts: hover and check a saved duration ------------------------------------------------------------------------
script = {"name": "tt", "params": {"accounts": {"type": "list"}}, "steps": [
    {"do": "each", "list": "accounts", "as": "acc", "steps": [
        {"do": "hover", "text": "{acc}", "window": "Zen", "save": "card"},
        {"do": "check", "var": "card", "after": "Token", "max_minutes": 60, "on_fail": "skip"},
        {"do": "say", "text": "{acc} is renewed"}]}]}
taskscripts.validate(script)
check("hover save + check var validate", True, True)
try:
    taskscripts.validate({"name": "tt", "steps": [{"do": "check", "var": "nope", "max_minutes": 5}]})
    check("unknown var refused", "ok", "refused")
except taskscripts.ScriptError:
    check("unknown var refused", True, True)

cards = {"A": "Credits 1.200 Inventory 100/280 Level 30 Token 23 h 0 min",
         "B": "Credits 900 Inventory 20/280 Level 4 Token 40 min",
         "C": "Credits 5 Inventory 1/280 Level 1 Token expired"}
desk.hover = lambda texts, window=None: {"hovered": [{"name": texts[0], "text": cards[texts[0]]}]}
r = taskscripts.Runner(taskscripts.validate(script), {"accounts": ["A", "B", "C"]}, lambda e: None, None, None)
out = r.run()
check("long token skipped, short and expired go on", [s["item"] for s in out["skipped"]], ["A"])
check("the last one reached the end", out["say"], "C is renewed")

for t, m in [("23 h 0 min", 1380), ("45 min", 45), ("2 days 3 h", 3060), ("1h 20m", 80), ("expired", 0),
             ("Level 30", None)]:
    check(f"minutes {t!r}", taskscripts.minutes(t), m)

# the same in Turkish (language pack tr, cases in packages/lang/tests/fixtures/tr_pc.json)
FIXTURE = json.loads((ROOT / "packages" / "lang" / "tests" / "fixtures" / "tr_pc.json").read_text(encoding="utf-8"))
lang.set_code("tr", save=False)
for t, m in FIXTURE["durations"]:
    check(f"tr minutes {t!r}", taskscripts.minutes(t), m)
cards = FIXTURE["duration_cards"]
r = taskscripts.Runner(taskscripts.validate(script), {"accounts": list(cards)}, lambda e: None, None, None)
out = r.run()
check("tr: long token skipped, short and expired go on", [s["item"] for s in out["skipped"]],
      FIXTURE["duration_cards_skipped"])
lang.set_code("en", save=False)

print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
