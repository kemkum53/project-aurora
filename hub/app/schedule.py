"""Scheduled and recurring requests: reminders and routines (a morning briefing, a check when leaving home).

Every schedule is the user's own: nothing is put here by the system (2026-11-18). The HUD offers ready ones
(TEMPLATES) to start from, and every field of every schedule can be changed there.

A schedule is a request in the user's words ("sum up the weather and the open jobs") plus a trigger.
When it is due, the request goes through the same assistant as a spoken one and the reply is
announced where the user is, so a schedule can do anything Aurora can (look at the camera, start a
PC agent, check the weather) without a special case per routine.

Triggers:
    {"at": epoch}                              once ("remind me in 10 minutes")
    {"daily": "08:30", "days": [0..6]}         every day or on some weekdays (0 = Monday)
    {"every_min": 60, "from": "09:00", "to": "23:00"}
    {"morning": "06:00"}                       once a day, the first time the user is around after
                                               that time (at the desk or talking), not at a fixed
                                               hour while they may be asleep
    {"on": "leave"} / {"on": "arrive"}         when the phone leaves or reaches home (presence.py)
    {"every_min": 3, "watch": true, "until": epoch}
                                               a watch ("tell me when the T3 thread finishes"): checks quietly
                                               (the reply 'Nothing.' is not said), the first time it has
                                               something to say it says it and removes itself; gone after until
                                               (2026-12-02: the assistant promised such a notice and set nothing up)
Scheduled runs never wake the PC over Wake-on-LAN.
"""

import json
import logging
import threading
import time
import uuid

log = logging.getLogger("schedule")

TICK_S = 20
FIELDS = ("title", "do", "when", "enabled")
MORNING_BRIEFING = (
    "Morning briefing: today's weather; the results of jobs that finished overnight and the jobs still open; any "
    "plan, appointment or reminder for today in the memory. Important mail since yesterday (with the mail skill; do "
    "not open a browser on the PC). Short and warm, five sentences at most.")
LEAVE_CHECK = (
    "The user just left home. If a light or device is still on at home, a PC is still on, or a job is still "
    "running, say so in one short sentence (it goes to the phone as a notification). If there is nothing to say, "
    "write only 'Nothing.'.")
# Ready schedules the HUD offers ("ADD FROM EXAMPLE"); added only when the user picks one. The title and the
# request become the user's own schedule, so they are messages in the user's language (templates()).
TEMPLATES = [
    {"title": "Morning briefing", "do": MORNING_BRIEFING, "when": {"morning": "06:00"}},
    {"title": "Leaving home check", "do": LEAVE_CHECK, "when": {"on": "leave"}},
]


def templates():
    """TEMPLATES in the user's language."""
    import lang
    return [{**t, "title": lang.t(t["title"]), "do": lang.t(t["do"])} for t in TEMPLATES]


def _hm(s):
    h, m = (int(x) for x in str(s).split(":")[:2])
    return h * 60 + m


def _minute(t):
    lt = time.localtime(t)
    return lt.tm_hour * 60 + lt.tm_min


class Scheduler:
    def __init__(self, hub, path):
        self.hub, self.path = hub, path
        self.lock = threading.Lock()
        self.items = []
        try:
            with open(path, encoding="utf-8") as f:
                self.items = json.load(f)
        except (OSError, ValueError):
            pass

    # storage ----------------------------------------------------------------------------

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.items, f, ensure_ascii=False, indent=1)
        except OSError as e:
            log.warning("could not save schedules: %s", e)

    def add(self, title, do, when):
        if not str(do or "").strip():
            raise ValueError("the request is empty")
        item = {"id": uuid.uuid4().hex[:8], "title": str(title or do)[:80], "do": str(do)[:1000], "when": when,
                "enabled": True, "created": time.time(), "last_run": 0}
        self._validate(when)
        with self.lock:
            self.items.append(item)
            self._save()
        log.info("schedule added: %s %s", item["title"], when)
        return item

    def update(self, sid, fields):
        """Change a schedule's title, request, trigger or switch (the HUD's EDIT)."""
        fields = {k: v for k, v in (fields or {}).items() if k in FIELDS}
        if "when" in fields:
            self._validate(fields["when"])
        if "title" in fields:
            fields["title"] = str(fields["title"] or "")[:80]
        if "do" in fields:
            fields["do"] = str(fields["do"] or "")[:1000]
            if not fields["do"].strip():
                raise ValueError("the request is empty")
        if "enabled" in fields:
            fields["enabled"] = bool(fields["enabled"])
        with self.lock:
            item = next((i for i in self.items if i["id"] == sid), None)
            if item is None:
                return None
            if "when" in fields and fields["when"] != item["when"]:
                item["last_run"] = 0          # a new time counts from now on
            item.update(fields)
            self._save()
        log.info("schedule %s changed: %s", sid, sorted(fields))
        return item

    def remove(self, sid):
        with self.lock:
            n = len(self.items)
            self.items = [i for i in self.items if i["id"] != sid]
            self._save()
            return len(self.items) < n

    def list(self):
        now = time.time()
        with self.lock:
            return [{**i, "next": self.next_run(i, now)} for i in self.items]

    @staticmethod
    def _validate(when):
        if not isinstance(when, dict) or not when:
            raise ValueError("when is required")
        if "at" in when:
            float(when["at"])
        elif "daily" in when:
            _hm(when["daily"])
        elif "every_min" in when:
            if int(when["every_min"]) < (2 if when.get("watch") else 5):
                raise ValueError("every_min must be at least 5 (a watch: 2)")
        elif "morning" in when:
            _hm(when["morning"])
        elif "on" in when:
            if when["on"] not in ("leave", "arrive"):
                raise ValueError("on must be leave or arrive")
        else:
            raise ValueError("unknown trigger")

    # timing -----------------------------------------------------------------------------

    @staticmethod
    def next_run(item, now):
        """Epoch of the next run (None: no more runs or "when the user is around")."""
        w = item["when"]
        if not item.get("enabled", True):
            return None
        if "at" in w:
            return None if item.get("last_run") else float(w["at"])
        if "morning" in w or "on" in w:
            return None
        if "daily" in w:
            target = _hm(w["daily"])
            days = w.get("days")
            for d in range(8):
                t = now + d * 86400
                lt = time.localtime(t)
                if days and lt.tm_wday not in days:
                    continue
                at = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, target // 60, target % 60, 0, 0, 0, -1))
                if at > now - 60 and at > item.get("last_run", 0) + 120:
                    return at
            return None
        if "every_min" in w:
            if w.get("until") and now > float(w["until"]):
                return None
            last = item.get("last_run") or 0
            at = max(now, last + int(w["every_min"]) * 60)
            lo, hi = _hm(w.get("from", "00:00")), _hm(w.get("to", "23:59"))
            if not lo <= _minute(at) <= hi:
                lt = time.localtime(at + (86400 if _minute(at) > hi else 0))
                at = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, lo // 60, lo % 60, 0, 0, 0, -1))
            return at
        return None

    def due(self, item, now):
        w = item["when"]
        if not item.get("enabled", True) or "on" in w:
            return False
        if "morning" in w:
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            done = time.strftime("%Y-%m-%d", time.localtime(item.get("last_run") or 0))
            return done != today and _minute(now) >= _hm(w["morning"]) and _minute(now) < 12 * 60 \
                and self.hub.user_around()
        at = self.next_run(item, now)
        return at is not None and at <= now

    # running ----------------------------------------------------------------------------

    def loop(self):
        while True:
            time.sleep(TICK_S)
            now = time.time()
            with self.lock:
                due = [i for i in self.items if self.due(i, now)]
                for i in due:
                    i["last_run"] = now
                gone = [i for i in self.items if i["when"].get("until") and now > float(i["when"]["until"])]
                for i in gone:
                    log.info("watch %s ended without news: %s", i["id"], i["title"])
                if due or gone:
                    self.items = [i for i in self.items
                                  if not ("at" in i["when"] and i.get("last_run")) and i not in gone]
                    self._save()
            for item in due:
                threading.Thread(target=self.run, args=(item,), name=f"schedule-{item['id']}", daemon=True).start()

    def event(self, name):
        """leave / arrive from presence.py: run the schedules waiting for it."""
        with self.lock:
            items = [i for i in self.items if i.get("enabled", True) and i["when"].get("on") == name]
            for i in items:
                i["last_run"] = time.time()
            if items:
                self._save()
        log.info("event %s: %d schedule(s)", name, len(items))
        for item in items:
            threading.Thread(target=self.run, args=(item,), name=f"schedule-{item['id']}", daemon=True).start()

    def run(self, item):
        log.info("schedule %s due: %s", item["id"], item["title"])
        try:
            watch = bool(item["when"].get("watch"))
            reply = self.hub.scheduled(item["title"], item["do"], watch=watch)
        except Exception as e:
            log.warning("schedule %s failed: %s", item["id"], e)
            return
        log.info("schedule %s: %s", item["id"], (reply or "")[:200])
        if watch and self.hub.worth_saying(reply):
            self.remove(item["id"])
            log.info("watch %s told the user and ended", item["id"])
