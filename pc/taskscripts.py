"""Saved-task scripts: a repeatable job as a fixed list of steps that runs without the model.

A saved task (memory folder Tasks) that works the same way every time is turned into a script by
the main assistant (agents plugin: fast_save). The runner does exactly the listed steps with the
desk helpers and nothing else: there is no step for a shell, a file or code, a template can only use
the script's declared inputs and the values earlier steps saved, and any step that does not succeed
stops the run (or, where the script says so, skips the current item of a loop). Only an "ai" step
uses the model, for a part that needs judgement (read a table, pick the rows that need work); it gets
the desk tools alone, may act only through the actions the step lists, must answer in the step's JSON
shape, and its answer is checked before the script goes on.

    {"name": "price-board-token", "title": "...", "description": "...", "note": "Tasks/...",
     "params": {"accounts": {"type": "list", "description": "..."}},
     "steps": [{"do": "focus", "app": "Steam"}, {"do": "each", "list": "accounts", "as": "acc", "steps": [...]}]}

A plugin can offer tools as steps ("plugin" step, the plugin's manifest "script_tools", pc/PLUGINS.md): the
Steam plugin (store/pc/steam) signs Steam in as another account this way. {"do": "steam", ...} is the older
form of those steps and still works when that plugin is installed.
"""

import json
import os
import pathlib
import re
import subprocess
import threading
import time
import uuid

import lang

if os.name == "nt":
    import desk
else:
    class _NoDesk:
        """desk drives Win32 and UI Automation: elsewhere a script still loads, saves and matches, and a step
        that needs the desk fails as a step (a DeskError), not the whole PC part at import."""

        class DeskError(Exception):
            pass

        @staticmethod
        def fold(s):
            return lang.L().fold(s or "")

        def __getattr__(self, name):
            def missing(*_a, **_k):
                raise self.DeskError(f"desk.{name} needs Windows")
            return missing

    desk = _NoDesk()

MAX_STEPS = 300                 # in the whole script, loops counted once
MAX_RUN_S = 30 * 60
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
VAR_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?:\.([A-Za-z_][A-Za-z0-9_]*))?\}")
PARAM_TYPES = {"text": str, "list": list, "number": (int, float)}
FAIL = ("stop", "skip", "continue")
AI_ACTIONS = ("focus", "tab", "click", "type", "key", "tray")          # what an ai step may be allowed
AI_READ = ("windows", "find", "elements", "read", "wait", "look")      # always allowed to an ai step

# op -> {field: (type, required)}; every step may also have "label" and "on_fail".
OPS = {
    "focus": {"app": (str, True)},
    "tab": {"match": (str, False), "url": (str, False), "browser": (str, False)},
    "click": {"text": (str, True), "window": (str, False), "role": (str, False), "nth": (int, False),
              "button": (str, False), "double": (bool, False), "exact": (bool, False), "near": (str, False)},
    "type": {"text": (str, True), "enter": (bool, False), "clear": (bool, False)},
    "secret": {"name": (str, True), "enter": (bool, False)},
    "key": {"keys": (str, True), "times": (int, False)},
    "wait": {"text": (str, True), "window": (str, False), "timeout": ((int, float), False), "gone": (bool, False)},
    "check": {"text": (str, False), "window": (str, False), "expect": (str, False),
              "var": (str, False), "after": (str, False), "max_minutes": ((int, float, str), False),
              "exact": (bool, False)},
    "hover": {"text": (str, True), "window": (str, False), "tab": (str, False), "save": (str, False)},
    "tray": {"icon": (str, True), "item": (str, False), "button": (str, False)},
    "pause": {"seconds": ((int, float), True)},
    "ai": {"goal": (str, True), "returns": (dict, False), "save": (str, False), "may": (list, False),
           "timeout": ((int, float), False)},
    "each": {"list": (str, True), "as": (str, True), "steps": (list, True)},
    "say": {"text": (str, True)},
    # In the background, without the screen or the mouse:
    "copy": {"tab": (str, True), "button": (str, True), "near": (str, False), "save": (str, True)},
    # a tool a plugin offers to scripts (its manifest "script_tools"); args may hold the secret values the tool
    # declares secret, nothing else may
    "plugin": {"plugin": (str, True), "tool": (str, True), "args": (dict, False), "save": (str, False),
               "timeout": ((int, float), False)},
    # the older form of the Steam plugin's steps (store/pc/steam): sign_in, open_page or not_playing
    "steam": {"login": (str, False), "password": (str, False), "open": (str, False), "wait": (str, False),
              "timeout": ((int, float), False), "not_playing": (bool, False)},
    "run": {"program": (str, True), "timeout": ((int, float), False)},
    # A panel on Aurora's screen while the script runs (docs/SCREEN.md, the same panels a plugin shows): the runner
    # fills it again after every step, so {saved} values and the loops' items stay current.
    "show": {"id": (str, False), "title": (str, False), "icon": (str, False), "blocks": (list, True),
             "stay": (bool, False)},
    "hide": {"id": (str, False)},
}
# Panel blocks a script may show (no buttons or toggles: nothing would answer them; no camera or image), plus two of
# its own, filled by the runner from a loop: items {"items": "<list>"} every item with a mark (done, failed, skipped,
# now) and a note, count {"count": "<list>"} a progress bar with how many are finished.
SHOW_BLOCKS = ("text", "stat", "gauge", "progress", "track", "list", "agenda", "table", "tiles", "status", "message",
               "chart", "qr", "items", "count")
SHOW_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,15}$")
SHOW_LINGER_S = 15              # a finished run's panel stays this long (stay: until the user closes it)
SHOW_EVERY_S = 1.0              # the screen gets a panel at most once a second (docs/SCREEN.md rule 5)
# A panel is a tile on the home screen and shows only a few rows (2026-11-26: 3 of 14 accounts were seen, the rest
# cut off with their reasons): while running, the rows around the one running now; when done, the ones renewed or
# failed, and the skipped ones counted in a line, by reason.
SHOW_ROWS = 3
# A trial run (dry) does the steps that read and only lists these, the ones that change something: nothing is clicked,
# typed, signed in or run. A plugin step may change anything, so it is left out too (steam not_playing only reads).
ACTS = {"focus", "tab", "click", "type", "secret", "key", "tray", "ai", "plugin", "run"}


def acts(step):
    return step["do"] in ACTS or step["do"] == "steam" and not step.get("not_playing")
# Steps that use the mouse or the keyboard: a script with none of them does not take the input lock and leaves the
# user at their own work (a hover with a tab goes through the browser extension; reading a window needs no lock).
SCREEN_OPS = {"focus", "tab", "click", "type", "secret", "key", "tray", "ai"}
HIDDEN = "_"                    # saved values named _x are secrets: only a plugin step's secret args may use them
PLUGIN_RE = re.compile(r"^[a-z][a-z0-9]*$")
TOOL_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
LABELS = {"hover": "Hovering", "focus": "Bringing to front", "tab": "Tab", "click": "Clicking", "type": "Typing", "secret": "Secret value",
          "key": "Key", "wait": "Waiting", "check": "Check", "tray": "Tray", "pause": "Short pause",
          "ai": "AI step", "each": "Loop", "say": "Result", "copy": "Copying", "plugin": "Plugin step", "steam": "Steam",
          "run": "Program", "show": "On the screen", "hide": "Off the screen"}


class ScriptError(Exception):
    pass


class AIRefused(ScriptError):
    """An ai step answered ok false: why is its own reason, said to the user."""
    def __init__(self, why):
        super().__init__(f"the ai step could not do it: {why}")
        self.why = why


# validation ------------------------------------------------------------------------------

def validate(script):
    """The script cleaned, or ScriptError listing every problem. Unknown fields are errors, not ignored:
    a field the runner does not know would be a rule nobody enforces."""
    errs = []
    if not isinstance(script, dict):
        raise ScriptError("a script is a JSON object")
    extra = set(script) - {"name", "title", "description", "note", "params", "steps"}
    if extra:
        errs.append(f"unknown fields {sorted(extra)}")
    name = str(script.get("name") or "")
    if not NAME_RE.match(name):
        errs.append("name: lowercase letters, digits and '-' (2-49 characters), e.g. price-board-token")
    params = script.get("params") or {}
    if not isinstance(params, dict):
        errs.append("params: an object {name: {type, description}}")
        params = {}
    for k, v in params.items():
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k) or not isinstance(v, dict) or v.get("type") not in PARAM_TYPES:
            errs.append(f"param {k!r}: needs type text, list or number")
        elif "default" in v and not isinstance(v["default"], PARAM_TYPES[v["type"]]):
            errs.append(f"param {k!r}: default must be a {v['type']}")
    steps = script.get("steps")
    if not isinstance(steps, list) or not steps:
        errs.append("steps: a non-empty list")
        steps = []
    count = [0]
    known = set(params)

    def check(steps, path, known):
        known = set(known)
        for i, s in enumerate(steps, 1):
            where = f"step {path}{i}"
            count[0] += 1
            if not isinstance(s, dict) or s.get("do") not in OPS:
                errs.append(f"{where}: 'do' must be one of {sorted(OPS)}")
                continue
            op, spec = s["do"], OPS[s["do"]]
            extra = set(s) - set(spec) - {"do", "label", "on_fail", "when"}
            if extra:
                errs.append(f"{where} ({op}): unknown fields {sorted(extra)}")
            for field, (typ, req) in spec.items():
                if field not in s:
                    if req:
                        errs.append(f"{where} ({op}): '{field}' is required")
                    continue
                if not isinstance(s[field], typ) or isinstance(s[field], bool) and typ in (int, (int, float)):
                    errs.append(f"{where} ({op}): '{field}' has the wrong type")
            if "when" in s:
                w = s["when"]
                if not isinstance(w, dict) or set(w) - {"window", "text", "not"} or not (w.get("window") or w.get("text"))                         or any(not isinstance(w.get(k), str) for k in ("window", "text") if k in w)                         or not isinstance(w.get("not", False), bool):
                    errs.append(f"{where}: when is {{window?, text?, not?}}: the step runs only if that window is "
                                f"open / that text is in it (not: only if it is not)")
            if s.get("on_fail", "stop") not in FAIL:
                errs.append(f"{where}: on_fail is stop, skip or continue")
            fields = [(k, v) for k, v in s.items() if k != "args"]
            if op == "plugin" and isinstance(s.get("args"), dict):
                fields += [(f"args.{k}", v) for k, v in s["args"].items()]
            for field, val in fields:
                if isinstance(val, str) and field not in ("do", "label", "on_fail"):
                    for m in VAR_RE.finditer(val):
                        if m.group(1) not in known:
                            errs.append(f"{where} ({op}): {{{m.group(1)}}} is not an input or a saved value")
                        elif m.group(1).startswith(HIDDEN) and not (op == "steam" and field in ("login", "password")
                                                                    or op == "plugin" and field.startswith("args.")):
                            errs.append(f"{where} ({op}): {{{m.group(1)}}} is a secret value: only a plugin step's "
                                        f"args the tool declares secret may use it")
            if op == "tab" and not (s.get("match") or s.get("url")):
                errs.append(f"{where} (tab): needs match or url")
            if op == "tab" and s.get("url") and not str(s["url"]).startswith(("https://", "http://")):
                errs.append(f"{where} (tab): url must be a full http(s) address")
            if op == "check" and s.get("expect", "present") not in ("present", "absent"):
                errs.append(f"{where} (check): expect is present or absent")
            if op == "check" and not (s.get("text") or s.get("var")):
                errs.append(f"{where} (check): needs text (on screen) or var (a saved value)")
            if op == "check" and s.get("var") and s.get("var") not in known:
                errs.append(f"{where} (check): var '{s.get('var')}' is not an input or a saved value")
            if op == "check" and s.get("max_minutes") is not None and not s.get("var"):
                errs.append(f"{where} (check): max_minutes compares a saved value: give var")
            if op == "hover" and s.get("save"):
                known.add(s["save"])
            if op == "copy":
                if not str(s.get("save") or "").startswith(HIDDEN):
                    errs.append(f"{where} (copy): save names a secret value, so it starts with _ (e.g. _password)")
                known.add(str(s.get("save") or ""))
            if op == "steam" and bool(s.get("login")) + bool(s.get("open")) + bool(s.get("not_playing")) != 1:
                errs.append(f"{where} (steam): one of login + password (sign in), open (a page) or not_playing")
            if op == "steam" and s.get("login") and not s.get("password"):
                errs.append(f"{where} (steam): login needs password")
            if op == "steam" and float(s.get("timeout") or 60) > 180:
                errs.append(f"{where} (steam): timeout at most 180 s")
            if op == "plugin":
                if not PLUGIN_RE.match(str(s.get("plugin") or "")) or not TOOL_RE.match(str(s.get("tool") or "")):
                    errs.append(f"{where} (plugin): plugin is a plugin id (steam), tool one of its script tools")
                if float(s.get("timeout") or 60) > 300:
                    errs.append(f"{where} (plugin): timeout at most 300 s")
                if s.get("save"):
                    known.add(s["save"])
            if op == "show":
                if s.get("id") and not SHOW_ID.match(s["id"]):
                    errs.append(f"{where} (show): id is 1-16 lowercase letters, digits or '-'")
                blocks = s.get("blocks") if isinstance(s.get("blocks"), list) else []
                if not 0 < len(blocks) <= 6:
                    errs.append(f"{where} (show): blocks is 1 to 6 blocks")
                for n, b in enumerate(blocks):
                    kind = next(iter(b)) if isinstance(b, dict) and len(b) == 1 else None
                    if kind not in SHOW_BLOCKS:
                        errs.append(f"{where} (show): blocks[{n}] is an object with one key, one of {list(SHOW_BLOCKS)}")
                    elif kind in ("items", "count") and b[kind] not in known:
                        errs.append(f"{where} (show): blocks[{n}] {kind}: {b[kind]!r} is not a list input or a "
                                    f"saved value (the list an each loop goes over)")
                for val in _strings([s.get("title"), blocks]):
                    for m in VAR_RE.finditer(val):
                        if m.group(1) not in known:
                            errs.append(f"{where} (show): {{{m.group(1)}}} is not an input or a saved value")
                        elif m.group(1).startswith(HIDDEN):
                            errs.append(f"{where} (show): {{{m.group(1)}}} is a secret value: never on the screen")
            if op == "run" and float(s.get("timeout") or 90) > 300:
                errs.append(f"{where} (run): timeout at most 300 s")
            if op == "pause" and not 0 < float(s.get("seconds") or 0) <= 10:
                errs.append(f"{where} (pause): 0-10 seconds; to wait for something use wait")
            if op == "wait" and float(s.get("timeout") or 30) > 180:
                errs.append(f"{where} (wait): timeout at most 180 s")
            if op == "ai":
                bad = [a for a in s.get("may") or [] if a not in AI_ACTIONS]
                if bad:
                    errs.append(f"{where} (ai): may lists only {list(AI_ACTIONS)}, not {bad}")
                if s.get("save") and not s.get("returns"):
                    errs.append(f"{where} (ai): save needs returns (the JSON schema of the value)")
                if float(s.get("timeout") or 120) > 300:
                    errs.append(f"{where} (ai): timeout at most 300 s")
                if s.get("save"):
                    known.add(s["save"])
            if op == "each":
                if s.get("list") not in known:
                    errs.append(f"{where} (each): list '{s.get('list')}' is not an input or a saved value")
                if isinstance(s.get("steps"), list):
                    check(s["steps"], f"{path}{i}.", known | {s.get("as")})
    check(steps, "", known)
    if count[0] > MAX_STEPS:
        errs.append(f"at most {MAX_STEPS} steps")
    if errs:
        raise ScriptError("; ".join(errs[:25]))
    return {"name": name, "title": str(script.get("title") or name)[:120],
            "description": str(script.get("description") or "")[:1000], "note": str(script.get("note") or "")[:200],
            "params": params, "steps": steps}


def _strings(v):
    """Every string inside v (lists and objects walked)."""
    if isinstance(v, str):
        yield v
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)


_ACTIONS = {}


def action_words():
    """Words that ask an ai step to act on the screen (language pack: script_action)."""
    L = lang.L()
    if L.code not in _ACTIONS:
        _ACTIONS[L.code] = re.compile(rf"\b(?:{L.pattern('script_action')})\w*", re.I)
    return _ACTIONS[L.code]


def warnings(script, plugin_tools=None):
    """Things that pass the checks but will most likely fail when run. plugin_tools: {(plugin, tool)} the installed
    plugins offer to scripts (None: not known here, not checked)."""
    out = []
    progs = programs()

    def walk(steps, path):
        for i, s in enumerate(steps, 1):
            where = f"step {path}{i}"
            if s["do"] == "ai" and not s.get("may") and action_words().search(s.get("goal", "")):
                out.append(f"{where} (ai): its goal acts (click, type...) but may is empty, so it can only look")
            if s["do"] == "run" and s.get("program") not in progs:
                out.append(f"{where} (run): no program {s.get('program')!r} in script-programs.json "
                           f"(known: {sorted(progs)}); the user adds it there")
            if plugin_tools is not None and s["do"] in ("plugin", "steam"):
                tool = (s.get("plugin"), s.get("tool")) if s["do"] == "plugin" else \
                    ("steam", "not_playing" if s.get("not_playing") else "open_page" if s.get("open") else "sign_in")
                if tool not in plugin_tools:
                    out.append(f"{where} ({s['do']}): no installed plugin offers {tool[0]}.{tool[1]} to scripts "
                               f"(see plugin_steps in fast_list); is the plugin installed and on?")
            if s["do"] in ("wait", "check") and not s.get("window") and not s.get("var"):
                out.append(f"{where} ({s['do']}): no window, it reads whatever window is in front then")
            if s["do"] == "each":
                walk(s["steps"], f"{path}{i}.")
    walk(script.get("steps") or [], "")
    return out


# storage ---------------------------------------------------------------------------------

def folder():
    d = desk_home() / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def desk_home():
    from common import aurora_home
    return aurora_home()


def save(script):
    clean = validate(script)
    path = folder() / f"{clean['name']}.json"
    version = 1
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        version = int(old.get("version") or 1) + 1
        path.with_name(f"{clean['name']}.v{old.get('version') or 1}.json.bak").write_text(
            path.read_text(encoding="utf-8"), encoding="utf-8")
    clean.update(version=version, saved=time.strftime("%Y-%m-%d %H:%M"))
    path.write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")
    return clean


def load(name):
    path = folder() / f"{name}.json"
    if not NAME_RE.match(name or "") or not path.exists():
        raise ScriptError(f"no script named {name!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def last_runs():
    """{script name: its newest run, short} for the lists (when, ok, seconds, why it stopped, skipped items)."""
    out = {}
    for r in runs(40):
        if r.get("script") in out:
            continue
        res = r.get("result") or {}
        out[r["script"]] = {"task": r.get("task"), "at": r.get("started"), "ok": bool(res.get("ok")),
                            "seconds": res.get("seconds"), "error": (res.get("error") or "")[:300],
                            "skipped": [x.get("item") for x in res.get("skipped") or []][:20],
                            "params": r.get("params")}
    return out


def all_scripts():
    out = []
    last = last_runs()
    for f in sorted(folder().glob("*.json")):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
            warn = warnings(s)
            params = s.get("params") or {}
            out.append({"name": s["name"], "title": s.get("title"), "description": s.get("description", "")[:200],
                        "params": {k: v.get("description", v.get("type")) for k, v in params.items()},
                        "inputs": {k: {"type": v.get("type"), "default": v.get("default")} for k, v in params.items()},
                        "note": s.get("note"), "version": s.get("version"), "saved": s.get("saved"),
                        "steps": len(s.get("steps") or []), "background": not uses_screen(s),
                        **({"last_run": last[s["name"]]} if s["name"] in last else {}),
                        **({"needs_fix": warn} if warn else {})})
        except (OSError, ValueError, KeyError):
            continue
    return out


def runs_folder():
    d = folder() / "runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_run(tid, script, params, out, log, keep=40):
    """The trace of one run: every step with its time and result (no screen content, no secrets)."""
    path = runs_folder() / f"{tid}.json"
    path.write_text(json.dumps({"task": tid, "script": script["name"], "title": script.get("title"),
                                "version": script.get("version"), "params": params, "started": out.get("started"),
                                "result": {k: v for k, v in out.items() if k != "started"}, "steps": log},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    for old in sorted(runs_folder().glob("*.json"))[:-keep]:
        old.unlink(missing_ok=True)


def runs(limit=15):
    out = []
    for f in sorted(runs_folder().glob("*.json"), reverse=True)[:limit]:
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


# running ---------------------------------------------------------------------------------

class Stop(Exception):
    pass


class Skip(Exception):
    """Leave the current item of an each loop: label is the step that decided it (said to the user); op is that
    step's kind (a check that is not so skips an item, any other step failed it); short, a few words of why."""
    def __init__(self, msg, label="", op="", short=""):
        super().__init__(msg)
        self.label, self.op, self.short = label, op, short


AI_RULES = (
    "You are one step of a fixed script that runs a saved task on the user's Windows PC. Do only this step's "
    "goal: nothing before or after it, no other app, no other change, no extra checks of things the goal does not "
    "ask about. Use the desk tools (windows, find, elements, read, wait, look{acts}). Actions allowed in this step: "
    "{may}. Text is faster than pictures: use look only when text is not enough. Secrets appear as «secret:NAME»; "
    "never try to read or reveal them. Answer with the JSON asked for: ok true and the value when the goal is "
    "met exactly; ok false and a short reason in why (it is read aloud to the user) when it is not, "
    "never a guess. "
    "Values from earlier steps: {vars}\r\n\r\nGoal of this step: {goal}")


def minutes(text):
    """Minutes in a duration: '23 h 0 min', '2 days 3 h', '45 min', '1h 20m'; 'expired' is 0. None when there
    is none."""
    t = desk.fold(text or "")
    expired, units = _durations()
    if expired.search(t):
        return 0.0
    total, found = 0.0, False
    for m in units.finditer(t):
        n = float(m.group(1).replace(",", "."))
        found = True
        total += n * (1440 if m.group("d") else 60 if m.group("h") else 1)
    return total if found else None


_DURATIONS = {}


def _durations():
    """The expiry words and the day / hour / minute units of Aurora's language (folded, from the pack)."""
    L = lang.L()
    if L.code not in _DURATIONS:
        _DURATIONS[L.code] = (
            re.compile(rf"\b(?:{L.pattern('duration_expired')})\b"),
            re.compile(rf"(\d+(?:[.,]\d+)?)\s*(?:(?P<d>{L.pattern('duration_day')})|"
                       rf"(?P<h>{L.pattern('duration_hour')})|(?P<m>{L.pattern('duration_minute')}))"))
    return _DURATIONS[L.code]


def fold_in(needle, hay):
    return desk.fold(needle) in desk.fold(hay)


def _item_text(x):
    """A loop item as one line on the screen: a text, or an object's name / title."""
    if isinstance(x, dict):
        x = x.get("name") or x.get("title") or json.dumps(x, ensure_ascii=False)
    return str(x)[:120]


def uses_screen(script):
    """Whether a script needs the mouse or the keyboard (and so the input lock)."""
    def walk(steps):
        for s in steps:
            if s["do"] in SCREEN_OPS or (s["do"] == "hover" and not s.get("tab")):
                return True
            if s["do"] == "each" and walk(s["steps"]):
                return True
        return False
    return walk(script.get("steps") or [])


# The page's own copy button, clicked in the background: what it would put on the clipboard is caught on its way
# (the page's navigator.clipboard.writeText, wrapped for that click) and given back here; the clipboard is untouched.
_COPY_JS = r"""
const want = args.button.trim().toLowerCase(), name = args.near.trim().toLowerCase();
let best = null, depth = 99;
for (const b of document.querySelectorAll("button, [role=button], a")) {
  if ((b.innerText || b.getAttribute("aria-label") || "").trim().toLowerCase() !== want) continue;
  if (!name) { best = b; break; }
  let p = b;
  for (let i = 0; i < 8 && p; i++, p = p.parentElement) {
    if ((p.innerText || "").toLowerCase().includes(name)) { if (i < depth) { best = b; depth = i; } break; }
  }
}
if (!best) return {error: "no " + args.button + " button" + (name ? " in the row of " + args.near : "")};
const w = window.wrappedJSObject, clip = w.navigator.clipboard;
let got = null;
const orig = clip.writeText;
clip.writeText = exportFunction((v) => { got = String(v); return w.Promise.resolve(); }, window);
try {
  best.click();
  for (let i = 0; i < 80 && got === null; i++) await new Promise((r) => setTimeout(r, 100));
} finally { clip.writeText = orig; }
return got === null ? {error: "the button gave nothing to copy"} : {value: got};
"""


def web_copy(tab, button, near=""):
    import browserclient
    try:
        r = browserclient.call("script", 30, tab=tab, code=_COPY_JS, args={"button": button, "near": near}).get("result") or {}
    except browserclient.BrowserError as e:
        raise ScriptError(f"the browser extension: {e}") from None
    if r.get("error") or not r.get("value"):
        raise ScriptError(r.get("error") or "nothing copied")
    return r["value"]


def programs():
    """The programs scripts may run, listed by the user in <app home>/script-programs.json
    ({name: {"exe": path, "args": [...]}}): a script names one, it can never give a command of its own."""
    try:
        progs = json.loads((desk_home() / "script-programs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(progs, dict):
        return {}
    return {k: v for k, v in progs.items() if isinstance(v, dict) and isinstance(v.get("exe"), str)
            and all(isinstance(a, str) for a in v.get("args") or [])}


def run_child(cmd, timeout, stopped=lambda: False, **kw):
    """subprocess.run that the user's STOP ends at once: the child and its children are killed (an ai step's
    Claude kept clicking for 30 s after STOP, 2026-11-21). -> CompletedProcess; Stop when stopped."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **kw)
    end = time.time() + timeout
    while True:
        try:
            out, err = proc.communicate(timeout=0.3)
            return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        except subprocess.TimeoutExpired:
            pass
        if stopped() or time.time() > end:
            import system
            system.kill_tree(proc)
            proc.communicate()
            if stopped():
                raise Stop("stopped by the user")
            raise subprocess.TimeoutExpired(cmd, timeout)


def run_program(name, timeout=90, stopped=lambda: False):
    prog = programs().get(name)
    if not prog:
        raise ScriptError(f"no program {name!r} in script-programs.json (known: {sorted(programs())})")
    path = os.path.expandvars(os.path.expanduser(prog["exe"]))
    if not os.path.isfile(path):
        raise ScriptError(f"{name}: {path} is not there")
    t0 = time.time()
    try:
        r = run_child([path, *(prog.get("args") or [])], timeout, stopped, text=True, encoding="utf-8",
                      errors="replace", cwd=os.path.dirname(path), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ScriptError(f"{name} took over {timeout:.0f} s") from None
    if r.returncode != 0:
        last = ((r.stderr or r.stdout or "").strip().splitlines() or [""])[-1][:160]
        raise ScriptError(f"{name} ended with exit {r.returncode}" + (f": {last}" if last else ""))
    return f"{name} done ({time.time() - t0:.1f} s)"


class Runner:
    """One run of a script. notify(event) gets each step for the live view; secret(name) types a vault
    value into the focused field; lock(session) hands the mouse and keyboard lock to a session."""

    def __init__(self, script, params, notify, secret, ai_env, call_plugin=None, show=None, hide=None, dry=False):
        self.s, self.notify, self.secret, self.ai_env = script, notify, secret, ai_env
        self.dry = dry              # a trial: the steps that act are only listed (ACTS)
        self.would = 0              # how many steps a trial left out
        # show(panel) / hide(panel id): Aurora's screen (the plugin kit's p.show / p.hide); None: no screen here
        self._show, self._hide = show, hide
        self.panels = {}            # show id -> its step (the blocks are filled again after every step)
        self.loops = {}             # list name -> {"items", "state", "note", "cur"}: what items / count show
        self.step_label = ""        # the step running now (the current item's note)
        self._pending = {}          # panel id -> the newest filled panel not sent yet (None: hide it)
        self._send_lock = threading.Lock()
        self._wake = threading.Event()
        self._sender = None
        # call_plugin(plugin, tool, args, timeout, secret_args) -> the tool's result, through the app, which checks
        # that the tool is one of the plugin's script tools and that only its secret fields got secret values
        self.call_plugin = call_plugin
        self.vars = dict(params)
        self.said = None
        self.started = time.time()
        self.done = 0
        self.skipped = []
        self.stopped = False
        self.failed = None          # {"step", "label", "reason", "why"} of the step that stopped the run
        self.log = []               # every step with its time, kept as the run's trace (task_steps reads it)
        self.ai_session = None

    def fill(self, val):
        if not isinstance(val, str):
            return val

        def sub(m):
            v = self.vars.get(m.group(1))
            if m.group(2):
                v = v.get(m.group(2)) if isinstance(v, dict) else None
            return "" if v is None else str(v) if not isinstance(v, (list, dict)) else json.dumps(v, ensure_ascii=False)
        return VAR_RE.sub(sub, val)

    def run(self):
        self.auto_panel()
        try:
            self.steps(self.s["steps"], "")
        except Stop as e:
            return {"ok": False, "error": str(e), **self.summary()}
        finally:
            self.finish_screen()
        return {"ok": True, **self.summary()}

    # the screen ------------------------------------------------------------------------------------------------

    def auto_panel(self):
        """A script with loops and no show step of its own shows their progress anyway: every fast task shows what
        it does without the one who wrote it having to remember."""
        lists = []

        def walk(steps):
            for s in steps:
                if s["do"] in ("show", "hide"):
                    return True
                if s["do"] == "each":
                    if s["list"] not in lists:
                        lists.append(s["list"])
                    if walk(s["steps"]):
                        return True
            return False
        if self._show is None or walk(self.s["steps"]) or not lists:
            return
        blocks = [b for name in lists[:3] for b in ({"count": name}, {"items": name})]
        self.panels["run"] = {"do": "show", "blocks": blocks}
        self.refresh()

    def panel_id(self, sid):
        return f"{self.s['name'][:23]}.{sid}"

    def render(self, sid):
        """A show step's panel with the values of now, or None when it has nothing to show (e.g. an empty loop)."""
        step = self.panels[sid]
        blocks = []
        for b in step["blocks"]:
            kind, val = next(iter(b.items()))
            if kind not in ("items", "count"):
                blocks.append(self.fill_deep(b))
                continue
            lp = self.loops.get(val)
            if lp is None:                          # the loop has not started: every item still to do
                items = self.vars.get(val)
                if not isinstance(items, list):
                    continue
                lp = {"items": [_item_text(x) for x in items], "state": [""] * len(items),
                      "note": [""] * len(items), "cur": None}
            n = len(lp["items"])
            if not n:
                continue
            if kind == "count":
                fin, bad = sum(1 for x in lp["state"] if x), lp["state"].count("failed")
                blocks.append({"progress": {"value": fin / n, "label": f"{fin}/{n}" + (f" · {bad} ✗" if bad else ""),
                                            "tone": "bad" if bad else "ok" if fin == n else None}})
                continue
            blocks += self.rows(lp)
        if not blocks:
            return None
        return {"id": self.panel_id(sid), "title": self.fill(step.get("title") or "") or self.s.get("title"),
                "icon": step.get("icon") or "pc", "keep": True, "blocks": blocks}

    def rows(self, lp):
        """The items block: a list of a few rows (SHOW_ROWS) and, at the end, a line for the skipped ones."""
        n, state = len(lp["items"]), lp["state"]
        running = lp["cur"] is not None or not all(state)
        if n <= SHOW_ROWS:
            idx, rest = list(range(n)), []
        elif running:
            # the one finished last above the one running now (its reason stays readable a moment), the next below
            at = lp["cur"] if lp["cur"] is not None else next((i for i, x in enumerate(state) if not x), n - 1)
            start = max(0, min(at - 1, n - SHOW_ROWS))
            idx, rest = list(range(start, start + SHOW_ROWS)), []
        else:
            shown = [i for i in range(n) if state[i] == "failed"] + [i for i in range(n) if state[i] == "done"]
            idx = sorted(shown[:SHOW_ROWS - 1])          # the line for the rest takes a row's place
            rest = [i for i in range(n) if i not in idx]
        out = []
        if idx:
            out.append({"list": {
                "items": [lp["items"][i] for i in idx],
                "notes": [lp["note"][i] or (self.step_label if lp["cur"] == i else "") for i in idx],
                **{k: [j for j, i in enumerate(idx) if state[i] == k] for k in ("done", "failed", "skipped")},
                "current": idx.index(lp["cur"]) if lp["cur"] in idx else None}})
        if rest:
            groups = {}
            for i in rest:
                why = lp["note"][i].split(":")[0] if state[i] == "skipped" else ""
                groups.setdefault((state[i], why), []).append(i)
            parts = []
            for (st, why), ii in groups.items():
                word = {"skipped": "–", "done": "✓", "failed": "✗"}.get(st, "")
                parts.append(f"{word} {len(ii)} · {why}" if why else f"{word} {len(ii)}")
            out.append({"text": {"value": "   ".join(parts), "size": "small"}})
        return out

    def fill_deep(self, v):
        if isinstance(v, str):
            return self.fill(v)
        if isinstance(v, list):
            return [self.fill_deep(x) for x in v]
        if isinstance(v, dict):
            return {k: self.fill_deep(x) for k, x in v.items()}
        return v

    def refresh(self):
        """Fill the shown panels again; a thread sends them, at most once a second, so the script never waits."""
        if not self.panels or self._show is None:
            return
        with self._send_lock:
            for sid in self.panels:
                self._pending[self.panel_id(sid)] = self.render(sid) or False
        if self._sender is None:
            self._sender = threading.Thread(target=self._send_loop, daemon=True, name="script-screen")
            self._sender.start()
        self._wake.set()

    def _send_loop(self):
        while True:
            self._wake.wait()
            self._wake.clear()
            self._send()
            time.sleep(SHOW_EVERY_S)

    def _send(self):
        with self._send_lock:
            pending, self._pending = self._pending, {}
            for pid, panel in pending.items():
                try:
                    if panel is None:
                        self._hide(pid)
                    elif panel:
                        self._show(panel)
                except Exception:           # noqa: BLE001  (the screen is extra: a run never stops for it)
                    pass

    def finish_screen(self):
        """The run is over: its panels get their last state at once and go after a while (stay: they wait for ✕)."""
        if self._show is None:
            return
        self.step_label = ""
        for lp in self.loops.values():
            lp["cur"] = None
        with self._send_lock:
            for sid in self.panels:
                self._pending[self.panel_id(sid)] = self.render(sid) or False
        self._send()
        gone = [self.panel_id(sid) for sid, st in self.panels.items() if not st.get("stay")]
        if gone and self._hide is not None:
            t = threading.Timer(SHOW_LINGER_S, lambda: [self._hide_quiet(pid) for pid in gone])
            t.daemon = True
            t.start()

    def _hide_quiet(self, pid):
        try:
            self._hide(pid)
        except Exception:               # noqa: BLE001
            pass

    def summary(self):
        return {"steps_done": self.done, "seconds": round(time.time() - self.started), "skipped": self.skipped,
                "say": self.said, "failed": self.failed, **({"dry": True, "not_done": self.would} if self.dry else {})}

    def steps(self, steps, path):
        for i, s in enumerate(steps, 1):
            if self.stopped:
                raise Stop("stopped by the user")
            if time.time() - self.started > MAX_RUN_S:
                raise Stop(f"the run took over {MAX_RUN_S // 60} minutes")
            where = f"{path}{i}"
            label = s.get("label") or lang.t(LABELS[s["do"]])       # spoken when the run stops here
            t0 = time.time()
            if s["do"] != "each":
                self.step_label = label
                self.refresh()
            self.ai_session = None
            entry = {"i": where, "do": s["do"], "label": label, "at": round(t0 - self.started, 1)}
            if s.get("when") and not self.holds(s["when"]):
                entry.update(s=round(time.time() - t0, 1), ok=True, detail="condition not met, skipped")
                self.log.append(entry)
                self.notify({"label": label, "detail": f"{where}. not needed, skipped", "s": entry["s"]})
                continue
            try:
                detail = self.one(s, where)
                self.done += 1
                entry.update(s=round(time.time() - t0, 1), ok=True, detail=str(detail)[:200])
                if self.ai_session:
                    entry["ai_session"] = self.ai_session
                if s["do"] != "each":
                    self.log.append(entry)
                self.notify({"label": label, "detail": f"{where}. {detail}"[:300], "s": round(time.time() - t0, 1)})
            except (desk.DeskError, ScriptError, Skip) as e:
                if isinstance(e, Skip):
                    raise
                mode = s.get("on_fail", "stop")
                entry.update(s=round(time.time() - t0, 1), ok=False, error=str(e)[:300], on_fail=mode)
                if self.ai_session:
                    entry["ai_session"] = self.ai_session
                self.log.append(entry)
                self.notify({"label": label, "detail": f"{where}. failed: {e}"[:300], "failed": True})
                if mode == "skip" and "." in where:
                    raise Skip(f"step {where}: {e}", label, s["do"], getattr(e, "short", ""))
                if mode == "continue":
                    continue
                self.failed = {"step": where, "label": label, "reason": str(e), "why": getattr(e, "why", None)}
                raise Stop(f"step {where} ({label}): {e}")
            except Stop:
                raise
            except Exception as e:                       # a bug or a COM failure: never improvise around it
                entry.update(s=round(time.time() - t0, 1), ok=False, error=f"{type(e).__name__}: {e}"[:300])
                self.log.append(entry)
                self.failed = {"step": where, "label": label, "reason": f"{type(e).__name__}: {e}", "why": None}
                raise Stop(f"step {where} ({label}): {type(e).__name__}: {e}")

    def holds(self, when):
        """A step's condition: the window is open, or the text is in it; reversed with not."""
        w = {k: self.fill(v) for k, v in when.items()}
        try:
            if w.get("text"):
                present = bool(desk.find(w["text"], w.get("window"), limit=1)["found"])
            else:
                present = desk.match_window(w["window"]) is not None
        except desk.DeskError:
            present = False
        return present != bool(w.get("not"))

    def one(self, s, where):
        if self.dry and acts(s):
            self.would += 1
            if s.get("save"):
                self.vars[s["save"]] = None
            return "trial: not done"
        op, f = s["do"], {k: self.fill(v) for k, v in s.items()}
        if op == "focus":
            return desk.focus(f["app"])["title"]
        if op == "tab":
            return desk.tab(f.get("match"), f.get("url"), f.get("browser") or None)["tab"]
        if op == "click":
            r = desk.click(f["text"], f.get("window"), f.get("role"), int(f.get("nth") or 1), f.get("button") or "left",
                           bool(f.get("double")), exact=bool(f.get("exact")), near=f.get("near"))
            return r["clicked"].get("name") or f["text"]
        if op == "type":
            desk.type_text(f["text"], bool(f.get("enter")), bool(f.get("clear")))
            return f"{len(f['text'])} characters"
        if op == "secret":
            self.secret(f["name"])
            if f.get("enter"):
                desk.key("enter")
            return f"«secret:{f['name']}»"
        if op == "key":
            desk.key(f["keys"], int(f.get("times") or 1))
            return f["keys"]
        if op == "wait":
            r = desk.wait_text(f["text"], f.get("window"), float(f.get("timeout") or 30), bool(f.get("gone")))
            return f"{f['text']} ({r['after_s']} s)"
        if op == "hover":
            r = None
            if f.get("tab"):
                # in the background through the browser extension: no mouse, the browser stays where it is
                import browserclient
                try:
                    r = browserclient.call("act", 60, tab=f["tab"], action="hover", texts=[f["text"]])["hovered"][0]
                    r = {"error": r["error"]} if r.get("error") else {"text": r.get("appeared") or ""}
                except browserclient.BrowserError:
                    r = None                  # the extension is not there: the screen and the mouse, as before
            if r is None:
                r = desk.hover([f["text"]], f.get("window"))["hovered"][0]
            if r.get("error"):
                raise ScriptError(r["error"])
            if s.get("save"):
                self.vars[s["save"]] = r["text"]
            return r["text"][:200] or "nothing appeared"
        if op == "check" and s.get("var"):
            text = str(self.vars.get(s["var"]) or "")
            if f.get("after"):
                m = re.search(re.escape(f["after"]) + r"\W*(.*)", text, re.I)
                text = m.group(1) if m else ""
            if s.get("max_minutes") is not None:
                mins = minutes(text)
                if mins is None:
                    raise ScriptError(f"no duration in {text[:80]!r}")
                try:
                    limit = float(f["max_minutes"])          # a number, or an input ("{max_minutes}")
                except (TypeError, ValueError):
                    raise ScriptError(f"max_minutes {f['max_minutes']!r} is not a number") from None
                if mins > limit:
                    err = ScriptError(f"{text[:40]} = {mins:.0f} min, more than {limit:.0f} min")
                    err.short = text[:24]           # beside the item on the screen
                    raise err
                return f"{text[:40]} ({mins:.0f} min)"
            want = f.get("expect", "present") == "present"
            if bool(f.get("text")):
                there = fold_in(f["text"], text)
                if there != want:
                    raise ScriptError(f"{f['text']!r} is {'not ' if want else ''}in {s['var']}")
            return text[:80]
        if op == "check":
            hits = desk.find(f["text"], f.get("window"), exact=bool(f.get("exact")), limit=1)["found"]
            want = f.get("expect", "present") == "present"
            if bool(hits) != want:
                raise ScriptError(f"{f['text']!r} is {'not ' if want else ''}there")
            return f"{f['text']} {'present' if want else 'absent'}"
        if op == "tray":
            r = desk.tray(f["icon"], f.get("item"), f.get("button") or "right")
            return f"{r['icon']} > {r.get('item') or ''}"
        if op == "pause":
            time.sleep(float(f["seconds"]))
            return f"{f['seconds']} s"
        if op == "ai":
            value = self.ai(s, f)
            if s.get("save"):
                self.vars[s["save"]] = value
            return json.dumps(value, ensure_ascii=False)[:200] if value is not None else "done"
        if op == "each":
            items = self.vars.get(s["list"])
            if not isinstance(items, list):
                raise ScriptError(f"{s['list']} is not a list")
            lp = self.loops[s["list"]] = {"items": [_item_text(x) for x in items], "state": [""] * len(items),
                                          "note": [""] * len(items), "cur": None}
            for n, item in enumerate(items, 1):
                self.vars[s["as"]] = item
                lp["cur"], t0 = n - 1, time.time()
                try:
                    self.steps(s["steps"], f"{where}.{n}.")
                    lp["state"][n - 1], lp["note"][n - 1] = "done", f"{time.time() - t0:.0f} s"
                except Skip as e:
                    self.skipped.append({"item": item if isinstance(item, str) else json.dumps(item, ensure_ascii=False),
                                         "label": e.label, "why": str(e)[:200]})
                    lp["state"][n - 1] = "skipped" if e.op == "check" else "failed"
                    lp["note"][n - 1] = f"{e.label}: {e.short}" if e.short else e.label
                except Stop:
                    lp["state"][n - 1], lp["note"][n - 1] = "failed", self.step_label
                    raise
                finally:
                    lp["cur"] = None
                    self.refresh()
            return f"{len(items)} items"
        if op == "say":
            self.said = f["text"]
            return f["text"]
        if op == "copy":
            value = web_copy(f["tab"], f["button"], f.get("near") or "")
            self.vars[s["save"]] = value
            return f"{f['button']} copied ({len(value)} characters)"
        if op == "plugin":
            raw = s.get("args") or {}
            r = self.plugin_step(s["plugin"], s["tool"], raw, float(s.get("timeout") or 60))
            if s.get("save"):
                self.vars[s["save"]] = r
            if isinstance(r, dict) and r.get("detail"):
                return r["detail"]
            return json.dumps(r, ensure_ascii=False)[:200] if r is not None else "done"
        if op == "steam":
            # the older form of the Steam plugin's steps
            if s.get("open"):
                tool, raw = "open_page", {"page": s["open"], "wait": s.get("wait"), "timeout": s.get("timeout") or 15}
            elif s.get("not_playing"):
                tool, raw = "not_playing", {}
            else:
                tool, raw = "sign_in", {"login": s["login"], "password": s["password"],
                                        "timeout": s.get("timeout") or 60}
            raw = {k: v for k, v in raw.items() if v is not None}
            r = self.plugin_step("steam", tool, raw, float(raw.get("timeout") or 15) + 30)
            return (r.get("detail") if isinstance(r, dict) else None) or "done"
        if op == "run":
            return run_program(f["program"], float(f.get("timeout") or 90), lambda: self.stopped)
        if op == "show":
            self.panels[s.get("id") or "run"] = s
            self.refresh()
            return "on the screen" if self._show is not None else "no screen here"
        if op == "hide":
            sid = s.get("id") or "run"
            if self.panels.pop(sid, None) is not None and self._hide is not None:
                with self._send_lock:
                    self._pending[self.panel_id(sid)] = None
                self._wake.set()
            return "off the screen"
        raise ScriptError(f"unknown step {op}")

    def plugin_step(self, plugin, tool, raw, timeout):
        """A plugin's script tool with the step's args filled in. The args filled from a secret value (_x) are
        named, so the app can check that the tool declares them secret."""
        if self.call_plugin is None:
            raise ScriptError("plugin steps cannot run here")
        args = {k: self.fill(v) for k, v in raw.items()}
        secret = sorted(k for k, v in raw.items() if isinstance(v, str)
                        and any(m.group(1).startswith(HIDDEN) for m in VAR_RE.finditer(v)))
        try:
            return self.call_plugin(plugin, tool, args, min(timeout, 300), secret)
        except ScriptError:
            raise
        except Exception as e:      # noqa: BLE001  (the plugin's own error, or the app refusing the call)
            msg = str(e)
            if "is not running" in msg or "script tool" in msg:
                msg = lang.t("The {plugin} plugin is not installed or not running.", plugin=plugin) + f" ({msg[:150]})"
            raise ScriptError(msg[:300]) from None

    def ai(self, s, f):
        """The model for one step, boxed in: the desk tools only, the listed actions only, a JSON answer."""
        may = [a for a in s.get("may") or [] if a in AI_ACTIONS]
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}, "why": {"type": "string"},
                                                    **({"value": s["returns"]} if s.get("returns") else {})},
                  "required": ["ok"] + (["value"] if s.get("save") else [])}
        visible = {k: v for k, v in self.vars.items() if not k.startswith(HIDDEN)}
        prompt = AI_RULES.format(acts=", " + ", ".join(may) if may else "", may=", ".join(may) or "none (only look)",
                                 vars=json.dumps(visible, ensure_ascii=False)[:3000], goal=f["goal"])
        blocked = [f"mcp__desk__{a}" for a in AI_ACTIONS if a not in may]
        e = self.ai_env
        if not e.get("claude"):
            raise ScriptError(e.get("claude_error") or "Claude Code is not installed on this PC")
        argv = e["claude"] if isinstance(e["claude"], list) else [e["claude"]]    # program (and script) to run
        session = self.ai_session = str(uuid.uuid4())
        cmd = [*argv, "-p", prompt, "--session-id", session, "--output-format", "json",
               "--json-schema", json.dumps(schema), "--model", e["model"], "--tools", "",
               "--strict-mcp-config", "--mcp-config", e["desk_mcp"], "--settings", e["settings"],
               "--permission-mode", "bypassPermissions"]
        if blocked:
            cmd += ["--disallowedTools", ",".join(blocked)]
        e["lock"](session)                  # the step's own session may use the mouse and keyboard now
        try:
            r = run_child(cmd, float(s.get("timeout") or 120), lambda: self.stopped, text=True, encoding="utf-8",
                          cwd=e["cwd"], env=e["env"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ScriptError(f"the ai step took over {s.get('timeout') or 120} s")
        finally:
            e["lock"](None)                 # back to the script
        try:
            out = json.loads(r.stdout or "{}")
        except ValueError:
            raise ScriptError(f"the ai step gave no answer ({(r.stderr or '')[:200]})")
        ans = out.get("structured_output")
        if not isinstance(ans, dict):
            raise ScriptError(f"the ai step did not answer in the asked shape: {str(out.get('result'))[:200]}")
        if not ans.get("ok"):
            raise AIRefused(ans.get("why") or lang.t("gave no reason"))
        return ans.get("value")
