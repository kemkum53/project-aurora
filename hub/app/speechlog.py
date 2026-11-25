"""Spoken commands kept for measuring speech recognition (the HUD's SPEECH page).

Every command a device or the hub recognises is kept here as a WAV with what was recognised, where, by which model
and how fast. The user listens on the HUD and writes what was really said (or marks it "no speech"); tools/stt_eval.py
then scores any model or setting against those. Only on the hub's own disk; the live setting stt_keep turns it off.

Unchecked clips: the newest KEEP; checked ones (the measuring set) up to KEEP_CHECKED.
"""

import json
import logging
import os
import re
import threading
import time
import wave

log = logging.getLogger("speechlog")

RATE = 16000
KEEP = 300
KEEP_CHECKED = 2000
MIN_S, MAX_S = 0.3, 30.0
ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")

STORE = None


class Store:
    def __init__(self, root):
        self.root = root
        os.makedirs(root, exist_ok=True)
        self.lock = threading.Lock()

    def _path(self, cid, ext):
        if not ID.match(str(cid or "")):
            raise ValueError("bad id")
        return os.path.join(self.root, f"{cid}.{ext}")

    def add(self, pcm, text, device, engine="", ms=None):
        """16 kHz mono s16le plus what was heard -> id (None when too short or too long to be a command)."""
        secs = len(pcm) / (2 * RATE)
        if not MIN_S <= secs <= MAX_S:
            return None
        cid = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(2).hex()
        meta = {"id": cid, "at": time.time(), "device": str(device or "?")[:40], "engine": str(engine or "")[:80],
                "ms": ms, "secs": round(secs, 1), "heard": str(text or "")[:500], "truth": None, "checked": False}
        with self.lock:
            with wave.open(self._path(cid, "wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(bytes(pcm))
            self._write(meta)
            self._prune()
        return cid

    def _write(self, meta):
        tmp = self._path(meta["id"], "json") + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        os.replace(tmp, self._path(meta["id"], "json"))

    def _all(self):
        out = []
        for name in os.listdir(self.root):
            if name.endswith(".json"):
                try:
                    with open(os.path.join(self.root, name), encoding="utf-8") as f:
                        out.append(json.load(f))
                except (OSError, ValueError):
                    continue
        return sorted(out, key=lambda m: m["id"], reverse=True)

    def _prune(self):
        items = self._all()
        for keep, group in ((KEEP, [m for m in items if not m["checked"]]),
                            (KEEP_CHECKED, [m for m in items if m["checked"]])):
            for m in group[keep:]:
                self._drop(m["id"])

    def _drop(self, cid):
        for ext in ("wav", "json"):
            try:
                os.remove(self._path(cid, ext))
            except FileNotFoundError:
                pass

    def list(self, limit=200, only=None):
        """Newest first; only = "checked" | "unchecked" | None."""
        with self.lock:
            items = self._all()
        if only == "checked":
            items = [m for m in items if m["checked"]]
        elif only == "unchecked":
            items = [m for m in items if not m["checked"]]
        return items[:limit]

    def stats(self):
        with self.lock:
            items = self._all()
        checked = [m for m in items if m["checked"]]
        errs = words = right = 0
        for m in checked:
            ref, hyp = norm(m["truth"] or ""), norm(m["heard"])
            if ref == hyp:
                right += 1
            if ref:
                errs += edits(ref.split(), hyp.split())
                words += len(ref.split())
        return {"total": len(items), "checked": len(checked), "right": right,
                "wer": round(errs / words, 3) if words else None}

    def wav(self, cid):
        with open(self._path(cid, "wav"), "rb") as f:
            return f.read()

    def label(self, cid, truth=None, checked=True):
        """What was really said ("" = no speech in it). checked=False undoes it."""
        with self.lock:
            with open(self._path(cid, "json"), encoding="utf-8") as f:
                meta = json.load(f)
            meta["truth"] = None if not checked else str(truth or "").strip()[:500]
            meta["checked"] = bool(checked)
            self._write(meta)
        return meta

    def remove(self, cid):
        with self.lock:
            self._drop(cid)


def norm(text):
    """For comparing: the language's lower case, no punctuation, single spaces."""
    import lang
    t = lang.L().lower(str(text or ""))
    t = re.sub(r"[^\w\s%']", " ", t)
    return " ".join(t.split())


def edits(a, b):
    """Word-level Levenshtein distance."""
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def init(root):
    global STORE
    STORE = Store(root)
    return STORE


def keep(pcm, text, device, engine="", ms=None):
    """Record one command if the store is on (called after every recognition; never raises)."""
    if STORE is None:
        return None
    try:
        import hub
        if hub.HUB is not None and hub.HUB.live.settings.get("stt_keep", True) is False:
            return None
        return STORE.add(pcm, text, device, engine, ms)
    except Exception as e:      # noqa: BLE001 - measuring must never break listening
        log.warning("could not keep a speech sample: %s", e)
        return None
