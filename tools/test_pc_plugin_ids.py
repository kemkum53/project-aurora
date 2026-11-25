"""Aurora PC: a user plugin (a zip, a folder, the store, an MCP import) never takes the id of a plugin that comes
with the app; one already in the user's plugins folder with such an id is skipped. Run from pc/:
    cd pc && python -I ../tools/test_pc_plugin_ids.py"""
import json
import os
import pathlib
import sys
import tempfile

TMP = pathlib.Path(tempfile.mkdtemp())
os.environ["AURORA_HOME"] = str(TMP / "home")
sys.path.insert(0, ".")
import agent  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def folder(pid, where=None):
    d = where or TMP / "src" / pid
    d.mkdir(parents=True)
    (d / "plugin.json").write_text(json.dumps({"id": pid, "name": pid, "version": "0.1.0",
                                               "server": {"command": "python", "args": ["server.py"]}}))
    return d


agent.USER_PLUGINS = TMP / "home" / "plugins"
agent.USER_PLUGINS.mkdir(parents=True, exist_ok=True)
check("built-ins known, also another system's", {"windows", "linux", "browser", "agents"} <= agent.builtin_ids(), True)
for pid in ("windows", "linux", "agents"):
    try:
        agent._place(folder(pid))
        check(f"install as {pid!r} refused", False, True)
    except ValueError as e:
        check(f"install as {pid!r} refused", "comes with Aurora PC" in str(e), True)
check("nothing placed", sorted(p.name for p in agent.USER_PLUGINS.iterdir()), [])
check("another id installs", agent._place(folder("mything")), "mything")
folder("browser", agent.USER_PLUGINS / "browser")         # put there by hand, or by an older version
found = agent.PLUGINS.discover()
check("a user folder with a built-in's id is skipped", (found["browser"][2], str(found["browser"][1].parent)),
      (True, str(agent.APP / "plugins")))
check("the user's own still found", found["mything"][2], False)
print("ALL OK" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
