"""Panels on the home screen (docs/SCREEN.md): what Aurora, a plugin or a device shows next to the words.

A panel says what to show, never how: an id, a title, up to six blocks of 19 kinds, and how long it stays. Aurora's
pages draw every panel the same way. The rules live here, once: check() turns a sender's panel (short forms allowed)
into the long form the pages draw, and lists what broke a rule; the rest of the panel is still shown.

Lifetime: "keep" stays until it is removed, "pop" (5-120 s) comes as a popup and goes by itself, neither is the
reply's panel (it goes 60 s after the talk). A timer counts here, not in the page, and says when it is done.
"""

import base64
import logging
import re
import threading
import time
import urllib.parse
import zlib

log = logging.getLogger("panels")

LIMITS = {"title": 40, "text": 280, "item": 120, "items": 30, "values": 60, "buttons": 3, "label": 24, "blocks": 6,
          "rows": 8, "cols": 4, "tiles": 8, "toggles": 6, "steps": 6, "image": 2_800_000, "side": 3}
CLOSED_S = 600            # a panel the user closed stays closed this long to its sender's updates
IMAGE_INLINE = 24_000     # a picture larger than this (its data address) is fetched on its own, not in the snapshot
BIG = ("image", "video", "chart", "timer", "media", "qr", "table")
TONES = ("ok", "warn", "bad", "info")
ICONS = ("music", "package", "bolt", "home", "light", "thermo", "door", "camera", "calendar", "mail", "chat", "pc",
         "phone", "check", "alert", "info", "sun", "cloud", "rain", "snow", "wind", "drop", "battery", "wifi", "lock",
         "timer", "cart", "car", "person", "star", "fan", "plug", "globe",
         "chip", "memory", "disk")
WHERE = ("reply", "side", "full")
REPLY_S = 60            # the reply's panel, after the talk
ID = re.compile(r"^[\w.-]{1,40}$")
FIELDS = {"id", "title", "icon", "tone", "keep", "pop", "where", "size", "blocks", "widget", "sizes", "parts", "pin"}
WIDGET_SIZES = ("xs", "s", "w", "m", "l", "xl")   # home.py: 2x1, 2x2, 4x1, 4x2, 4x4, 6x4 cells
PARTS = 12               # a widget's parts the user may hide
ALIASES = {"camera": "video"}       # what a model writes for the camera's live picture


class Bad(ValueError):
    pass


# The words of an object a model put where text goes ({"title": ..., "text": ...} in a list showed as JSON on the
# screen, 2026-11-28): its fields in this order, then the rest; never its braces.
WORD_KEYS = ("title", "name", "label", "text", "value", "status", "state", "note", "detail", "details", "when", "date",
             "time", "info", "description")
SKIP_KEYS = {"id", "icon", "tone", "url", "href", "image", "src"}


def _flat(v):
    if isinstance(v, dict):
        keys = [k for k in WORD_KEYS if k in v] + [k for k in v if k not in WORD_KEYS and k not in SKIP_KEYS]
        return " · ".join(w for w in (_flat(v[k]) for k in keys) if w)
    if isinstance(v, (list, tuple)):
        return ", ".join(w for w in (_flat(x) for x in v) if w)
    return "" if v is None else str(v)


def _s(v, n):
    v = _flat(v)
    return v if len(v) <= n else v[:n - 1] + "…"


def _head_note(x):
    """A list item as (its line, its note): "a", ["a", "note"], {title, text|note|status...}."""
    if isinstance(x, dict):
        head = next((k for k in ("title", "name", "label", "text") if x.get(k)), None)
        if head is None:
            return _flat(x), ""
        return _flat(x[head]), _flat({k: v for k, v in x.items() if k != head})
    if isinstance(x, (list, tuple)):
        return (_flat(x[0]) if x else ""), _flat(list(x[1:]))
    return _flat(x), ""


def _num(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise Bad(f"{what}: a number")
    return float(v)


def _icon(v):
    return v if v in ICONS else ("info" if v else None)


def _tone(v):
    return v if v in TONES else None


def _list(v, what):
    if not isinstance(v, list):
        raise Bad(f"{what}: a list")
    return v


# One function per block: the sender's value (short or long form) -> the long form. Bad -> the sender is told.
def _text(v):
    if isinstance(v, str):
        return {"value": _s(v, LIMITS["text"]), "size": "normal"}
    return {"value": _s(v.get("value"), LIMITS["text"]), "size": v.get("size") if v.get("size") in ("big", "small") else "normal"}


def _stat(v):
    if isinstance(v, list):
        v = {"label": v[0] if v else "", "value": v[1] if len(v) > 1 else "", "note": v[2] if len(v) > 2 else None}
    return {"label": _s(v.get("label"), 40), "value": _s(v.get("value"), 24), "note": _s(v.get("note"), 40) or None,
            "icon": _icon(v.get("icon")), "tone": _tone(v.get("tone"))}


def _list_block(v):
    if isinstance(v, list):
        v = {"items": v}
    items = _list(v.get("items"), "list")
    if len(items) > LIMITS["items"]:
        raise Bad(f"list: at most {LIMITS['items']} items")
    def marks(key):
        return [i for i in (v.get(key) or []) if isinstance(i, int) and not isinstance(i, bool)]
    cur = v.get("current")
    notes = v.get("notes") if isinstance(v.get("notes"), list) else []
    # an item may carry its own note: ["TP-Link router", "shipped, 1 Dec"] or {title, text}
    pairs = [_head_note(x) for x in items]
    notes = [_flat(notes[i]) if i < len(notes) and notes[i] else pairs[i][1] for i in range(len(items))]
    # done (✓), failed (✗) and skipped (–): a script's run, item by item (taskscripts.py); notes beside each item
    return {"items": [_s(h, LIMITS["item"]) for h, _ in pairs], "numbered": bool(v.get("numbered")), "done": marks("done"),
            "failed": marks("failed"), "skipped": marks("skipped"),
            "notes": [_s(x, 90) if x else "" for x in notes],
            "current": cur if isinstance(cur, int) and not isinstance(cur, bool) else None}


def _progress(v):
    if not isinstance(v, dict):
        v = {"value": v}
    x = _num(v.get("value"), "progress")
    if not 0 <= x <= 1:
        raise Bad("progress: between 0 and 1")
    return {"value": x, "label": _s(v.get("label"), 40) or None, "tone": _tone(v.get("tone"))}


def _chart(v):
    if isinstance(v, list):
        v = {"values": v}
    vals = _list(v.get("values"), "chart")
    if not 0 < len(vals) <= LIMITS["values"]:
        raise Bad(f"chart: 1 to {LIMITS['values']} numbers")
    comp = v.get("compare") or []
    return {"kind": "line" if v.get("kind") == "line" else "bar", "values": [_num(x, "chart") for x in vals],
            "compare": [_num(x, "chart") for x in _list(comp, "compare")[:LIMITS["values"]]],
            "labels": [_s(x, 12) for x in (v.get("labels") or [])[:LIMITS["values"]]], "unit": _s(v.get("unit"), 12)}


def _image(v):
    if isinstance(v, str):
        v = {"src": v}
    src = str(v.get("src") or "")
    if not re.match(r"^data:image/(jpeg|png|webp);base64,", src):
        raise Bad("image: a data:image/jpeg, png or webp address")
    if len(src) > LIMITS["image"]:
        raise Bad("image: at most 2 MB")
    return {"src": src, "alt": _s(v.get("alt"), 80)}


def _video(v):
    if isinstance(v, str):
        v = {"camera": v}
    return {"camera": _s(v.get("camera"), 40)}


def _timer(v):
    if not isinstance(v, dict):
        v = {"seconds": v}
    secs = _num(v.get("seconds"), "timer")
    if not 1 <= secs <= 24 * 3600:
        raise Bad("timer: 1 s to 24 h")
    return {"seconds": int(secs), "label": _s(v.get("label"), 40) or None}


def _buttons(v):
    items = []
    for b in _list(v, "buttons"):
        b = {"id": b, "label": b} if isinstance(b, str) else b
        items.append({"id": _s(b.get("id") or b.get("label"), 40), "label": _s(b.get("label"), LIMITS["label"])})
    if len(items) > LIMITS["buttons"]:
        raise Bad(f"buttons: at most {LIMITS['buttons']}")
    return {"items": items}


def _gauge(v):
    if isinstance(v, list):
        v = {"label": v[0] if v else "", "value": v[1] if len(v) > 1 else None, "max": v[2] if len(v) > 2 else 100,
             "unit": v[3] if len(v) > 3 else ""}
    mx = _num(v.get("max", 100), "gauge max")
    if mx <= 0:
        raise Bad("gauge: max above 0")
    return {"label": _s(v.get("label"), 30), "value": _num(v.get("value"), "gauge value"), "max": mx,
            "unit": _s(v.get("unit"), 8), "tone": _tone(v.get("tone"))}


def _table(v):
    if isinstance(v, list):
        v = {"rows": v}
    rows = _list(v.get("rows"), "table")
    head = v.get("head")
    if len(rows) > LIMITS["rows"]:
        raise Bad(f"table: at most {LIMITS['rows']} rows")
    if any(len(_list(r, "table row")) > LIMITS["cols"] for r in rows + ([head] if head else [])):
        raise Bad(f"table: at most {LIMITS['cols']} columns")
    return {"head": [_s(c, 30) for c in head] if head else None, "rows": [[_s(c, 40) for c in r] for r in rows]}


def _media(v):
    if isinstance(v, str):
        v = {"title": v}
    p = v.get("progress")
    return {"title": _s(v.get("title"), 60), "artist": _s(v.get("artist"), 60), "playing": v.get("playing") is not False,
            "progress": max(0.0, min(1.0, float(p))) if isinstance(p, (int, float)) else None}


def _tiles(v):
    items = v if isinstance(v, list) else (v or {}).get("items")
    out = []
    for x in _list(items, "tiles"):
        x = {"icon": x[0], "label": x[1] if len(x) > 1 else "", "value": x[2] if len(x) > 2 else ""} if isinstance(x, list) else x
        out.append({"icon": _icon(x.get("icon")) or "info", "label": _s(x.get("label"), 16), "value": _s(x.get("value"), 12),
                    "tone": _tone(x.get("tone"))})
    if len(out) > LIMITS["tiles"]:
        raise Bad(f"tiles: at most {LIMITS['tiles']}")
    return {"items": out}


def _toggles(v):
    items = v if isinstance(v, list) else (v or {}).get("items")
    out = []
    for x in _list(items, "toggles"):
        x = {"label": x[0], "on": x[1] if len(x) > 1 else False, "icon": x[2] if len(x) > 2 else None} if isinstance(x, list) else x
        out.append({"id": _s(x.get("id") or x.get("label"), 40), "label": _s(x.get("label"), 30), "on": bool(x.get("on")),
                    "icon": _icon(x.get("icon"))})
    if len(out) > LIMITS["toggles"]:
        raise Bad(f"toggles: at most {LIMITS['toggles']}")
    return {"items": out}


def _message(v):
    if isinstance(v, list):
        v = {"from": v[0] if v else "", "text": v[1] if len(v) > 1 else "", "time": v[2] if len(v) > 2 else ""}
    return {"from": _s(v.get("from"), 40), "text": _s(v.get("text"), LIMITS["text"]), "time": _s(v.get("time"), 16)}


def _agenda(v):
    items = v if isinstance(v, list) else (v or {}).get("items")
    out = []
    for x in _list(items, "agenda")[:LIMITS["items"]]:
        x = {"time": x[0], "text": x[1] if len(x) > 1 else "", "note": x[2] if len(x) > 2 else None} if isinstance(x, list) else x
        out.append({"time": _s(x.get("time"), 12), "text": _s(x.get("text"), 60), "note": _s(x.get("note"), 60) or None})
    return {"items": out}


def _track(v):
    if isinstance(v, list):
        v = {"steps": v, "at": 0}
    steps = _list(v.get("steps"), "track")
    if not 2 <= len(steps) <= LIMITS["steps"]:
        raise Bad(f"track: 2 to {LIMITS['steps']} steps")
    at = v.get("at")
    return {"steps": [_s(x, 16) for x in steps], "at": at if isinstance(at, int) else 0}


def _status(v):
    if isinstance(v, str):
        v = {"text": v}
    elif isinstance(v, list):
        v = {"tone": v[0] if v else None, "text": v[1] if len(v) > 1 else ""}
    return {"text": _s(v.get("text"), 120), "tone": _tone(v.get("tone")) or "info", "icon": _icon(v.get("icon"))}


def _qr(v):
    if isinstance(v, str):
        v = {"value": v}
    val = str(v.get("value") or "")
    if not 0 < len(val) <= 300:
        raise Bad("qr: 1 to 300 characters")
    return {"value": val, "label": _s(v.get("label"), 60) or None}


BLOCKS = {"text": _text, "stat": _stat, "list": _list_block, "progress": _progress, "chart": _chart, "image": _image,
          "video": _video, "timer": _timer, "buttons": _buttons, "gauge": _gauge, "table": _table, "media": _media,
          "tiles": _tiles, "toggles": _toggles, "message": _message, "agenda": _agenda, "track": _track,
          "status": _status, "qr": _qr}


def check(p):
    """(panel in the long form, errors). The panel is None when nothing of it can be shown."""
    errors = []
    if not isinstance(p, dict):
        return None, ["a panel is an object"]
    pid = str(p.get("id") or "")
    if not ID.match(pid):
        return None, ["id: 1-40 letters, digits, '.', '_' or '-'"]
    raw = p.get("blocks")
    if not isinstance(raw, list) or not raw:
        return None, ["blocks: at least one block"]
    if len(raw) > LIMITS["blocks"]:
        errors.append(f"blocks: at most {LIMITS['blocks']}")
    # A field that does nothing must not look like it worked ("bigger" sent size: large and nothing changed,
    # 2026-11-26): unknown fields are told back.
    errors += [f"{k}: not a panel field (fields: {', '.join(sorted(FIELDS))})" for k in p if k not in FIELDS]
    blocks, seen, big = [], set(), 0
    for i, b in enumerate(raw[:LIMITS["blocks"]]):
        if isinstance(b, dict) and len(b) > 1 and any(k in BLOCKS or k in ALIASES for k in b):
            extra = [k for k in b if k not in BLOCKS and k not in ALIASES]
            errors.append(f"blocks[{i}]: one key per block; {', '.join(extra)} ignored (a panel's size is its where)")
            b = {k: v for k, v in b.items() if k in BLOCKS or k in ALIASES}
            b = dict([next(iter(b.items()))])
        kind = next(iter(b), None) if isinstance(b, dict) and len(b) == 1 else None
        if kind in ALIASES:
            b, kind = {ALIASES[kind]: b[kind]}, ALIASES[kind]
        if kind not in BLOCKS:
            errors.append(f"blocks[{i}]: unknown block {kind!r} (one of {', '.join(BLOCKS)})")
            continue
        if kind in BIG:
            if kind in seen:
                errors.append(f"blocks[{i}]: one {kind} per panel")
                continue
            if big >= 2:
                errors.append(f"blocks[{i}]: at most two big blocks per panel ({', '.join(BIG)})")
                continue
            big += 1
        try:
            blocks.append([kind, BLOCKS[kind](b[kind])])
            seen.add(kind)
        except (Bad, ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
            errors.append(f"blocks[{i}]: {e if isinstance(e, Bad) else kind + ' could not be read'}")
    if not blocks:
        return None, errors or ["no block could be shown"]
    pop = p.get("pop")
    out = {"id": pid, "title": _s(p.get("title"), LIMITS["title"]) or None, "icon": _icon(p.get("icon")),
           "tone": _tone(p.get("tone")), "blocks": blocks,
           "keep": bool(p.get("keep")),
           "pop": int(max(5, min(120, pop))) if isinstance(pop, (int, float)) and not isinstance(pop, bool) and pop else None,
           "where": p.get("where") if p.get("where") in WHERE else
           "full" if p.get("size") in ("big", "large", "full") else "side" if p.get("size") == "small" else None}
    if p.get("where") and p.get("where") not in WHERE:
        # "top-left" did nothing and nothing said so (2026-11-28)
        errors.append(f"where: one of {', '.join(WHERE)}; a place on the home screen: pin: true (the first free place)")
    if out["keep"] and out["pop"]:
        out["pop"] = None
        errors.append("keep and pop: keep wins")
    if out["where"] is None and any(k == "video" for k, _ in blocks) and not out["pop"]:
        out["where"] = "full"           # a live picture wants the room: big, on the stage
    # A widget: a kept panel the user places on the home screen's grid; "sizes" lists, per widget size, the
    # blocks it shows there (by their place in "blocks"); a size not listed is not offered.
    out["widget"] = bool(p.get("widget"))
    out["sizes"] = out["parts"] = None
    if out["widget"]:
        out["keep"], out["pop"] = True, None
        sizes = p.get("sizes") if isinstance(p.get("sizes"), dict) else {}
        n = len(out["blocks"])
        clean = {}
        for k, v in sizes.items():
            if k not in WIDGET_SIZES or not isinstance(v, list):
                errors.append(f"sizes.{k}: one of {', '.join(WIDGET_SIZES)}, a list of block places")
                continue
            idx = [i for i in v if isinstance(i, int) and 0 <= i < n]
            if idx:
                clean[k] = idx
        out["sizes"] = clean or {"m": list(range(n)), "l": list(range(n))}
        out["parts"] = _parts(p.get("parts"), out["blocks"], errors)
    return out, errors


def _parts(raw, blocks, errors):
    """A widget's parts the user may hide on a screen (its content menu while editing the home screen): [{id, label,
    block, item?}], item is one tile or row of that block. None: the page offers each block (and each tile)."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        errors.append("parts: a list of {id, label, block, item?}")
        return None
    out, seen = [], set()
    for i, x in enumerate(raw[:PARTS]):
        pid = str(x.get("id") or "") if isinstance(x, dict) else ""
        b = x.get("block") if isinstance(x, dict) else None
        if not ID.match(pid) or pid in seen or isinstance(b, bool) or not isinstance(b, int) or not 0 <= b < len(blocks):
            errors.append(f"parts[{i}]: {{id, label, block (a block's place), item?}}, ids differ")
            continue
        seen.add(pid)
        part = {"id": pid, "label": _s(x.get("label") or pid, LIMITS["label"]), "block": b}
        if isinstance(x.get("item"), int) and not isinstance(x.get("item"), bool) and x["item"] >= 0:
            part["item"] = x["item"]
        out.append(part)
    return out or None


class Board:
    """The panels on the screens now. announce(text) says a timer's end where the user is."""

    def __init__(self, announce=None):
        self.lock = threading.Lock()
        self.panels = {}            # key ("<source>:<id>") -> panel + source, from, at, until, pinned, timers
        self.announce = announce
        self.actions = {}           # source -> fn(panel id, button or toggle id, label): a test's or a special sender's
        self.route = None           # fn(source, panel id, button id, label): to a hub plugin or an ADP device
        self.seq = 0
        self.closed = {}            # key -> when the user closed it: its sender's updates do not bring it back

    @staticmethod
    def key(source, pid):
        return f"{source}:{pid}"

    def show(self, panel, source="aurora", name="Aurora", asked=False, art=None):
        """{ok, key, errors}. The same id from the same source replaces (updates) its panel. asked: the user asked for
        it now (Aurora's screen tool in a turn): a panel they closed before comes back. art: a drawn picture that
        passed artgate (an SVG address), first in the panel; no sender can put an SVG in by itself."""
        pin = bool(isinstance(panel, dict) and panel.get("pin"))
        p, errors = check(panel)
        if p is None and art:
            p, errors = check({**panel, "blocks": [{"text": " "}]})
            if p:
                p["blocks"] = []
        if p is None:
            return {"ok": False, "errors": errors}
        if art:
            p["blocks"] = [b for b in p["blocks"] if b[0] != "image"][:LIMITS["blocks"] - 1]
            p["blocks"].insert(0, ["image", {"src": art, "alt": p.get("title") or "", "art": True}])
        now = time.time()
        k = self.key(source, p["id"])
        with self.lock:
            old = self.panels.get(k)
            # Closed by the user: a sender that updates every few seconds (a browser's live view, a fast task's
            # progress) brought it straight back. Back only once the sender took it away itself, or after a while.
            if old is None and not asked and now - self.closed.get(k, -CLOSED_S) < CLOSED_S:
                return {"ok": False, "key": k, "closed": True, "errors": ["closed by the user"]}
            self.closed.pop(k, None)
            self.seq += 1
            p.update(key=k, source=source, own=source == "aurora", sender=_s(name, 40), at=old["at"] if old else now,
                     seq=self.seq, pinned=bool(old and old.get("pinned")) or pin, talk_end=None)
            if pin and not p["widget"]:
                # pinned ("sabitle", "keep it in front of me"): on the home screen's grid, kept, in the first free place
                p.update(keep=True, pop=None)
            p["kind"] = "widget" if p["widget"] else "keep" if p["keep"] else "pop" if p["pop"] else "reply"
            p["where"] = p["where"] or ("side" if p["kind"] == "keep" else "reply")
            p["until"] = now + p["pop"] if p["kind"] == "pop" else None
            for kind, b in p["blocks"]:
                if kind == "timer":
                    # an update keeps a running timer as it is unless the seconds changed
                    prev = next((x for kk, x in (old or {}).get("blocks", []) if kk == "timer"), None)
                    if prev and prev["seconds"] == b["seconds"]:
                        b.update({k2: prev[k2] for k2 in ("ends", "left", "running", "done")})
                    else:
                        b.update(ends=now + b["seconds"], left=b["seconds"], running=True, done=False)
            if p["kind"] == "reply":
                # one reply panel at a time on a screen: the new one takes its place
                for kk in [kk for kk, x in self.panels.items() if x["kind"] == "reply" and kk != k]:
                    del self.panels[kk]
            self.panels[k] = p
        log.info("panel %s from %s (%s, %d blocks)%s", k, name, p["kind"], len(p["blocks"]),
                 f"; errors: {errors}" if errors else "")
        return {"ok": True, "key": k, "errors": errors}

    def hide(self, key, by_user=False):
        with self.lock:
            if by_user:
                self.closed[key] = time.time()
            return self.panels.pop(key, None) is not None

    def hide_from(self, source, pid):
        k = self.key(source, pid)
        with self.lock:
            self.closed.pop(k, None)        # its sender is done with it: its next one shows again
        return self.hide(k)

    def pin(self, key, on=True):
        with self.lock:
            p = self.panels.get(key)
            if not p:
                return False
            p["pinned"] = bool(on)
            if on:                      # pinned: stays, at the side
                p.update(kind="keep", where="side", until=None, pop=None)
            return True

    def touch(self, key):
        """A popup tapped: it stops counting down."""
        with self.lock:
            p = self.panels.get(key)
            if p and p["kind"] == "pop":
                p["until"] = None
            return bool(p)

    def talk_over(self):
        """The talk ended: reply panels go REPLY_S later."""
        now = time.time()
        with self.lock:
            for p in self.panels.values():
                if p["kind"] == "reply" and not p["talk_end"]:
                    p["talk_end"] = now

    def timer(self, key, action, seconds=0):
        """pause / resume / add (seconds) / stop for the timer in a panel."""
        now = time.time()
        with self.lock:
            p = self.panels.get(key)
            t = next((b for kind, b in (p or {}).get("blocks", []) if kind == "timer"), None)
            if t is None:
                return {"error": "no timer there"}
            if action == "pause" and t["running"]:
                t.update(left=max(0, t["ends"] - now), running=False)
            elif action == "resume" and not t["running"] and not t["done"]:
                t.update(ends=now + t["left"], running=True)
            elif action == "add":
                if t["running"]:
                    t["ends"] += seconds
                else:
                    t["left"] += seconds
                t["seconds"] += seconds
                t["done"] = False
            elif action == "stop":
                del self.panels[key]
            return {"ok": True}

    def tick(self):
        """Ends timers (announced once) and removes panels whose time is up. Called about once a second."""
        now, ended = time.time(), []
        with self.lock:
            for k, p in list(self.panels.items()):
                for kind, b in p["blocks"]:
                    if kind == "timer" and b["running"] and now >= b["ends"]:
                        b.update(running=False, done=True, left=0)
                        ended.append(p.get("title") or b.get("label") or "")
                if p["kind"] == "pop" and p["until"] and now > p["until"]:
                    del self.panels[k]
                elif p["kind"] == "reply" and p["talk_end"] and now - p["talk_end"] > REPLY_S:
                    del self.panels[k]
        for title in ended:
            if self.announce:
                try:
                    self.announce(title)
                except Exception as e:      # noqa: BLE001 - a timer's end must not stop the board
                    log.warning("timer end not said: %s", e)

    def snapshot(self):
        """What the pages draw: every panel, timers with their seconds left, newest last."""
        now = time.time()
        out = []
        with self.lock:
            for p in sorted(self.panels.values(), key=lambda x: x["seq"]):
                q = {k: v for k, v in p.items() if k not in ("talk_end",)}
                q["blocks"] = []
                for kind, b in p["blocks"]:
                    if kind == "timer":
                        b = {**b, "left": round(max(0, b["ends"] - now) if b["running"] else b["left"])}
                        b.pop("ends", None)
                    elif kind == "image" and len(b["src"]) > IMAGE_INLINE:
                        # a big picture by its address: every page asks this snapshot four times a second, and a
                        # browser's live view changing every few seconds made it megabytes a second (2026-11-26)
                        b = {**b, "src": f"/api/hub/panel_image?key={urllib.parse.quote(p['key'])}"
                                         f"&v={zlib.crc32(b['src'].encode()):x}"}
                    q["blocks"].append([kind, b])
                q["left_s"] = round(p["until"] - now, 1) if p["until"] else None
                out.append(q)
        return out

    def image(self, key):
        """A panel's picture as (bytes, mime type), or None (the snapshot gives big ones by address)."""
        with self.lock:
            p = self.panels.get(key)
            b = next((b for kind, b in (p["blocks"] if p else []) if kind == "image"), {})
        src = b.get("src") or ""
        # an SVG only as a drawn card (artgate), never from a sender
        m = re.match(r"^data:(image/(?:jpeg|png|webp|svg\+xml));base64,", src)
        if m and m.group(1) == "image/svg+xml" and not b.get("art"):
            return None
        if not m:
            return None
        try:
            return base64.b64decode(src[m.end():]), m.group(1)
        except ValueError:
            return None

    def note(self):
        """For the model: what is on the screen now (one line each)."""
        rows = []
        for p in self.snapshot():
            t = next((b for kind, b in p["blocks"] if kind == "timer"), None)
            extra = f", timer {t['left'] // 60}:{t['left'] % 60:02d} {'running' if t['running'] else 'done' if t['done'] else 'paused'}" if t else ""
            rows.append(f"{p['key']} ({p['kind']}{', pinned' if p['pinned'] else ''}): {p['title'] or p['blocks'][0][0]}"
                        f" from {p['sender']}{extra}")
        return "; ".join(rows)

    def press(self, key, button):
        """A button or a toggle on a page. Aurora's own: the words for a turn ({say}); another sender's: its action."""
        with self.lock:
            p = self.panels.get(key)
            if not p:
                return {"error": "the panel is gone"}
            label = None
            for kind, b in p["blocks"]:
                for it in b.get("items", []) if kind in ("buttons", "toggles") else []:
                    if it["id"] == button:
                        label = it["label"]
                        if kind == "toggles":
                            it["on"] = not it["on"]
            if label is None:
                return {"error": "no such button"}
            source, pid = p["source"], p["id"]
            title = p.get("title") or ""
        if source == "aurora":
            return {"say": f"{label} ({title})" if title else label}
        fn = self.actions.get(source)
        if fn:
            fn(pid, button, label)
        elif self.route:
            self.route(source, pid, button, label)
        return {"ok": True}

    def forget(self, source):
        """A device unpaired or a plugin removed: its panels go."""
        with self.lock:
            for k in [k for k, p in self.panels.items() if p["source"] == source]:
                del self.panels[k]


BOARD = None
