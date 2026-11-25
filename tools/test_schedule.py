"""Scheduler timing: once, daily, every N minutes and the morning trigger (no hub, no LLM)."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub", "app"))
import schedule  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


class FakeHub:
    around = False

    def user_around(self):
        return self.around


def at(h, m, day_offset=0):
    lt = time.localtime(time.time() + day_offset * 86400)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))


hub = FakeHub()
s = schedule.Scheduler(hub, os.path.join(tempfile.mkdtemp(), "s.json"))
check("nothing is scheduled by the system", s.items, [])
t = schedule.TEMPLATES[0]
m = s.add(t["title"], t["do"], t["when"])
check("a ready one is added only when picked", [i["title"] for i in s.items], ["Morning briefing"])
s.update(m["id"], {"when": {"morning": "06:00"}, "title": "Good morning", "enabled": True})
check("every field can be changed", (m["title"], m["when"]), ("Good morning", {"morning": "06:00"}))
try:
    s.update(m["id"], {"do": "  "})
    check("an empty request is refused", False, True)
except ValueError:
    check("an empty request is refused", True, True)
check("morning: not before 06:00", s.due(m, at(5, 50)), False)
hub.around = False
check("morning: not while nobody is around", s.due(m, at(7, 10)), False)
hub.around = True
check("morning: first time the user is around", s.due(m, at(7, 10)), True)
m["last_run"] = at(7, 10)
check("morning: once a day", s.due(m, at(9, 0)), False)
check("morning: next day again", s.due(m, at(7, 0, 1)), True)
check("morning: not after noon", s.due({**m, "last_run": 0}, at(12, 30)), False)

once = s.add("reminder", "laundry", {"at": time.time() + 600})
check("once: not yet", s.due(once, time.time()), False)
check("once: due after 10 min", s.due(once, time.time() + 601), True)
once["last_run"] = time.time()
check("once: done", s.next_run(once, time.time() + 700), None)

daily = s.add("light", "turn off the light", {"daily": "20:00", "days": [0, 1, 2, 3, 4]})
nxt = s.next_run(daily, at(19, 0))
check("daily: next run on a weekday at 20:00",
      (time.localtime(nxt).tm_hour, time.localtime(nxt).tm_min, time.localtime(nxt).tm_wday in (0, 1, 2, 3, 4)),
      (20, 0, True))
every = s.add("water", "drink water", {"every_min": 60, "from": "09:00", "to": "22:00"})
every["last_run"] = at(21, 30)
check("every: not after 22:00, next morning 09:00", time.localtime(s.next_run(every, at(21, 31))).tm_hour, 9)
try:
    s.add("x", "y", {"every_min": 1})
    check("every_min < 5 refused", False, True)
except ValueError:
    check("every_min < 5 refused", True, True)
t = schedule.TEMPLATES[1]
lv = s.add(t["title"], t["do"], t["when"])
s2 = schedule.Scheduler(hub, s.path)
check("saved and loaded", len(s2.items), 5)

ran = []
s2.run = lambda item: ran.append(item["id"])
leave = next(i for i in s2.items if i["id"] == lv["id"])
check("leave: never due by time", s2.due(leave, time.time()), False)
s2.event("leave")
time.sleep(0.2)
check("leave event runs the leave check", ran, [lv["id"]])
s2.event("arrive")
time.sleep(0.2)
check("arrive event: nothing set up for it", ran, [lv["id"]])
try:
    s2.add("x", "y", {"on": "lunch"})
    check("unknown event refused", False, True)
except ValueError:
    check("unknown event refused", True, True)

# The ready schedules in the user's language (their titles and requests become the user's own schedule).
import json  # noqa: E402
import config  # noqa: E402
import lang  # noqa: E402
fx = json.loads(open(os.path.join(os.path.dirname(__file__), "..", "packages", "lang", "tests", "fixtures", "tr_hub.json"),
                     encoding="utf-8").read())
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
config.VALUES["language"] = fx["language"]
check(f"{fx['language']}: template titles", [t["title"] for t in schedule.templates()], fx["schedule"]["titles"])
check(f"{fx['language']}: the leave check asks for the quiet answer the hub knows",
      f"'{fx['schedule']['leave_quiet']}'" in schedule.templates()[1]["do"] and lang.t("Nothing.") == fx["schedule"]["leave_quiet"],
      True)
check(f"{fx['language']}: the fixed list stays English", schedule.TEMPLATES[0]["title"], "Morning briefing")
config.VALUES["language"] = "en"
check("en: template titles", [t["title"] for t in schedule.templates()], ["Morning briefing", "Leaving home check"])
print("all passed" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
