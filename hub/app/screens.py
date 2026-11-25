"""Screens: the browsers that open Aurora's pages (the main screen, the settings).

A new browser does not need the hub's own key. It asks to be added, the same way a device pairs over ADP:
it shows six digits, a screen that is already in shows the same six digits, and the user approves there when
they match. The new browser then gets a key of its own, shown once; the hub keeps only its hash. Every screen
is listed in the settings (Devices) and can be removed there; its key stops working at once.

A screen's key opens what the hub's key opens on the pages (it is the user at another screen). Devices'
keys (arms) never approve a screen. A browser that opened the pages with the hub's own key takes a key of its
own the first time (enrol): so every browser is listed and each can be removed alone.
"""

import hashlib
import json
import logging
import os
import pathlib
import secrets
import threading
import time

log = logging.getLogger("screens")

PENDING_S = 600          # a request waits this long for the user
MAX_PER_SOURCE = 5       # pending requests from one address
MAX_PENDING = 20
SEEN_SAVE_S = 300        # last_seen is written at most this often


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def _name(text):
    return " ".join(str(text or "").split())[:60] or "Browser"


class Screens:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.lock = threading.Lock()
        self.pending = {}            # pair_id -> {code, poll, name, source, at, state, key, screen}
        self.screens = {}            # screen id -> {name, hash, source, created, last_seen}
        try:
            self.screens = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("screens: %s unreadable (%s); starting empty", self.path, e)
        self._by_hash = {s["hash"]: sid for sid, s in self.screens.items()}
        self._saved_at = time.time()

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.screens, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        self._saved_at = time.time()

    def _expire(self):
        now = time.time()
        for pid, r in list(self.pending.items()):
            if now - r["at"] > PENDING_S:
                del self.pending[pid]

    # the new browser (no key) ---------------------------------------------------------------

    def request(self, name, source):
        """A browser asks to be added: -> {pair_id, code, poll}. The poll secret lets only this browser collect."""
        with self.lock:
            self._expire()
            mine = [r for r in self.pending.values() if r["source"] == source and r["state"] == "pending"]
            if len(mine) >= MAX_PER_SOURCE or len(self.pending) >= MAX_PENDING:
                raise ValueError("too many waiting requests; try again in a moment")
            pid = secrets.token_urlsafe(9)
            r = {"code": f"{secrets.randbelow(10 ** 6):06d}", "poll": secrets.token_urlsafe(24), "name": _name(name),
                 "source": str(source), "at": time.time(), "state": "pending", "key": None, "screen": None}
            self.pending[pid] = r
        log.info("screen %r from %s asks to be added", r["name"], source)
        return {"pair_id": pid, "code": r["code"], "poll": r["poll"], "expires_s": PENDING_S}

    def collect(self, pair_id, poll):
        """The waiting browser asks how it went: {"state"}; once approved, the key (only once)."""
        with self.lock:
            self._expire()
            r = self.pending.get(pair_id)
            if r is None or not secrets.compare_digest(str(poll or ""), r["poll"]):
                return {"state": "expired"}
            if r["state"] == "approved":
                del self.pending[pair_id]           # the key leaves the hub once
                return {"state": "approved", "key": r["key"], "screen": r["screen"]}
            if r["state"] == "rejected":
                del self.pending[pair_id]
            return {"state": r["state"]}

    def cancel(self, pair_id, poll):
        """The waiting browser gave up ("Back"): the request leaves the other screens at once."""
        with self.lock:
            r = self.pending.get(pair_id)
            if r is not None and r["state"] == "pending" and secrets.compare_digest(str(poll or ""), r["poll"]):
                del self.pending[pair_id]
        return {"ok": True}

    # a screen that is in ------------------------------------------------------------------------

    def requests(self):
        with self.lock:
            self._expire()
            return [{"pair_id": pid, "code": r["code"], "name": r["name"], "source": r["source"],
                     "age_s": round(time.time() - r["at"])}
                    for pid, r in self.pending.items() if r["state"] == "pending"]

    def approve(self, pair_id, by=None):
        with self.lock:
            r = self.pending.get(pair_id)
            if r is None or r["state"] != "pending":
                raise ValueError("no such request, or it expired")
            key, sid = secrets.token_urlsafe(32), "s" + secrets.token_hex(4)
            now = time.time()
            self.screens[sid] = {"name": r["name"], "hash": _hash(key), "source": r["source"],
                                 "created": now, "last_seen": now, "by": by or ""}
            self._by_hash[self.screens[sid]["hash"]] = sid
            self._save()
            r.update(state="approved", key=key, screen=sid)
        log.info("screen %s (%r from %s) added by %s", sid, r["name"], r["source"], by or "the hub key")
        return {"ok": True, "screen": sid, "name": r["name"]}

    def enrol(self, name, source):
        """A browser that came in with the hub's own key gets a key of its own: it is then listed and can be
        removed alone (the hub's key cannot be taken back from one browser). -> {key, screen, name}"""
        key, sid = secrets.token_urlsafe(32), "s" + secrets.token_hex(4)
        now = time.time()
        with self.lock:
            self.screens[sid] = {"name": _name(name), "hash": _hash(key), "source": str(source), "created": now,
                                 "last_seen": now, "by": "hub key"}
            self._by_hash[self.screens[sid]["hash"]] = sid
            self._save()
        log.info("screen %s (%r from %s) took its own key (it had the hub's)", sid, _name(name), source)
        return {"ok": True, "key": key, "screen": sid, "name": _name(name)}

    def reject(self, pair_id):
        with self.lock:
            r = self.pending.get(pair_id)
            if r is not None and r["state"] == "pending":
                r["state"] = "rejected"
        return {"ok": True}

    def list(self):
        with self.lock:
            return [{"id": sid, **{k: s.get(k) for k in ("name", "source", "created", "last_seen")}}
                    for sid, s in sorted(self.screens.items(), key=lambda x: -x[1].get("last_seen", 0))]

    def prune(self, idle_s, keep=None):
        """Remove the screens not seen for idle_s seconds (but keep): Devices > Screens > remove the closed ones."""
        cut = time.time() - max(60, float(idle_s))
        with self.lock:
            gone = [sid for sid, s in self.screens.items() if sid != keep and s.get("last_seen", 0) < cut]
            for sid in gone:
                self._by_hash.pop(self.screens.pop(sid)["hash"], None)
            if gone:
                self._save()
        log.info("%d closed screen(s) removed", len(gone))
        return {"ok": True, "removed": len(gone)}

    def rename(self, sid, name):
        with self.lock:
            if sid not in self.screens:
                raise ValueError("no such screen")
            self.screens[sid]["name"] = _name(name)
            self._save()
        return {"ok": True}

    def remove(self, sid):
        with self.lock:
            s = self.screens.pop(sid, None)
            if s is None:
                raise ValueError("no such screen")
            self._by_hash.pop(s["hash"], None)
            self._save()
        log.info("screen %s (%r) removed", sid, s["name"])
        return {"ok": True}

    def check(self, key):
        """The screen id this key belongs to, or None."""
        if not key:
            return None
        h = _hash(key)
        with self.lock:
            sid = self._by_hash.get(h)
            if sid is None:
                return None
            now = time.time()
            self.screens[sid]["last_seen"] = now
            if now - self._saved_at > SEEN_SAVE_S:
                self._save()
            return sid


STORE = None


def start(state_dir):
    global STORE
    STORE = Screens(os.path.join(state_dir, "screens.json"))
    return STORE
