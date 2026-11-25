"""The hub's settings API against a local test hub on 8190 (python tools/settings_probe.py <key>)."""
import json
import sys
import time
import urllib.error
import urllib.request

B, KEY = "http://127.0.0.1:8190", sys.argv[1]
failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def req(path, body=None):
    r = urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None,
                               {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=90) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return {"http": e.code, **json.loads(e.read() or b"{}")}


def wait_up():
    time.sleep(2.5)
    for _ in range(40):
        try:
            urllib.request.urlopen(B + "/hello", timeout=2)
            return True
        except OSError:
            time.sleep(0.5)
    return False


r = req("/api/hub/llm/test", {"url": "https://api.openai.com/v1", "key": "sk-wrong", "model": "gpt-4.1-mini"})
check("llm test with a wrong key fails clearly", (r["ok"], "401" in (r.get("error", "") + r.get("models_error", ""))), (False, True))
check("default prompt readable", "You are {name}" in req("/api/hub/prompt")["system"], True)
svc = {s["id"]: s for s in req("/api/hub/services")["services"]}
check("four services listed", sorted(svc), ["memory", "search", "stt", "tts"])
r = req("/api/hub/plugins/install/mcp", {"id": "hue", "name": "Hue", "url": "http://127.0.0.1:9/mcp", "token": "abc123",
                                          "category": "home", "summary": "Lights"})
check("MCP server by address added, off", (r.get("ok"), r["plugin"]["enabled"], r["plugin"]["category"], r["plugin"]["kind"]),
      (True, False, "home", "url"))
check("same id asks to replace", req("/api/hub/plugins/install/mcp", {"id": "hue", "url": "http://x/mcp"}).get("exists"), "hue")
r = req("/api/hub/plugins/install/new", {"id": "hello", "name": "Hello", "summary": "Test"})
check("template plugin", r.get("ok"), True)
r = req("/api/hub/plugins", {"id": "hello", "enabled": True})
check("template runs when switched on", r["plugin"]["running"], True)
check("bad github url", req("/api/hub/plugins/install/github", {"url": "https://gitlab.com/a/b"}).get("error", "")[:6], "GitHub")
check("built-in cannot be removed", req("/api/hub/plugins/remove", {"id": "web"}).get("error"), "A built-in plugin cannot be removed, only switched off")
for pid in ("hue", "hello"):
    check(f"remove {pid}", req("/api/hub/plugins/remove", {"id": pid}).get("ok"), True)
check("only built-ins left", [p["id"] for p in req("/api/hub/plugins")["plugins"]], ["web"])
r = req("/api/hub/config", {"use_search": False, "instructions": "Keep it short."})
check("switching a service restarts the hub", (r.get("restart"), sorted(r.get("changed", []))), (True, ["instructions", "use_search"]))
check("hub back", wait_up(), True)
p = req("/api/hub/plugins")
check("search off: the web plugin is not loaded", [x["running"] for x in p["plugins"] if x["id"] == "web"], [False])
check("instructions in the prompt", req("/api/hub/config")["config"]["instructions"], "Keep it short.")
req("/api/hub/config", {"use_search": True, "instructions": ""})
check("hub back again", wait_up(), True)
print("all passed" if not failed else f"{failed} failed")
