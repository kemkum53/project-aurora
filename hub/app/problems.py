"""Problems with a code: what went wrong, where, and what to do, for Settings > Problems and the diagnostics file.

A problem is reported where it happens (speech recognition, a service, the language model, the Windows keeper)
with a code from CATALOG and a detail (the error itself). Settings shows each code once, with how often and when
it was last seen, its explanation and its fix; docs/errors.md lists every code for a search on the web.

Kept in state/problems.jsonl, one line per report, appended: the keeper (supervise.py, another process) writes
there too, and nothing else is shared. Small on purpose: only paths is imported (supervise.py loads no hub module).
"""

import json
import logging
import os
import sys
import threading
import time

import paths

log = logging.getLogger("problems")
FILE = paths.STATE / "problems.jsonl"
_lock = threading.Lock()
MAX_LINES = 400

# code -> (area, title, what to do). English; the settings page translates title and fix (ui language pack).
CATALOG = {
    "AUR-101": ("hub", "The hub stopped unexpectedly and was started again",
                "If it keeps happening, look at the hub's log in the diagnostics file (Download diagnostics) "
                "for the last lines before the stop. A stop right after speech recognition loads points to the "
                "graphics card: set Voice > Speech recognition > Device to CPU."),
    "AUR-102": ("hub", "The hub could not start",
                "The hub's log in the diagnostics file shows why. On Windows run install/windows/diagnose.ps1."),
    "AUR-201": ("speech", "Speech recognition could not load",
                "Check the detail: a model download that failed needs the internet once; not enough memory needs "
                "a smaller model (Voice > Speech recognition > Model: small or base)."),
    "AUR-202": ("speech", "The graphics card could not run speech recognition: it runs on the CPU",
                "Nothing to do: the CPU works, only slower. To try the card again, update the NVIDIA driver and "
                "choose Device: GPU under Voice > Speech recognition."),
    "AUR-203": ("speech", "Speech recognition is not installed",
                "Install the hub again (the setup puts faster-whisper in), or use the PC's speech recognition."),
    "AUR-301": ("services", "The memory service keeps stopping",
                "The detail has the last lines of its log. A second copy of Aurora on this computer, or another "
                "program on port 8095, stops it: close that one, or turn memory off under Services."),
    "AUR-302": ("services", "The voice service keeps stopping",
                "The detail has the last lines of its log. A voice that did not download needs the internet once; "
                "a program on port 10200 stops it too."),
    "AUR-303": ("services", "A service's program is not installed",
                "Install the hub again, or turn the service off under Services."),
    "AUR-401": ("model", "The language model's key was refused",
                "The key is wrong, expired or has no access to this model: enter it again under Language model."),
    "AUR-402": ("model", "The language model's limit is used up",
                "Free models have a daily limit (OpenRouter: 50 a day without credit). Wait until tomorrow, add "
                "credit, or choose another model or provider under Language model."),
    "AUR-403": ("model", "The language model cannot be reached",
                "The internet, the provider's address under Language model, or the provider itself is down."),
    "AUR-404": ("model", "The language model answered with an error",
                "The detail has the provider's answer. A model name that does not exist (anymore) is the most "
                "common cause: choose the model again under Language model."),
    "AUR-405": ("model", "No language model is set up", "Choose a provider, key and model under Language model."),
}


def _append(rec):
    with _lock:
        try:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            log.warning("problems: %s", e)


def report(code, detail="", source=""):
    """Note a problem (and log it with its code). Safe to call often: the page shows each code once."""
    area, title, _fix = CATALOG.get(code, ("other", code, ""))
    detail = str(detail or "")[-1500:]
    vault = sys.modules.get("vault")       # a key in an error message stays out of the file (not in the keeper)
    if vault and detail:
        try:
            detail = vault.redact(detail, keep=True)[0]
        except Exception:                  # noqa: BLE001
            pass
    log.error("[%s] %s%s%s", code, title, f" ({source})" if source else "", f": {detail[:300]}" if detail else "")
    _append({"t": time.time(), "code": code, "source": source, "detail": detail})


def resolve(code, source=""):
    """The problem is gone (a service runs again): it leaves the page's list until it is reported again."""
    if any(p["code"] == code and p["source"] == source and not p.get("resolved") for p in active()):
        _append({"t": time.time(), "code": code, "source": source, "resolved": True})


def dismiss(code=None):
    """The user read it: one code, or all of them."""
    for p in active():
        if code in (None, p["code"]):
            _append({"t": time.time(), "code": p["code"], "source": p["source"], "resolved": True})


def _lines():
    try:
        with open(FILE, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    if len(lines) > MAX_LINES * 2:          # keep the file small
        with _lock:
            try:
                tmp = FILE.with_suffix(".tmp")
                tmp.write_text("".join(lines[-MAX_LINES:]), encoding="utf-8")
                os.replace(tmp, FILE)
            except OSError:
                pass
        lines = lines[-MAX_LINES:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def active():
    """[{code, source, area, title, fix, detail, first, last, count}] newest first, without the resolved ones."""
    by = {}
    for r in _lines():
        key = (r.get("code", ""), r.get("source", ""))
        if r.get("resolved"):
            by.pop(key, None)
            continue
        p = by.setdefault(key, {"code": key[0], "source": key[1], "first": r["t"], "count": 0})
        p.update(last=r["t"], detail=r.get("detail", ""))
        p["count"] += 1
    out = []
    for p in by.values():
        area, title, fix = CATALOG.get(p["code"], ("other", p["code"], ""))
        out.append({**p, "area": area, "title": title, "fix": fix})
    return sorted(out, key=lambda p: -p["last"])


def history(n=60):
    """The last reports, resolved ones too (the diagnostics file)."""
    return _lines()[-n:]
