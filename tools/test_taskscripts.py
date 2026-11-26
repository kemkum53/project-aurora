"""Saved-task scripts (pc/taskscripts.py): the checks that keep a script inside its rules, and a run with the
desk helpers replaced, so nothing touches the screen. Run from pc/: python ../tools/test_taskscripts.py"""

import json
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, os.getcwd())
os.environ["AURORA_HOME"] = tempfile.mkdtemp()
import taskscripts  # noqa: E402
import desk  # noqa: E402
import lang  # noqa: E402

lang.set_code("en", save=False)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # Turkish cases on a cp1252 console

fails = 0


def check(name, got, want=True):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else f"-> {got!r}")


def rejects(script, part):
    try:
        taskscripts.validate(script)
        return False
    except taskscripts.ScriptError as e:
        return part in str(e) or str(e)


GOOD = {
    "name": "price-board-token", "title": "Price Board token", "note": "Tasks/Price Board Weekly Sync",
    "params": {"accounts": {"type": "list", "description": "account names"}},
    "steps": [
        {"do": "tab", "match": "price board", "url": "https://prices.example.com/#board"},
        {"do": "ai", "goal": "Read the rows", "returns": {"type": "array"}, "save": "rows"},
        {"do": "each", "list": "accounts", "as": "acc", "steps": [
            {"do": "focus", "app": "Steam"},
            {"do": "click", "text": "{acc}", "window": "Zen"},
            {"do": "check", "text": "Stop", "window": "Steam", "expect": "absent", "on_fail": "skip"},
            {"do": "type", "text": "{acc}", "enter": True},
            {"do": "wait", "text": "LIBRARY", "window": "Steam", "timeout": 60},
            {"do": "tray", "icon": "Price Board Sync", "item": "Update now"}]},
        {"do": "say", "text": "Done: {accounts}"}]}

check("a good script passes", taskscripts.validate(GOOD)["name"], "price-board-token")
check("unknown op", rejects({**GOOD, "steps": [{"do": "shell", "cmd": "del x"}]}, "'do' must be one of"))
check("unknown field on a step", rejects({**GOOD, "steps": [{"do": "focus", "app": "x", "run": "y"}]}, "unknown fields"))
check("unknown top field", rejects({**GOOD, "code": "x"}, "unknown fields"))
check("undeclared variable", rejects({**GOOD, "steps": [{"do": "type", "text": "{password}"}]}, "{password}"))
check("variable of a loop outside it", rejects({**GOOD, "steps": [GOOD["steps"][2], {"do": "type", "text": "{acc}"}]},
                                               "{acc}"))
check("ai may only list actions", rejects({**GOOD, "steps": [{"do": "ai", "goal": "x", "may": ["PowerShell"]}]},
                                          "may lists only"))
check("ai save needs returns", rejects({**GOOD, "steps": [{"do": "ai", "goal": "x", "save": "v"}]}, "save needs returns"))
check("long pause", rejects({**GOOD, "steps": [{"do": "pause", "seconds": 60}]}, "0-10 seconds"))
check("long wait", rejects({**GOOD, "steps": [{"do": "wait", "text": "x", "timeout": 999}]}, "at most 180"))
check("url must be http", rejects({**GOOD, "steps": [{"do": "tab", "url": "file:///c:/x"}]}, "full http"))
check("bad name", rejects({**GOOD, "name": "Price Board!"}, "name:"))
check("bool is not a number", rejects({**GOOD, "steps": [{"do": "key", "keys": "enter", "times": True}]}, "wrong type"))
check("each over an unknown list", rejects({**GOOD, "steps": [{"do": "each", "list": "nope", "as": "x", "steps": []}]},
                                           "is not an input"))

# storage: versions kept
s1 = taskscripts.save(GOOD)
s2 = taskscripts.save({**GOOD, "title": "v2"})
check("versions count up", (s1["version"], s2["version"]), (1, 2))
check("old version kept", (taskscripts.folder() / "price-board-token.v1.json.bak").exists())
check("listed", [s["name"] for s in taskscripts.all_scripts()], ["price-board-token"])

# a run, with the desk replaced
calls = []


class Fake:
    def __init__(self, game_on=("bad",)):
        self.game_on = game_on

    def focus(self, app, **k):
        calls.append(("focus", app))
        return {"title": app}

    def tab(self, match, url, browser):
        calls.append(("tab", match))
        return {"tab": "Price Board"}

    def click(self, text, window, *a, **k):
        calls.append(("click", text))
        return {"clicked": {"name": text}}

    def type_text(self, text, enter=False, clear=False):
        calls.append(("type", text, enter))
        return {}

    def key(self, keys, times=1):
        calls.append(("key", keys))
        return {}

    def wait_text(self, text, window, timeout, gone):
        calls.append(("wait", text))
        return {"after_s": 0.1}

    def find(self, text, window=None, limit=1, **k):
        acc = runner.vars.get("acc")
        return {"found": [{"name": text}] if acc in self.game_on else []}

    def tray(self, icon, item, button):
        calls.append(("tray", item))
        return {"icon": icon, "item": item}


fake = Fake()
for fn in ("focus", "tab", "click", "type_text", "key", "wait_text", "find", "tray"):
    setattr(desk, fn, getattr(fake, fn))

events = []
runner = taskscripts.Runner(taskscripts.validate(GOOD), {"accounts": ["good", "bad", "good2"]}, events.append,
                      lambda n: None, None)
runner.ai = lambda s, f: [{"name": "good"}]
out = runner.run()
check("run ok", out["ok"])
check("ai value saved", runner.vars["rows"], [{"name": "good"}])
check("an item that fails a skip-check is skipped", len(out["skipped"]), 1)
check("skipped item typed nothing after the check", ("type", "bad", True) in calls, False)
check("other items done", [c for c in calls if c[0] == "type"], [("type", "good", True), ("type", "good2", True)])
check("say filled", out["say"], 'Done: ["good", "bad", "good2"]')

# a failing step stops everything after it
calls.clear()


def broken(*a, **k):
    raise desk.DeskError("no window matches 'Steam'")


desk.focus = broken
runner = taskscripts.Runner(taskscripts.validate(GOOD), {"accounts": ["good"]}, events.append, lambda n: None, None)
runner.ai = lambda s, f: []
out = runner.run()
check("failure stops the run", out["ok"], False)
check("failure names the step", "step 3.1.1" in out["error"] and "Steam" in out["error"], True)
check("nothing after the failed step", [c for c in calls if c[0] in ("click", "type", "tray")], [])

# the user stops it
desk.focus = fake.focus
runner = taskscripts.Runner(taskscripts.validate(GOOD), {"accounts": ["good"]}, events.append, lambda n: None, None)
runner.ai = lambda s, f: []
runner.stopped = True
check("stop before the next step", runner.run()["error"], "stopped by the user")

# when: a step that runs only if a window is open; near on click; the run log; skipped items named
check("when validates", taskscripts.validate({**GOOD, "steps": [{"do": "key", "keys": "esc", "when": {"window": "Sign in"}}]})
      ["name"], "price-board-token")
check("bad when", rejects({**GOOD, "steps": [{"do": "key", "keys": "esc", "when": {"title": "x"}}]}, "when is"))
check("near validates", taskscripts.validate({**GOOD, "steps": [{"do": "click", "text": "ID", "near": "{accounts}"}]})["name"],
      "price-board-token")
desk.match_window = lambda name, wins=None: {"title": "Sign in to Steam"} if "sign in" in name.lower() else None
calls.clear()
runner = taskscripts.Runner(taskscripts.validate({**GOOD, "steps": [
    {"do": "key", "keys": "f1", "label": "only when signed out", "when": {"window": "Sign in to Steam"}},
    {"do": "key", "keys": "f2", "label": "only when signed in", "when": {"window": "Sign in to Steam", "not": True}},
    {"do": "each", "list": "accounts", "as": "acc", "steps": [
        {"do": "check", "text": "STOP", "window": "Steam", "expect": "absent", "on_fail": "skip",
         "label": "Game running"}]}]}), {"accounts": ["good", "bad"]}, events.append, lambda n: None, None)
out = runner.run()
check("when: ran the step whose window is open", ("key", "f1") in calls)
check("when: skipped the other", ("key", "f2") in calls, False)
check("skipped item named with the deciding step", out["skipped"][0]["item"] + "/" + out["skipped"][0]["label"],
      "bad/Game running")
check("run log has every step", [x["label"] for x in runner.log][:2], ["only when signed out", "only when signed in"])
check("run log marks the skip check failed", [x["ok"] for x in runner.log if x["do"] == "check"], [True, False])

# Turkish (language pack tr, cases in packages/lang/tests/fixtures/tr_pc.json): an ai step whose goal acts needs
# "may"; a run that stops says the step's name in the user's language
FIXTURE = json.loads((pathlib.Path(__file__).resolve().parents[1] / "packages" / "lang" / "tests" / "fixtures" / "tr_pc.json")
                     .read_text(encoding="utf-8"))
lang.set_code("tr", save=False)
for goal, acts in FIXTURE["script_action_goals"]:
    warned = any("(ai)" in w for w in taskscripts.warnings(taskscripts.validate(
        {**GOOD, "steps": [{"do": "ai", "goal": goal}]})))
    check(f"tr: {goal!r} acts", warned, acts)
stop = FIXTURE["script_stop_label"]
desk.click = broken
runner = taskscripts.Runner(taskscripts.validate({**GOOD, "steps": [{"do": stop["op"], "text": "x", "window": "w"}]}),
                            {"accounts": []}, events.append, lambda n: None, None)
out = runner.run()
check("tr: the stopping step is named in Turkish", (out["failed"] or {}).get("label"), stop["label"])
lang.set_code("en", save=False)

# background steps: copy keeps a secret that only a plugin step's secret args may use; steam and run check their fields;
# a script without screen steps takes no input lock
BG = {**GOOD, "steps": [{"do": "each", "list": "accounts", "as": "acc", "steps": [
    {"do": "hover", "text": "{acc}", "tab": "price board", "save": "card"},
    {"do": "copy", "tab": "price board", "button": "ID", "near": "{acc}", "save": "_id"},
    {"do": "copy", "tab": "price board", "button": "Password", "near": "{acc}", "save": "_pw"},
    {"do": "steam", "login": "{_id}", "password": "{_pw}"},
    {"do": "steam", "open": "nav/games/details/1808500", "wait": "ARC Raiders"},
    {"do": "check", "text": "STOP", "window": "Steam", "expect": "absent", "on_fail": "skip"},
    {"do": "run", "program": "mint"}]}]}
check("background script validates", taskscripts.validate(BG)["name"], "price-board-token")
check("background script takes no input lock", taskscripts.uses_screen(BG), False)
check("a screen step takes the lock", taskscripts.uses_screen(GOOD), True)
check("copy must save a secret name", rejects({**GOOD, "steps": [
    {"do": "copy", "tab": "t", "button": "ID", "save": "id"}]}, "starts with _"))
check("a secret cannot be typed or said", rejects({**GOOD, "steps": [
    {"do": "copy", "tab": "t", "button": "ID", "save": "_id"}, {"do": "say", "text": "{_id}"}]}, "secret value"))
check("steam needs login or open", rejects({**GOOD, "steps": [{"do": "steam"}]}, "one of login"))
check("steam login needs password", rejects({**GOOD, "steps": [{"do": "steam", "login": "x"}]}, "needs password"))

# The Steam steps are the Steam plugin's script tools now (store/pc/steam): the runner hands them to call_plugin
# (the app checks them), with the args that hold a secret value named.
signed, plugin_calls = [], []
SCRIPT_TOOLS = {("steam", "sign_in"): {"login", "password"}, ("steam", "open_page"): set(),
                ("steam", "not_playing"): set(), ("demo", "count"): set()}


def call_plugin(plugin, tool, args, timeout, secret_args):
    """What the app does (agent.host_request): only script tools, secret values only in their secret fields."""
    plugin_calls.append((plugin, tool, sorted(args), secret_args))
    if (plugin, tool) not in SCRIPT_TOOLS:
        raise RuntimeError(f"{tool} is not a script tool of plugin '{plugin}'")
    if set(secret_args) - SCRIPT_TOOLS[(plugin, tool)]:
        raise PermissionError(f"{plugin}_{tool} takes no secret value in {secret_args}")
    if tool == "sign_in":
        signed.append((args["login"], args["password"]))
        return {"ok": True, "account": 1, "detail": "signed in (account 1, 0.1 s)"}
    if tool == "count":
        return {"ok": True, "n": len(args.get("text") or "")}
    return {"ok": True, "detail": "done"}


taskscripts.web_copy = lambda tab, button, near="": {"ID": "login-" + near, "Password": "pw-" + near}[button]
taskscripts.run_program = lambda name, timeout=90, stopped=None: calls.append(("run", name)) or f"{name} done"
desk.find = lambda text, window=None, limit=20, **k: {"found": [{"name": "STOP"}] if text == "STOP" and
                                                     window == "Steam" and signed[-1][0] == "login-busy" else []}
import browserclient  # noqa: E402
browserclient.call = lambda op, timeout=40, **a: {"hovered": [{"appeared": "Token 10 dk"}]}
calls.clear()
runner = taskscripts.Runner(taskscripts.validate(BG), {"accounts": ["free", "busy"]}, events.append, lambda n: None, None,
                            call_plugin)
out = runner.run()
check("background run ok", out["ok"])
check("steam got each account's own login", signed, [("login-free", "pw-free"), ("login-busy", "pw-busy")])
check("the older steam step goes to the plugin, its secret args named",
      plugin_calls[0], ("steam", "sign_in", ["login", "password", "timeout"], ["login", "password"]))
check("account in play elsewhere skipped, no mint", ([c for c in calls if c[0] == "run"], [s["item"] for s in out["skipped"]]),
      ([("run", "mint")], ["busy"]))
check("secrets not in the run log", any("pw-" in json.dumps(x) or "login-" in json.dumps(x) for x in runner.log), False)

# plugin steps: a plugin's script tool; a secret value only in its args (the app checks the tool declares it secret)
PL = {**GOOD, "steps": [
    {"do": "copy", "tab": "t", "button": "Password", "near": "x", "save": "_pw"},
    {"do": "plugin", "plugin": "steam", "tool": "sign_in", "args": {"login": "me", "password": "{_pw}"},
     "timeout": 90},
    {"do": "plugin", "plugin": "demo", "tool": "count", "args": {"text": "hello"}, "save": "counted"},
    {"do": "say", "text": "{counted.n} letters"}]}
check("plugin steps validate", taskscripts.validate(PL)["name"], "price-board-token")
check("a plugin step needs plugin and tool", rejects({**GOOD, "steps": [{"do": "plugin", "plugin": "steam"}]},
                                                      "'tool' is required"))
check("a plugin id is checked", rejects({**GOOD, "steps": [{"do": "plugin", "plugin": "../x", "tool": "t"}]},
                                        "plugin id"))
check("a secret outside a plugin step's args is refused", rejects({**GOOD, "steps": [
    {"do": "copy", "tab": "t", "button": "ID", "save": "_id"},
    {"do": "plugin", "plugin": "steam", "tool": "{_id}"}]}, "secret value"))
check("a plugin step's timeout is limited", rejects({**GOOD, "steps": [
    {"do": "plugin", "plugin": "steam", "tool": "sign_in", "timeout": 999}]}, "at most 300"))
signed.clear()
plugin_calls.clear()
runner = taskscripts.Runner(taskscripts.validate(PL), {}, events.append, lambda n: None, None, call_plugin)
out = runner.run()
check("plugin steps run, the saved result is used", (out["ok"], out.get("say")), (True, "5 letters"))
check("only the secret arg is named secret", plugin_calls[0][3], ["password"])
check("the plugin step's secret is not in the run log", any("pw-x" in json.dumps(x) for x in runner.log), False)
BAD = {**GOOD, "steps": [{"do": "copy", "tab": "t", "button": "Password", "near": "x", "save": "_pw"},
                         {"do": "plugin", "plugin": "demo", "tool": "count", "args": {"text": "{_pw}"}}]}
out = taskscripts.Runner(taskscripts.validate(BAD), {}, events.append, lambda n: None, None, call_plugin).run()
check("a secret into a field the tool does not declare secret stops the run",
      (out["ok"], "takes no secret value" in json.dumps(out.get("failed"))), (False, True))
out = taskscripts.Runner(taskscripts.validate({**GOOD, "steps": [{"do": "plugin", "plugin": "nope", "tool": "x"}]}),
                         {}, events.append, lambda n: None, None, call_plugin).run()
check("a plugin that is not installed: a clear reason", "not a script tool" in json.dumps(out.get("failed")), True)
out = taskscripts.Runner(taskscripts.validate(PL), {}, events.append, lambda n: None, None).run()
check("no call_plugin (an older app): the step fails, no crash", out["ok"], False)

# show: the run's panel on the screen, each item marked as it finishes
SHOWN = {**GOOD, "steps": [
    {"do": "show", "title": "Token · {who}", "blocks": [{"count": "accounts"}, {"items": "accounts"},
                                                       {"text": "for {who}"}]},
    {"do": "each", "list": "accounts", "as": "acc", "steps": [
        {"do": "check", "text": "Stop", "window": "Steam", "expect": "absent", "on_fail": "skip",
         "label": "In a game"},
        {"do": "click", "text": "{acc}", "window": "Zen", "on_fail": "skip", "label": "Sign in"}]}],
    "params": {"accounts": {"type": "list"}, "who": {"type": "text"}}}
check("show passes", taskscripts.validate(SHOWN)["name"], "price-board-token")
check("show: an unknown block", rejects({**SHOWN, "steps": [{"do": "show", "blocks": [{"buttons": ["x"]}]}]},
                                        "one of"))
check("show: items of an unknown list", rejects({**SHOWN, "steps": [{"do": "show", "blocks": [{"items": "nope"}]}]},
                                                "is not a list input"))
check("show: a secret value never on the screen",
      rejects({**SHOWN, "steps": [{"do": "copy", "tab": "t", "button": "ID", "save": "_id"},
                                  {"do": "show", "blocks": [{"text": "{_id}"}]}]}, "never on the screen"))
check("show: an unknown value in a block", rejects({**SHOWN, "steps": [{"do": "show", "blocks": [{"text": "{x}"}]}]},
                                                   "{x}"))
check("show is not a screen op", taskscripts.uses_screen(taskscripts.validate({**SHOWN, "steps": SHOWN["steps"][:1]})),
      False)

shown, hidden = [], []
taskscripts.SHOW_EVERY_S = 0
real_click, real_find = desk.click, desk.find


def click(text, window, *a, **k):
    if text == "broken":
        raise desk.DeskError("no such row")
    return {"clicked": {"name": text}}


desk.click = click
desk.find = lambda text, window=None, limit=1, **k: {"found": [{"name": text}] if runner.vars.get("acc") == "bad" else []}
runner = taskscripts.Runner(taskscripts.validate(SHOWN), {"accounts": ["good", "bad", "broken"], "who": "Kemal"},
                            events.append, lambda n: None, None, show=shown.append, hide=hidden.append)
renders, render = [], runner.render
runner.render = lambda sid: renders.append(render(sid)) or renders[-1]
out = runner.run()
desk.click, desk.find = real_click, real_find
last = shown[-1]
blocks = dict((next(iter(b)), b[next(iter(b))]) for b in last["blocks"])
check("show: filled again while running", len(renders) >= 6, True)
check("show: the last state was sent", shown[-1] == renders[-1], True)
check("show: title filled", last["title"], "Token · Kemal")
check("show: id is the script's", last["id"], "price-board-token.run")
check("show: kept on the side", last["keep"], True)
check("show: items marked", (blocks["list"]["done"], blocks["list"]["skipped"], blocks["list"]["failed"]),
      ([0], [1], [2]))
check("show: notes", (blocks["list"]["notes"][1], blocks["list"]["notes"][2]), ("In a game", "Sign in"))
check("show: nothing running at the end", blocks["list"]["current"], None)
check("show: count", (blocks["progress"]["value"], blocks["progress"]["label"]), (1.0, "3/3 · 1 ✗"))
check("show: other blocks filled", blocks["text"], "for Kemal")
check("show: a panel while running had a current item",
      any(dict((next(iter(b)), b[next(iter(b))]) for b in x["blocks"])["list"]["current"] is not None for x in renders),
      True)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "hub" / "app"))
import panels  # noqa: E402
check("show: the hub takes the panel", panels.check(last)[1], [])

# many items: a few rows while running, and at the end the renewed / failed ones with the skipped ones counted
many = ["good", "bad", "bad", "bad", "bad", "bad", "good", "broken"]
r = taskscripts.Runner(taskscripts.validate(SHOWN), {"accounts": many, "who": "x"}, events.append, lambda n: None, None,
                       show=shown.append, hide=hidden.append)
r.panels["run"] = SHOWN["steps"][0]
lp = r.loops["accounts"] = {"items": many, "state": ["done", "skipped", "skipped", "", "", "", "", ""],
                            "note": ["3 s", "In a game", "In a game", "", "", "", "", ""], "cur": 3}
mid = dict((next(iter(b)), b[next(iter(b))]) for b in r.render("run")["blocks"])
check("many: rows around the running one", (mid["list"]["items"], mid["list"]["current"]),
      (["bad", "bad", "bad"], 1))
lp.update(state=["done", "skipped", "skipped", "skipped", "skipped", "skipped", "done", "failed"], cur=None,
          note=["3 s", "In a game", "In a game", "In a game", "In a game", "In a game", "4 s", "Sign in"])
end = dict((next(iter(b)), b[next(iter(b))]) for b in r.render("run")["blocks"])
check("many: at the end the renewed and failed ones", (end["list"]["items"], end["list"]["failed"]),
      (["good", "broken"], [1]))
check("many: skipped ones counted by reason", [b["text"] for b in r.render("run")["blocks"] if "text" in b][0]["value"],
      "– 5 · In a game   ✓ 1")
check("many: the hub takes it", panels.check(r.render("run"))[1], [])

shown.clear()
taskscripts.Runner(taskscripts.validate({**SHOWN, "steps": [*SHOWN["steps"][:1], {"do": "hide"}]}),
                   {"accounts": ["a"], "who": "x"}, events.append, lambda n: None, None,
                   show=shown.append, hide=hidden.append).run()
check("hide: taken off", hidden[-1:], ["price-board-token.run"])

out = taskscripts.Runner(taskscripts.validate(SHOWN), {"accounts": ["good"], "who": "x"}, events.append,
                         lambda n: None, None, show=lambda panel: 1 / 0, hide=hidden.append).run()
check("show: a broken screen never stops the run", out["ok"], True)

# a loop with no show step of its own: its progress is on the screen anyway
shown.clear()
taskscripts.Runner(taskscripts.validate({**SHOWN, "steps": SHOWN["steps"][1:]}), {"accounts": ["good"], "who": "x"},
                   events.append, lambda n: None, None, show=shown.append, hide=hidden.append).run()
check("auto panel: shown for a loop", [next(iter(b)) for b in shown[-1]["blocks"]] if shown else None,
      ["progress", "list"])
shown.clear()
taskscripts.Runner(taskscripts.validate({**SHOWN, "steps": [{"do": "say", "text": "hi"}]}), {"accounts": [], "who": "x"},
                   events.append, lambda n: None, None, show=shown.append, hide=hidden.append).run()
check("auto panel: none without a loop", shown, [])

# a trial (dry): what reads runs, what acts is only counted
calls.clear()
desk.find = lambda text, window=None, limit=1, **k: {"found": []}
r = taskscripts.Runner(taskscripts.validate(GOOD), {"accounts": ["good", "good2"]}, events.append, lambda n: None, None,
                       dry=True)
out = r.run()
desk.find = real_find
check("dry: nothing acted (only waits read)", [c for c in calls if c[0] != "wait"], [])
check("dry: the acting steps counted", (out["ok"], out["dry"], out["not_done"]), (True, True, 2 + 2 * 4))
check("dry: reads ran (wait)", any(e.get("detail", "").startswith("LIBRARY") for e in r.log), True)
check("dry: an ai value is None", r.vars["rows"], None)

# warnings: a program not listed, a plugin tool not installed
w = taskscripts.warnings(taskscripts.validate({**GOOD, "steps": [{"do": "run", "program": "nope"}]}))
check("warning: unknown program", "no program 'nope'" in " ".join(w), True)
PLS = {**GOOD, "steps": [{"do": "plugin", "plugin": "steam", "tool": "sign_in"}, {"do": "steam", "not_playing": True}]}
check("warning: plugin tools not installed", len(taskscripts.warnings(taskscripts.validate(PLS), set())), 2)
check("no warning: plugin tools installed",
      taskscripts.warnings(taskscripts.validate(PLS), {("steam", "sign_in"), ("steam", "not_playing")}), [])
check("no plugin check when not known", taskscripts.warnings(taskscripts.validate(PLS)), [])

# the reference names every step
doc = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "SCRIPTS.md").read_text(encoding="utf-8")
check("docs/SCRIPTS.md has every op", [op for op in taskscripts.OPS if f"`{op}`" not in doc], [])

# STOP ends a running child at once (an ai step, a program), not after it finishes
import time  # noqa: E402
t0 = time.time()
try:
    taskscripts.run_child(["ping", "-n", "30", "127.0.0.1"], 60, lambda: time.time() - t0 > 1)
    check("stop ends a child", "no Stop raised")
except taskscripts.Stop:
    check("stop ends a child within 3 s", time.time() - t0 < 3)

print("\nall passed" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
