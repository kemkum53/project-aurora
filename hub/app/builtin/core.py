"""Aurora's core, as MCP servers in the hub process: long-term notes, schedules, where the user is,
and the secret vault.

Each server's context (aurora://context) is in every prompt: who the user is and which notes
exist, where the user is now. So "am I home" is answered at once, without a tool call; the tools
change or look further.
"""

import json
import logging
import os
import time

import hub
import lang
import memory
import vault
from builtin.mcpserve import Server

log = logging.getLogger("core")


def make_memory():
    srv = Server("memory")

    @srv.tool("Long-term memory (Obsidian-style markdown notes with [[links]]). Search or read before answering "
              "about the user's life, people, projects, plans or how something is done. Write at once when the "
              "user tells you something worth keeping (a fact, preference, decision, date, 'don't forget', 'remember'): "
              "append to the right note, or write a new one in People, Projects or HowTo with [[links]] to related "
              f"notes. Facts about the user themselves (who they are, family, work, preferences, habits, routines, "
              f"their accounts and devices) go to the note '{memory.user_name()}' (append; write it, folder empty, "
              f"when it does not exist yet); a longer topic about them (how they write to someone, their health, "
              f"their car) gets its own note in the folder '{memory.user_name()}'. Not for small talk. "
              "search: find notes; read: one note; write: a new note (title, folder, content); append: add lines "
              "to an existing note; rewrite: replace an existing note's whole content (same title and folder as "
              "it has, folder is the part of its path before the title). Use rewrite to restructure a note, above "
              "all a saved task after you analysed or optimized it: work the fixes into its steps, drop what is "
              "obsolete or repeated, and end it with a short '## Changes' list (date: what changed and why). "
              "Keep every fact the steps rely on (each site's full URL, app and window names, paths); if a step "
              "opens a site and the note has no URL, take it from the task's steps and add it. "
              "Do not append analysis sections to such a note.",
              {"op": {"type": "string", "enum": ["search", "read", "write", "append", "rewrite"]},
               "query": {"type": "string"},
               "note": {"type": "string", "description": "read/append: note title or path"},
               "title": {"type": "string", "description": "write: title of the new note"},
               "folder": {"type": "string", "description": f"write/rewrite: {memory.user_name()} (about the user), People, Projects, HowTo, Tasks, "
                                                           "Journal or empty"},
               "content": {"type": "string", "description": "write/append: markdown; facts as '- [category] text "
                                                            "#tag', links as [[Note title]]"}},
              required=["op"])
    def notes(op=None, query=None, note=None, title=None, folder=None, content=None):
        # op may arrive missing or empty (the model sometimes calls with {} to list): fall back to a search
        # instead of a bare TypeError. A note/title with no op means read it.
        op = (op or ("read" if (note or title) and not content else "search")).strip().lower()
        if op not in ("search", "read", "write", "append", "rewrite"):
            return {"error": f"op must be search, read, write, append or rewrite (not '{op}')"}
        try:
            return {"text": memory.tool(op, query, note, title, folder, content)[:3000]}
        except memory.MemoryError_ as e:
            return {"error": str(e)}

    srv.context = lambda: (f"{memory.user_note()}\n"
                           f"Notes in long-term memory: {memory.index_text()}")
    return srv


def make_schedule():
    srv = Server("schedule")

    @srv.tool("Reminders, routines and timed jobs ('remind me in 10 minutes', 'every morning at 9 ...', 'turn off "
              "the light at 8 pm', the morning briefing): run a request later or regularly, or list / remove them. The "
              "request is in the user's words and comes back to you at that time from the source 'schedule'; your "
              "reply is then spoken where the user is. A reminder needs what to remind about: when the user gave "
              "only a time ('remind me at 9'), ask what about before adding it. 'Tell me when ... finishes / "
              "happens' is a watch: every_min 2-5 with watch true, and a request that says how to check and what "
              "to say ('Check the T3 thread 02-sales-engine with the T3 tools; once it is no longer running, tell "
              "the user it finished'). A watch stays quiet until it has something to say, then removes itself; "
              "it stops after for_min minutes (default 720).",
              {"op": {"type": "string", "enum": ["add", "list", "remove"]},
               "title": {"type": "string", "description": "short name"},
               "request": {"type": "string", "description": "add: what to do then, in the user's words "
                                                            "('remind Sam to hang up the laundry', 'tell me the weather')"},
               "in_min": {"type": "number", "description": "once, this many minutes from now"},
               "at": {"type": "string", "description": "once, local 'YYYY-MM-DD HH:MM'"},
               "daily": {"type": "string", "description": "every day at local 'HH:MM'"},
               "days": {"type": "array", "items": {"type": "integer"}, "description": "with daily: weekdays, 0 = Monday"},
               "every_min": {"type": "integer", "description": "repeat every N minutes (at least 5; a watch at least 2)"},
               "watch": {"type": "boolean", "description": "with every_min: check until it happens, tell once, then stop"},
               "for_min": {"type": "number", "description": "with watch: give up after this many minutes (default 720)"},
               "from": {"type": "string", "description": "with every_min: 'HH:MM'"},
               "to": {"type": "string", "description": "with every_min: 'HH:MM'"},
               "morning": {"type": "string", "description": "once a day when the user is first around after 'HH:MM'"},
               "on": {"type": "string", "enum": ["leave", "arrive"], "description": "when the user leaves or comes home"},
               "id": {"type": "string", "description": "remove: id from list"}},
              required=["op"], name="routines")
    def routines(op, **a):
        s = hub.HUB.scheduler if hub.HUB else None
        if s is None:
            return {"error": "scheduler not running"}
        if op == "list":
            return {"schedules": [{"id": i["id"], "title": i["title"], "request": i["do"][:200], "when": i["when"],
                                   "next": time.strftime("%Y-%m-%d %H:%M", time.localtime(i["next"])) if i["next"] else
                                   ("when the user is around" if "morning" in i["when"] else i["when"].get("on"))}
                                  for i in s.list()]}
        if op == "remove":
            return {"ok": s.remove(str(a.get("id") or ""))}
        when = {}
        if a.get("in_min"):
            when = {"at": time.time() + float(a["in_min"]) * 60}
        elif a.get("at"):
            when = {"at": time.mktime(time.strptime(str(a["at"])[:16], "%Y-%m-%d %H:%M"))}
        elif a.get("daily"):
            when = {"daily": str(a["daily"])[:5], **({"days": [int(d) for d in a["days"]]} if a.get("days") else {})}
        elif a.get("every_min"):
            when = {"every_min": int(a["every_min"]), "from": a.get("from") or "00:00", "to": a.get("to") or "23:59"}
            if a.get("watch"):
                when.update(watch=True, until=time.time() + float(a.get("for_min") or 720) * 60)
        elif a.get("morning"):
            when = {"morning": str(a["morning"])[:5]}
        elif a.get("on") in ("leave", "arrive"):
            when = {"on": a["on"]}
        try:
            item = s.add(a.get("title"), a.get("request") or a.get("title") or "", when)
        except (ValueError, TypeError) as e:
            return {"error": f"bad schedule: {e}"}
        nxt = s.next_run(item, time.time())
        return {"ok": True, "id": item["id"], "next": time.strftime("%Y-%m-%d %H:%M", time.localtime(nxt)) if nxt else
                "when the user is around"}

    return srv


def make_location():
    srv = Server("location")

    def presence():
        return hub.HUB.presence if hub.HUB else None

    @srv.tool("Where the user's phone is now. At home: from the Wi-Fi, instant. Away: asks the phone for one GPS fix "
              "(up to 30 s) and returns distance and driving time home. Only when needed (where am I, when will I "
              "get home, a job that should be ready when they arrive); 'am I home' is answered from the prompt.")
    def locate():
        p = presence()
        return p.locate() if p else {"error": "no presence"}

    def context():
        p = presence()
        if p is None:
            return ""
        return ("Where the user is now: " + p.note() + ". A job meant for their arrival is a schedule with "
                "on=arrive. Results that come later go to the phone as a notification when the user is away or "
                "asked from the phone.")
    srv.context = context
    return srv


def make_vault():
    srv = Server("vault")

    @srv.tool("The local vault and private zones. list: secret names (never values); rename: give a masked secret a "
              "clear name (wifi_password), do it at once when the user tells you a secret; delete; zones / zone_add / "
              "zone_remove: people, chats, senders or windows Aurora never reads ('Mom', 'Acme Bank').",
              {"op": {"type": "string", "enum": ["list", "rename", "delete", "zones", "zone_add", "zone_remove"]},
               "name": {"type": "string", "description": "secret label without «secret:», or a zone name"},
               "new_name": {"type": "string"}},
              required=["op"])
    def secret(op, name=None, new_name=None):
        v = vault.vault()
        name = str(name or "").replace("«secret:", "").strip("» ")
        if op == "list":
            return {"secrets": [s["name"] for s in v.names()]}
        if op == "rename":
            new = v.rename(name, str(new_name or ""))
            return {"ok": bool(new), "label": vault.LABEL.format(new) if new else None}
        if op == "delete":
            return {"ok": v.delete(name)}
        if op == "zone_add":
            return {"zones": v.zone_add(name)}
        if op == "zone_remove":
            return {"zones": v.zone_remove(name)}
        return {"zones": v.zones()}

    return srv


def make_devices():
    srv = Server("devices")

    @srv.tool("Turn on a PC that is off, over the network (Wake-on-LAN): 'turn on the PC' when it is off. "
              "device: its id or name from the prompt's device list; default the main PC. It takes a minute to "
              "come up; its tools work after that (using one of them also wakes it).",
              {"device": {"type": "string"}})
    def wake(device=None):
        arms = hub.HUB.arms if hub.HUB else None
        if arms is None:
            return {"error": "no devices"}
        pcs = arms.ids("pc")
        want = (device or "").strip().lower()
        sid = next((s for s in pcs if want in (s.lower(), (arms.info[s].get("name") or "").lower())), None) \
            if want else arms.primary("pc")
        if sid is None:
            return {"error": f"no PC named {device}", "pcs": [arms.info[s].get("name") or s for s in pcs]}
        name = arms.info[sid].get("name") or sid
        if arms.online(sid):
            return {"say": lang.t("{name} is already on.", name=name)}
        if arms.windows_up(sid):
            return {"say": lang.t("{name} is on but waiting at the Windows sign-in screen. Aurora connects once someone "
                                  "signs in.", name=name)}
        if not arms.can_wake(sid):
            return {"say": lang.t("{name} cannot be turned on remotely: remote wake is off in Aurora PC or its MAC "
                                  "address is unknown.", name=name)}
        arms.wake_later(sid)
        return {"say": lang.t("{name} is turning on.", name=name)}
    return srv


STILL = {"text", "stat", "gauge", "progress", "track", "list", "agenda", "table", "tiles", "status", "message",
         "chart"}       # blocks a picture can stand for; the rest live or are pressed (timer, media, video, buttons...)
_DRAWN = {}             # panel key -> (the data's fingerprint, its picture): the same card is not drawn twice


def _worth_drawing(panel):
    """A card of things to look at (a parcel list, a plan), kept or pinned, nothing in it that lives or is pressed,
    with enough in it to be worth a picture."""
    import artgate
    blocks = panel.get("blocks") or []
    if not (panel.get("keep") or panel.get("pin")) or panel.get("pop") or panel.get("widget") or not blocks:
        return False
    kinds = [next(iter(b)) if isinstance(b, dict) and len(b) == 1 else None for b in blocks]
    if not all(k in STILL for k in kinds):
        return False
    if kinds == ["list"] and isinstance(blocks[0]["list"], dict) and (blocks[0]["list"].get("done") is not None):
        return False                    # a list to tick
    return len(artgate.strings(artgate.clean_data(blocks))) >= 3


def _draw_later(board, panel, data, style, key):
    """The drawn card (artgate), in the background: it replaces the plain blocks when it passes the gates and the
    card is still the one it was drawn for; else the plain card stays. True when a picture of the same data was
    drawn before and is shown at once."""
    import hashlib
    import threading
    mark = hashlib.sha1(json.dumps([data, style], ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    seq = (board.panels.get(key) or {}).get("seq")
    done = _DRAWN.get(key)
    if done and done[0] == mark:
        board.show({**panel, "blocks": []}, "aurora", "Aurora", asked=True, art=done[1])
        return True

    def run():
        import artgate
        import brain
        try:
            pic = artgate.draw(data, style, chat=lambda m: (brain._chat(m, tools=[], max_tokens=7000, timeout=150,
                                                                        model=os.environ.get("DESIGN_MODEL") or None)
                                                            .get("content") or ""))
        except artgate.Refused as e:
            log.info("drawn card %s not shown: %s", panel.get("id"), e)
            return
        except Exception as e:  # noqa: BLE001 - the model or the network: the plain card stays
            log.warning("drawn card %s failed: %s", panel.get("id"), e)
            return
        _DRAWN[key] = (mark, pic["src"])
        now = board.panels.get(key)
        if not now or now.get("seq") != seq:
            # closed by the user, or shown anew while it was being drawn: this picture is not for it now
            log.info("drawn card %s not shown: the card changed or was closed meanwhile", key)
            return
        board.show({**panel, "blocks": []}, "aurora", "Aurora", asked=True, art=pic["src"])

    threading.Thread(target=run, name="draw", daemon=True).start()
    return False


def make_screen():
    srv = Server("screen")

    @srv.tool("Show something on the home screen next to your words, or keep it there: a timer, a recipe's steps, a "
              "list, a comparison, a chart, a picture. Use it when the user asks to see something ('put it on the "
              "screen', 'show me') or when a timer, steps, a list or numbers are clearer to see than to hear; say "
              "briefly that it is on the screen and do not read it out. Not for what one sentence says. 'Show the "
              "camera' / 'kamerayı göster' / 'open the camera on the screen' means its live picture here: one panel "
              "{id: 'camera', title, keep: true, where: full, blocks: [{video: '<camera's name>'}]}, not the camera's "
              "look tool (that one is for what it sees: 'who is in the room').\n"
              "A panel: {id, title, icon, tone, keep | pop, blocks}. id: a short name (the same id updates it). keep: "
              "true stays until removed (timers, recipes, lists); pop: seconds (5-120) for a short notice; neither: "
              "beside this reply, gone a minute after the talk. pin: true puts it on the home screen's grid, kept, in "
              "the first free place from the top left ('pin it', 'sabitle', 'keep it in front of me'). where: full = big in the middle ('bigger', 'full "
              "screen'), side = small at the side, reply = beside the words: send the same id again to move or "
              "resize it. If the result lists errors, say what did not work. Up to 6 blocks, each one key: "
              "text \"words\" | {value, size: big|normal|small}; stat [label, value, note]; gauge [label, value, max, unit]; "
              "progress 0..1; track {steps: [...], at}; list [\"a\", \"b\"] | {items, numbered, done: [i], current: i}, "
              "an item with a detail line under it: [\"TP-Link router\", \"shipped · arrives 1 Dec\"]; "
              "agenda [[time, text, note]]; table {head, rows}; tiles [[icon, label, value]]; toggles [[label, on, icon]]; "
              "status [ok|warn|bad|info, text]; message [from, text, time]; media {title, artist, progress}; "
              "chart [numbers] | {kind: bar|line, values, compare, unit}; timer seconds; qr \"text\"; "
              "video \"<camera's name>\" (its live picture); "
              "buttons [\"label\"] (at most 3; pressing one is the user saying it). Icons by name: music, package, "
              "bolt, home, light, thermo, door, camera, calendar, mail, chat, pc, phone, check, alert, info, sun, "
              "cloud, rain, snow, wind, drop, battery, wifi, lock, timer, cart, car, person, star, fan, plug. "
              "No colours or layout: tone is ok, warn, bad or info. Short texts: a list line is the thing (a product, "
              "a name), its detail goes under it, not in the line; numbers go in stat or tiles, a state in status. "
              "Plain strings and numbers only, never objects of your own.\n"
              "op draw: the default for a card of things the user asks to see (their parcels, a trip, a match, an "
              "order, a day's plan, a summary): it is drawn in Aurora's own look, they need not ask for it to be "
              "nice. panel {id, title, keep, pin} with its plain blocks, shown at once, plus data: the card's "
              "content as short strings and numbers (for a parcel: items with name, carrier, state, step of steps, "
              "arrives) and style: what it is, and a look only if the user named one. The picture replaces the "
              "blocks a few seconds later. Only the data's own words can appear in it. Use show instead for what "
              "lives or is pressed (timer, media, video, toggles, buttons, a list to tick), a short notice (pop), "
              "or one value said in a word.\n"
              "op hide: remove panel id. op timer: action pause | resume | add (seconds) | stop for panel id.",
              {"op": {"type": "string", "enum": ["show", "draw", "hide", "timer"]},
               "panel": {"type": "object", "description": "show, draw: the panel"},
               "data": {"type": "object", "description": "draw: the card's content (strings, numbers, lists)"},
               "style": {"type": "string", "description": "draw: what the card is; a look only if the user named one"},
               "id": {"type": "string", "description": "hide / timer: the panel's id"},
               "action": {"type": "string", "enum": ["pause", "resume", "add", "stop"]},
               "seconds": {"type": "integer", "description": "timer add: seconds to add (negative takes away)"}},
              required=["op"])
    def screen(op, panel=None, id=None, action=None, seconds=0, data=None, style=""):
        import panels
        board = panels.BOARD
        if board is None:
            return {"error": "the screen is not running"}
        # the screen's note names panels "aurora:<id>": the model writes that back as the id
        own = lambda x: str(x or "").removeprefix("aurora:")      # noqa: E731
        if op in ("show", "draw"):
            panel = dict(panel or {})
            if "id" in panel:
                panel["id"] = own(panel["id"])
            if op == "draw" and not panel.get("blocks"):
                # the plain card until the picture is in: the data's strings as a list
                import artgate
                words = artgate.strings(artgate.clean_data(data))[:12]
                panel["blocks"] = [{"list": words}] if words else [{"text": panel.get("title") or "…"}]
            if op == "show" and _worth_drawing(panel):
                # a card of things to look at, kept or pinned: drawn by default, whatever the model chose
                op, data = "draw", {"title": panel.get("title") or "", "content": panel.get("blocks")}
            r = board.show(panel, "aurora", "Aurora", asked=True)
            if r.get("ok") and op == "draw":
                if _draw_later(board, panel, data, style, r["key"]):
                    return {**r, "note": "It is on the screen; say so briefly."}
                return {**r, "note": "The plain card is on the screen; its drawn picture follows in a few seconds. Say "
                                     "briefly that it is on the screen."}
            if not r.get("ok"):
                return r
            return {**r, "note": "It is on the screen; say so briefly." if not r.get("errors") else
                    "Shown, but some of it did not work (errors): say what did not."}
        key = board.key("aurora", own(id))
        if op == "hide":
            return {"ok": board.hide(key)}
        if op == "timer":
            return board.timer(key, str(action or ""), int(seconds or 0))
        return {"error": "unknown op"}

    def context():
        import panels
        note = panels.BOARD.note() if panels.BOARD else ""
        return f"On the home screen now: {note}." if note else ""
    srv.context = context
    return srv


def register_all(register):
    for name, make in (("memory", make_memory), ("schedule", make_schedule), ("location", make_location),
                       ("vault", make_vault), ("devices", make_devices), ("screen", make_screen)):
        register(name, make())

