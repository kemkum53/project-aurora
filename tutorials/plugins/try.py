"""Try a plugin on your own computer, without a hub: start it as the hub would, list its tools, call one.

    python tutorials/plugins/try.py tutorials/plugins/hello
    python tutorials/plugins/try.py tutorials/plugins/hello greet '{"name": "Ada"}'
    python tutorials/plugins/try.py tutorials/plugins/hello greet '{"name": "Ada"}' --settings '{"style": "excited", "repeat": 2}'

It passes the settings the way the hub does (AURORA_PLUGIN_SETTINGS, the defaults from plugin.json filled in),
puts the plugin kit (packages/plugin/aurora_plugin.py) on the path, and prints what the plugin answers: its tools, the result of
the call, and its context text.
"""

import argparse
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", help="the plugin folder (with plugin.json)")
    ap.add_argument("tool", nargs="?", help="a tool to call")
    ap.add_argument("args", nargs="?", default="{}", help="the tool's arguments as JSON")
    ap.add_argument("--settings", default="{}", help="settings as JSON (over the defaults in plugin.json)")
    ap.add_argument("--pc", action="store_true", help="an Aurora PC plugin (on by itself for pc/ and store/pc/)")
    a = ap.parse_args()

    folder = pathlib.Path(a.folder).resolve()
    m = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
    props = (m.get("settings") or {}).get("properties") or {}
    settings = {**{k: v["default"] for k, v in props.items() if "default" in v}, **json.loads(a.settings)}
    srv = m.get("server") or {}
    cmd = srv.get("command") or "python"
    cmd = [sys.executable if cmd in ("python", "python3") else cmd, *srv.get("args", [])]
    # A PC plugin has Aurora PC's folder on its path too (its lang, common, ...), as the app gives it
    pc = a.pc or any(part in folder.parts for part in ("pc",)) or (ROOT / "store" / "pc") in folder.parents
    path = [str(ROOT / "packages" / "plugin")] + ([str(ROOT / "pc"), str(ROOT / "packages" / "lang")] if pc else [])
    env = {**os.environ, "AURORA_PLUGIN_ID": m["id"], "AURORA_PLUGIN_SETTINGS": json.dumps(settings),
           "PYTHONPATH": os.pathsep.join(path), "PYTHONIOENCODING": "utf-8", "AURORA_HOST": "none"}

    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    if a.tool:
        msgs.append({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                     "params": {"name": a.tool, "arguments": json.loads(a.args)}})
    if m.get("context"):
        msgs.append({"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "aurora://context"}})

    proc = subprocess.Popen(cmd, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8")
    want = {x["id"] for x in msgs if "id" in x}
    for x in msgs:
        proc.stdin.write(json.dumps(x) + "\n")
    proc.stdin.flush()
    answers = {}
    while want - answers.keys():
        line = proc.stdout.readline()
        if not line:
            break
        try:
            r = json.loads(line)
        except ValueError:
            print("not JSON on stdout (print() goes to the hub's protocol; log with sys.stderr):", line.rstrip())
            continue
        if r.get("id") in want:
            answers[r["id"]] = r
    proc.stdin.close()
    proc.wait(timeout=10)
    err = proc.stderr.read().strip()

    print(f"{m.get('name')} ({m['id']})  settings: {json.dumps(settings, ensure_ascii=False)}\n")
    for t in (answers.get(2, {}).get("result") or {}).get("tools", []):
        print(f"  tool {t['name']}: {t['description']}")
        for k, v in (t.get("inputSchema") or {}).get("properties", {}).items():
            print(f"       {k}: {v.get('type', '')}  {v.get('description', '')}")
    if 3 in answers:
        r = answers[3]
        out = r.get("result") or r.get("error")
        print(f"\n{a.tool} ->")
        for c in (out or {}).get("content", []) if isinstance(out, dict) else []:
            print("  " + (c.get("text") if c.get("type") == "text" else f"[{c.get('type')}]"))
        if isinstance(out, dict) and (out.get("isError") or "message" in out):
            print("  (error)", out.get("message", ""))
    if 4 in answers:
        text = ((answers[4].get("result") or {}).get("contents") or [{}])[0].get("text", "")
        print(f"\ncontext: {text}")
    if err:
        print("\nstderr:\n" + err)
    if want - answers.keys():
        print("\nThe plugin stopped before it answered everything (see stderr above).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
